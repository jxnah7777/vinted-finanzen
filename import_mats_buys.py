import datetime
import json
import pathlib
import re
import shutil

# Trage hier bei jedem Artikel den echten Kaufpreis (z. B. 12.50) ein.
# Eintraege mit amount = 0.0 oder TODO_ werden beim Import uebersprungen.
MATS_BUYS = [
    {"date": "14.11.2026", "amount": 0.0, "title": "TODO_14_11"},
    {"date": "15.11.2026", "amount": 0.0, "title": "TODO_15_11_1"},
    {"date": "15.11.2026", "amount": 0.0, "title": "TODO_15_11_2"},

    {"date": "20.11.2026", "amount": 14.50, "title": "Hollister kuschel Jacke"},
    {"date": "20.11.2026", "amount": 0.0, "title": "Lotto 2 Giacche Tuta Sportive Nike Manchester United + Adidas"},
    {"date": "21.11.2026", "amount": 28.00, "title": "Carhartt Jacket"},
    {"date": "21.11.2026", "amount": 0.0, "title": "3er Set T-Shirts"},
    {"date": "21.11.2026", "amount": 0.0, "title": "Trainingsjacke"},
    {"date": "25.11.2026", "amount": 0.0, "title": "Hollister Pullover Sweater Hoodie mit Fakefell-Kapuze weinrot Gr. M"},
    {"date": "25.11.2026", "amount": 0.0, "title": "Hollister Teddyjacke"},
    {"date": "25.11.2026", "amount": 0.0, "title": "Jacke von Abercrombie"},
    {"date": "25.11.2026", "amount": 0.0, "title": "Pullover mit suessem Hunde Print"},
    {"date": "25.11.2026", "amount": 0.0, "title": "Superdry Kapuzenbluse"},
    {"date": "02.12.2026", "amount": 0.0, "title": "Hollister Sweatshirtjacke"},
    {"date": "02.12.2026", "amount": 0.0, "title": "Maenner Winter-Jacke"},
    {"date": "05.12.2026", "amount": 0.0, "title": "Hollister Damen Sweatjacke, Gr. L in dunkelblau mit Fell innen"},
    {"date": "05.12.2026", "amount": 0.0, "title": "Superdry Jacke"},
    {"date": "06.12.2026", "amount": 0.0, "title": "Hollister Jacke mit Fell"},
    {"date": "06.12.2026", "amount": 0.0, "title": "Jackenhoody"},
    {"date": "08.12.2026", "amount": 0.0, "title": "Abercrombie & Fitch Damen Sipper"},
    {"date": "11.12.2026", "amount": 22.00, "title": "Parka"},
    {"date": "11.12.2026", "amount": 0.0, "title": "Lacoste Pulli"},
    {"date": "15.12.2026", "amount": 0.0, "title": "Fell Jacke Abercrombie & Fitch"},
    {"date": "16.12.2026", "amount": 0.0, "title": "The North Face - Daunenjacke Groesse L"},
    {"date": "16.12.2026", "amount": 0.0, "title": "Hollister Kapuzenjacke / Zip-Hoodie · Tuerkis · Gr. L"},
    {"date": "16.12.2026", "amount": 0.0, "title": "Sweatjacke von Hollister"},
]

def norm(t: str) -> str:
    return re.sub(r"\s+", " ", str(t or "").strip().lower())

ledger_path = pathlib.Path("ledger.json")
ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
shutil.copy2(ledger_path, pathlib.Path(f"ledger.backup_before_mats_{ts}.json"))

raw = json.loads(ledger_path.read_text(encoding="utf-8"))
items = raw.get("entries", raw) if isinstance(raw, dict) else raw

existing_keys = {
    (
        str(e.get("owner", "")).strip().lower(),
        str(e.get("type", "")).strip().lower(),
        norm(e.get("title")),
        str(e.get("date", "")).strip(),
    )
    for e in items if isinstance(e, dict)
}

added = 0
for row in MATS_BUYS:
    amt = float(row.get("amount") or 0)
    if amt <= 0 or row["title"].startswith("TODO_"):
        continue
    key = ("mats", "kauf", norm(row["title"]), row["date"].strip())
    if key in existing_keys:
        continue
    items.append({
        "owner": "Mats",
        "type": "kauf",
        "amount": round(amt, 2),
        "title": row["title"].strip(),
        "date": row["date"].strip(),
        "source": "manual_mail_list",
    })
    existing_keys.add(key)
    added += 1

payload = dict(raw, entries=items) if isinstance(raw, dict) else items
ledger_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
print(f"Fertig! +{added} Mats-Kaeufe hinzugefuegt. Gesamt: {len(items)} Eintraege.")
