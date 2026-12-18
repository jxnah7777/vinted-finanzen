import asyncio
import base64
import html as html_lib
import json
import math
import os
import re
import html
import time
from datetime import datetime, timezone
from typing import Any
from urllib.parse import parse_qs, urlencode, urlparse

import discord
from discord import app_commands
from curl_cffi import requests as cffi_requests
import random

CONFIG_PATH = "config.json"
SEEN_PATH = "seen_items.json"
PROFILES_PATH = "user_profiles.json"

DEFAULT_CHROME_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36"
)
DEFAULT_SEC_CH_UA = '"Chromium";v="158", "Not.A/Brand";v="24", "Google Chrome";v="158"'

BROWSER_HEADERS = {
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
    "Accept-Language": "de-DE,de;q=0.9,en-US;q=0.8,en;q=0.7",
    "Referer": "https://www.vinted.de/",
    "Upgrade-Insecure-Requests": "1",
    "sec-ch-ua": DEFAULT_SEC_CH_UA,
    "sec-ch-ua-mobile": "?0",
    "sec-ch-ua-platform": '"Windows"',
    "Sec-Fetch-Dest": "document",
    "Sec-Fetch-Mode": "navigate",
    "Sec-Fetch-Site": "same-origin",
}

API_HEADERS = {
    "Accept": "application/json,text/plain,*/*",
    "Accept-Language": "de-DE,de;q=0.9,en-US;q=0.8,en;q=0.7",
    "locale": "de-DE",
    "Referer": "https://www.vinted.de/",
    "Origin": "https://www.vinted.de",
    "X-Requested-With": "XMLHttpRequest",
}

COUNTRY_FLAGS: dict[str, str] = {
    "DE": "🇩🇪", "FR": "🇫🇷", "PL": "🇵🇱", "IT": "🇮🇹", "ES": "🇪🇸", "NL": "🇳🇱",
    "BE": "🇧🇪", "AT": "🇦🇹", "PT": "🇵🇹", "LU": "🇱🇺", "CZ": "🇨🇿", "LT": "🇱🇹",
    "SK": "🇸🇰", "RO": "🇷🇴", "HU": "🇭🇺", "SE": "🇸🇪", "DK": "🇩🇰", "FI": "🇫🇮",
    "IE": "🇮🇪", "GB": "🇬🇧", "UK": "🇬🇧", "US": "🇺🇸",
}

KNOWN_BRANDS: list[tuple[str, str]] = [
    (r"\bpolo\s+ralph\s+lauren\b", "Polo Ralph Lauren"),
    (r"\bralph\s+lauren\b|\bpolo\s+rl\b|\brl\b", "Ralph Lauren"),
    (r"\babercrombie\s*&?\s*fitch\b", "Abercrombie & Fitch"),
    (r"\babercrombie\b", "Abercrombie"),
    (r"\bfred\s+perry\b", "Fred Perry"),
    (r"\btommy\s+hilfiger\b", "Tommy Hilfiger"),
    (r"\blacoste\b", "Lacoste"),
    (r"\bstone\s+island\b", "Stone Island"),
    (r"\bmoncler\b", "Moncler"),
    (r"\bburberry\b", "Burberry"),
    (r"\bcarhartt\b", "Carhartt"),
    (r"\bnike\b", "Nike"),
    (r"\badidas\b", "Adidas"),
]

KNOWN_CONDITIONS: list[tuple[str, str]] = [
    (r"\bneu\s+mit\s+etikett\b|\bnew\s+with\s+tags\b|\bnwt\b|\bnuovo\s+con\s+cartellino\b|\bneuf\s+avec\s+[ée]tiquette\b", "Neu mit Etikett"),
    (r"\bneu\s+ohne\s+etikett\b|\bnew\s+without\s+tags\b|\bnwot\b|\bnuovo\s+senza\s+cartellino\b|\bneuf\s+sans\s+[ée]tiquette\b|\bmai\s+indossato\b", "Neu ohne Etikett"),
    (r"\bsehr\s+gut\b|\bvery\s+good\b|\bottimo\b|\bcome\s+nuovo\b|\btr[èe]s\s+bon\s+[ée]tat\b|\bproche\s+du\s+neuf\b|\bparfait\s+[ée]tat\b", "Sehr gut"),
    (r"\bgut\b|\bgood\b|\bbuono\s+condizioni\b|\bbuono\b|\bbon\s+[ée]tat\b", "Gut"),
    (r"\bzufriedenstellend\b|\bsatisfactory\b|\bdiscreto\b|\bsatisfaisant\b|\bused\b|\bgetragen\b", "Zufriedenstellend"),
]

DEFAULT_DELIVERY: dict[str, Any] = {
    "mode": "pickup_point",
    "postal_code": "",
    "city": "",
    "street": "",
    "country_code": "DE",
    "preferred_carriers": ["DPD", "DHL", "Hermes", "GLS"],
    "custom_stations": [],
    "carrier_top_stations": {},
    "last_found_point": "",
}

LOCAL_FALLBACK_STATIONS: dict[str, list[dict[str, Any]]] = {
    "24568": [
        {"id": "kaki_247_flex_1", "carrier": "DPD / GLS / myflexbox (24/7)", "address": "Kieler Straße 40, 24568 Kaltenkirchen", "summary": "24/7 myflexbox / DPD / GLS Station – Kieler Straße 40, 24568 Kaltenkirchen"},
        {"id": "kaki_247_pack_1", "carrier": "DHL Packstation (24/7)", "address": "Hamburger Straße 14, 24568 Kaltenkirchen", "summary": "24/7 DHL Packstation – Hamburger Straße 14, 24568 Kaltenkirchen"},
        {"id": "kaki_247_pack_2", "carrier": "DHL Packstation (24/7)", "address": "Flottkamp 22-26, 24568 Kaltenkirchen", "summary": "24/7 DHL Packstation REWE – Flottkamp 22-26, 24568 Kaltenkirchen"},
        {"id": "kaki_247_pack_3", "carrier": "DHL Packstation (24/7)", "address": "Kisdorfer Weg 11, 24568 Kaltenkirchen", "summary": "24/7 DHL Packstation – Kisdorfer Weg 11, 24568 Kaltenkirchen"},
        {"id": "kaki_shop_dpd_1", "carrier": "DPD Paketshop", "address": "Holsten Straße 29, 24568 Kaltenkirchen", "summary": "DPD Paketshop – Holsten Straße 29, 24568 Kaltenkirchen"},
        {"id": "kaki_shop_dpd_2", "carrier": "DPD Paketshop", "address": "Kieler Straße 40, 24568 Kaltenkirchen", "summary": "DPD Pickup Paketshop – Kieler Straße 40, 24568 Kaltenkirchen"},
        {"id": "kaki_shop_dhl_1", "carrier": "DHL Paketshop", "address": "Friedenstraße 3, 24568 Kaltenkirchen", "summary": "DHL Paketshop 687 – Friedenstraße 3, 24568 Kaltenkirchen"},
        {"id": "kaki_shop_dhl_2", "carrier": "DHL Paketshop", "address": "Hamburger Straße 14, 24568 Kaltenkirchen", "summary": "DHL Paketshop 498 – Hamburger Straße 14, 24568 Kaltenkirchen"},
        {"id": "kaki_shop_dhl_3", "carrier": "DHL Paketshop", "address": "Flottkamp 22-26, 24568 Kaltenkirchen", "summary": "DHL Paketshop REWE – Flottkamp 22-26, 24568 Kaltenkirchen"},
        {"id": "kaki_shop_dhl_4", "carrier": "DHL Paketshop", "address": "Krauser Baum 4, 24568 Kaltenkirchen", "summary": "DHL Paketshop 478 – Krauser Baum 4, 24568 Kaltenkirchen"},
        {"id": "kaki_shop_gls_1", "carrier": "GLS Paketshop", "address": "Schützenstraße 2, 24568 Kaltenkirchen", "summary": "GLS Paketshop – Schützenstraße 2, 24568 Kaltenkirchen"},
        {"id": "kaki_shop_hermes_1", "carrier": "Hermes PaketShop", "address": "Hamburger Straße 22, 24568 Kaltenkirchen", "summary": "Hermes PaketShop – Hamburger Straße 22, 24568 Kaltenkirchen"},
    ]
}


def load_json(path: str, default: Any) -> Any:
    if not os.path.exists(path):
        return default
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def save_json(path: str, data: Any) -> None:
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def _detect_carrier_key(station: dict[str, Any]) -> str:
    hay = f"{station.get('carrier') or ''} {station.get('summary') or ''}".lower()
    for key, label in (
        ("dpd", "DPD"),
        ("dhl", "DHL"),
        ("hermes", "Hermes"),
        ("gls", "GLS"),
        ("ups", "UPS"),
        ("myflexbox", "myflexbox"),
    ):
        if key in hay:
            return label
    raw_c = str(station.get("carrier") or "").strip()
    return raw_c if raw_c else "Allgemein"


def _normalize_delivery_dict(raw: Any, fallback: dict[str, Any] | None = None) -> dict[str, Any]:
    merged = dict(DEFAULT_DELIVERY)
    if isinstance(fallback, dict):
        merged.update(fallback)
    if isinstance(raw, dict):
        for k, v in raw.items():
            if v is not None:
                merged[k] = v
    if not isinstance(merged.get("custom_stations"), list):
        merged["custom_stations"] = []
    if not isinstance(merged.get("carrier_top_stations"), dict):
        merged["carrier_top_stations"] = {}
    if not isinstance(merged.get("preferred_carriers"), list) or not merged["preferred_carriers"]:
        merged["preferred_carriers"] = ["DPD", "DHL", "Hermes", "GLS"]
    if merged.get("mode") not in ("pickup_point", "home"):
        merged["mode"] = "pickup_point"
    return merged


def get_delivery_config(config: dict[str, Any]) -> dict[str, Any]:
    config["delivery"] = _normalize_delivery_dict(config.get("delivery"))
    return config["delivery"]


def get_user_profile(profiles: dict[str, Any], user_id: int | str, base_config: dict[str, Any]) -> dict[str, Any]:
    uid = str(user_id)
    base_del = get_delivery_config(base_config)
    raw = profiles.get(uid)
    if not isinstance(raw, dict):
        raw = {
            "vinted_cookie": "",
            "vinted_csrf_token": "",
            "vinted_user_agent": "",
            "vinted_anon_id": "",
            "vinted_siid": "",
            "delivery": _normalize_delivery_dict({}, base_del),
        }
        profiles[uid] = raw
    else:
        for k in ("vinted_cookie", "vinted_csrf_token", "vinted_user_agent", "vinted_anon_id", "vinted_siid"):
            raw.setdefault(k, "")
        raw["delivery"] = _normalize_delivery_dict(raw.get("delivery"), base_del)
    return raw


def resolve_auth_for_user(user_id: int | str, profiles: dict[str, Any], base_config: dict[str, Any]) -> tuple[str, str, str, str, str]:
    prof = profiles.get(str(user_id)) if isinstance(profiles, dict) else None
    return (
        str((prof or {}).get("vinted_cookie") or base_config.get("vinted_cookie") or "").strip(),
        str((prof or {}).get("vinted_user_agent") or base_config.get("vinted_user_agent") or "").strip(),
        str((prof or {}).get("vinted_csrf_token") or base_config.get("vinted_csrf_token") or "").strip(),
        str((prof or {}).get("vinted_anon_id") or base_config.get("vinted_anon_id") or "").strip(),
        str((prof or {}).get("vinted_siid") or base_config.get("vinted_siid") or "").strip(),
    )


def resolve_delivery_for_user(user_id: int | str, profiles: dict[str, Any], base_config: dict[str, Any]) -> dict[str, Any]:
    prof = profiles.get(str(user_id)) if isinstance(profiles, dict) else None
    p_del = (prof or {}).get("delivery") if isinstance((prof or {}).get("delivery"), dict) else {}
    merged = _normalize_delivery_dict({}, get_delivery_config(base_config))
    for k, v in p_del.items():
        if v not in (None, ""):
            merged[k] = v
    return _normalize_delivery_dict(merged)


def _register_station_choice(delivery: dict[str, Any], station: dict[str, Any], make_first: bool = False) -> None:
    stations = [s for s in (delivery.get("custom_stations") or []) if isinstance(s, dict)]
    summary = str(station.get("summary") or "Paketstation").strip()
    carrier_key = _detect_carrier_key(station)
    entry = {
        "id": str(station.get("id") or ""),
        "carrier": carrier_key,
        "summary": summary,
    }

    stations = [s for s in stations if str(s.get("summary") or "") != summary]
    if make_first:
        stations.insert(0, entry)
    else:
        stations.append(entry)
    delivery["custom_stations"] = stations[:10]

    top_map = dict(delivery.get("carrier_top_stations") or {})
    if make_first or carrier_key not in top_map:
        top_map[carrier_key] = entry
    delivery["carrier_top_stations"] = top_map
    delivery["mode"] = "pickup_point"


def _clean_cookie_value(cookie_str: str) -> str:
    cleaned = cookie_str.strip()
    if cleaned.lower().startswith("cookie:"):
        cleaned = cleaned.split(":", 1)[1].strip()
    cleaned = re.sub(r"[\r\n]+", " ", cleaned)
    return cleaned


def _extract_cookie_field(cookie_str: str, key: str) -> str:
    matches = re.findall(rf"(?:^|;\s*){re.escape(key)}=([^;]+)", cookie_str or "", re.IGNORECASE)
    return matches[-1].strip() if matches else ""


def _decode_jwt_payload(token: str) -> dict[str, Any]:
    try:
        parts = token.split(".")
        if len(parts) < 2:
            return {}
        b64 = parts[1] + "=" * (-len(parts[1]) % 4)
        raw_bytes = base64.urlsafe_b64decode(b64.encode("ascii"))
        parsed = json.loads(raw_bytes.decode("utf-8", errors="ignore"))
        return parsed if isinstance(parsed, dict) else {}
    except Exception:
        return {}


def _has_session_cookie_parts(cookie_str: str) -> bool:
    low = _clean_cookie_value(cookie_str).lower()
    return any(tok in low for tok in ("_vinted_fr_session=", "access_token=", "access_token_web=", "refresh_token=", "vinted_session="))


def _extract_bearer_token(cookie_str: str, csrf_token: str = "") -> str:
    if csrf_token.strip().lower().startswith("bearer "):
        return csrf_token.strip()[7:].strip()
    return _extract_cookie_field(cookie_str, "access_token_web") or _extract_cookie_field(cookie_str, "access_token")


