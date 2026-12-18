import ast
import email
import html
import imaplib
import json
import os
import re
import socket
import sys
import time
from datetime import datetime
from email.header import decode_header
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any

BOT_FILE = Path("live_button_bot.py")
LEDGER_PATH = "ledger.json"
BATCH_SIZE = int(os.getenv("SYNC_BATCH_SIZE", "250"))

NEEDED_FUNCS = {
    "load_ledger",
    "save_ledger",
    "_append_to_archive",
    "load_processed_mails",
    "save_processed_mails",
    "_decode_mime",
    "_extract_email_body",
    "_clean_mail_text",
    "_parse_vinted_email",
    "fetch_new_vinted_entries_sync",
}


def load_sync_namespace() -> dict[str, Any]:
    source = BOT_FILE.read_text(encoding="utf-8-sig")
    tree = ast.parse(source, filename=str(BOT_FILE))

    selected_nodes = [
        node for node in tree.body
        if isinstance(node, ast.FunctionDef) and (
            node.name in NEEDED_FUNCS
            or (
                node.name.startswith("_")
                and any(k in node.name.lower() for k in ("mail", "text", "html", "parse"))
            )
        )
    ]
    mod = ast.Module(body=selected_nodes, type_ignores=[])
    code = compile(mod, filename=str(BOT_FILE), mode="exec")

    ns: dict[str, Any] = {
        "__name__": "cloud_sync_extracted",
        "Any": Any,
        "LEDGER_PATH": LEDGER_PATH,
        "ARCHIVE_PATH": "ledger_archive.json",
        "PROCESSED_MAILS_PATH": "processed_mails.json",
        "json": json,
        "html": html,
        "os": os,
        "re": re,
        "email": email,
        "imaplib": imaplib,
        "datetime": datetime,
        "decode_header": decode_header,
        "parsedate_to_datetime": parsedate_to_datetime,
        "Path": Path,
    }
    import email.message as _email_message
    ns["email"] = email
    ns["email"].message = _email_message
    exec(code, ns)
    return ns


def get_accounts() -> list[dict[str, Any]]:
    jonah_email = os.getenv("GMAIL_JONAH_EMAIL")
    jonah_pw = os.getenv("GMAIL_JONAH_APP_PASSWORD")
    mats_email = os.getenv("GMAIL_MATS_EMAIL")
    mats_pw = os.getenv("GMAIL_MATS_APP_PASSWORD")

    accounts: list[dict[str, Any]] = []
    if jonah_email and jonah_pw:
        accounts.append({
            "owner": "Jonah",
            "imap_host": "imap.gmail.com",
            "imap_port": 993,
            "email": jonah_email,
            "password": jonah_pw,
        })
    if mats_email and mats_pw:
        accounts.append({
            "owner": "Mats",
            "imap_host": "imap.gmail.com",
            "imap_port": 993,
            "email": mats_email,
            "password": mats_pw,
        })

    if accounts:
        return accounts

    cfg_path = Path("config.json")
    if cfg_path.exists():
        cfg = json.loads(cfg_path.read_text(encoding="utf-8-sig"))
        return cfg.get("email_accounts") or []

    return []


def connect_imap(acc: dict[str, Any]) -> imaplib.IMAP4_SSL:
    host = str(acc.get("imap_host") or "").strip()
    port = int(acc.get("imap_port") or 993)
    user = str(acc.get("email") or "").strip()
    pw = str(acc.get("password") or "").strip()
    mail = imaplib.IMAP4_SSL(host, port)
    mail.login(user, pw)
    mail.select("INBOX")
    return mail


def main() -> None:
    socket.setdefaulttimeout(25)
    accounts = get_accounts()
    if not accounts:
        print("Keine email_accounts gefunden.", flush=True)
        return

    ns = load_sync_namespace()
    processed = ns["load_processed_mails"]()
    entries = ns["load_ledger"]()
    total_added = 0

    for acc in accounts:
        t0 = time.time()
        owner = str(acc.get("owner") or "Unbekannt").strip()
        user = str(acc.get("email") or "").strip()
        pw = str(acc.get("password") or "").strip()
        if not user or not pw or "APP_PASSWORT" in pw:
            continue

        print(f"[{owner}] Lade Vinted-Mail-IDs...", flush=True)
        try:
            mail = connect_imap(acc)
        except Exception as exc:
            print(f"[{acc.get('owner', 'Account')}] IMAP-Login fehlgeschlagen, ?berspringe: {exc}")
            continue
        status, data = mail.search(None, '(FROM "vinted")')
        msg_ids = data[0].split() if (status == "OK" and data and data[0]) else []
        mail.logout()

        pending = [mid for mid in msg_ids if f"{user}:{mid.decode(errors='ignore')}" not in processed]
        print(f"[{owner}] Gesamt: {len(msg_ids)} | Noch offen: {len(pending)}", flush=True)

        acc_added = 0
        for start in range(0, len(pending), BATCH_SIZE):
            chunk = pending[start:start + BATCH_SIZE]
            batch_added = 0
            batch_changed = False

            for attempt in range(2):
                try:
                    mail = connect_imap(acc)
                    for mid in chunk:
                        uid_key = f"{user}:{mid.decode(errors='ignore')}"
                        if uid_key in processed:
                            continue
                        st, msg_data = mail.fetch(mid, "(RFC822)")
                        if st != "OK" or not msg_data or not isinstance(msg_data[0], tuple):
                            continue
                        msg = email.message_from_bytes(msg_data[0][1])
                        subj = ns["_decode_mime"](msg.get("Subject"))
                        body = ns["_extract_email_body"](msg)
                        parsed = ns["_parse_vinted_email"](subj, body)
                        processed.add(uid_key)
                        batch_changed = True
                        if parsed:
                            kind, amount, title = parsed
                            try:
                                mail_dt = parsedate_to_datetime(msg.get("Date"))
                                mail_date_str = mail_dt.strftime("%d.%m.%Y")
                            except Exception:
                                mail_date_str = datetime.now().strftime("%d.%m.%Y")
                            entries.append({
                                "type": kind,
                                "amount": amount,
                                "title": title,
                                "owner": owner,
                                "source": "email",
                                "date": mail_date_str,
                            })
                            batch_added += 1
                    mail.logout()
                    break
                except Exception as exc:
                    print(f"[{owner}] Batch-Fehler (Versuch {attempt + 1}/2): {exc}", flush=True)
                    try:
                        mail.logout()
                    except Exception:
                        pass
                    time.sleep(2)

            if batch_added > 0:
                ns["save_ledger"](entries)
                acc_added += batch_added
                total_added += batch_added
            if batch_changed:
                ns["save_processed_mails"](processed)

            done = min(start + len(chunk), len(pending))
            print(
                f"[{owner}] {done}/{len(pending)} verarbeitet | +{batch_added} Buchungen in Batch | {time.time() - t0:.1f}s",
                flush=True,
            )

        print(f"[{owner}] Komplett fertig (+{acc_added} Buchungen).", flush=True)

    print(f"GESAMT FERTIG: {total_added} neue Buchung(en) in {LEDGER_PATH}.", flush=True)


if __name__ == "__main__":
    sys.exit(main() or 0)
