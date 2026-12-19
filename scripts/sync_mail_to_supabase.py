import datetime, email, imaplib, json, os, re, urllib.error, urllib.parse, urllib.request
import signal
from email.header import decode_header

IMAP_HOST = os.environ["IMAP_HOST"].strip()
IMAP_PORT = int(os.environ.get("IMAP_PORT", "993"))
SUPABASE_URL = os.environ["SUPABASE_URL"].rstrip("/")
SUPABASE_KEY = os.environ["SUPABASE_SERVICE_ROLE_KEY"].strip()

def decode_mime(val):
    if not val:
        return ""
    parts = decode_header(val)
    out = []
    for data, enc in parts:
        if isinstance(data, bytes):
            out.append(data.decode(enc or "utf-8", errors="replace"))
        else:
            out.append(str(data))
    return "".join(out)

def extract_text(msg):
    chunks = []
    if msg.is_multipart():
        for part in msg.walk():
            ctype = part.get_content_type()
            if ctype in ("text/plain", "text/html"):
                payload = part.get_payload(decode=True)
                if payload:
                    txt = payload.decode(part.get_content_charset() or "utf-8", errors="replace")
                    if ctype == "text/html":
                        txt = re.sub(r"<[^>]+>", " ", txt)
                    chunks.append(txt)
    else:
        payload = msg.get_payload(decode=True)
        if payload:
            chunks.append(payload.decode(msg.get_content_charset() or "utf-8", errors="replace"))
    return re.sub(r"\s+", " ", " ".join(chunks)).strip()

def looks_like_tx_subject(subject):
    s = (subject or "").lower()
    return any(k in s for k in (
        "verkauft", "auszahlung", "bestellung versenden", "sold",
        "gekauft", "bestellung bestätigt", "bezahlt", "purchased"
    ))

def parse_vinted_mail(subject, body, mail_date, owner):
    combined = f"{subject} {body}".lower()
    if "vinted" not in combined:
        return None
    if any(k in combined for k in ("verkauft", "auszahlung", "bestellung versenden", "sold")):
        entry_type = "verkauf"
    elif any(k in combined for k in ("gekauft", "bestellung bestätigt", "bezahlt", "purchased")):
        entry_type = "kauf"
    else:
        return None

    m_amt = re.search(r"(\d+[.,]\d{2})\s*(?:€|eur)", combined)
    if not m_amt:
        return None
    amount = round(float(m_amt.group(1).replace(",", ".")), 2)
    if amount <= 0:
        return None

    title = re.sub(r"^(fwd?:|aw:|re:)\s*", "", subject, flags=re.I).strip() or "Vinted Artikel"
    title = title[:120]
    return {
        "type": entry_type,
        "owner": owner,
        "title": title,
        "amount": amount,
        "date": mail_date,
        "source": "email_auto",
    }