def _resolve_csrf_token(cookie_str: str, csrf_token: str = "") -> str:
    if csrf_token.strip():
        return csrf_token.strip()
    for key in ("x-csrf-token", "csrf_token", "_csrf_token", "xsrf-token", "XSRF-TOKEN"):
        val = _extract_cookie_field(cookie_str, key)
        if val:
            return val
    return ""


def _sanitize_ua(ua_str: str) -> str:
    clean = (ua_str or "").strip()
    return clean if clean else DEFAULT_CHROME_UA


def _build_api_headers(
    cookie_str: str,
    user_agent: str = "",
    csrf_token: str = "",
    anon_id: str = "",
    siid: str = "",
    same_site_origin: bool = False,
) -> dict[str, str]:
    clean_cookie = _clean_cookie_value(cookie_str)
    ua = _sanitize_ua(user_agent)
    headers = {
        "User-Agent": ua,
        "Accept": "application/json,text/plain,*/*",
        "Accept-Language": "de-DE,de;q=0.9,en-US;q=0.8,en;q=0.7",
        "locale": "de-DE",
        "Origin": "https://www.vinted.de",
        "Referer": "https://www.vinted.de/",
        "X-Requested-With": "XMLHttpRequest",
    }
    if clean_cookie:
        headers["Cookie"] = clean_cookie
    resolved_csrf = _resolve_csrf_token(clean_cookie, csrf_token)
    if resolved_csrf and not resolved_csrf.lower().startswith("bearer "):
        headers["x-csrf-token"] = resolved_csrf
    return headers


def _extract_csrf_from_html_or_headers(resp: Any) -> str:
    try:
        hdrs = getattr(resp, "headers", None)
        if hdrs:
            for hkey in ("x-csrf-token", "X-CSRF-Token"):
                if hdrs.get(hkey):
                    return str(hdrs.get(hkey)).strip()
    except Exception:
        pass
    txt = getattr(resp, "text", "") or ""
    for pat in (
        r'name=["\']csrf-token["\']\s+content=["\']([^"\']+)["\']',
        r'"csrfToken"\s*:\s*"([^"]+)"',
        r'"csrf_token"\s*:\s*"([^"]+)"',
    ):
        m = re.search(pat, txt)
        if m and m.group(1).strip():
            return m.group(1).strip()
    return ""


def _format_vinted_error(resp: Any) -> str:
    status = getattr(resp, "status_code", 0)
    raw_txt = (getattr(resp, "text", "") or "").strip()
    low_txt = raw_txt.lower()
    if "user_login_required" in low_txt or "login erforderlich" in low_txt or "invalid_authentication_token" in low_txt or status == 401:
        return "Vinted verlangt einen aktiven Login (`user_login_required` / Session abgelaufen)."
    if status == 404:
        return "HTTP 404 (Endpunkt oder Artikel auf Vinted nicht gefunden/verfügbar)."
    title_m = re.search(r"<title>(.*?)</title>", raw_txt, re.IGNORECASE | re.DOTALL)
    if title_m:
        return f"HTTP {status} ({html_lib.unescape(re.sub(r'\s+', ' ', title_m.group(1))).strip()})"
    return f"HTTP {status}: {re.sub(r'\s+', ' ', raw_txt)[:160]}"


def _vinted_api_call_sync(
    method: str,
    path: str,
    cookie_str: str,
    user_agent: str = "",
    csrf_token: str = "",
    anon_id: str = "",
    json_payload: dict[str, Any] | None = None,
    timeout: float = 8.0,
    siid: str = "",
    prefer_core: bool = False,
) -> tuple[bool, Any, str]:
    clean_path = path if path.startswith("/") else f"/{path}"
    bases = (
        [("https://core.vinted.de", False), ("https://www.vinted.de", True)]
        if prefer_core
        else [("https://www.vinted.de", True), ("https://core.vinted.de", False)]
    )
    last_err = "Keine Antwort von Vinted."
    try:
        with cffi_requests.Session(impersonate="chrome124") as s:
            fetched_csrf = _resolve_csrf_token(cookie_str, csrf_token)
            m = method.upper()

            if m in ("POST", "PUT", "DELETE") and not fetched_csrf:
                try:
                    warm_h = dict(BROWSER_HEADERS)
                    warm_h["User-Agent"] = _sanitize_ua(user_agent)
                    if cookie_str.strip():
                        warm_h["Cookie"] = _clean_cookie_value(cookie_str)
                    warm_r = s.get("https://www.vinted.de/", headers=warm_h, timeout=timeout)
                    fetched_csrf = _extract_csrf_from_html_or_headers(warm_r)
                except Exception:
                    pass

            for base_url, is_same_origin in bases:
                headers = _build_api_headers(
                    cookie_str,
                    user_agent,
                    fetched_csrf or csrf_token,
                    anon_id,
                    siid=siid,
                    same_site_origin=is_same_origin,
                )
                url = f"{base_url}{clean_path}"
                if m == "GET":
                    resp = s.get(url, headers=headers, timeout=timeout)
                elif m == "POST":
                    resp = s.post(url, headers=headers, json=json_payload or {}, timeout=timeout)
                elif m == "PUT":
                    resp = s.put(url, headers=headers, json=json_payload or {}, timeout=timeout)
                else:
                    return False, None, f"Unbekannte Methode: {method}"

                new_csrf = _extract_csrf_from_html_or_headers(resp)
                if new_csrf and not fetched_csrf:
                    fetched_csrf = new_csrf

                if 200 <= resp.status_code < 300:
                    try:
                        parsed = resp.json()
                    except Exception:
                        parsed = {}
                    return True, parsed, f"HTTP {resp.status_code} – Ausgeführt."

                last_err = _format_vinted_error(resp)
                if resp.status_code not in (401, 403, 404):
                    break
    except Exception as exc:
        last_err = f"Fehler: {exc}"
    return False, None, last_err


def verify_vinted_login_sync(
    cookie_str: str,
    user_agent: str = "",
    csrf_token: str = "",
    anon_id: str = "",
    siid: str = "",
) -> tuple[bool, str]:
    if not cookie_str.strip():
        return False, "Kein Cookie eingetragen."
    clean_cookie = _clean_cookie_value(cookie_str)
    bearer = _extract_bearer_token(clean_cookie, csrf_token)
    jwt_data = _decode_jwt_payload(bearer) if bearer else {}
    uid_from_jwt = str(jwt_data.get("sub") or jwt_data.get("account_id") or "").strip()

    for endpoint in ("/api/v2/users/current", "/api/v2/notifications", "/api/v2/wallet"):
        ok, data, _ = _vinted_api_call_sync("GET", endpoint, clean_cookie, user_agent, csrf_token, anon_id, timeout=6, siid=siid, prefer_core=False)
        if ok:
            u = data.get("user") if isinstance(data, dict) and isinstance(data.get("user"), dict) else (data if isinstance(data, dict) else {})
            login_name = str((u or {}).get("login") or "").strip()
            uid = str((u or {}).get("id") or uid_from_jwt or "").strip()
            label = f"@{login_name}" if login_name else (f"ID {uid}" if uid else "OK")
            return True, f"Login aktiv ({label}, HTTP 200)"

    if uid_from_jwt and _has_session_cookie_parts(clean_cookie):
        return True, f"Session & Token erkannt (User-ID {uid_from_jwt}, Cookie bereit)"

    ok, _, err = _vinted_api_call_sync("GET", "/api/v2/users/current", clean_cookie, user_agent, csrf_token, anon_id, timeout=6, siid=siid, prefer_core=False)
    return ok, err


def _parse_money(raw_val: Any, default_curr: str = "EUR") -> tuple[float | None, str]:
    curr = default_curr
    amount_raw = raw_val
    if isinstance(raw_val, dict):
        amount_raw = raw_val.get("amount") or raw_val.get("price")
        curr = raw_val.get("currency_code") or raw_val.get("currency") or curr
    if amount_raw is None:
        return None, curr
    try:
        num = float(str(amount_raw).replace("€", "").replace("EUR", "").replace(",", ".").strip())
        return (num, str(curr).upper()) if num > 0 else (None, str(curr).upper())
    except ValueError:
        return None, str(curr).upper()


def _curr_symbol(curr: str) -> str:
    return "€" if curr in ("EUR", "€", "") else curr


def format_price_parts(item: dict[str, Any]) -> tuple[str, str]:
    item_price, curr = _parse_money(item.get("price"))
    sym = _curr_symbol(curr)
    total_price, total_curr = _parse_money(item.get("total_item_price"), curr)
    total_sym = _curr_symbol(total_curr)
    if item_price is None and total_price is None:
        return "—", "—"
    if total_price is not None and item_price is not None and total_price > item_price + 0.009:
        fee = total_price - item_price
        return f"{total_price:.2f} {total_sym}", f"**{item_price:.2f} {sym}** (+ {fee:.2f} {total_sym})"
    if total_price is not None:
        return f"{total_price:.2f} {total_sym}", f"**{total_price:.2f} {total_sym}**"
    assert item_price is not None
    return f"{item_price:.2f} {sym}", f"**{item_price:.2f} {sym}**"


def extract_photo_urls(item: dict[str, Any]) -> list[str]:
    urls: list[str] = []
    if isinstance(item.get("photos"), list):
        for p in item["photos"]:
            if isinstance(p, dict):
                u = p.get("full_size_url") or p.get("url")
                if isinstance(u, str) and u.startswith("http") and u not in urls:
                    urls.append(u)
            if len(urls) >= 2:
                break
    if not urls and isinstance(item.get("photo"), dict):
        u = item["photo"].get("full_size_url") or item["photo"].get("url")
        if isinstance(u, str) and u.startswith("http"):
            urls.append(u)
    return urls


def detect_flag(item: dict[str, Any]) -> str:
    user_obj = item.get("user") if isinstance(item.get("user"), dict) else {}
    code = str(item.get("country_code") or item.get("country") or user_obj.get("country_code") or user_obj.get("country_iso_code") or "").strip().upper()
    return COUNTRY_FLAGS.get(code, "🇩🇪")


def _extract_named_field(val: Any) -> str:
    if isinstance(val, dict):
        for k in ("title", "name", "label"):
            if val.get(k) and str(val[k]).strip():
                return str(val[k]).strip()
        return ""
    return str(val).strip() if val is not None and str(val).strip() else ""


def detect_brand(item: dict[str, Any], monitor_name: str = "") -> str:
    for key in ("brand_title", "brand_name", "brand"):
        extracted = _extract_named_field(item.get(key))
        if extracted:
            return extracted
    text = f"{item.get('title') or ''} {item.get('description') or ''} {item.get('_raw_html_text') or ''}"
    for pattern, label in KNOWN_BRANDS:
        if re.search(pattern, text, re.IGNORECASE):
            return label
    m = re.search(r"\b(?:marke|brand|marca|marque)\s*[:\-]\s*([A-Za-z0-9&.\- ]{2,35})", text, re.IGNORECASE)
    if m:
        return m.group(1).strip()
    if monitor_name:
        for pattern, label in KNOWN_BRANDS:
            if re.search(pattern, monitor_name.replace("-", " "), re.IGNORECASE):
                return label
    return "—"


def detect_size(item: dict[str, Any]) -> str:
    for key in ("size_title", "size_name", "size"):
        extracted = _extract_named_field(item.get(key))
        if extracted:
            return extracted
    text = f"{item.get('title') or ''} {item.get('description') or ''}"
    m = re.search(r"\b(?:taglia|größe|groesse|size|taille|gr\.?)\s*[:\-]?\s*(XXS|XS|S|M|L|XL|XXL|XXXL|2XL|3XL|\d{2,3}/\d{2,3}|\d{2,3})\b", text, re.IGNORECASE)
    if m:
        return m.group(1).upper()
    m2 = re.search(r"\b(XXS|XS|S|M|L|XL|XXL|XXXL|2XL|3XL|\d{2,3}/\d{2,3})\b", text, re.IGNORECASE)
    return m2.group(1).upper() if m2 else "—"


def _normalize_condition_text(raw_s: str) -> str:
    cleaned = raw_s.strip()
    low = cleaned.lower()
    if low in ("open", "closed", "sold", "reserved", "hidden", "is_closed", "is_reserved", "active"):
        return ""
    for pattern, label in KNOWN_CONDITIONS:
        if re.search(pattern, cleaned, re.IGNORECASE):
            return label
    mapping = {
        "new_with_tags": "Neu mit Etikett", "new_with_tag": "Neu mit Etikett",
        "new_without_tags": "Neu ohne Etikett", "new_with_tags_off": "Neu ohne Etikett", "like_new": "Neu ohne Etikett",
        "very_good": "Sehr gut", "very_good_condition": "Sehr gut",
        "good": "Gut", "good_condition": "Gut",
        "satisfactory": "Zufriedenstellend", "fair": "Zufriedenstellend",
    }
    return mapping.get(low, cleaned)


def detect_condition(item: dict[str, Any]) -> str:
    for key in ("condition_title", "condition", "status_title", "item_condition", "status"):
        extracted = _extract_named_field(item.get(key))
        if extracted and _normalize_condition_text(extracted):
            return _normalize_condition_text(extracted)
    text = f"{item.get('title') or ''} {item.get('description') or ''} {item.get('_raw_html_text') or ''}"
    for pattern, label in KNOWN_CONDITIONS:
        if re.search(pattern, text, re.IGNORECASE):
            return label
    return "Gut"


def _resolve_upload_dt(item: dict[str, Any]) -> datetime:
    ts = item.get("created_at_ts")
    if isinstance(ts, (int, float)) and ts > 0:
        return datetime.fromtimestamp(ts, tz=timezone.utc)
    for key in ("created_at", "updated_at"):
        raw = item.get(key)
        if isinstance(raw, str) and raw.strip():
            try:
                dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
                return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)
            except ValueError:
                pass
    seen_ts = item.get("_detected_ts")
    if isinstance(seen_ts, (int, float)) and seen_ts > 0:
        return datetime.fromtimestamp(seen_ts, tz=timezone.utc)
    return datetime.now(timezone.utc)


def detect_published_timer(item: dict[str, Any]) -> str:
    diff_sec = max(0, int((datetime.now(timezone.utc) - _resolve_upload_dt(item)).total_seconds()))
    if diff_sec < 60:
        return f"vor {max(1, diff_sec)} Sekunde{'n' if diff_sec != 1 else ''}"
    mins = diff_sec // 60
    if mins < 60:
        return f"vor {mins} Minute{'n' if mins != 1 else ''}"
    hours = mins // 60
    if hours < 24:
        return f"vor {hours} Stunde{'n' if hours != 1 else ''}"
    days = hours // 24
    return f"vor {days} Tag{'en' if days != 1 else ''}"


