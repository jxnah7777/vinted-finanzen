import datetime, email, imaplib, json, os, re, urllib.request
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
        print(f"[{owner}] Uebersprungen (Mail-Secrets nicht gesetzt).")
        return []

    since_date = (datetime.date.today() - datetime.timedelta(days=3)).strftime("%d-%b-%Y")
    imap = imaplib.IMAP4_SSL(IMAP_HOST, IMAP_PORT)
    imap.login(user, password)
    imap.select("INBOX")
    typ, data = imap.search(None, f'(SINCE "{since_date}")')
    ids = data[0].split() if typ == "OK" and data[0] else []

    entries = []
    for msg_id in ids[-80:]:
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
    imap.logout()
    print(f"[{owner}] Erkannte Vinted-Eintraege: {len(entries)}")
    return entries

def main():
    accounts = [
        ("Jonah", os.environ.get("IMAP_USER_JONAH", "").strip(), os.environ.get("IMAP_PASS_JONAH", "")),
        ("Mats",  os.environ.get("IMAP_USER_MATS", "").strip(),  os.environ.get("IMAP_PASS_MATS", "")),
    ]

    all_entries = []
    for owner, user, pw in accounts:
        all_entries.extend(fetch_mailbox(owner, user, pw))

    if not all_entries:
        print("Keine neuen Vinted-Buchungen fuer Jonah oder Mats gefunden.")
        return

    url = f"{SUPABASE_URL}/rest/v1/ledger_entries?on_conflict=type,owner,date,title,amount"
    req = urllib.request.Request(
        url,
        data=json.dumps(all_entries, ensure_ascii=False).encode("utf-8"),
        headers={
            "apikey": SUPABASE_KEY,
            "Authorization": f"Bearer {SUPABASE_KEY}",
            "Content-Type": "application/json",
            "Prefer": "resolution=ignore-duplicates,return=minimal",
        },
        method="POST",
    )
    with urllib.request.urlopen(req) as resp:
        print(f"Sync OK ({resp.status}) | Gesamt geprueft: {len(all_entries)}")

if __name__ == "__main__":
    main()
