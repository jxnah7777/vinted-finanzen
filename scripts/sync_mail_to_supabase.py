import argparse, datetime, email, imaplib, json, os, re, urllib.parse, urllib.request
from email.header import decode_header

IMAP_HOST = os.environ["IMAP_HOST"].strip()
IMAP_PORT = int(os.environ.get("IMAP_PORT", "993"))
SUPABASE_URL = os.environ["SUPABASE_URL"].rstrip("/")
SUPABASE_KEY = os.environ["SUPABASE_SERVICE_ROLE_KEY"].strip()

BUY_HINTS = (
    "beleg für", "dein beleg", "bestellung bestätigt", "kauf bestätigt",
    "online frankierung", "zahlung bestätigt", "receipt for", "order confirmed", "purchased"
)
SALE_HINTS = (
    "dein artikel wurde gekauft", "wurde verkauft", "artikel verkauft", "verkauft",
    "shipping label", "auszahlung", "ausgezahlt", "geldbeutel", "gutgeschrieben",
    "bestellung versenden", "versandschein", "item sold", "payout", "sold"
)

def decode_mime(val):
    if not val:
        return ""
    out = []
    for data, enc in decode_header(val):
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
                        txt = re.sub(r"<style.*?>.*?</style>", " ", txt, flags=re.S | re.I)
                        txt = re.sub(r"<[^>]+>", " ", txt)
                    chunks.append(txt)
    else:
        payload = msg.get_payload(decode=True)
        if payload:
            chunks.append(payload.decode(msg.get_content_charset() or "utf-8", errors="replace"))
    return re.sub(r"\s+", " ", " ".join(chunks)).strip()

def extract_amount(subject, body, entry_type):
    subj_l = subject.lower()
    body_l = body.lower()
    for pat in (r"(\d+[.,]\d{2})\s*(?:€|eur)", r"(?:€|eur)\s*(\d+[.,]\d{2})"):
        m = re.search(pat, subj_l)
        if m:
            val = round(float(m.group(1).replace(",", ".")), 2)
            if 0.1 <= val <= 5000:
                return val

    hints = (
        ("auszahlung|gutgeschrieben|verkauf|verdient|geldbeutel|gesamt|summe",)
        if entry_type == "verkauf"
        else ("beleg|bezahlt|gesamt|summe|preis|gekauft",)
    )
    for h in hints:
        for m in re.finditer(r"(\d+[.,]\d{2})\s*(?:€|eur)|(?:€|eur)\s*(\d+[.,]\d{2})", body_l):
            val = round(float((m.group(1) or m.group(2)).replace(",", ".")), 2)
            if not (0.1 <= val <= 5000):
                continue
            ctx = body_l[max(0, m.start() - 60): min(len(body_l), m.end() + 60)]
            if re.search(h, ctx):
                return val

    for m in re.finditer(r"(\d+[.,]\d{2})\s*(?:€|eur)|(?:€|eur)\s*(\d+[.,]\d{2})", body_l):
        val = round(float((m.group(1) or m.group(2)).replace(",", ".")), 2)
        if 0.1 <= val <= 5000:
            return val
    return None

def subject_looks_relevant(subject):
    s = subject.lower()
    if "wurde reduziert" in s or "neues angebot" in s or "bewertet hat" in s:
        return False
    return any(p in s for p in BUY_HINTS + SALE_HINTS) or "vinted" in s or "frankierung" in s

def parse_vinted_mail(subject, body, mail_date, owner):
    s = subject.lower()
    b = body.lower()
    if "vinted" not in s and "vinted" not in b and "frankierung" not in s:
        return None, None

    if any(p in s for p in BUY_HINTS) and "verkauft" not in s and "auszahlung" not in s:
        entry_type = "kauf"
    elif any(p in s for p in SALE_HINTS):
        entry_type = "verkauf"
    elif "dein beleg für" in b or "online frankierung" in b:
        entry_type = "kauf"
    elif "dein artikel wurde verkauft" in b or "wurde auf deinen geldbeutel" in b or "auszahlung" in b:
        entry_type = "verkauf"
    else:
        return None, subject

    amount = extract_amount(subject, body, entry_type)
    if not amount:
        return None, f"{subject} [KEIN_BETRAG]"

    title = re.sub(r"^(fwd?:|aw:|re:)\s*", "", subject, flags=re.I).strip()[:120] or "Vinted Artikel"
    return {
        "type": entry_type,
        "owner": owner,
        "title": title,
        "amount": amount,
        "date": mail_date,
        "source": "email_auto",
    }, None