def detect_reviews_block(item: dict[str, Any]) -> str:
    user_obj = item.get("user") if isinstance(item.get("user"), dict) else {}
    count_val = user_obj.get("feedback_count") if user_obj.get("feedback_count") is not None else user_obj.get("positive_feedback_count")
    if count_val is None or str(count_val).strip() == "":
        return "—"
    stars_count = 5
    rating = user_obj.get("feedback_reputation")
    if rating is not None and str(rating).strip():
        try:
            r_val = float(rating)
            stars_count = max(1, min(5, round(r_val * 5))) if r_val <= 1.0 else max(1, min(5, round(r_val)))
        except ValueError:
            pass
    return f"{'⭐' * stars_count}\n({count_val})"


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    p1 = math.radians(lat1)
    p2 = math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return round(2 * r * math.atan2(math.sqrt(a), math.sqrt(1 - a)), 2)


def _geocode_sync(session: Any, query: str) -> tuple[float, float] | None:
    if not query.strip():
        return None
    try:
        url = f"https://nominatim.openstreetmap.org/search?{urlencode({'q': query.strip(), 'format': 'json', 'limit': '1'})}"
        resp = session.get(url, headers={"User-Agent": "VintedBot/1.0"}, timeout=4)
        if resp.status_code == 200:
            data = resp.json()
            if isinstance(data, list) and data:
                return float(data[0]["lat"]), float(data[0]["lon"])
    except Exception:
        pass
    return None


def _format_station_summary(pt: dict[str, Any], postal: str = "", city: str = "", dist_km: float | None = None) -> str:
    name = str(pt.get("name") or pt.get("title") or "Paketstation").strip()
    carrier = str(pt.get("carrier_name") or pt.get("carrier") or "").strip()
    addr = str(pt.get("address") or pt.get("street") or "").strip()
    loc_txt = f", {postal} {city}".strip() if (postal or city) else ""
    carrier_txt = f" ({carrier})" if carrier and carrier.lower() not in name.lower() else ""
    dist_txt = f" [{dist_km:.1f} km]" if dist_km is not None else ""
    return f"{name}{carrier_txt} – {addr}{loc_txt}{dist_txt}".strip(" ,–")


def _search_nearby_osm_stations_sync(postal: str, city: str, street: str, limit: int = 25) -> list[dict[str, Any]]:
    origin_coords: tuple[float, float] | None = None
    center_coords: tuple[float, float] | None = None
    merged_results: list[dict[str, Any]] = []
    seen_keys: set[str] = set()

    def _add_station(sid: str, carrier: str, summary: str, dist_km: float | None, raw: Any) -> None:
        clean_sum = summary[:100]
        key = re.sub(r"\s*\[[^\]]+\]\s*$", "", clean_sum).strip().lower()
        if clean_sum and key not in seen_keys and len(merged_results) < limit:
            seen_keys.add(key)
            merged_results.append({
                "id": sid,
                "carrier": carrier or _detect_carrier_key({"carrier": carrier, "summary": clean_sum}),
                "summary": clean_sum,
                "distance_km": dist_km,
                "raw": raw,
            })

    try:
        with cffi_requests.Session(impersonate="chrome124") as s:
            center_coords = _geocode_sync(s, ", ".join(p for p in (postal, city, "Germany") if p))
            if street.strip():
                origin_coords = _geocode_sync(s, ", ".join(p for p in (street, postal, city, "Germany") if p))
            if origin_coords is None:
                origin_coords = center_coords

            if center_coords is not None:
                clat, clon = center_coords
                overpass_q = (
                    f"[out:json][timeout:5];("
                    f'node["amenity"="parcel_locker"](around:10000,{clat},{clon});'
                    f'way["amenity"="parcel_locker"](around:10000,{clat},{clon});'
                    f'node["amenity"="parcel_pickup"](around:10000,{clat},{clon});'
                    f'node["amenity"="post_office"](around:10000,{clat},{clon});'
                    f'node["brand"~"DPD|DHL|Packstation|Hermes|GLS|UPS|myflexbox",i](around:10000,{clat},{clon});'
                    f");out center body 40;"
                )
                ov_resp = s.post("https://overpass-api.de/api/interpreter", data={"data": overpass_q}, headers={"User-Agent": "VintedBot/1.0"}, timeout=5)
                if ov_resp.status_code == 200:
                    elements = (ov_resp.json() or {}).get("elements") or []
                    for idx, el in enumerate(elements):
                        if not isinstance(el, dict):
                            continue
                        tags = el.get("tags") if isinstance(el.get("tags"), dict) else {}
                        raw_name = str(tags.get("name") or tags.get("operator") or tags.get("brand") or f"Station {idx + 1}").strip()
                        carrier = str(tags.get("brand") or tags.get("operator") or "").strip()
                        is_24_7 = (
                            str(tags.get("opening_hours") or "").strip() == "24/7"
                            or str(tags.get("amenity") or "").strip() == "parcel_locker"
                            or "packstation" in f"{raw_name} {carrier}".lower()
                            or "myflexbox" in f"{raw_name} {carrier}".lower()
                        )
                        tag_24_7 = "24/7 " if is_24_7 and "24/7" not in raw_name else ""
                        road = str(tags.get("addr:street") or "").strip()
                        housenr = str(tags.get("addr:housenumber") or "").strip()
                        st_plz = str(tags.get("addr:postcode") or postal).strip()
                        st_city = str(tags.get("addr:city") or city).strip()
                        street_full = f"{road} {housenr}".strip()
                        loc_part = f"{street_full}, {st_plz} {st_city}".strip(", ")
                        carrier_part = f" ({carrier})" if carrier and carrier.lower() not in raw_name.lower() else ""

                        center_obj = el.get("center") if isinstance(el.get("center"), dict) else {}
                        el_lat = el.get("lat") if el.get("lat") is not None else center_obj.get("lat")
                        el_lon = el.get("lon") if el.get("lon") is not None else center_obj.get("lon")
                        dist_km: float | None = None
                        if origin_coords is not None and el_lat is not None and el_lon is not None:
                            try:
                                dist_km = _haversine_km(origin_coords[0], origin_coords[1], float(el_lat), float(el_lon))
                            except Exception:
                                dist_km = None

                        dist_txt = f" [{dist_km:.1f} km]" if dist_km is not None else ""
                        summary = f"{tag_24_7}{raw_name}{carrier_part} – {loc_part}{dist_txt}".strip(" –")
                        _add_station(str(el.get("id") or f"osm_{idx}"), carrier, summary, dist_km, tags)

            if postal in LOCAL_FALLBACK_STATIONS:
                for fb in LOCAL_FALLBACK_STATIONS[postal]:
                    addr_str = str(fb.get("address") or "")
                    dist_km = None
                    if origin_coords is not None and addr_str:
                        st_coords = _geocode_sync(s, f"{addr_str}, Germany")
                        if st_coords is not None:
                            dist_km = _haversine_km(origin_coords[0], origin_coords[1], st_coords[0], st_coords[1])
                    dist_txt = f" [{dist_km:.1f} km]" if dist_km is not None else ""
                    summary = f"{fb.get('summary')}{dist_txt}"
                    _add_station(str(fb.get("id") or ""), str(fb.get("carrier") or ""), summary, dist_km, fb)
    except Exception:
        if postal in LOCAL_FALLBACK_STATIONS:
            for fb in LOCAL_FALLBACK_STATIONS[postal]:
                _add_station(str(fb.get("id") or ""), str(fb.get("carrier") or ""), str(fb.get("summary") or ""), None, fb)

    merged_results.sort(key=lambda x: float(x["distance_km"]) if isinstance(x.get("distance_km"), (int, float)) else 9999.0)
    return merged_results


def search_pickup_points_sync(delivery: dict[str, Any], cookie_str: str, user_agent: str = "", csrf_token: str = "", anon_id: str = "", limit: int = 25, siid: str = "") -> tuple[bool, list[dict[str, Any]] | str]:
    postal = str(delivery.get("postal_code") or "").strip()
    city = str(delivery.get("city") or "").strip()
    street = str(delivery.get("street") or "").strip()
    country = str(delivery.get("country_code") or "DE").strip().upper()

    if not postal and not city:
        return False, "Bitte zuerst über **📦 Paketstation & PLZ** PLZ und Ort eintragen."

    search_query = ", ".join(p for p in (street, postal, city, country) if p)
    q_path = f"/api/v2/shipping_points?{urlencode({'country_code': country, 'postal_code': postal, 'city': city, 'query': search_query, 'per_page': str(limit)})}"

    points: list[dict[str, Any]] = []
    ok_api, data, _ = _vinted_api_call_sync("GET", q_path, cookie_str, user_agent, csrf_token, anon_id, timeout=4, siid=siid)
    if ok_api and data is not None:
        raw_list = data.get("shipping_points") or data.get("pickup_points") or data.get("points") if isinstance(data, dict) else (data if isinstance(data, list) else [])
        if isinstance(raw_list, list) and raw_list:
            points = [p for p in raw_list if isinstance(p, dict)]

    osm_points = _search_nearby_osm_stations_sync(postal, city, street, limit=limit)
    combined: list[dict[str, Any]] = []
    seen_keys: set[str] = set()

    for idx, pt in enumerate(points):
        s_txt = _format_station_summary(pt, postal, city)[:100]
        key = re.sub(r"\s*\[[^\]]+\]\s*$", "", s_txt).strip().lower()
        if s_txt and key not in seen_keys:
            seen_keys.add(key)
            combined.append({
                "id": str(pt.get("id") or pt.get("code") or pt.get("point_id") or f"pt_{idx}"),
                "carrier": str(pt.get("carrier_name") or pt.get("carrier") or "").strip(),
                "summary": s_txt,
                "distance_km": pt.get("distance") or pt.get("distance_km"),
                "raw": pt,
            })

    for st in osm_points:
        s_txt = str(st.get("summary") or "")[:100]
        key = re.sub(r"\s*\[[^\]]+\]\s*$", "", s_txt).strip().lower()
        if s_txt and key not in seen_keys:
            seen_keys.add(key)
            combined.append(st)

    if combined:
        combined.sort(key=lambda x: float(x["distance_km"]) if isinstance(x.get("distance_km"), (int, float)) else 9999.0)
        return True, combined[:limit]

    return False, f"Keine Stationen in der Nähe für `{postal} {city}` gefunden."


def find_nearest_pickup_point_sync(
    delivery: dict[str, Any],
    cookie_str: str,
    user_agent: str = "",
    csrf_token: str = "",
    anon_id: str = "",
    allowed_carriers: list[str] | None = None,
    siid: str = "",
) -> tuple[bool, dict[str, Any] | str]:
    norm_del = _normalize_delivery_dict(delivery)
    preferred = [str(c).strip().lower() for c in (norm_del.get("preferred_carriers") or []) if str(c).strip()]
    custom_stations = [s for s in (norm_del.get("custom_stations") or []) if isinstance(s, dict)]
    carrier_top = norm_del.get("carrier_top_stations") if isinstance(norm_del.get("carrier_top_stations"), dict) else {}

    def _matches_allowed(st: dict[str, Any]) -> bool:
        if not allowed_carriers:
            return True
        hay = f"{st.get('carrier') or ''} {st.get('summary') or ''}".lower()
        return any(str(ac).strip().lower() in hay for ac in allowed_carriers if str(ac).strip())

    if allowed_carriers:
        for ac in allowed_carriers:
            ac_low = str(ac).strip().lower()
            for k, st in carrier_top.items():
                if isinstance(st, dict) and ac_low in f"{k} {st.get('carrier') or ''} {st.get('summary') or ''}".lower():
                    return True, {
                        "id": st.get("id") or "",
                        "name": st.get("summary") or "Paketstation",
                        "carrier": st.get("carrier") or "",
                        "address": "",
                        "summary": str(st.get("summary") or "Paketstation"),
                        "raw": st,
                    }
        for st in custom_stations:
            if _matches_allowed(st):
                return True, {
                    "id": st.get("id") or "",
                    "name": st.get("summary") or "Paketstation",
                    "carrier": st.get("carrier") or "",
                    "address": "",
                    "summary": str(st.get("summary") or "Paketstation"),
                    "raw": st,
                }

    for st in custom_stations[:3]:
        if _matches_allowed(st):
            return True, {
                "id": st.get("id") or "",
                "name": st.get("summary") or "Ausgewählte Paketstation",
                "carrier": st.get("carrier") or "",
                "address": "",
                "summary": str(st.get("summary") or "Ausgewählte Paketstation"),
                "raw": st,
            }
    if custom_stations and not allowed_carriers:
        first_st = custom_stations[0]
        return True, {
            "id": first_st.get("id") or "",
            "name": first_st.get("summary") or "Ausgewählte Paketstation",
            "carrier": first_st.get("carrier") or "",
            "address": "",
            "summary": str(first_st.get("summary") or "Ausgewählte Paketstation"),
            "raw": first_st,
        }

    res = search_pickup_points_sync(norm_del, cookie_str, user_agent, csrf_token, anon_id, limit=25, siid=siid)
    if not res[0]:
        return False, str(res[1])
    points = [p for p in list(res[1]) if _matches_allowed(p)] or list(res[1])  # type: ignore[arg-type]

    def _score_point(pt: dict[str, Any]) -> tuple[int, float]:
        carrier_name = str(pt.get("carrier") or pt.get("summary") or "").lower()
        pref_rank = len(preferred) + 1
        for idx, pref in enumerate(preferred):
            if pref in carrier_name:
                pref_rank = idx
                break
        try:
            dist = float(pt.get("distance_km") if pt.get("distance_km") is not None else 9999.0)
        except (TypeError, ValueError):
            dist = 9999.0
        return (pref_rank, dist)

    points.sort(key=_score_point)
    best = points[0]
    return True, {
        "id": best.get("id") or "",
        "name": best.get("summary") or "Paketstation",
        "carrier": best.get("carrier") or "",
        "address": "",
        "summary": best.get("summary") or "Paketstation",
        "raw": best.get("raw") or best,
    }


