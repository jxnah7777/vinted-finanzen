import argparse, datetime, email, imaplib, json, os, re, urllib.error, urllib.parse, urllib.request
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

def extract_amount(subject, body):
    for src in (subject.lower(), body.lower()):
        for pat in (
            r"(?:gesamt|summe|bezahlt|auszahlung|preis|betrag)[^\d]{0,25}(\d+[.,]\d{2})\s*(?:€|eur)",
            r"(\d+[.,]\d{2})\s*(?:€|eur)",
            r"(?:€|eur)\s*(\d+[.,]\d{2})",
        ):
            m = re.search(pat, src)
            if m:
                val = round(float(m.group(1).replace(",", ".")), 2)
                if val > 0:
                    return val
    return None

def parse_vinted_mail(subject, body, mail_date, owner):
    subj_l = subject.lower()
    body_l = body.lower()
    combined = f"{subj_l} {body_l}"
    if "vinted" not in combined and "frankierung" not in combined:
        return None

    # Eindeutige Kauf-Signale zuerst (verhindert, dass Belege im Footer als Verkauf landen)
    buy_subj = (
        "beleg für",
        "dein beleg",
        "bestellung bestätigt",
        "kauf bestätigt",
        "online frankierung",
        "zahlung bestätigt",
        "receipt for",
        "order confirmed",
        "purchased",
    )
    sale_subj = (
        "wurde verkauft",
        "artikel verkauft",
        "verkauft!",
        "auszahlung",
        "geldbeutel",
        "bestellung versenden",
        "item sold",
        "payout",
    )

    if any(p in subj_l for p in buy_subj):
        entry_type = "kauf"
    elif any(p in subj_l for p in sale_subj):
        entry_type = "verkauf"
    elif "beleg für" in body_l or "online frankierung" in body_l or "zahlung bestätigt" in body_l:
        entry_type = "kauf"
    elif "wurde verkauft" in body_l or "auszahlung" in body_l:
        entry_type = "verkauf"
    else:
        return None

    amount = extract_amount(subject, body)
    if not amount:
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

def fetch_mailbox(owner, user, password, days=0, offset=0, limit=50):
    if not user or not password:
        print(f"[{owner}] Uebersprungen (Secrets fehlen).", flush=True)
        return []

    print(f"[{owner}] Verbinde zu {IMAP_HOST}...", flush=True)
    imap = imaplib.IMAP4_SSL(IMAP_HOST, IMAP_PORT, timeout=15)
    imap.login(user, password)
    imap.select("INBOX", readonly=True)

    if days > 0:
        since_date = (datetime.date.today() - datetime.timedelta(days=days)).strftime("%d-%b-%Y")
        criteria = f'(SINCE "{since_date}" FROM "vinted")'
    else:
        criteria = 'FROM "vinted"'

    typ, data = imap.search(None, criteria)
    ids = data[0].split() if typ == "OK" and data[0] else []
    end = len(ids) - offset if offset > 0 else len(ids)
    start = max(0, end - limit)
    selected = ids[start:end]
    print(f"[{owner}] Gefunden: {len(ids)} | Fenster [{start}:{end}] -> Pruefe: {len(selected)}", flush=True)

    entries = []
    for idx, msg_id in enumerate(selected, start=1):
        try:
            typ, msg_data = imap.fetch(msg_id, "(RFC822)")
        except Exception as e:
            print(f"[{owner}] Fehler bei Mail {idx}/{len(selected)}: {e}", flush=True)
            continue
        if typ != "OK" or not msg_data or not msg_data[0]:
            continue
        msg = email.message_from_bytes(msg_data[0][1])
        subject = decode_mime(msg.get("Subject"))
        body = extract_text(msg)
        parsed_dt = email.utils.parsedate_to_datetime(msg.get("Date")) if msg.get("Date") else None
        if not parsed_dt:
            continue
        mail_date = parsed_dt.strftime("%d.%m.%Y")
        item = parse_vinted_mail(subject, body, mail_date, owner)
        if item:
            entries.append(item)
    try:
        imap.logout()
    except Exception:
        pass
    sales = sum(1 for e in entries if e["type"] == "verkauf")
    buys = sum(1 for e in entries if e["type"] == "kauf")
    print(f"[{owner}] Erkannt: {len(entries)} (Kaeufe: {buys}, Verkaeufe: {sales})", flush=True)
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
    q = urllib.parse.urlencode({"select": "type,owner,date,title,amount", "limit": "10000"})
    req = urllib.request.Request(f"{SUPABASE_URL}/rest/v1/ledger_entries?{q}", headers=headers, method="GET")
    with urllib.request.urlopen(req, timeout=25) as resp:
        rows = json.loads(resp.read().decode("utf-8"))
        return {norm_key(r) for r in rows}

def insert_entries(headers, rows):
    if not rows:
        return
    req = urllib.request.Request(
        f"{SUPABASE_URL}/rest/v1/ledger_entries",
        data=json.dumps(rows).encode("utf-8"),
        headers={**headers, "Prefer": "return=minimal"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        resp.read()

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--owner", choices=["Jonah", "Mats", "all"], default="all")
    parser.add_argument("--days", type=int, default=0)
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--limit", type=int, default=50)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    headers = {
        "apikey": SUPABASE_KEY,
        "Authorization": f"Bearer {SUPABASE_KEY}",
        "Content-Type": "application/json",
    }

    existing = load_existing_keys(headers)
    targets = []
    if args.owner in ("Jonah", "all"):
        targets.append(("Jonah", "IMAP_USER_JONAH", "IMAP_PASS_JONAH"))
    if args.owner in ("Mats", "all"):
        targets.append(("Mats", "IMAP_USER_MATS", "IMAP_PASS_MATS"))

    total_new = 0
    for owner, u_env, p_env in targets:
        fetched = fetch_mailbox(owner, os.environ.get(u_env, ""), os.environ.get(p_env, ""), days=args.days, offset=args.offset, limit=args.limit)
        owner_new = []
        for item in fetched:
            k = norm_key(item)
            if k not in existing:
                owner_new.append(item)
                existing.add(k)
        if owner_new and not args.dry_run:
            insert_entries(headers, owner_new)
            total_new += len(owner_new)
        print(f"[{owner}] Neu gespeichert: {len(owner_new)}", flush=True)

    print(f"FERTIG. Neu gespeichert gesamt: {total_new}", flush=True)

if __name__ == "__main__":
    main()
