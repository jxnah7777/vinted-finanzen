import argparse, datetime, email, imaplib, json, os, re, urllib.error, urllib.parse, urllib.request
from email.header import decode_header

def load_dotenv_if_present(path=".env"):
    if not os.path.exists(path):
        return
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))

load_dotenv_if_present()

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

    sale_keys = ("verkauft", "auszahlung", "bestellung versenden", "geldbeutel", "sold", "payout")
    buy_keys = ("bestellung bestätigt", "bezahlt", "purchased", "gekauft")

    if any(k in combined for k in sale_keys):
        entry_type = "verkauf"
    elif any(k in combined for k in buy_keys):
        entry_type = "kauf"
    else:
        return None

    m_amt = re.search(r"(?:€|eur\s*)?(\d+[.,]\d{2})\s*(?:€|eur)?", combined)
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

def fetch_mailbox(owner, user, password, days=3, limit=30):
    if not user or not password:
        print(f"[{owner}] Uebersprungen (Mail-Secrets nicht gesetzt).", flush=True)
        return []

    since_date = (datetime.date.today() - datetime.timedelta(days=days)).strftime("%d-%b-%Y")
    print(f"[{owner}] Verbinde zu {IMAP_HOST} (seit {since_date})...", flush=True)
    imap = imaplib.IMAP4_SSL(IMAP_HOST, IMAP_PORT, timeout=15)
    imap.login(user, password)
    imap.select("INBOX", readonly=True)

    typ, data = imap.search(None, f'(SINCE "{since_date}" FROM "vinted")')
    ids = data[0].split() if typ == "OK" and data[0] else []
    selected = ids[-limit:]
    print(f"[{owner}] Gefundene Vinted-Mails: {len(ids)} (verarbeite {len(selected)})", flush=True)

    entries = []
    for idx, msg_id in enumerate(selected, start=1):
        try:
            typ, msg_data = imap.fetch(msg_id, "(RFC822)")
        except Exception as e:
            print(f"[{owner}] Fetch-Fehler bei Mail {idx}/{len(selected)}: {e}", flush=True)
            continue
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
        if idx % 10 == 0 or idx == len(selected):
            print(f"[{owner}] Fortschritt: {idx}/{len(selected)} Mails geprueft", flush=True)
    try:
        imap.logout()
    except Exception:
        pass
    print(f"[{owner}] Erkannte Vinted-Eintraege: {len(entries)}", flush=True)
    return entries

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
    q = urllib.parse.urlencode({"select": "type,owner,date,title,amount", "limit": "2000"})
    req = urllib.request.Request(f"{SUPABASE_URL}/rest/v1/ledger_entries?{q}", headers=headers, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            rows = json.loads(resp.read().decode("utf-8"))
            return {norm_key(r) for r in rows}
    except urllib.error.HTTPError as e:
        print("Warnung beim Laden bestehender Eintraege:", e.code, e.read().decode("utf-8", errors="replace"), flush=True)
        return set()

def insert_entries(headers, rows):
    if not rows:
        return
    req = urllib.request.Request(
        f"{SUPABASE_URL}/rest/v1/ledger_entries",
        data=json.dumps(rows).encode("utf-8"),
        headers={**headers, "Prefer": "return=minimal"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        resp.read()

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--days", type=int, default=3)
    parser.add_argument("--limit", type=int, default=30)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    headers = {
        "apikey": SUPABASE_KEY,
        "Authorization": f"Bearer {SUPABASE_KEY}",
        "Content-Type": "application/json",
    }

    existing = load_existing_keys(headers)
    total_inserted = 0

    for owner, u_env, p_env in [
        ("Jonah", "IMAP_USER_JONAH", "IMAP_PASS_JONAH"),
        ("Mats", "IMAP_USER_MATS", "IMAP_PASS_MATS"),
    ]:
        fetched = fetch_mailbox(owner, os.environ.get(u_env, ""), os.environ.get(p_env, ""), days=args.days, limit=args.limit)
        owner_new = []
        for item in fetched:
            k = norm_key(item)
            if k not in existing:
                owner_new.append(item)
                existing.add(k)
        print(f"[{owner}] Neue Eintraege: {len(owner_new)}", flush=True)
        if not args.dry_run and owner_new:
            insert_entries(headers, owner_new)
            total_inserted += len(owner_new)
            print(f"[{owner}] In Supabase gespeichert.", flush=True)

    print(f"Sync abgeschlossen. Neu eingefuegt gesamt: {total_inserted}", flush=True)

if __name__ == "__main__":
    main()