def execute_autobuy_for_user_sync(item_id: str, user_id: int | str, profiles: dict[str, Any], base_config: dict[str, Any]) -> tuple[bool, str]:
    cookie_str, user_agent, csrf_token, anon_id, siid = resolve_auth_for_user(user_id, profiles, base_config)
    if not cookie_str.strip():
        return False, "Kein Vinted-Cookie hinterlegt. Klicke auf **🍪 Cookie**."
    delivery = resolve_delivery_for_user(user_id, profiles, base_config)
    mode = str(delivery.get("mode", "pickup_point")).strip().lower()
    target_id: int | str = int(item_id) if str(item_id).isdigit() else item_id

    pickup_info: dict[str, Any] | None = None
    if mode == "pickup_point":
        ok_pt, pt_res = find_nearest_pickup_point_sync(delivery, cookie_str, user_agent, csrf_token, anon_id, siid=siid)
        if not ok_pt:
            return False, f"Paketstation-Auswahl fehlgeschlagen: {pt_res}"
        assert isinstance(pt_res, dict)
        pickup_info = pt_res

    checkout_payload: dict[str, Any] = {
        "item_id": target_id,
        "delivery_type": "pickup_point" if mode == "pickup_point" else "home",
    }
    if pickup_info and pickup_info.get("id"):
        checkout_payload["shipping_point_id"] = pickup_info["id"]
        checkout_payload["pickup_point_id"] = pickup_info["id"]

    ok_b, build_json, err_b = _vinted_api_call_sync("POST", "/api/v2/checkout/build", cookie_str, user_agent, csrf_token, anon_id, checkout_payload, timeout=8, siid=siid)
    if not ok_b:
        return False, f"Checkout-Build fehlgeschlagen: {err_b}"
    if isinstance(build_json, dict):
        checkout_obj = build_json.get("checkout") if isinstance(build_json.get("checkout"), dict) else {}
        if isinstance(checkout_obj, dict) and checkout_obj.get("id"):
            checkout_payload["checkout_id"] = checkout_obj["id"]

    ok_p, _, err_p = _vinted_api_call_sync("POST", "/api/v2/transactions/purchase", cookie_str, user_agent, csrf_token, anon_id, checkout_payload, timeout=8, siid=siid)
    if ok_p:
        return True, f"Gekauft: **{pickup_info['summary']}**" if pickup_info else "Gekauft (Hauslieferung)."
    return False, f"Vinted: {err_p}"


def send_offer_sync(item_id: str, price_val: float, cookie_str: str, user_agent: str = "", csrf_token: str = "", anon_id: str = "", siid: str = "") -> tuple[bool, str]:
    if not cookie_str.strip():
        return False, "Kein Vinted-Cookie hinterlegt. Klicke auf **🍪 Cookie**."
    target_id: int | str = int(item_id) if str(item_id).isdigit() else item_id
    price_str = f"{price_val:.2f}"
    payloads = [
        {"offer": {"price": price_str, "currency": "EUR"}},
        {"price": price_str, "currency": "EUR"},
    ]
    last_msg = "Angebot fehlgeschlagen."
    for payload in payloads:
        ok, _, msg = _vinted_api_call_sync("POST", f"/api/v2/items/{target_id}/offers", cookie_str, user_agent, csrf_token, anon_id, payload, timeout=8, siid=siid)
        if ok:
            return True, f"Angebot über {price_str} € gesendet ({msg})"
        last_msg = msg
    return False, last_msg


def vinted_request(method: str, url: str, cookie_str: str, json_payload: dict[str, Any] | None = None, user_agent: str = "", csrf_token: str = "", anon_id: str = "", siid: str = "") -> tuple[bool, str]:
    if not cookie_str.strip():
        return False, "Kein Vinted-Cookie hinterlegt. Klicke auf **🍪 Cookie**."
    parsed = urlparse(url)
    path = parsed.path + (f"?{parsed.query}" if parsed.query else "")
    ok, _, msg = _vinted_api_call_sync(method, path, cookie_str, user_agent, csrf_token, anon_id, json_payload, timeout=8, siid=siid)
    return ok, msg


def send_favorite_sync(item_id: str, cookie_str: str, user_agent: str = "", csrf_token: str = "", anon_id: str = "", siid: str = "") -> tuple[bool, str]:
    if not cookie_str.strip():
        return False, "Kein Vinted-Cookie hinterlegt. Klicke auf **🍪 Cookie**."
    target_id: int | str = int(item_id) if str(item_id).isdigit() else item_id
    payload = {"type": "item", "user_favourites": [target_id]}
    ok, _, msg = _vinted_api_call_sync("POST", "/api/v2/user_favourites/toggle", cookie_str, user_agent, csrf_token, anon_id, payload, timeout=8, siid=siid, prefer_core=False)
    return ok, msg


def _extract_details_from_item_html(raw_html: str, item_id: str) -> dict[str, Any]:
    text = html_lib.unescape(raw_html).replace('\\"', '"').replace("\\/", "/")
    details: dict[str, Any] = {}
    visible_text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", text)).strip()
    if visible_text:
        details["_raw_html_text"] = visible_text[:5000]
    title_m = re.search(r'<meta\s+property=["\']og:title["\']\s+content=["\']([^"\']+)["\']', text, re.IGNORECASE)
    if title_m:
        og_title = re.sub(r"\s*[-–|]\s*Vinted.*$", "", title_m.group(1)).strip()
        if og_title:
            details["title"] = og_title
    desc_m = re.search(r'<meta\s+property=["\']og:description["\']\s+content=["\']([^"\']+)["\']', text, re.IGNORECASE)
    if desc_m and desc_m.group(1).strip():
        details["description"] = desc_m.group(1).strip()
    img_m = re.search(r'<meta\s+property=["\']og:image["\']\s+content=["\']([^"\']+)["\']', text, re.IGNORECASE)
    if img_m and img_m.group(1).startswith("http"):
        details["photo"] = {"url": img_m.group(1).strip()}
    for b_pat in (r'"brand_title"\s*:\s*"([^"]+)"', r'"brand_name"\s*:\s*"([^"]+)"', r'"brand"\s*:\s*\{[^{}]*"title"\s*:\s*"([^"]+)"'):
        bm = re.search(b_pat, text, re.DOTALL)
        if bm and bm.group(1).strip():
            details["brand_title"] = bm.group(1).strip()
            break
    for s_pat in (r'"size_title"\s*:\s*"([^"]+)"', r'"size_name"\s*:\s*"([^"]+)"', r'"size"\s*:\s*\{[^{}]*"title"\s*:\s*"([^"]+)"'):
        sm = re.search(s_pat, text, re.DOTALL)
        if sm and sm.group(1).strip():
            details["size_title"] = sm.group(1).strip()
            break
    for c_pat in (r'"condition_title"\s*:\s*"([^"]+)"', r'"status_title"\s*:\s*"([^"]+)"', r'"condition"\s*:\s*"([^"]+)"'):
        cm = re.search(c_pat, text, re.DOTALL)
        if cm and cm.group(1).strip():
            norm = _normalize_condition_text(cm.group(1))
            if norm:
                details["condition_title"] = norm
                break
    ts_m = re.search(r'"created_at_ts"\s*:\s*(\d{9,12})', text)
    if ts_m:
        details["created_at_ts"] = int(ts_m.group(1))
    price_m = re.search(r'"price"\s*:\s*\{[^{}]*"amount"\s*:\s*"([^"]+)"[^{}]*"currency_code"\s*:\s*"([^"]+)"', text)
    if price_m:
        details["price"] = {"amount": price_m.group(1), "currency_code": price_m.group(2)}
    user_info: dict[str, Any] = {}
    login_m = re.search(r'"login"\s*:\s*"([^"]+)"', text)
    if login_m:
        user_info["login"] = login_m.group(1).strip()
    fb_m = re.search(r'"feedback_count"\s*:\s*(\d+)', text)
    if fb_m:
        user_info["feedback_count"] = int(fb_m.group(1))
    pos_m = re.search(r'"positive_feedback_count"\s*:\s*(\d+)', text)
    if pos_m:
        user_info["positive_feedback_count"] = int(pos_m.group(1))
    cc_m = re.search(r'"country_code"\s*:\s*"([A-Za-z]{2})"', text)
    if cc_m:
        details["country_code"] = cc_m.group(1).upper()
    if user_info:
        details["user"] = user_info
    return details


def enrich_item_details_sync(item: dict[str, Any], cookie_str: str, user_agent: str = "", csrf_token: str = "", anon_id: str = "") -> dict[str, Any]:
    item_id = str(item.get("id", "")).strip()
    if not item_id or not item_id.isdigit():
        return item
    merged = dict(item)
    merged.setdefault("_detected_ts", datetime.now(timezone.utc).timestamp())
    item_url = str(merged.get("url") or f"https://www.vinted.de/items/{item_id}")
    headers = dict(BROWSER_HEADERS)
    if cookie_str.strip():
        headers["Cookie"] = _clean_cookie_value(cookie_str)
    headers["User-Agent"] = _sanitize_ua(user_agent)
    try:
        with cffi_requests.Session(impersonate="chrome124") as s:
            resp = s.get(item_url, headers=headers, timeout=10)
            if resp.status_code == 200 and resp.text:
                parsed = _extract_details_from_item_html(resp.text, item_id)
                for k, v in parsed.items():
                    if k == "user" and isinstance(v, dict):
                        u_merged = dict(merged.get("user") if isinstance(merged.get("user"), dict) else {})
                        u_merged.update({uk: uv for uk, uv in v.items() if uv is not None})
                        merged["user"] = u_merged
                    elif v is not None and (k not in merged or merged[k] in (None, "", "—")):
                        merged[k] = v
    except Exception:
        pass
    return merged


def _format_top3_and_carriers_text(delivery: dict[str, Any]) -> tuple[str, str]:
    stations = [s for s in (delivery.get("custom_stations") or []) if isinstance(s, dict)]
    if stations:
        top3_lines = [f"**{idx}.** {st.get('summary') or 'Paketstation'}" for idx, st in enumerate(stations[:3], start=1)]
    else:
        top3_lines = ["Automatisch nach Entfernung & Wunsch-Dienst"]

    top_map = delivery.get("carrier_top_stations") if isinstance(delivery.get("carrier_top_stations"), dict) else {}
    carrier_lines: list[str] = []
    for cname in ("DPD", "DHL", "Hermes", "GLS"):
        st = top_map.get(cname)
        if isinstance(st, dict) and st.get("summary"):
            carrier_lines.append(f"**{cname} #1:** {st['summary']}")
        else:
            carrier_lines.append(f"**{cname} #1:** Automatisch nächstgelegene {cname}-Station")

    return "\n".join(top3_lines), "\n".join(carrier_lines)


def build_user_panel_embed(user_id: int, profiles: dict[str, Any], base_config: dict[str, Any], login_check_text: str = "") -> discord.Embed:
    prof = get_user_profile(profiles, user_id, base_config)
    delivery = prof["delivery"]
    raw_cookie = str(prof.get("vinted_cookie") or "").strip()
    has_cookie = bool(raw_cookie)
    has_session = _has_session_cookie_parts(raw_cookie)
    cookie_status = "✅ Gespeichert" if (has_cookie and has_session) else ("⚠️ Gespeichert (Session-Token prüfen)" if has_cookie else "❌ Fehlt")
    mode_label = "📦 Paketstation" if delivery.get("mode", "pickup_point") == "pickup_point" else "🏠 Nach Hause"
    postal = str(delivery.get("postal_code") or "—").strip()
    city = str(delivery.get("city") or "—").strip()
    street = str(delivery.get("street") or "—").strip()
    carriers = ", ".join(str(c) for c in (delivery.get("preferred_carriers") or ["DPD", "DHL", "Hermes", "GLS"]))
    top3_txt, carrier_top_txt = _format_top3_and_carriers_text(delivery)

    embed = discord.Embed(title="🔒 Deine Einstellungen", color=0x00B894 if delivery.get("mode") == "pickup_point" else 0x0984E3, timestamp=datetime.now(timezone.utc))
    embed.add_field(name="🍪 Cookie", value=cookie_status, inline=True)
    embed.add_field(name="🚚 Modus", value=f"**{mode_label}**", inline=True)
    embed.add_field(name="📮 PLZ & Ort", value=f"{postal} {city}".strip() or "—", inline=True)
    embed.add_field(name="📍 Straße", value=street, inline=True)
    embed.add_field(name="🚛 Priorität Dienste", value=carriers, inline=True)
    if login_check_text:
        embed.add_field(name="🔐 Vinted-Status", value=login_check_text, inline=False)
    embed.add_field(name="🏆 Allgemeine Top 3 Stationen", value=top3_txt, inline=False)
    embed.add_field(name="📦 Deine Nr. 1 pro Versanddienst", value=carrier_top_txt, inline=False)
    embed.set_footer(text=f"Nur für dich · ID: {user_id}")
    return embed


