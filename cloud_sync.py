import email
from email.header import decode_header
from email.utils import parsedate_to_datetime
import html as html_lib
import imaplib
import json
import os
import re
from datetime import datetime, timezone

LEDGER_FILE = "ledger.json"
WEB_LEDGER_FILE = os.path.join("web_app", "ledger.json")
WEB_INDEX_FILE = os.path.join("web_app", "index.html")
PROCESSED_FILE = "processed_emails.json"

IMAP_HOST = os.getenv("IMAP_HOST", "imap.gmail.com")
MAX_MAILS_PER_ACCOUNT = int(os.getenv("MAX_MAILS_PER_ACCOUNT", "250"))

# Mails mit Angeboten / Preisvorschlägen sind KEINE abgeschlossenen Käufe oder Verkäufe
OFFER_PATTERNS = [
    r"preisvorschlag",
    r"angebot erhalten",
    r"angebot gesendet",
    r"neues angebot",
    r"ein angebot gemacht",
    r"hat dir ein angebot",
    r"gegenangebot",
    r"offer received",
    r"new offer",
    r"made an offer",
    r"counteroffer",
]

SALE_PATTERNS = [
    r"dein artikel wurde gekauft",
    r"du hast einen artikel verkauft",
    r"artikel verkauft",
    r"verkauf bestätigt",
    r"versandschein",
    r"paket versenden",
    r"your item was sold",
    r"you sold an item",
    r"item sold",
]

BUY_PATTERNS = [
    r"bestellung bestätigt",
    r"deine bestellung",
    r"vielen dank für deinen kauf",
    r"zahlung abgeschlossen",
    r"kauf bestätigt",
    r"order confirmed",
    r"payment completed",
]


def load_json_list(path):
    if not os.path.exists(path):
        return []
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, list) else []
    except Exception:
        return []


def load_processed_ids(path):
    if not os.path.exists(path):
        return set()
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, list):
            return set(str(x) for x in data)
        if isinstance(data, dict) and isinstance(data.get("ids"), list):
            return set(str(x) for x in data["ids"])
    except Exception:
        pass
    return set()


def save_processed_ids(path, ids_set):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(sorted(list(ids_set)), f, ensure_ascii=False, indent=2)


def decode_mime_words(raw_val):
    if not raw_val:
        return ""
    parts = []
    for chunk, enc in decode_header(raw_val):
        if isinstance(chunk, bytes):
            charset = enc or "utf-8"
            try:
                parts.append(chunk.decode(charset, errors="replace"))
            except LookupError:
                parts.append(chunk.decode("utf-8", errors="replace"))
        else:
            parts.append(str(chunk))
    return "".join(parts).strip()


def extract_email_date(msg):
    raw_date = msg.get("Date")
    if raw_date:
        try:
            dt = parsedate_to_datetime(raw_date)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.astimezone().strftime("%d.%m.%Y")
        except Exception:
            pass
    return datetime.now().strftime("%d.%m.%Y")


def extract_plain_text(msg):
    texts = []
    if msg.is_multipart():
        for part in msg.walk():
            c_type = (part.get_content_type() or "").lower()
            c_disp = str(part.get("Content-Disposition") or "").lower()
            if "attachment" in c_disp:
                continue
            if c_type in ("text/plain", "text/html"):
                payload = part.get_payload(decode=True)
                if not payload:
                    continue
                charset = part.get_content_charset() or "utf-8"
                try:
                    decoded = payload.decode(charset, errors="replace")
                except LookupError:
                    decoded = payload.decode("utf-8", errors="replace")
                if c_type == "text/html":
                    decoded = re.sub(r"<[^>]+>", " ", decoded)
                    decoded = html_lib.unescape(decoded)
                texts.append(decoded)
    else:
        c_type = (msg.get_content_type() or "").lower()
        payload = msg.get_payload(decode=True)
        if payload:
            charset = msg.get_content_charset() or "utf-8"
            try:
                decoded = payload.decode(charset, errors="replace")
            except LookupError:
                decoded = payload.decode("utf-8", errors="replace")
            if c_type == "text/html":
                decoded = re.sub(r"<[^>]+>", " ", decoded)
                decoded = html_lib.unescape(decoded)
            texts.append(decoded)

    combined = "\n".join(texts)
    return re.sub(r"\s+", " ", combined).strip()


def parse_amount_eur(text):
    euro_matches = re.findall(r"(?:€\s*)?(\d{1,4}(?:[.,]\d{2}))\s*€|€\s*(\d{1,4}(?:[.,]\d{2}))", text)
    for a, b in euro_matches:
        raw = a or b
        if raw:
            try:
                val = round(float(raw.replace(",", ".")), 2)
                if 0.01 <= val <= 5000.0:
                    return val
            except ValueError:
                pass
    return None


