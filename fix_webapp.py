import pathlib, re, sys

p = pathlib.Path("web_app/index.html")
html = p.read_text(encoding="utf-8")

# 1. URL setzen (Key bleibt leer, falls keiner übergeben wurde)
html = re.sub(r'supabaseUrl:\s*"[^"]*"', 'supabaseUrl: "https://hgdgsszuhtbruxdakwvn.supabase.co"', html)

key = sys.argv[1].strip() if len(sys.argv) > 1 else ""
if key:
    if key.startswith("sb_secret_") or "service_role" in key:
        raise SystemExit("ABBRUCH: Secret/service_role Key darf niemals ins Frontend!")
    html = re.sub(r'supabaseAnonKey:\s*"[^"]*"', f'supabaseAnonKey: "{key}"', html)

# 2. Ledger-Loader sauber ersetzen (kein kaputtes if/else-Verschachteln)
old_block = re.search(
    r'var embedded = getEmbeddedData\(\);.*?entries = loaded;',
    html,
    flags=re.S,
)
if not old_block:
    raise SystemExit("Konnte Ladeblock in web_app/index.html nicht finden.")

new_block = """var embedded = getEmbeddedData();
        var loaded = embedded;
        if (window.ledgerLiveApi && typeof window.ledgerLiveApi.list === "function") {
          try {
            var sbRows = await window.ledgerLiveApi.list();
            if (Array.isArray(sbRows) && sbRows.length > 0) {
              loaded = sbRows;
            }
          } catch (sbErr) {
            console.warn("Supabase list fallback:", sbErr);
          }
        }
        entries = loaded;"""

html = html[:old_block.start()] + new_block + html[old_block.end():]

# 3. Intervall-Poll auf ledger.json entschärfen
html = html.replace(
    'var res = await fetch("./ledger.json?ts=" + Date.now(), { cache: "no-store" });',
    'var res = { ok: false };'
)

p.write_text(html, encoding="utf-8")
print("OK: web_app/index.html aktualisiert.")