class StationPickerView(discord.ui.View):
    def __init__(self, bot_ref: "VintedLiveBot", user_id: int, candidates: list[dict[str, Any]]) -> None:
        super().__init__(timeout=180)
        self.bot_ref = bot_ref
        self.user_id = user_id
        self.candidates = candidates
        self.last_selected_idx: int | None = None

        options = [
            discord.SelectOption(
                label=str(pt.get("summary") or f"Station {idx + 1}").strip()[:100],
                description=str(pt.get("carrier") or "24/7 Station & Paketshop").strip()[:100],
                value=str(idx),
            )
            for idx, pt in enumerate(candidates[:25])
        ]
        if options:
            select = discord.ui.Select(placeholder="24/7 Paketstation oder Paketshop wählen...", min_values=1, max_values=1, options=options)
            select.callback = self.on_select  # type: ignore[method-assign]
            self.add_item(select)

    async def on_select(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True)
        if interaction.user.id != self.user_id:
            await interaction.followup.send("Nicht deine Auswahl.", ephemeral=True)
            return
        if not self.candidates:
            return
        idx = int(interaction.data["values"][0])  # type: ignore[index]
        idx = max(0, min(len(self.candidates) - 1, idx))
        self.last_selected_idx = idx
        chosen = self.candidates[idx]

        prof = get_user_profile(self.bot_ref.profiles, self.user_id, self.bot_ref.config)
        _register_station_choice(prof["delivery"], chosen, make_first=False)
        save_json(PROFILES_PATH, self.bot_ref.profiles)

        await interaction.followup.send(
            embed=build_user_panel_embed(self.user_id, self.bot_ref.profiles, self.bot_ref.config),
            view=UserSettingsView(self.bot_ref),
            ephemeral=True,
        )

    @discord.ui.button(label="⭐ Als Nr. 1 (am ehesten)", style=discord.ButtonStyle.success, custom_id="make_station_first")
    async def make_first_btn(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await interaction.response.defer(ephemeral=True)
        if interaction.user.id != self.user_id:
            await interaction.followup.send("Nicht deine Auswahl.", ephemeral=True)
            return
        prof = get_user_profile(self.bot_ref.profiles, self.user_id, self.bot_ref.config)
        delivery = prof["delivery"]
        stations = [s for s in (delivery.get("custom_stations") or []) if isinstance(s, dict)]

        if self.last_selected_idx is not None and 0 <= self.last_selected_idx < len(self.candidates):
            chosen = self.candidates[self.last_selected_idx]
            _register_station_choice(delivery, chosen, make_first=True)
        elif stations:
            _register_station_choice(delivery, stations[0], make_first=True)

        save_json(PROFILES_PATH, self.bot_ref.profiles)

        await interaction.followup.send(
            embed=build_user_panel_embed(self.user_id, self.bot_ref.profiles, self.bot_ref.config),
            view=UserSettingsView(self.bot_ref),
            ephemeral=True,
        )


class CookieSetupModal(discord.ui.Modal, title="Vinted-Cookie eintragen"):
    cookie_input = discord.ui.TextInput(label="Vinted Cookie (eingeloggt von vinted.de)", style=discord.TextStyle.paragraph, placeholder="_vinted_fr_session=...; anon_id=...; ...", required=True, max_length=3500)
    csrf_input = discord.ui.TextInput(label="X-CSRF-Token (optional)", required=False, max_length=300)
    ua_input = discord.ui.TextInput(label="User-Agent (optional)", placeholder=DEFAULT_CHROME_UA[:100], required=False, max_length=300)

    def __init__(self, bot_ref: "VintedLiveBot", target_user_id: int) -> None:
        super().__init__()
        self.bot_ref = bot_ref
        self.target_user_id = target_user_id
        prof = get_user_profile(self.bot_ref.profiles, self.target_user_id, self.bot_ref.config)
        if prof.get("vinted_cookie"):
            self.cookie_input.default = str(prof["vinted_cookie"])[:3500]
        if prof.get("vinted_csrf_token"):
            self.csrf_input.default = str(prof["vinted_csrf_token"])[:300]
        self.ua_input.default = str(prof.get("vinted_user_agent") or DEFAULT_CHROME_UA)[:300]

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True)
        prof = get_user_profile(self.bot_ref.profiles, self.target_user_id, self.bot_ref.config)
        raw_text = self.cookie_input.value
        cleaned = _clean_cookie_value(raw_text)
        csrf_val = _resolve_csrf_token(cleaned, self.csrf_input.value.strip())
        ua_val = _sanitize_ua(self.ua_input.value)
        anon_m = re.search(r"\bx-anon-id\s*[:\s]+([A-Za-z0-9\-]+)", raw_text, re.IGNORECASE)
        siid_m = re.search(r"\bsiid\s*[:\s]+([A-Za-z0-9\-]+)", raw_text, re.IGNORECASE)
        anon_val = anon_m.group(1).strip() if anon_m else _extract_cookie_field(cleaned, "anon_id")
        siid_val = siid_m.group(1).strip() if siid_m else _extract_cookie_field(cleaned, "v_sid")

        prof["vinted_cookie"] = cleaned
        prof["vinted_csrf_token"] = csrf_val
        prof["vinted_user_agent"] = ua_val
        if anon_val:
            prof["vinted_anon_id"] = anon_val
        if siid_val:
            prof["vinted_siid"] = siid_val
        save_json(PROFILES_PATH, self.bot_ref.profiles)

        ok_login, login_msg = await asyncio.to_thread(verify_vinted_login_sync, cleaned, ua_val, csrf_val, anon_val, siid_val)
        status_txt = f"✅ {login_msg}" if ok_login else f"⚠️ {login_msg}"

        await interaction.followup.send(
            embed=build_user_panel_embed(self.target_user_id, self.bot_ref.profiles, self.bot_ref.config, login_check_text=status_txt),
            view=UserSettingsView(self.bot_ref),
            ephemeral=True,
        )


class DeliveryAddressModal(discord.ui.Modal, title="PLZ, Ort & Straße"):
    postal_input = discord.ui.TextInput(label="PLZ", placeholder="z. B. 24568", required=True, max_length=10)
    city_input = discord.ui.TextInput(label="Ort", placeholder="z. B. Kaltenkirchen", required=True, max_length=60)
    street_input = discord.ui.TextInput(label="Straße & Hausnummer (für km-Angabe)", placeholder="z. B. Kieler Straße 10", required=False, max_length=80)
    carriers_input = discord.ui.TextInput(label="Paketdienste (1. zuerst)", placeholder="DPD, DHL, Hermes, GLS", required=False, max_length=80)

    def __init__(self, bot_ref: "VintedLiveBot", target_user_id: int) -> None:
        super().__init__()
        self.bot_ref = bot_ref
        self.target_user_id = target_user_id
        delivery = get_user_profile(self.bot_ref.profiles, self.target_user_id, self.bot_ref.config)["delivery"]
        if delivery.get("postal_code"):
            self.postal_input.default = str(delivery["postal_code"])
        if delivery.get("city"):
            self.city_input.default = str(delivery["city"])
        if delivery.get("street"):
            self.street_input.default = str(delivery["street"])
        self.carriers_input.default = ", ".join(str(c) for c in (delivery.get("preferred_carriers") or ["DPD", "DHL", "Hermes", "GLS"]))

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True)
        prof = get_user_profile(self.bot_ref.profiles, self.target_user_id, self.bot_ref.config)
        delivery = prof["delivery"]
        delivery["postal_code"] = self.postal_input.value.strip()
        delivery["city"] = self.city_input.value.strip()
        delivery["street"] = self.street_input.value.strip()
        raw_carriers = [c.strip() for c in self.carriers_input.value.split(",") if c.strip()]
        delivery["preferred_carriers"] = raw_carriers or ["DPD", "DHL", "Hermes", "GLS"]
        delivery["mode"] = "pickup_point"
        save_json(PROFILES_PATH, self.bot_ref.profiles)

        cookie_str, ua, csrf, anon, siid = resolve_auth_for_user(self.target_user_id, self.bot_ref.profiles, self.bot_ref.config)
        ok, res = await asyncio.to_thread(search_pickup_points_sync, delivery, cookie_str, ua, csrf, anon, 25, siid)
        if ok and isinstance(res, list) and res:
            lines = "\n".join(f"• {pt['summary']}" for pt in res[:18])
            loc_label = f"{delivery['street']}, {delivery['postal_code']} {delivery['city']}".strip(", ")
            await interaction.followup.send(
                f"📍 24/7-Paketstationen & Paketshops für **{loc_label}** ({len(res)} gefunden, sortiert nach Entfernung):\n{lines}",
                view=StationPickerView(self.bot_ref, self.target_user_id, res),
                ephemeral=True,
            )
        else:
            await interaction.followup.send(
                embed=build_user_panel_embed(self.target_user_id, self.bot_ref.profiles, self.bot_ref.config),
                view=UserSettingsView(self.bot_ref),
                ephemeral=True,
            )


async def _open_nearby_station_picker(bot_ref: "VintedLiveBot", interaction: discord.Interaction) -> None:
    await interaction.response.defer(ephemeral=True)
    prof = get_user_profile(bot_ref.profiles, interaction.user.id, bot_ref.config)
    cookie_str, ua, csrf, anon, siid = resolve_auth_for_user(interaction.user.id, bot_ref.profiles, bot_ref.config)
    ok, res = await asyncio.to_thread(search_pickup_points_sync, prof["delivery"], cookie_str, ua, csrf, anon, 25, siid)
    if ok and isinstance(res, list) and res:
        lines = "\n".join(f"• {pt['summary']}" for pt in res[:18])
        d = prof["delivery"]
        loc_label = f"{d.get('street') or ''}, {d.get('postal_code') or ''} {d.get('city') or ''}".strip(", ")
        await interaction.followup.send(
            f"📍 24/7-Paketstationen & Paketshops für **{loc_label}** ({len(res)} gefunden):\n{lines}\n\nWähle unten eine aus:",
            view=StationPickerView(bot_ref, interaction.user.id, res),
            ephemeral=True,
        )
    else:
        await interaction.followup.send(f"⚠️ {res}", ephemeral=True)


