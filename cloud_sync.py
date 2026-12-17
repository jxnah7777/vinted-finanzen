import os, json, re, imaplib, email, pathlib
from email.header import decode_header
from datetime import datetime

LEDGER = pathlib.Path("ledger.json")
WEB_LEDGER = pathlib.Path("web_app/ledger.json")
INDEX_HTML = pathlib.Path("web_app/index.html")
PROCESSED = pathlib.Path("processed_emails.json")

ACCOUNTS = [
    {"owner": "Jonah", "email": os.getenv("JONAH_EMAIL", ""), "password": os.getenv("JONAH_PASS", "")},
    {"owner": "Mats",  "email": os.getenv("MATS_EMAIL", ""),  "password": os.getenv("MATS_PASS", "")},
]

def dec(val):
    if not val:
        return ""
    return "".join(
        t.decode(enc or "utf-8", errors="ignore") if isinstance(t, bytes) else str(t)
        for t, enc in decode_header(val)
    )

def get_body(msg):
    if msg.is_multipart():
        for p in msg.walk():
            if p.get_content_type() == "text/plain" and "attachment" not in str(p.get("Content-Disposition") or ""):
                pl = p.get_payload(decode=True)
                if pl:
                    return pl.decode(p.get_content_charset() or "utf-8", errors="ignore")
        for p in msg.walk():
            if p.get_content_type() == "text/html":
                pl = p.get_payload(decode=True)
                if pl:
                    return re.sub(r"<[^>]+>", " ", pl.decode(p.get_content_charset() or "utf-8", errors="ignore"))
        return ""
    pl = msg.get_payload(decode=True)
    return pl.decode(msg.get_content_charset() or "utf-8", errors="ignore") if pl else ""

def parse_mail(subj, body):
    text = f"{subj} {body}"
    low = text.lower()
    if any(w in low for w in ("dein artikel wurde gekauft", "du hast einen artikel verkauft", "verkauft!", "versandschein")):
        kind = "verkauf"
    elif any(w in low for w in ("bestellung bestätigt", "deine bestellung", "vielen dank für deinen kauf", "zahlung abgeschlossen", "order confirmed")):
        kind = "kauf"
    else:
        return None

    m_price = re.search(r"(\d{1,4}[.,]\d{2})\s*€|€\s*(\d{1,4}[.,]\d{2})", text)
    if not m_price:
        return None
    amount = float((m_price.group(1) or m_price.group(2)).replace(",", "."))
    title = re.sub(r"\s+", " ", subj).strip()[:60] or f"Vinted-{kind.capitalize()}"
    return kind, amount, title

def main():
    entries = json.loads(LEDGER.read_text(encoding="utf-8")) if LEDGER.exists() else []
    processed = set(json.loads(PROCESSED.read_text(encoding="utf-8"))) if PROCESSED.exists() else set()
    added = 0

    for acc in ACCOUNTS:
        if not acc["email"] or not acc["password"]:
            continue
        try:
            m = imaplib.IMAP4_SSL("imap.gmail.com", 993)
            m.login(acc["email"], acc["password"])
            m.select("INBOX")
            st, data = m.search(None, '(FROM "vinted")')
            if st == "OK" and data and data[0]:
                for mid in data[0].split()[-40:]:
                    uid = f"{acc['email']}:{mid.decode(errors='ignore')}"
                    if uid in processed:
                        continue
                    ok, md = m.fetch(mid, "(RFC822)")
                    if ok != "OK" or not md or not isinstance(md[0], tuple):
                        continue
                    msg = email.message_from_bytes(md[0][1])
                    parsed = parse_mail(dec(msg.get("Subject")), get_body(msg))
                    processed.add(uid)
                    if parsed:
                        kind, amount, title = parsed
                        entries.append({
                            "type": kind,
                            "amount": amount,
                            "title": title,
                            "owner": acc["owner"],
                            "source": "email",
                            "date": datetime.now().strftime("%d.%m.%Y"),
                        })
                        added += 1
            m.logout()
        except Exception as e:
            print(f"Fehler bei {acc['owner']}: {e}")

    json_text = json.dumps(entries, indent=2, ensure_ascii=False)
    LEDGER.write_text(json_text, encoding="utf-8")
    WEB_LEDGER.write_text(json_text, encoding="utf-8")
    PROCESSED.write_text(json.dumps(sorted(list(processed))[-2000:], indent=2), encoding="utf-8")

    if INDEX_HTML.exists():
        html = INDEX_HTML.read_text(encoding="utf-8")
        s_tag = '<script id="embedded-ledger" type="application/json">'
        e_tag = '</script>'
        s_idx = html.find(s_tag)
        if s_idx != -1:
            after = s_idx + len(s_tag)
            e_idx = html.find(e_tag, after)
            if e_idx != -1:
                INDEX_HTML.write_text(html[:after] + "\n" + json_text + "\n  " + html[e_idx:], encoding="utf-8")

    print(f"Fertig. Neu hinzugefügt: {added}")

if __name__ == "__main__":
    main()