def fetch_mailbox(owner, user, password):
    if not user or not password:
        print(f"[{owner}] Uebersprungen (Mail-Secrets nicht gesetzt).", flush=True)
        return []

    since_date = (datetime.date.today() - datetime.timedelta(days=1)).strftime("%d-%b-%Y")
    print(f"[{owner}] Verbinde zu {IMAP_HOST} (seit {since_date})...", flush=True)
    def _imap_alarm(signum, frame):
            raise TimeoutError("IMAP mailbox timeout")
        signal.signal(signal.SIGALRM, _imap_alarm)
        signal.alarm(35)
        imap = imaplib.IMAP4_SSL(IMAP_HOST, IMAP_PORT, timeout=12)
    try:
        imap.login(user, password)
        imap.select("INBOX", readonly=True)

        typ, data = imap.search(None, f'(SINCE "{since_date}" FROM "vinted")')
        ids = data[0].split() if typ == "OK" and data[0] else []
        print(f"[{owner}] Gefundene Vinted-Mails: {len(ids)}", flush=True)

        entries = []
        for msg_id in ids[-10:]:
            # Schneller Header-Vorfilter vor vollem RFC822-Download
            typ, hdr_data = imap.fetch(msg_id, "(BODY.PEEK[HEADER.FIELDS (SUBJECT DATE)])")
            if typ != "OK" or not hdr_data or not hdr_data[0]:
                continue
            hdr_msg = email.message_from_bytes(hdr_data[0][1])
            subj = decode_mime(hdr_msg.get("Subject"))
            if not looks_like_tx_subject(subj):
                continue

            typ, msg_data = imap.fetch(msg_id, "(RFC822)")
            if typ != "OK" or not msg_data or not msg_data[0]:
                continue
            msg = email.message_from_bytes(msg_data[0][1])
            subject = decode_mime(msg.get("Subject"))
            body = extract_text(msg)
            parsed_dt = email.utils.parsedate_to_datetime(msg.get("Date")) if msg.get("Date") else datetime.datetime.now()
            mail_date = parsed_dt.strftime("%d.%m.%Y")
            item = parse_vinted_mail(subject, body, mail_date, owner)
            if item:
                entries.append(item)
        print(f"[{owner}] Erkannte Vinted-Eintraege: {len(entries)}", flush=True)
        return entries
    except Exception as exc:
        print(f"[{owner}] Warnung/Fehler beim IMAP-Sync: {exc}", flush=True)
        return []
    finally:
        try:
            signal.alarm(0)
        except Exception:
            pass
        try:
            imap.logout()
        except Exception:
            pass

def norm_key(item):
    title = re.sub(r"\s+", " ", str(item.get("title", "")).strip()).lower()
    return (
        str(item.get("type", "")).strip().lower(),
        str(item.get("owner", "")).strip().lower(),
        str(item.get("date", "")).strip(),
        title,
        round(float(item.get("amount", 0)), 2),
    )

def load_existing_keys(headers):
    q = urllib.parse.urlencode({"select": "type,owner,date,title,amount", "limit": "5000"})
    req = urllib.request.Request(f"{SUPABASE_URL}/rest/v1/ledger_entries?{q}", headers=headers, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            rows = json.loads(resp.read().decode("utf-8"))
            return {norm_key(r) for r in rows}
    except urllib.error.HTTPError as e:
        print("Warnung beim Laden bestehender Eintraege:", e.code, e.read().decode("utf-8", errors="replace"), flush=True)
        return set()

def main():
    accounts = [
        ("Jonah", os.environ.get("IMAP_USER_JONAH", "").strip(), os.environ.get("IMAP_PASS_JONAH", "")),
        ("Mats",  os.environ.get("IMAP_USER_MATS", "").strip(),  os.environ.get("IMAP_PASS_MATS", "")),
    ]

    all_entries = []
    for owner, user, pw in accounts:
        all_entries.extend(fetch_mailbox(owner, user, pw))

    if not all_entries:
        print("Keine neuen Vinted-Buchungen fuer Jonah oder Mats gefunden.", flush=True)
        return

    headers = {
        "apikey": SUPABASE_KEY,
        "Authorization": f"Bearer {SUPABASE_KEY}",
        "Content-Type": "application/json",
        "Prefer": "return=minimal",
    }

    existing = load_existing_keys(headers)
    new_entries = []
    seen_batch = set()
    for item in all_entries:
        if float(item.get("amount", 0)) <= 0:
            continue
        k = norm_key(item)
        if k not in existing and k not in seen_batch:
            seen_batch.add(k)
            new_entries.append(item)

    if not new_entries:
        print(f"Alles aktuell (alle {len(all_entries)} Eintraege bereits vorhanden).", flush=True)
        return

    req = urllib.request.Request(
        f"{SUPABASE_URL}/rest/v1/ledger_entries",
        data=json.dumps(new_entries, ensure_ascii=False).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            print(f"Sync OK ({resp.status}) | Neu eingefuegt: {len(new_entries)} / Geprueft: {len(all_entries)}", flush=True)
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="replace")
        print(f"Supabase Fehler {e.code}: {body}", flush=True)
        raise

if __name__ == "__main__":
    main()