class UserSettingsView(discord.ui.View):
    def __init__(self, bot_ref: "VintedLiveBot") -> None:
        super().__init__(timeout=None)
        self.bot_ref = bot_ref

    @discord.ui.button(label="🍪 Cookie", style=discord.ButtonStyle.primary, custom_id="user_set_cookie")
    async def cookie_btn(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await interaction.response.send_modal(CookieSetupModal(self.bot_ref, interaction.user.id))

    @discord.ui.button(label="🧪 Login prüfen", style=discord.ButtonStyle.secondary, custom_id="user_check_login")
    async def check_login_btn(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await interaction.response.defer(ephemeral=True)
        cookie_str, ua, csrf, anon, siid = resolve_auth_for_user(interaction.user.id, self.bot_ref.profiles, self.bot_ref.config)
        ok_login, login_msg = await asyncio.to_thread(verify_vinted_login_sync, cookie_str, ua, csrf, anon, siid)
        status_txt = f"✅ {login_msg}" if ok_login else f"⚠️ {login_msg}"
        await interaction.followup.send(
            embed=build_user_panel_embed(interaction.user.id, self.bot_ref.profiles, self.bot_ref.config, login_check_text=status_txt),
            view=UserSettingsView(self.bot_ref),
            ephemeral=True,
        )

    @discord.ui.button(label="📦 Paketstation", style=discord.ButtonStyle.success, custom_id="user_mode_pickup")
    async def pickup_btn(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await interaction.response.defer(ephemeral=True)
        get_user_profile(self.bot_ref.profiles, interaction.user.id, self.bot_ref.config)["delivery"]["mode"] = "pickup_point"
        save_json(PROFILES_PATH, self.bot_ref.profiles)
        await interaction.followup.send(embed=build_user_panel_embed(interaction.user.id, self.bot_ref.profiles, self.bot_ref.config), view=UserSettingsView(self.bot_ref), ephemeral=True)

    @discord.ui.button(label="🏠 Nach Hause", style=discord.ButtonStyle.secondary, custom_id="user_mode_home")
    async def home_btn(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await interaction.response.defer(ephemeral=True)
        get_user_profile(self.bot_ref.profiles, interaction.user.id, self.bot_ref.config)["delivery"]["mode"] = "home"
        save_json(PROFILES_PATH, self.bot_ref.profiles)
        await interaction.followup.send(embed=build_user_panel_embed(interaction.user.id, self.bot_ref.profiles, self.bot_ref.config), view=UserSettingsView(self.bot_ref), ephemeral=True)

    @discord.ui.button(label="⚙️ PLZ & Ort", style=discord.ButtonStyle.secondary, custom_id="user_edit_addr")
    async def addr_btn(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await interaction.response.send_modal(DeliveryAddressModal(self.bot_ref, interaction.user.id))

    @discord.ui.button(label="📍 Station in der Nähe", style=discord.ButtonStyle.secondary, custom_id="user_pick_station")
    async def pick_station_btn(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await _open_nearby_station_picker(self.bot_ref, interaction)

    @discord.ui.button(label="🗑️ Stationen leeren", style=discord.ButtonStyle.danger, custom_id="user_clear_stations")
    async def clear_stations_btn(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await interaction.response.defer(ephemeral=True)
        d = get_user_profile(self.bot_ref.profiles, interaction.user.id, self.bot_ref.config)["delivery"]
        d["custom_stations"] = []
        d["carrier_top_stations"] = {}
        save_json(PROFILES_PATH, self.bot_ref.profiles)
        await interaction.followup.send(embed=build_user_panel_embed(interaction.user.id, self.bot_ref.profiles, self.bot_ref.config), view=UserSettingsView(self.bot_ref), ephemeral=True)


class LauncherButtonView(discord.ui.View):
    def __init__(self, bot_ref: "VintedLiveBot") -> None:
        super().__init__(timeout=None)
        self.bot_ref = bot_ref

    @discord.ui.button(label="⚙️ Einstellungen", style=discord.ButtonStyle.success, custom_id="open_my_settings_panel")
    async def open_panel_btn(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await interaction.response.send_message(embed=build_user_panel_embed(interaction.user.id, self.bot_ref.profiles, self.bot_ref.config), view=UserSettingsView(self.bot_ref), ephemeral=True)

    @discord.ui.button(label="🍪 Cookie", style=discord.ButtonStyle.primary, custom_id="quick_set_cookie")
    async def quick_cookie_btn(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await interaction.response.send_modal(CookieSetupModal(self.bot_ref, interaction.user.id))

    @discord.ui.button(label="📦 Paketstation & PLZ", style=discord.ButtonStyle.secondary, custom_id="quick_set_delivery")
    async def quick_delivery_btn(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await interaction.response.send_modal(DeliveryAddressModal(self.bot_ref, interaction.user.id))

    @discord.ui.button(label="📍 Station in der Nähe", style=discord.ButtonStyle.secondary, custom_id="quick_pick_station")
    async def quick_station_btn(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await _open_nearby_station_picker(self.bot_ref, interaction)


class OfferModal(discord.ui.Modal, title="Preisvorschlag senden"):
    amount_input = discord.ui.TextInput(label="Dein Angebot in EUR (z. B. 25.00)", placeholder="25.00", required=True, max_length=12)

    def __init__(self, item_id: str, title: str, bot_ref: "VintedLiveBot") -> None:
        super().__init__()
        self.item_id = item_id
        self.title_text = title
        self.bot_ref = bot_ref

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True)
        try:
            price_val = float(self.amount_input.value.strip().replace(",", "."))
            if price_val <= 0:
                raise ValueError()
        except ValueError:
            await interaction.followup.send("Ungültiger Betrag.", ephemeral=True)
            return
        cookie_str, ua, csrf, anon, siid = resolve_auth_for_user(interaction.user.id, self.bot_ref.profiles, self.bot_ref.config)
        ok, msg = await asyncio.to_thread(send_offer_sync, self.item_id, price_val, cookie_str, ua, csrf, anon, siid)
        await interaction.followup.send(f"{'✅' if ok else '⚠️'} **Offer ({price_val:.2f} €)** (*{self.title_text}*): {msg}", ephemeral=True)


class ItemActionView(discord.ui.View):
    def __init__(self, item_id: str, seller_id: str, title: str, bot_ref: "VintedLiveBot") -> None:
        super().__init__(timeout=None)
        self.item_id = item_id
        self.seller_id = seller_id
        self.title_text = title
        self.bot_ref = bot_ref

    @discord.ui.button(label="Autobuy", style=discord.ButtonStyle.success, custom_id="vinted_autobuy")
    async def auto_buy_btn(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await interaction.response.defer(ephemeral=True)
        ok, msg = await asyncio.to_thread(execute_autobuy_for_user_sync, self.item_id, interaction.user.id, self.bot_ref.profiles, self.bot_ref.config)
        await interaction.followup.send(f"{'✅' if ok else '⚠️'} **Autobuy** (*{self.title_text}*): {msg}", ephemeral=True)

    @discord.ui.button(label="Offer", style=discord.ButtonStyle.primary, custom_id="vinted_offer")
    async def offer_btn(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await interaction.response.send_modal(OfferModal(self.item_id, self.title_text, self.bot_ref))

    @discord.ui.button(label="Favourite", style=discord.ButtonStyle.secondary, custom_id="vinted_favorite")
    async def favorite_btn(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await interaction.response.defer(ephemeral=True)
        cookie_str, ua, csrf, anon, siid = resolve_auth_for_user(interaction.user.id, self.bot_ref.profiles, self.bot_ref.config)
        ok, msg = await asyncio.to_thread(send_favorite_sync, self.item_id, cookie_str, ua, csrf, anon, siid)
        await interaction.followup.send(f"{'✅' if ok else '⚠️'} **Favourite** (*{self.title_text}*): {msg}", ephemeral=True)

    @discord.ui.button(label="Block", style=discord.ButtonStyle.danger, custom_id="vinted_block")
    async def block_btn(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await interaction.response.defer(ephemeral=True)
        if not self.seller_id:
            await interaction.followup.send("⚠️ Verkäufer-ID fehlt.", ephemeral=True)
            return
        cookie_str, ua, csrf, anon, siid = resolve_auth_for_user(interaction.user.id, self.bot_ref.profiles, self.bot_ref.config)
        ok, msg = await asyncio.to_thread(vinted_request, "POST", f"https://www.vinted.de/api/v2/users/{self.seller_id}/block", cookie_str, None, ua, csrf, anon, siid)
        await interaction.followup.send(f"{'✅' if ok else '⚠️'} **Block** (`{self.seller_id}`): {msg}", ephemeral=True)


def build_embeds(monitor_name: str, item: dict[str, Any]) -> list[discord.Embed]:
    item_id = str(item.get("id", ""))
    raw_title = str(item.get("title") or f"Vinted-Artikel #{item_id}").strip()
    flag = detect_flag(item)
    title_price_short, price_field_val = format_price_parts(item)
    size = detect_size(item)

    suffix = ""
    if size != "—" and title_price_short != "—":
        suffix = f" – {size} | {title_price_short}"
    elif title_price_short != "—":
        suffix = f" | {title_price_short}"
    elif size != "—":
        suffix = f" – {size}"

    headline = f"{flag} {raw_title}{suffix}"[:250]
    url = item.get("url") or f"https://www.vinted.de/items/{item_id}"
    desc_clean = re.sub(r"\s+", " ", str(item.get("description") or "").strip())
    if len(desc_clean) > 220:
        desc_clean = desc_clean[:217].rstrip() + " [...]"

    user_obj = item.get("user") if isinstance(item.get("user"), dict) else {}
    seller_login = str(user_obj.get("login") or "").strip()
    seller_photo = user_obj.get("photo") if isinstance(user_obj.get("photo"), dict) else {}
    seller_avatar = seller_photo.get("url") if isinstance(seller_photo.get("url"), str) else None

    main_embed = discord.Embed(title=headline, url=url, description=desc_clean or None, color=0x1E88E5)
    if seller_login:
        main_embed.set_author(name=seller_login, icon_url=seller_avatar)
    main_embed.add_field(name="🏷️ Brand", value=detect_brand(item, monitor_name), inline=True)
    main_embed.add_field(name="📏 Size", value=size, inline=True)
    main_embed.add_field(name="✨ Condition", value=detect_condition(item), inline=True)
    main_embed.add_field(name="⏱️ Published", value=detect_published_timer(item), inline=True)
    main_embed.add_field(name="🌟 Reviews", value=detect_reviews_block(item), inline=True)
    main_embed.add_field(name="💰 Price", value=price_field_val, inline=True)

    photos = [u for u in extract_photo_urls(item) if isinstance(u, str) and u.startswith("http")]
    if photos:
        main_embed.set_image(url=photos[0])
    elif isinstance(seller_avatar, str) and seller_avatar.startswith("http"):
        main_embed.set_image(url=seller_avatar)
    main_embed.set_footer(text=f"🔗 {monitor_name} · #{item_id}")

    embeds: list[discord.Embed] = [main_embed]
    if len(photos) > 1:
        second = discord.Embed(url=url, color=0x1E88E5)
        second.set_image(url=photos[1])
        embeds.append(second)
    return embeds


def _extract_items_from_html(raw_html: str) -> list[dict[str, Any]]:
    text = html_lib.unescape(raw_html).replace('\\"', '"').replace("\\/", "/")
    found: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for m in re.finditer(r'(?:https?://www\.vinted\.de)?/items/(\d+)(?:-([a-zA-Z0-9\-]+))?', text):
        item_id = m.group(1)
        if item_id in seen_ids:
            continue
        seen_ids.add(item_id)
        slug = (m.group(2) or "").replace("-", " ").strip()
        found.append({
            "id": int(item_id),
            "title": slug.title() if slug else f"Artikel #{item_id}",
            "url": f"https://www.vinted.de/items/{item_id}" + (f"-{m.group(2)}" if m.group(2) else ""),
        })
        if len(found) >= 25:
            break
    return found


def _build_catalog_api_url(vinted_url: str) -> str | None:
    clean_url = "".join(str(vinted_url).split())
    qs = parse_qs(urlparse(clean_url).query)
    params: dict[str, str] = {"per_page": "25", "page": "1", "order": (qs.get("order") or ["newest_first"])[0]}
    for key in ("search_text", "brand_ids[]", "catalog_ids[]", "price_from", "price_to", "currency", "status_ids[]", "size_ids[]"):
        if key in qs and qs[key]:
            params[key] = qs[key][0]
    if not any(k in params for k in ("search_text", "brand_ids[]", "catalog_ids[]")):
        return None
    return f"https://www.vinted.de/api/v2/catalog/items?{urlencode(params)}"


def fetch_items_sync(vinted_url: str, cookie_str: str, user_agent: str = "", csrf_token: str = "", anon_id: str = "") -> list[dict[str, Any]]:
    clean_url = "".join(str(vinted_url).split())
    api_url = _build_catalog_api_url(clean_url)
    with cffi_requests.Session(impersonate="chrome124") as s:
        if api_url:
            api_headers = _build_api_headers(cookie_str, user_agent, csrf_token, anon_id, same_site_origin=True)
            api_headers["Referer"] = clean_url
            resp_api = s.get(api_url, headers=api_headers, timeout=10)
            if resp_api.status_code == 200:
                try:
                    raw_items = (resp_api.json() or {}).get("items")
                    if isinstance(raw_items, list) and raw_items:
                        return [x for x in raw_items if isinstance(x, dict) and x.get("id")]
                except Exception:
                    pass
        headers = dict(BROWSER_HEADERS)
        if cookie_str.strip():
            headers["Cookie"] = _clean_cookie_value(cookie_str)
        headers["User-Agent"] = _sanitize_ua(user_agent)
        resp = s.get(clean_url, headers=headers, timeout=12)
        resp.raise_for_status()
        body = resp.text

    items = _extract_items_from_html(body)
    if not items:
        raise RuntimeError(f"HTTP {resp.status_code}, 0 Artikel gefunden.")
    return items


def is_blacklisted(item: dict[str, Any], blacklist_words: list[str]) -> bool:
    if not blacklist_words:
        return False
    haystack = f"{item.get('title', '')} {item.get('brand_title', '')} {item.get('status', '')}".lower()
    return any(re.search(rf"\b{re.escape(str(w).strip().lower())}\b", haystack) for w in blacklist_words if str(w).strip())


def _build_launcher_embed() -> discord.Embed:
    return discord.Embed(
        title="🎛️ Auto-Buy & Paketstation",
        description="⚙️ **Einstellungen** · 🍪 **Cookie** · 📦 **Paketstation & PLZ** · 📍 **Station in der Nähe**",
        color=0x00B894,
    )


class VintedLiveBot(discord.Client):
    def __init__(self, config: dict[str, Any]) -> None:
        intents = discord.Intents.default()
        intents.guilds = True
        intents.message_content = True
        super().__init__(intents=intents)
        self.config = config
        get_delivery_config(self.config)
        self.profiles: dict[str, Any] = load_json(PROFILES_PATH, {})
        self.tree = app_commands.CommandTree(self)
        self.seen: set[str] = set(str(x) for x in load_json(SEEN_PATH, []))
        self.bg_task: asyncio.Task | None = None
        self.timer_task: asyncio.Task | None = None
        self.tracked_messages: list[dict[str, Any]] = []
        self._register_commands()

    def _register_commands(self) -> None:
        @self.tree.command(name="panel", description="Postet die Knöpfe in den Kanal")
        async def cmd_panel(interaction: discord.Interaction) -> None:
            await interaction.response.defer(ephemeral=True)
            if interaction.channel and hasattr(interaction.channel, "send"):
                await interaction.channel.send(embed=_build_launcher_embed(), view=LauncherButtonView(self))
                await interaction.followup.send("✅ Gepostet.", ephemeral=True)

    async def _post_launcher_to_settings_channels(self) -> None:
        for guild in self.guilds:
            for ch in guild.text_channels:
                norm_name = re.sub(r"[^a-z0-9]", "", ch.name.lower())
                if False:  # Deaktiviert, um wiederholtes Posten im Autobuy-Channel zu stoppen
                    try:
                        await ch.send(embed=_build_launcher_embed(), view=LauncherButtonView(self))
                    except Exception:
                        pass

    async def setup_hook(self) -> None:
        await self.tree.sync()
        for guild in self.guilds:
            try:
                self.tree.copy_global_to(guild=guild)
                await self.tree.sync(guild=guild)
            except Exception:
                pass
        self.bg_task = asyncio.create_task(self.poll_loop())
        self.timer_task = asyncio.create_task(self.published_timer_loop())

    async def on_ready(self) -> None:
        print(f"Eingeloggt als {self.user} (ID: {self.user.id})")
        for guild in self.guilds:
            try:
                self.tree.copy_global_to(guild=guild)
                await self.tree.sync(guild=guild)
            except Exception:
                pass
        await self._post_launcher_to_settings_channels()

    async def published_timer_loop(self) -> None:
        await self.wait_until_ready()
        while not self.is_closed():
            now_mono = time.monotonic()
            now_utc = datetime.now(timezone.utc)
            keep: list[dict[str, Any]] = []
            for entry in self.tracked_messages:
                age_sec = max(0, int((now_utc - entry["upload_dt"]).total_seconds()))
                if age_sec > 86400:
                    continue
                update_interval = 5.0 if age_sec < 120 else (30.0 if age_sec < 3600 else 120.0)
                if now_mono - entry.get("last_edit_mono", 0.0) >= update_interval and entry.get("message"):
                    try:
                        await entry["message"].edit(embeds=build_embeds(entry["monitor_name"], entry["item"]), view=entry.get("view"))
                        entry["last_edit_mono"] = now_mono
                    except discord.NotFound:
                        continue
                    except Exception:
                        pass
                keep.append(entry)
            self.tracked_messages = keep[-60:]
            await asyncio.sleep(2.0)

    async def poll_loop(self) -> None:
        await self.wait_until_ready()
        interval = max(5, int(self.config.get("check_interval_seconds", 60)))
        cookie_str = str(self.config.get("vinted_cookie", ""))
        user_agent = str(self.config.get("vinted_user_agent", ""))
        csrf_token = str(self.config.get("vinted_csrf_token", ""))
        anon_id = str(self.config.get("vinted_anon_id", ""))
        monitors = self.config.get("monitors", [])
        first_run = True

        while not self.is_closed():
            for mon in monitors:
                name = str(mon.get("name", "Monitor"))
                channel_id = int(mon.get("channel_id", 0))
                vinted_url = str(mon.get("vinted_url", ""))
                blacklist = mon.get("blacklist_words") or []
                if not channel_id or not vinted_url:
                    continue
                channel = self.get_channel(channel_id)
                if channel is None:
                    try:
                        channel = await self.fetch_channel(channel_id)
                    except Exception:
                        continue
                try:
                    items = await asyncio.to_thread(fetch_items_sync, vinted_url, cookie_str, user_agent, csrf_token, anon_id)
                except Exception as exc:
                    print(f"[{name}] Abruf fehlgeschlagen: {exc}")
                    continue

                new_matches: list[dict[str, Any]] = []
                for item in items:
                    item_id = str(item.get("id", ""))
                    if not item_id or item_id in self.seen:
                        continue
                    self.seen.add(item_id)
                    if not first_run and not is_blacklisted(item, blacklist):
                        item["_detected_ts"] = datetime.now(timezone.utc).timestamp()
                        new_matches.append(item)

                print(f"[{datetime.now().strftime('%H:%M:%S')}] {name}: {len(items)} Artikel, {len(new_matches)} neu.")
                for item in reversed(new_matches):
                    enriched = await asyncio.to_thread(enrich_item_details_sync, item, cookie_str, user_agent, csrf_token, anon_id)
                    seller_id = str((enriched.get("user") or {}).get("id") or "") if isinstance(enriched.get("user"), dict) else ""
                    view = ItemActionView(str(enriched.get("id", "")), seller_id, str(enriched.get("title") or "Artikel"), self)
                    try:
                        sent_msg = await channel.send(embeds=build_embeds(name, enriched), view=view)
                        self.tracked_messages.append({"message": sent_msg, "view": view, "monitor_name": name, "item": enriched, "upload_dt": _resolve_upload_dt(enriched), "last_edit_mono": time.monotonic()})
                    except Exception as exc:
                        print(f"[{name}] Senden fehlgeschlagen: {exc}")

                await asyncio.sleep(random.uniform(0.6, 1.2))

            first_run = False
            save_json(SEEN_PATH, sorted(self.seen)[-5000:])
            await asyncio.sleep(max(5.0, interval + random.uniform(-1.5, 2.5)))




# ==================== KI-LISTING & FINANZEN ADDON ====================
LISTING_AUTO_DELETE_SECONDS = 300  # 5 Minuten
LEDGER_PATH = "ledger.json"
STATS_STATE_PATH = "ledger_state.json"

def load_ledger() -> list[dict[str, Any]]:
    try:
        with open(LEDGER_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, list) else []
    except Exception:
        return []

ARCHIVE_PATH = "ledger_archive.json"

def _append_to_archive(new_or_all: list[dict[str, Any]]) -> None:
    try:
        try:
            with open(ARCHIVE_PATH, "r", encoding="utf-8") as af:
                arch = json.load(af)
                if not isinstance(arch, list):
                    arch = []
        except Exception:
            arch = []
        seen = {
            (
                str(x.get("type", "")).lower(),
                round(float(x.get("amount", 0) or 0), 2),
                str(x.get("title", "")).strip().lower(),
                str(x.get("date", "")).strip(),
                str(x.get("owner", "")).strip().lower(),
            )
            for x in arch
        }
        added = False
        for item in new_or_all:
            key = (
                str(item.get("type", "")).lower(),
                round(float(item.get("amount", 0) or 0), 2),
                str(item.get("title", "")).strip().lower(),
                str(item.get("date", "")).strip(),
                str(item.get("owner", "")).strip().lower(),
            )
            if key not in seen:
                seen.add(key)
                arch.append(item)
                added = True
        if added:
            with open(ARCHIVE_PATH, "w", encoding="utf-8") as af:
                json.dump(arch, af, ensure_ascii=False, indent=2)
    except Exception:
        pass

def save_ledger(entries: list[dict[str, Any]]) -> None:
    with open(LEDGER_PATH, "w", encoding="utf-8") as f:
        json.dump(entries, f, ensure_ascii=False, indent=2)
    _append_to_archive(entries)

def load_stats_state() -> dict[str, Any]:
    try:
        with open(STATS_STATE_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, dict) else {}
    except Exception:
        return {}

def save_stats_state(state: dict[str, Any]) -> None:
    with open(STATS_STATE_PATH, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)

def _is_buy_entry(e: dict[str, Any]) -> bool:
    t = str(e.get("type") or "").strip().lower()
    return t in ("kauf", "buy", "ausgabe", "expense")

def _is_sell_entry(e: dict[str, Any]) -> bool:
    t = str(e.get("type") or "").strip().lower()
    return t in ("verkauf", "sell", "einnahme", "income")

def build_ledger_embed(entries: list[dict[str, Any]]) -> discord.Embed:
    buys = [e for e in entries if _is_buy_entry(e)]
    sells = [e for e in entries if _is_sell_entry(e)]

    spent = sum(float(e.get("amount", 0) or 0) for e in buys)
    earned = sum(float(e.get("amount", 0) or 0) for e in sells)
    profit = earned - spent
    roi = (profit / spent * 100.0) if spent > 0 else 0.0

    month_prefix = datetime.now().strftime("%m.%Y")
    m_spent = sum(float(e.get("amount", 0) or 0) for e in buys if str(e.get("date", "")).endswith(month_prefix))
    m_earned = sum(float(e.get("amount", 0) or 0) for e in sells if str(e.get("date", "")).endswith(month_prefix))
    m_profit = m_earned - m_spent

    positive = profit >= 0
    color = 0x10B981 if positive else 0xF43F5E
    now_str = datetime.now().strftime("%d.%m.%Y • %H:%M")

    embed = discord.Embed(
        title="◈ VINTED FINANCE LEDGER",
        description=(
            f"✦ **Live-Status:** Automatisch synchronisiert • `{now_str}`\n"
            f"━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
        ),
        color=color,
    )

    embed.add_field(
        name="◈ GESAMTGEWINN (NETTO)",
        value=f"**{profit:+.2f} €**\n`ROI: {roi:+.1f}%`",
        inline=True,
    )
    embed.add_field(
        name="▲ EINNAHMEN",
        value=f"**+{earned:.2f} €**\n`{len(sells)} Verkäufe`",
        inline=True,
    )
    embed.add_field(
        name="▼ AUSGABEN",
        value=f"**-{spent:.2f} €**\n`{len(buys)} Käufe`",
        inline=True,
    )

    embed.add_field(
        name=f"▣ MONATSÜBERSICHT ({datetime.now().strftime('%m/%Y')})",
        value=(
            f"Netto: **{m_profit:+.2f} €**  │  "
            f"Einnahmen: **+{m_earned:.2f} €**  │  "
            f"Ausgaben: **-{m_spent:.2f} €**"
        ),
        inline=False,
    )

    if buys:
        buy_lines = []
        for idx, e in enumerate(reversed(buys), 1):
            amt = float(e.get("amount", 0) or 0)
            title = str(e.get("title") or "Artikel").strip()
            dt = str(e.get("date") or "").strip()
            owner = str(e.get("owner") or "").strip()
            meta = " • ".join(p for p in (dt, owner) if p)
            suffix = f"  `[{meta}]`" if meta else ""
            buy_lines.append(f"`{idx:02d}.` **-{amt:.2f} €** — {title}{suffix}")
        embed.add_field(
            name=f"▤ ALLE KÄUFE ({len(buys)} Positionen)",
            value="\n".join(buy_lines)[:1024],
            inline=False,
        )
    else:
        embed.add_field(
            name="▤ ALLE KÄUFE (0 Positionen)",
            value="Noch keine Käufe hinterlegt. Nutze `kauf <Betrag> <Artikel>` oder `!suche <Begriff>` zum Nachschlagen.",
            inline=False,
        )

    recent_sells = list(reversed(sells))[:6]
    if recent_sells:
        sell_lines = []
        for e in recent_sells:
            amt = float(e.get("amount", 0) or 0)
            title = str(e.get("title") or "Artikel").strip()
            dt = str(e.get("date") or "").strip()
            owner = str(e.get("owner") or "").strip()
            meta = " • ".join(p for p in (dt, owner) if p)
            suffix = f"  `[{meta}]`" if meta else ""
            sell_lines.append(f"• **+{amt:.2f} €** — {title}{suffix}")
        embed.add_field(
            name=f"▥ LETZTE VERKÄUFE (zeige {len(recent_sells)} von {len(sells)})",
            value="\n".join(sell_lines)[:1024],
            inline=False,
        )

    embed.set_footer(text="Auto-Update aktiv • kauf/verkauf <Betrag> <Artikel> • !kaeufe • !verlauf • !suche <Wort> • !bilanz")
    return embed

class LedgerView(discord.ui.View):
    def __init__(self) -> None:
        super().__init__(timeout=None)

    @discord.ui.button(label="Aktualisieren", emoji="🔄", style=discord.ButtonStyle.primary, custom_id="ledger_refresh")
    async def refresh_btn(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        if not interaction.response.is_done():
            try:
                await interaction.response.defer()
            except Exception:
                pass
        try:
            entries = load_ledger()
            emb = build_ledger_embed(entries)
            if interaction.message is not None:
                await interaction.message.edit(embed=emb, view=self)
        except Exception as exc:
            print(f"[Finanzen-Button Refresh Fehler] {exc}")
        client = interaction.client
        accounts = getattr(client, "config", {}).get("email_accounts") or []
        if accounts and "fetch_new_vinted_entries_sync" in globals():
            async def _bg_refresh():
                try:
                    new_entries = await asyncio.to_thread(fetch_new_vinted_entries_sync, accounts)
                    if new_entries:
                        cur = load_ledger()
                        cur.extend(new_entries)
                        save_ledger(cur)
                        if interaction.message is not None:
                            await interaction.message.edit(embed=build_ledger_embed(cur), view=self)
                except Exception as exc:
                    print(f"[Finanzen-Sync] Hintergrund-Aktualisierung fehlgeschlagen: {exc}")
            asyncio.create_task(_bg_refresh())

    @discord.ui.button(label="Letzte Buchung löschen", emoji="↩️", style=discord.ButtonStyle.danger, custom_id="ledger_undo")
    async def undo_btn(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        if not interaction.response.is_done():
            try:
                await interaction.response.defer()
            except Exception:
                pass
        try:
            entries = load_ledger()
            if entries:
                entries.pop()
                save_ledger(entries)
            emb = build_ledger_embed(entries)
            if interaction.message is not None:
                await interaction.message.edit(embed=emb, view=self)
        except Exception as exc:
            print(f"[Finanzen-Button Undo Fehler] {exc}")

async def update_live_stats_message(channel: discord.abc.Messageable, entries: list[dict[str, Any]]) -> None:
    state = load_stats_state()
    msg_id = int(state.get("stats_message_id") or 0)
    embed = build_ledger_embed(entries)
    view = LedgerView()

    if msg_id:
        try:
            old_msg = await channel.fetch_message(msg_id)
            await old_msg.edit(embed=embed, view=view)
            return
        except Exception:
            pass

    new_msg = await channel.send(embed=embed, view=view)
    state["stats_message_id"] = new_msg.id
    save_stats_state(state)
    try:
        await new_msg.pin()
    except Exception:
        pass

def _parse_listing_sections(text: str) -> tuple[str, str]:
    title = ""
    desc = text.strip()
    m_title = re.search(r"\*\*Titel:\*\*\s*(.+)", text)
    if m_title:
        title = m_title.group(1).strip()
    m_desc = re.search(r"\*\*Beschreibung:\*\*\s*(.+?)(?=\n\*\*(?:Kategorie|Preisvorschlag|Hashtags):|\Z)", text, flags=re.S)
    m_tags = re.search(r"\*\*Hashtags:\*\*\s*(.+)", text, flags=re.S)
    if m_desc:
        desc = m_desc.group(1).strip()
        if m_tags:
            desc += "\n\n" + m_tags.group(1).strip()
    return title, desc

class ListingReadyView(discord.ui.View):
    def __init__(self, title_text: str, desc_text: str) -> None:
        super().__init__(timeout=None)
        self.title_text = title_text
        self.desc_text = desc_text
        self.add_item(discord.ui.Button(
            label="Auf Vinted hochladen",
            emoji="🚀",
            style=discord.ButtonStyle.link,
            url="https://www.vinted.de/items/new",
        ))

    @discord.ui.button(label="Titel kopieren", emoji="📋", style=discord.ButtonStyle.secondary)
    async def copy_title(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await interaction.response.send_message(self.title_text or "Kein Titel erkannt.", ephemeral=True)

    @discord.ui.button(label="Beschreibung + Tags kopieren", emoji="📝", style=discord.ButtonStyle.secondary)
    async def copy_desc(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await interaction.response.send_message((self.desc_text or "Keine Beschreibung erkannt.")[:1990], ephemeral=True)

async def generate_listing_from_attachments(attachments: list[discord.Attachment], api_key: str) -> str:
    from google import genai
    from google.genai import types

    if not api_key:
        return "FEHLER: Bitte trage deinen `gemini_api_key` in `config.json` ein (von aistudio.google.com)."

    parts = [
        "Erstelle aus den angehängten Fotos ein sofort hochladbares, verkaufsstarkes Vinted-Inserat auf Deutsch. "
        "Nutze exakt diesen Aufbau angepasst an das gezeigte Teil (erfinde nichts, was auf den Fotos nicht erkennbar ist):\n"
        "**Titel:** <Marke, Artikelart, Farbe/Design, Zustand falls sichtbar>\n"
        "**Beschreibung:**\n"
        "<1-2 lockere, begeisternde Sätze mit 1-2 passenden Emojis zum gezeigten Teil und Stil>\n\n"
        "📌 Details:\n"
        "- Marke: <Marke oder Unbekannt / Keine Angabe>\n"
        "- Kategorie: <Artikelart / Kategorie>\n"
        "- Farbe & Design: <Farbe und Muster/Details>\n"
        "- Zustand: <Zustand laut Foto, z. B. Neu mit Etikett / Sehr gut / Gebraucht>\n"
        "- Stil: <z. B. Y2K / 2000s / Retro / Streetwear / Vintage>\n\n"
        "🎁 Paketrabatte:\n"
        "- Ab 2 Teilen: 5 % Rabatt\n"
        "- Ab 3 Teilen: 10 % Rabatt\n"
        "- Ab 5 Teilen: 20 % Rabatt\n\n"
        "ℹ️ Hinweis: Nur der beschriebene Artikel steht zum Verkauf, andere abgebildete Sachen dienen nur der Ansicht.\n\n"
        "💬 Bei Fragen oder für genaue Maße melde dich gerne! Privatverkauf, daher keine Garantie oder Rücknahme.\n\n"
        "#<tag1> #<tag2> #<tag3> ..."
    ]
    for att in attachments[:4]:
        img_bytes = await att.read()
        mime = att.content_type or "image/jpeg"
        parts.append(types.Part.from_bytes(data=img_bytes, mime_type=mime))

    def _call():
        client = genai.Client(api_key=api_key)
        resp = client.models.generate_content(model="gemini-3.5-flash-lite", contents=parts)
        return resp.text or "Keine Antwort erhalten."

    return await asyncio.to_thread(_call)

_orig_on_message = getattr(VintedLiveBot, "on_message", None)

async def _addon_on_message(self, message: discord.Message) -> None:
    if message.author.bot:
        return

    listing_ch = int(self.config.get("listing_channel_id") or 0)
    accounting_ch = int(self.config.get("accounting_channel_id") or 0)

    # 1) KI-Listing-Channel
    if listing_ch and message.channel.id == listing_ch:
        imgs = [a for a in message.attachments if (a.content_type or "").startswith("image/")]
        if imgs:
            status = await message.reply("⏳ Analysiere Foto(s) und mache das Vinted-Inserat fertig ...")
            try:
                text = await generate_listing_from_attachments(imgs, str(self.config.get("gemini_api_key", "")).strip())
                title_txt, desc_txt = _parse_listing_sections(text)
                embed = discord.Embed(title="✅ Inserat bereit zum Hochladen", description=text[:4000], color=0x5865F2)
                embed.set_thumbnail(url=imgs[0].url)
                await status.edit(content=None, embed=embed, view=ListingReadyView(title_txt, desc_txt))

                async def _auto_delete_listing(msg_obj):
                    try:
                        await asyncio.sleep(LISTING_AUTO_DELETE_SECONDS)
                        await msg_obj.delete()
                    except Exception:
                        pass

                asyncio.create_task(_auto_delete_listing(status))
            except Exception as exc:
                await status.edit(content=f"❌ Fehler beim Erstellen: {exc}")
            return

    # 2) Buchhaltungs-Channel (Live-Statistik)
    if accounting_ch and message.channel.id == accounting_ch:
        raw = message.content.strip()
        low = raw.lower()
        if low in ("!bilanz", "bilanz", "übersicht", "uebersicht", "statistik", "!stats"):
            await update_live_stats_message(message.channel, load_ledger())
            return
        if low in ("!kaeufe", "!käufe", "käufe", "kaeufe"):
            all_e = load_ledger()
            buys_e = [x for x in all_e if _is_buy_entry(x)]
            if not buys_e:
                await message.reply("Keine Käufe in der Statistik gefunden.", mention_author=False)
                return
            lines = [
                f"`{i:02d}.` **-{float(x.get('amount', 0) or 0):.2f} €** — {str(x.get('title') or 'Artikel').strip()} ({str(x.get('date') or 'ohne Datum')})"
                for i, x in enumerate(reversed(buys_e), 1)
            ]
            await message.reply(f"**Alle erfassten Käufe ({len(buys_e)}):**\n" + "\n".join(lines)[:1900], mention_author=False)
            return
        if low in ("!verlauf", "verlauf", "historie", "!historie"):
            all_e = load_ledger()
            if not all_e:
                await message.reply("Noch keine Buchungen vorhanden.", mention_author=False)
                return
            lines = []
            for x in reversed(all_e[-25:]):
                tag = "KAUF" if _is_buy_entry(x) else "VERKAUF"
                sign = "-" if _is_buy_entry(x) else "+"
                lines.append(
                    f"`[{tag}]` **{sign}{float(x.get('amount', 0) or 0):.2f} €** — {str(x.get('title') or 'Artikel').strip()} ({str(x.get('date') or '')})"
                )
            await message.reply(f"**Transaktionsverlauf (letzte {min(25, len(all_e))} von {len(all_e)}):**\n" + "\n".join(lines)[:1900], mention_author=False)
            return
        if low.startswith("!suche "):
            q = raw[7:].strip().lower()
            all_e = load_ledger()
            matches = [
                x for x in all_e
                if q in str(x.get("title") or "").lower()
                or q in str(x.get("date") or "").lower()
                or q in str(x.get("owner") or "").lower()
                or q in str(x.get("type") or "").lower()
            ]
            if not matches:
                await message.reply(f"Keine Treffer für `{q}` gefunden.", mention_author=False)
                return
            lines = []
            for x in reversed(matches[-20:]):
                tag = "KAUF" if _is_buy_entry(x) else "VERKAUF"
                sign = "-" if _is_buy_entry(x) else "+"
                lines.append(
                    f"`[{tag}]` **{sign}{float(x.get('amount', 0) or 0):.2f} €** — {str(x.get('title') or 'Artikel').strip()} ({str(x.get('date') or '')})"
                )
            await message.reply(f"**Suchergebnisse für `{q}` ({len(matches)}):**\n" + "\n".join(lines)[:1900], mention_author=False)
            return
        m = re.match(r"^(kauf|ausgabe|verkauf|einnahme)\s+(\d+(?:[.,]\d{1,2})?)\s*(.*)$", raw, flags=re.IGNORECASE)
        if m:
            kind = "kauf" if m.group(1).lower() in ("kauf", "ausgabe") else "verkauf"
            amount = float(m.group(2).replace(",", "."))
            raw_rest = m.group(3).strip()
            dt_match = re.search(r"(\d{1,2}\.\d{1,2}\.\d{2,4})\s*$", raw_rest)
            if dt_match:
                entry_date = dt_match.group(1)
                title = raw_rest[:dt_match.start()].strip() or "Unbenannter Artikel"
            else:
                entry_date = datetime.now().strftime("%d.%m.%Y")
                title = raw_rest or "Unbenannter Artikel"
            entries = load_ledger()
            entries.append({
                "type": kind,
                "amount": amount,
                "title": title,
                "date": entry_date,
            })
            save_ledger(entries)
            try:
                await message.add_reaction("✅")
            except Exception:
                pass
            await update_live_stats_message(message.channel, entries)
            return

    if _orig_on_message is not None:
        await _orig_on_message(self, message)

VintedLiveBot.on_message = _addon_on_message
# ==================== ENDE ADDON ====================




# ==================== VINTED E-MAIL AUTO-BUCHHALTUNG (2 PERSONEN) ====================
import imaplib
import email
from email.header import decode_header
from email.utils import parsedate_to_datetime

PROCESSED_MAILS_PATH = "processed_emails.json"

def load_processed_mails() -> set[str]:
    try:
        with open(PROCESSED_MAILS_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
            return set(data) if isinstance(data, list) else set()
    except Exception:
        return set()

def save_processed_mails(ids: set[str]) -> None:
    with open(PROCESSED_MAILS_PATH, "w", encoding="utf-8") as f:
        json.dump(sorted(list(ids))[-2000:], f, ensure_ascii=False, indent=2)

def _decode_mime(val: str | None) -> str:
    if not val:
        return ""
    parts = decode_header(val)
    out = []
    for text, enc in parts:
        if isinstance(text, bytes):
            out.append(text.decode(enc or "utf-8", errors="ignore"))
        else:
            out.append(str(text))
    return "".join(out)

def _extract_email_body(msg: email.message.Message) -> str:
    if msg.is_multipart():
        for part in msg.walk():
            ctype = part.get_content_type()
            disp = str(part.get("Content-Disposition") or "")
            if ctype == "text/plain" and "attachment" not in disp:
                payload = part.get_payload(decode=True)
                if payload:
                    return payload.decode(part.get_content_charset() or "utf-8", errors="ignore")
        for part in msg.walk():
            if part.get_content_type() == "text/html":
                payload = part.get_payload(decode=True)
                if payload:
                    raw = payload.decode(part.get_content_charset() or "utf-8", errors="ignore")
                    return re.sub(r"<[^>]+>", " ", raw)
        return ""
    payload = msg.get_payload(decode=True)
    if not payload:
        return ""
    return payload.decode(msg.get_content_charset() or "utf-8", errors="ignore")

def _clean_mail_text(raw: str) -> str:
    if not raw:
        return ""
    txt = re.sub(r"<(style|script)[^>]*>.*?</\1>", " ", raw, flags=re.S | re.I)
    txt = re.sub(r"<[^>]+>", "\n", txt)
    txt = html.unescape(txt)
    txt = txt.replace("\xa0", " ")
    return txt

def _parse_vinted_email(subject: str, body: str) -> tuple[str, float, str] | None:
    clean_subj = re.sub(r"\s+", " ", html.unescape(subject or "")).strip()
    subj_low = clean_subj.lower()

    if "shipping label" in subj_low or "versandschein" in subj_low:
        return None
    if subj_low.startswith("bestellstatus von ") and "gekauft" not in subj_low:
        return None

    clean_body = _clean_mail_text(body or "")
    lines = [re.sub(r"\s+", " ", ln).strip() for ln in clean_body.splitlines()]
    lines = [ln for ln in lines if ln]
    joined = "\n".join(lines)
    low_all = f"{clean_subj}\n{joined}".lower()

    m_sold = re.search(
        r"\bhat gekauft\b\s*\n(.+?)\n(\d{1,4}[.,]\d{2})\s*€",
        joined,
        flags=re.I,
    )
    if m_sold:
        title = re.sub(r"\s+", " ", m_sold.group(1)).strip()[:120]
        amount = float(m_sold.group(2).replace(",", "."))
        return "verkauf", amount, title

    buy_words = (
        "bestellung bestätigt",
        "deine bestellung",
        "vielen dank für deinen kauf",
        "du hast einen artikel gekauft",
        "zahlung erfolgreich",
        "order confirmed",
        "you bought",
    )
    sell_words = (
        "dein artikel wurde gekauft",
        "du hast einen artikel verkauft",
        "artikel verkauft",
        "you sold",
    )

    if any(w in low_all for w in buy_words) and "hat gekauft" not in low_all:
        kind = "kauf"
    elif any(w in low_all for w in sell_words):
        kind = "verkauf"
    else:
        return None

    m_price = re.search(r"(\d{1,4}[.,]\d{2})\s*€|€\s*(\d{1,4}[.,]\d{2})", joined)
    if not m_price:
        return None
    amount = float((m_price.group(1) or m_price.group(2)).replace(",", "."))

    skip_re = re.compile(
        r"^(vinted|hallo|hi|danke|versand|käuferschutz|gesamt|summe|impressum|datenschutz|abmelden|zum nachrichtenverlauf)\b",
        re.I,
    )
    item_title = ""
    for i, ln in enumerate(lines):
        if ln.lower() == "hat gekauft" and i + 1 < len(lines):
            cand = lines[i + 1]
            if not re.match(r"^\d{1,4}[.,]\d{2}\s*€$", cand):
                item_title = cand
                break
        if re.match(r"^\d{1,4}[.,]\d{2}\s*€$", ln) and i > 0:
            cand = lines[i - 1]
            if len(cand) >= 4 and not skip_re.search(cand) and cand.lower() != "hat gekauft":
                item_title = cand
                break

    if not item_title:
        m_subj = re.match(r"^bestellstatus von\s+(.+)$", clean_subj, re.I)
        if m_subj:
            item_title = m_subj.group(1).strip()

    title = (item_title or clean_subj or f"Vinted-{kind.capitalize()}")[:120]
    return kind, amount, title

def fetch_new_vinted_entries_sync(accounts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    processed = load_processed_mails()
    new_entries: list[dict[str, Any]] = []
    changed = False

    for acc in accounts:
        owner = str(acc.get("owner") or "Unbekannt").strip()
        host = str(acc.get("imap_host") or "").strip()
        port = int(acc.get("imap_port") or 993)
        user = str(acc.get("email") or "").strip()
        pw = str(acc.get("password") or "").strip()
        if not host or not user or not pw or "APP_PASSWORT" in pw:
            continue

        try:
            mail = imaplib.IMAP4_SSL(host, port)
            mail.login(user, pw)
            mail.select("INBOX")
            status, data = mail.search(None, '(FROM "vinted")')
            if status != "OK" or not data or not data[0]:
                mail.logout()
                continue

            msg_ids = data[0].split()  # alle Vinted-Mails im Postfach prüfen
            for mid in msg_ids:
                uid_key = f"{user}:{mid.decode(errors='ignore')}"
                if uid_key in processed:
                    continue
                st, msg_data = mail.fetch(mid, "(RFC822)")
                if st != "OK" or not msg_data or not isinstance(msg_data[0], tuple):
                    continue
                msg = email.message_from_bytes(msg_data[0][1])
                subj = _decode_mime(msg.get("Subject"))
                body = _extract_email_body(msg)
                parsed = _parse_vinted_email(subj, body)
                processed.add(uid_key)
                changed = True
                if parsed:
                    kind, amount, title = parsed
                    try:
                        mail_dt = parsedate_to_datetime(msg.get("Date"))
                        mail_date_str = mail_dt.strftime("%d.%m.%Y")
                    except Exception:
                        mail_date_str = datetime.now().strftime("%d.%m.%Y")
                    new_entries.append({
                        "type": kind,
                        "amount": amount,
                        "title": title,
                        "owner": owner,
                        "source": "email",
                        "date": mail_date_str,
                    })
            mail.logout()
        except Exception as exc:
            print(f"[E-Mail-Sync Fehler] {owner} ({user}): {exc}")

    if changed:
        save_processed_mails(processed)
    return new_entries

_orig_build_ledger_embed = build_ledger_embed

def _build_ledger_embed_with_owners(entries: list[dict[str, Any]]) -> discord.Embed:
    embed = _orig_build_ledger_embed(entries)
    owners: dict[str, list[float]] = {}
    for e in entries:
        owner = str(e.get("owner") or "").strip()
        if not owner:
            continue
        owners.setdefault(owner, [0.0, 0.0])
        if _is_buy_entry(e):
            owners[owner][0] += float(e.get("amount", 0) or 0)
        elif _is_sell_entry(e):
            owners[owner][1] += float(e.get("amount", 0) or 0)
    if owners:
        lines = []
        for name, (sp, ea) in owners.items():
            diff = ea - sp
            lines.append(f"• **{name}:** Gewinn **{diff:+.2f} €** (Einn. {ea:.2f} € / Ausg. {sp:.2f} €)")
        embed.add_field(name="Personen", value="\n".join(lines)[:1024], inline=False)
    return embed

build_ledger_embed = _build_ledger_embed_with_owners

async def _email_sync_loop(bot: VintedLiveBot) -> None:
    await bot.wait_until_ready()
    while not bot.is_closed():
        accounts = bot.config.get("email_accounts") or []
        interval = max(60, int(bot.config.get("email_poll_interval_seconds") or 300))
        if accounts:
            new_entries = await asyncio.to_thread(fetch_new_vinted_entries_sync, accounts)
            if new_entries:
                entries = load_ledger()
                entries.extend(new_entries)
                save_ledger(entries)
                accounting_ch_id = int(bot.config.get("accounting_channel_id") or 0)
                if accounting_ch_id:
                    ch = bot.get_channel(accounting_ch_id)
                    if ch is None:
                        try:
                            ch = await bot.fetch_channel(accounting_ch_id)
                        except Exception:
                            ch = None
                    if ch is not None:
                        await update_live_stats_message(ch, entries)
                print(f"[E-Mail-Sync] {len(new_entries)} neue Vinted-Buchung(en) automatisch eingetragen.")
        await asyncio.sleep(interval)

_orig_setup_hook = getattr(VintedLiveBot, "setup_hook", None)

async def _email_setup_hook(self) -> None:
    if _orig_setup_hook is not None:
        await _orig_setup_hook(self)
    asyncio.create_task(_email_sync_loop(self))

VintedLiveBot.setup_hook = _email_setup_hook
# ==================== ENDE VINTED E-MAIL AUTO-BUCHHALTUNG ====================

def main() -> None:
    config = load_json(CONFIG_PATH, {})
    token = str(config.get("discord_bot_token", "")).strip()
    if not token or token == "HIER_DEINEN_BOT_TOKEN_EINFUEGEN":
        print("FEHLER: Bitte trage deinen discord_bot_token in config.json ein.")
        return
    VintedLiveBot(config).run(token)


if __name__ == "__main__":
    main()

# ==================== FAST CTRL+C EXIT ====================
import os as _fast_os
import signal as _fast_signal

def _fast_sigint_handler(signum, frame):
    try:
        print("\nBot wird sofort beendet...", flush=True)
    except Exception:
        pass
    _fast_os._exit(0)

try:
    _fast_signal.signal(_fast_signal.SIGINT, _fast_sigint_handler)
except Exception:
    pass
try:
    _fast_signal.signal(_fast_signal.SIGTERM, _fast_sigint_handler)
except Exception:
    pass