def fetch_mailbox(owner, user, password, days=0, offset=0, limit=40):
    if not user or not password:
        print(f"[{owner}] Secrets fehlen.", flush=True)
        return []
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
    end = max(0, len(ids) - offset)
    start = max(0, end - limit)
    selected = ids[start:end]
    print(f"[{owner}] Gesamt: {len(ids)} | Fenster [{start}:{end}] -> {len(selected)} Mails", flush=True)

    entries, skipped = [], []
    for idx, msg_id in enumerate(selected, start=1):
        try:
            typ, hdr_data = imap.fetch(msg_id, "(BODY.PEEK[HEADER.FIELDS (SUBJECT DATE)])")
        except Exception as e:
            print(f"[{owner}] Header-Fehler {idx}: {e}", flush=True)
            continue
        if typ != "OK" or not hdr_data or not hdr_data[0]:
            continue
        hdr_msg = email.message_from_bytes(hdr_data[0][1])
        subject = decode_mime(hdr_msg.get("Subject"))
        dt = email.utils.parsedate_to_datetime(hdr_msg.get("Date")) if hdr_msg.get("Date") else None
        if not dt or not subject_looks_relevant(subject):
            if subject and len(skipped) < 15:
                skipped.append(subject)
            continue

        try:
            typ, msg_data = imap.fetch(msg_id, "(BODY.PEEK[])")
        except Exception as e:
            print(f"[{owner}] Fetch-Fehler {idx}: {e}", flush=True)
            continue
        if typ != "OK" or not msg_data or not msg_data[0]:
            continue
        msg = email.message_from_bytes(msg_data[0][1])
        body = extract_text(msg)
        item, reason = parse_vinted_mail(subject, body, dt.strftime("%d.%m.%Y"), owner)
        if item:
            entries.append(item)
        elif reason and len(skipped) < 15:
            skipped.append(reason)
    try:
        imap.logout()
    except Exception:
        pass

    buys = sum(1 for e in entries if e["type"] == "kauf")
    sales = sum(1 for e in entries if e["type"] == "verkauf")
    print(f"[{owner}] Erkannt: {len(entries)} (Kaeufe: {buys}, Verkaeufe: {sales})", flush=True)
    for r in skipped:
        print(f"[{owner}] SKIP: {r}", flush=True)
    return entries

def norm_key(item):
    return (
        str(item.get("type", "")).lower(),
        str(item.get("owner", "")).lower(),
        str(item.get("date", "")).strip(),
        re.sub(r"\s+", " ", str(item.get("title", "")).strip()).lower(),
        round(float(item.get("amount", 0)), 2),
    )

def load_existing_keys(headers):
    q = urllib.parse.urlencode({"select": "type,owner,date,title,amount", "limit": "10000"})
    req = urllib.request.Request(f"{SUPABASE_URL}/rest/v1/ledger_entries?{q}", headers=headers)
    with urllib.request.urlopen(req, timeout=25) as resp:
        return {norm_key(r) for r in json.loads(resp.read().decode("utf-8"))}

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
    p = argparse.ArgumentParser()
    p.add_argument("--owner", choices=["Jonah", "Mats", "all"], default="all")
    p.add_argument("--days", type=int, default=0)
    p.add_argument("--offset", type=int, default=0)
    p.add_argument("--limit", type=int, default=40)
    args = p.parse_args()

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

    total = 0
    for owner, u, pw in targets:
        fetched = fetch_mailbox(owner, os.environ.get(u, ""), os.environ.get(pw, ""), args.days, args.offset, args.limit)
        new_rows = []
        for item in fetched:
            k = norm_key(item)
            if k not in existing:
                new_rows.append(item)
                existing.add(k)
        if new_rows:
            insert_entries(headers, new_rows)
            total += len(new_rows)
        print(f"[{owner}] Neu gespeichert: {len(new_rows)}", flush=True)
    print(f"FERTIG. Neu gespeichert gesamt: {total}", flush=True)

if __name__ == "__main__":
    main()