def classify_mail(subject, body):
    subj_low = (subject or "").lower()
    haystack = f"{subject} {body}".lower()

    # Reine Angebots- / Preisvorschlags-Mails immer ignorieren
    if any(re.search(p, subj_low) for p in OFFER_PATTERNS):
        return None
    if any(re.search(p, haystack) for p in OFFER_PATTERNS) and not any(
        re.search(p, haystack) for p in (SALE_PATTERNS + BUY_PATTERNS)
    ):
        return None

    is_sale = any(re.search(p, haystack) for p in SALE_PATTERNS)
    is_buy = any(re.search(p, haystack) for p in BUY_PATTERNS)

    if is_sale and not is_buy:
        return "verkauf"
    if is_buy and not is_sale:
        return "kauf"
    return None


def clean_title(subject):
    title = re.sub(r"\s+", " ", subject or "").strip()
    return title[:120] if title else "Vinted-Buchung"


def entry_signature(entry):
    amt = round(float(entry.get("amount", 0) or 0), 2)
    return (
        str(entry.get("date", "")).strip(),
        str(entry.get("type", "")).strip().lower(),
        f"{amt:.2f}",
        str(entry.get("owner", "")).strip().lower(),
    )


def fetch_account_entries(owner, email_addr, app_pass, processed_ids):
    if not email_addr or not app_pass:
        print(f"Hinweis {owner}: Zugangsdaten nicht gesetzt, überspringe.")
        return []

    found = []
    imap = None
    try:
        imap = imaplib.IMAP4_SSL(IMAP_HOST)
        imap.login(email_addr, app_pass)
        imap.select("INBOX")

        status, data = imap.search(None, '(FROM "vinted")')
        if status != "OK" or not data or not data[0]:
            status, data = imap.search(None, "ALL")

        msg_ids = data[0].split() if (status == "OK" and data and data[0]) else []
        recent_ids = msg_ids[-MAX_MAILS_PER_ACCOUNT:]

        for mid in recent_ids:
            mid_str = mid.decode("utf-8", errors="ignore")
            uid = f"{email_addr.lower()}:{mid_str}"
            if uid in processed_ids:
                continue

            res, msg_data = imap.fetch(mid, "(RFC822)")
            if res != "OK" or not msg_data or not msg_data[0]:
                continue

            raw_email = msg_data[0][1]
            if not isinstance(raw_email, (bytes, bytearray)):
                continue

            msg = email.message_from_bytes(raw_email)
            subject = decode_mime_words(msg.get("Subject", ""))
            body = extract_plain_text(msg)
            tx_type = classify_mail(subject, body)
            amount = parse_amount_eur(f"{subject} {body}")

            processed_ids.add(uid)

            if tx_type and amount is not None:
                found.append({
                    "date": extract_email_date(msg),
                    "type": tx_type,
                    "amount": amount,
                    "title": clean_title(subject),
                    "owner": owner,
                    "source": "email_imap",
                })
    except Exception as exc:
        print(f"Fehler bei {owner}: {exc}")
    finally:
        if imap is not None:
            try:
                imap.logout()
            except Exception:
                pass

    return found


def write_outputs(ledger):
    os.makedirs("web_app", exist_ok=True)
    serialized = json.dumps(ledger, ensure_ascii=False, indent=2)

    with open(LEDGER_FILE, "w", encoding="utf-8") as f:
        f.write(serialized + "\n")

    with open(WEB_LEDGER_FILE, "w", encoding="utf-8") as f:
        f.write(serialized + "\n")

    if os.path.exists(WEB_INDEX_FILE):
        with open(WEB_INDEX_FILE, "r", encoding="utf-8") as f:
            html_content = f.read()

        pattern = re.compile(
            r'(<script\s+id="embedded-ledger"\s+type="application/json">\s*)(.*?)(\s*</script>)',
            re.DOTALL,
        )
        embedded_json = json.dumps(ledger, ensure_ascii=False)
        if pattern.search(html_content):
            new_html = pattern.sub(rf"\g<1>{embedded_json}\g<3>", html_content, count=1)
            with open(WEB_INDEX_FILE, "w", encoding="utf-8") as f:
                f.write(new_html)


def main():
    ledger = load_json_list(LEDGER_FILE)
    if not ledger:
        ledger = load_json_list(WEB_LEDGER_FILE)

    processed_ids = load_processed_ids(PROCESSED_FILE)
    existing_sigs = {entry_signature(e) for e in ledger}

    accounts = [
        ("Jonah", os.getenv("JONAH_EMAIL", "").strip(), os.getenv("JONAH_PASS", "").strip()),
        ("Mats", os.getenv("MATS_EMAIL", "").strip(), os.getenv("MATS_PASS", "").strip()),
    ]

    added_count = 0
    for owner, addr, pwd in accounts:
        new_candidates = fetch_account_entries(owner, addr, pwd, processed_ids)
        for item in new_candidates:
            sig = entry_signature(item)
            if sig in existing_sigs:
                continue
            ledger.append(item)
            existing_sigs.add(sig)
            added_count += 1

    write_outputs(ledger)
    save_processed_ids(PROCESSED_FILE, processed_ids)
    print(f"Fertig. Neu hinzugefügt: {added_count} (Gesamt: {len(ledger)})")


if __name__ == "__main__":
    main()