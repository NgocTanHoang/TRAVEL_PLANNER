"""
Vietnamese Address Geocoding & Reverse Geocoding Service.
Primary provider: Geoapify Geocoding & Address Autocomplete API v1.
Optional fallback: Photon (OpenStreetMap-based geocoder, no public Nominatim autocomplete).
Enforces Vietnam bounds/country filtering, query normalization, precision/confidence tagging,
6h/24h caching, timeouts, and quota/429 graceful failover.
"""
from __future__ import annotations

import logging
import os
import re
import time
from typing import Any, Dict, List, Optional, Tuple

import requests
from django.conf import settings

from services.admin_normalization import (
    CANONICAL_ADMIN_UNITS,
    UNITS_BY_CODE,
    extract_provinces_from_address,
    fold_vi,
    haversine_km,
    resolve_province_name,
    validate_coordinates,
)
from utils.cache import cache_get, cache_set, generate_cache_key

logger = logging.getLogger(__name__)

GEOAPIFY_AUTOCOMPLETE_URL = "https://api.geoapify.com/v1/geocode/autocomplete"
GEOAPIFY_SEARCH_URL = "https://api.geoapify.com/v1/geocode/search"
GEOAPIFY_REVERSE_URL = "https://api.geoapify.com/v1/geocode/reverse"

PHOTON_SEARCH_URL = os.getenv("PHOTON_URL", "https://photon.komoot.io/api").strip() or "https://photon.komoot.io/api"
PHOTON_REVERSE_URL = os.getenv("PHOTON_REVERSE_URL", "https://photon.komoot.io/reverse").strip() or "https://photon.komoot.io/reverse"

GEOAPIFY_ATTRIBUTION = "Powered by Geoapify | © OpenStreetMap contributors"
PHOTON_ATTRIBUTION = "© OpenStreetMap contributors"

# Vietnam bounding box for Photon bias/filter (minLon, minLat, maxLon, maxLat)
VN_PHOTON_BBOX = "101.8,6.5,118.0,24.0"
DEFAULT_TIMEOUT_SECONDS = 3.5
GEOAPIFY_CACHE_TTL_SECONDS = 21600  # 6 hours (permitted by Geoapify terms)
REVERSE_CACHE_TTL_SECONDS = 86400   # 24 hours
QUOTA_COOLDOWN_SECONDS = 120.0

_geoapify_cooldown_until: float = 0.0
_DEFAULT_HEADERS = {
    "User-Agent": "ViVuTravelPlanner/1.0 (+https://vivu.vn; address-geocoding)",
    "Accept": "application/json",
}

_ACCENTED_STREET_HINT_RE = re.compile(
    r"(?:^|\b)(?:đường|phố|hẻm|ngõ|ngách|kiệt|quận|phường|xã|huyện|thị xã|tòa nhà|chung cư|số\s*\d+)\b",
    re.IGNORECASE,
)
_UNACCENTED_STREET_HINT_RE = re.compile(
    r"(?:^\s*(?:duong|pho|hem|ngo|ngach|kiet|quan|phuong|toa nha|chung cu)\s+\S|\b(?:quan\s+\d+|phuong\s+\d+|so\s+\d+|ql\s*\d+|tl\s*\d+|dt\s*\d+)\b)",
    re.IGNORECASE,
)
_LEADING_HOUSENUMBER_RE = re.compile(
    r"^(?:so\s*(?:nha)?\s*)?(\d+[a-z]?(?:/\d+[a-z]?)*)\b[,\s]+(.+)$",
    re.IGNORECASE,
)
_ALLEY_PREFIX_RE = re.compile(
    r"^(?:hem|ngo|ngach|kiet)\s+(\d+[a-z]?(?:/\d+[a-z]?)*)[,\s]+(.+)$",
    re.IGNORECASE,
)


def _get_geoapify_keys() -> List[str]:
    keys: List[str] = []
    for candidate in (
        getattr(settings, "GEOAPIFY_API_KEY", "") or os.getenv("GEOAPIFY_API_KEY", ""),
        os.getenv("GEOAPIFY_API_KEY_2", ""),
    ):
        k = (candidate or "").strip()
        if k and k not in keys:
            keys.append(k)
    return keys


def _is_geoapify_in_cooldown() -> bool:
    return time.monotonic() < _geoapify_cooldown_until


def _trigger_geoapify_cooldown(seconds: float = QUOTA_COOLDOWN_SECONDS) -> None:
    global _geoapify_cooldown_until
    _geoapify_cooldown_until = max(_geoapify_cooldown_until, time.monotonic() + seconds)


def reset_provider_cooldown_for_tests() -> None:
    """Reset in-memory Geoapify cooldown flag (used by unit tests)."""
    global _geoapify_cooldown_until
    _geoapify_cooldown_until = 0.0


def analyze_address_query(query: Optional[str]) -> Dict[str, Any]:
    """
    Inspect a raw Vietnamese address query to determine whether it contains street/house
    components, extract requested house/alley numbers, and prepare normalized variants.
    """
    raw = " ".join(str(query or "").strip().split())
    folded = fold_vi(raw)

    requested_housenumber: Optional[str] = None
    base_housenumber: Optional[str] = None
    is_alley = False
    street_remainder = raw

    m_alley = _ALLEY_PREFIX_RE.match(folded)
    if m_alley:
        is_alley = True
        requested_housenumber = m_alley.group(1)
        base_housenumber = requested_housenumber.split("/")[0]
        # Strip matching prefix from raw cleanly
        raw_m = re.match(r"^(?:hẻm|hem|ngõ|ngo|ngách|ngach|kiệt|kiet)\s+\S+[,\s]+(.+)$", raw, re.IGNORECASE)
        if raw_m:
            street_remainder = raw_m.group(1).strip()
    else:
        m_num = _LEADING_HOUSENUMBER_RE.match(folded)
        if m_num:
            requested_housenumber = m_num.group(1)
            is_alley = "/" in requested_housenumber
            base_housenumber = requested_housenumber.split("/")[0]
            raw_m = re.match(r"^(?:số\s*(?:nhà)?\s*)?\S+[,\s]+(.+)$", raw, re.IGNORECASE)
            if raw_m:
                street_remainder = raw_m.group(1).strip()

    has_comma = "," in raw
    has_street_hint = bool(_ACCENTED_STREET_HINT_RE.search(raw) or _UNACCENTED_STREET_HINT_RE.search(folded))
    is_address_like = bool(
        requested_housenumber
        or has_comma
        or has_street_hint
    )

    normalized_query = normalize_vietnamese_address_query(raw)
    normalized_street_fallback = normalize_vietnamese_address_query(street_remainder) if street_remainder and street_remainder != raw else ""

    return {
        "raw": raw,
        "folded": folded,
        "normalized_query": normalized_query,
        "street_fallback_query": normalized_street_fallback,
        "requested_housenumber": requested_housenumber,
        "base_housenumber": base_housenumber,
        "is_alley": is_alley,
        "has_comma": has_comma,
        "is_address_like": is_address_like,
    }


def normalize_vietnamese_address_query(query: str) -> str:
    """
    Normalize common Vietnamese abbreviations and city aliases before sending to geocoders
    while keeping Vietnamese diacritics and street structure intact.
    """
    text = " ".join(str(query or "").strip().split())
    if not text:
        return ""

    replacements = (
        (r"(?i)\btp\.?\s*hcm\b", "Thành phố Hồ Chí Minh"),
        (r"(?i)\btphcm\b", "Thành phố Hồ Chí Minh"),
        (r"(?i)(?:,\s*|\s+)hcm\b", lambda m: (", Thành phố Hồ Chí Minh" if "," in m.group(0) else " Thành phố Hồ Chí Minh")),
        (r"(?i)\bs[aà]i\s*g[oò]n\b", "Thành phố Hồ Chí Minh"),
        (r"(?i)(?:^|,\s*)hn\b", lambda m: (", Thành phố Hà Nội" if "," in m.group(0) else "Thành phố Hà Nội")),
        (r"(?i)\bq\.\s*(\d+)\b", r"Quận \1"),
        (r"(?i)\bp\.\s*(\d+|[A-Za-zÀ-ỹ])", r"Phường \1"),
        (r"(?i)\bđ\.\s*([A-Za-zÀ-ỹ])", r"Đường \1"),
        (r"(?i)\btp\.\s*([A-Za-zÀ-ỹ])", r"Thành phố \1"),
        (r"(?i)\bbà\s*rịa\s*-?\s*vũng\s*tàu\b", "Vũng Tàu, Thành phố Hồ Chí Minh"),
    )
    for pat, repl in replacements:
        text = re.sub(pat, repl, text)
    return " ".join(text.split())


def _dedupe_comma_segments(text: Optional[str]) -> str:
    """Remove consecutive identical comma-separated segments (case/accent-normalized)."""
    raw = str(text or "").strip()
    if not raw:
        return ""
    out: List[str] = []
    prev_folded = ""
    for seg in raw.split(","):
        cleaned = " ".join(seg.strip().split())
        if not cleaned:
            continue
        f_seg = fold_vi(cleaned)
        if f_seg and f_seg == prev_folded:
            continue
        out.append(cleaned)
        prev_folded = f_seg
    return ", ".join(out)


def _normalize_admin_in_address(formatted: str, state_or_city: str = "") -> Dict[str, Any]:
    """Attach canonical vn_admin_2026_09_v1 code and historical metadata to an external address."""
    matches = extract_provinces_from_address(formatted)
    if matches:
        _, code, legacy = matches[0]
        unit = UNITS_BY_CODE.get(code)
        if unit:
            return {
                "admin_code": unit.code,
                "province_name": unit.official_name,
                "canonical_name": unit.official_name,
                "is_historical_alias": bool(legacy),
                "historical_province": legacy,
            }
    if state_or_city:
        res = resolve_province_name(state_or_city)
        if res:
            unit, legacy = res
            return {
                "admin_code": unit.code,
                "province_name": unit.official_name,
                "canonical_name": unit.official_name,
                "is_historical_alias": bool(legacy),
                "historical_province": legacy,
            }
    return {
        "admin_code": "",
        "province_name": state_or_city or "",
        "canonical_name": state_or_city or "",
        "is_historical_alias": False,
        "historical_province": None,
    }


def _housenumbers_match(requested: Optional[str], returned: Optional[str]) -> bool:
    if not requested or not returned:
        return False
    req = fold_vi(requested).replace("so ", "").strip()
    ret = fold_vi(returned).replace("so ", "").strip()
    if not req or not ret:
        return False
    if req == ret:
        return True
    # Match when query asked for alley "135/12/4" and geocoder matched "135/12/4" or "135/12"
    return ret == req


def _classify_precision(
    *,
    result_type: str,
    housenumber: Optional[str],
    street: Optional[str],
    confidence: float,
    confidence_building: Optional[float],
    confidence_street: Optional[float],
    query_info: Dict[str, Any],
    is_street_fallback: bool = False,
) -> Tuple[str, str, bool]:
    """
    Determine (precision, precision_label, is_exact).
    Never silently mark approximate or unverified house numbers as exact.
    """
    req_num = query_info.get("requested_housenumber")
    is_alley = bool(query_info.get("is_alley"))

    if is_street_fallback:
        if is_alley:
            return ("alley_approximate", "Gần đúng · đầu hẻm / đoạn đường", False)
        if req_num:
            return ("street", f"Gần đúng · Mức đường (chưa khớp số {req_num})", False)
        return ("street", "Mức đường (gần đúng)", False)

    if req_num:
        if housenumber and _housenumbers_match(req_num, housenumber):
            return ("exact_address", "Số nhà chính xác", True)
        if housenumber and is_alley and housenumber == query_info.get("base_housenumber"):
            return ("alley_approximate", f"Gần đúng · đầu hẻm số {housenumber}", False)
        if street or result_type in ("street", "building", "amenity"):
            return ("street", f"Gần đúng · Mức đường (chưa khớp số {req_num})", False)
        return ("district_ward", "Gần đúng · Khu vực / Phường", False)

    # No house number requested
    if housenumber and result_type in ("building", "amenity") and (confidence_building is None or confidence_building >= 0.7):
        return ("exact_address", "Địa chỉ chính xác", True)
    if result_type in ("amenity", "poi") and street:
        return ("poi", "Địa điểm / Tiện ích", True)
    if result_type == "street" or street:
        return ("street", "Mức đường (gần đúng)", False)
    if result_type in ("suburb", "quarter", "neighbourhood", "district", "locality"):
        return ("district_ward", "Phường / Xã / Quận", False)
    if result_type in ("city", "town", "county"):
        return ("city", "Thành phố / Đô thị", False)
    if result_type in ("state",):
        return ("province", "Tỉnh / Thành phố", False)
    return ("city" if confidence >= 0.6 else "unknown", "Khu vực gần đúng", False)


def _normalize_geoapify_result(
    raw_item: Dict[str, Any],
    query_info: Dict[str, Any],
    *,
    is_street_fallback: bool = False,
) -> Optional[Dict[str, Any]]:
    lat = raw_item.get("lat")
    lon = raw_item.get("lon")
    valid, _ = validate_coordinates(lat, lon)
    if not valid:
        return None

    formatted = _dedupe_comma_segments(raw_item.get("formatted") or "")
    if not formatted:
        parts = [
            raw_item.get("name"),
            " ".join(x for x in (raw_item.get("housenumber"), raw_item.get("street")) if x),
            raw_item.get("suburb"),
            raw_item.get("city") or raw_item.get("state"),
        ]
        formatted = _dedupe_comma_segments(", ".join(str(p).strip() for p in parts if p))
    if not formatted:
        return None

    rank = raw_item.get("rank") or {}
    confidence = float(rank.get("confidence") or 0.5)
    conf_building = rank.get("confidence_building_level")
    conf_street = rank.get("confidence_street_level")
    result_type = str(raw_item.get("result_type") or "unknown").lower()
    housenumber = raw_item.get("housenumber")
    street = raw_item.get("street")

    # Reject garbage street-fallback hallucinations from alley queries when street level confidence is tiny
    if not is_street_fallback and query_info.get("requested_housenumber") and conf_street is not None:
        if float(conf_street) < 0.35 and not _housenumbers_match(query_info.get("requested_housenumber"), housenumber):
            return None

    precision, precision_label, is_exact = _classify_precision(
        result_type=result_type,
        housenumber=str(housenumber) if housenumber else None,
        street=str(street) if street else None,
        confidence=confidence,
        confidence_building=float(conf_building) if conf_building is not None else None,
        confidence_street=float(conf_street) if conf_street is not None else None,
        query_info=query_info,
        is_street_fallback=is_street_fallback,
    )

    state_or_city = str(raw_item.get("state") or raw_item.get("city") or "").strip()
    admin_meta = _normalize_admin_in_address(formatted, state_or_city)

    # Clean concise primary title vs subtitle
    name_part = str(raw_item.get("name") or "").strip()
    street_line = " ".join(str(x).strip() for x in (housenumber, street) if x).strip()
    if is_street_fallback and query_info.get("requested_housenumber") and street:
        title = f"{query_info['requested_housenumber']} {street}".strip()
        subtitle_parts = [p for p in (raw_item.get("suburb"), admin_meta["province_name"] or raw_item.get("city")) if p]
    elif name_part and street_line and fold_vi(name_part) != fold_vi(street_line):
        title = f"{name_part}, {street_line}"
        subtitle_parts = [p for p in (raw_item.get("suburb"), admin_meta["province_name"] or raw_item.get("city")) if p]
    elif street_line or name_part:
        title = street_line or name_part
        subtitle_parts = [p for p in (raw_item.get("suburb"), admin_meta["province_name"] or raw_item.get("city")) if p]
    else:
        segs = [s.strip() for s in formatted.split(",") if s.strip() and fold_vi(s) not in ("viet nam", "vietnam")]
        title = segs[0] if segs else formatted
        subtitle_parts = segs[1:3]

    subtitle = ", ".join(dict.fromkeys(str(p).strip() for p in subtitle_parts if p))
    if not subtitle:
        subtitle = admin_meta["province_name"] or "Việt Nam"

    loc_type = "address" if precision == "exact_address" else ("poi" if precision == "poi" else "street")
    if precision in ("district_ward", "city", "province"):
        loc_type = "address"

    place_id = str(raw_item.get("place_id") or f"{round(float(lat), 6)},{round(float(lon), 6)}")
    display_raw = f"{title}, {subtitle}" if subtitle and fold_vi(subtitle) not in fold_vi(title) else title
    display_name = _dedupe_comma_segments(display_raw)

    return {
        "id": f"geoapify:{place_id[:28]}",
        "name": _dedupe_comma_segments(title),
        "display_name": display_name,
        "address": formatted,
        "subtitle": f"{precision_label} · {subtitle}",
        "location_type": loc_type,
        "group_key": "address",
        "group_label": "Địa chỉ & Đường phố",
        "admin_code": admin_meta["admin_code"],
        "province_name": admin_meta["province_name"],
        "canonical_name": admin_meta["canonical_name"],
        "is_historical_alias": admin_meta["is_historical_alias"],
        "lat": round(float(lat), 6),
        "lng": round(float(lon), 6),
        "precision": precision,
        "precision_label": precision_label,
        "is_exact": is_exact,
        "confidence": round(confidence, 3),
        "source": "geoapify",
        "attribution": GEOAPIFY_ATTRIBUTION,
        "match_tier": 4 if is_exact else 5,
    }


def _normalize_photon_feature(
    feature: Dict[str, Any],
    query_info: Dict[str, Any],
    *,
    is_street_fallback: bool = False,
) -> Optional[Dict[str, Any]]:
    geom = feature.get("geometry") or {}
    coords = geom.get("coordinates") or []
    if len(coords) < 2:
        return None
    lon, lat = coords[0], coords[1]
    valid, _ = validate_coordinates(lat, lon)
    if not valid:
        return None

    props = feature.get("properties") or {}
    cc = str(props.get("countrycode") or "").upper()
    if cc and cc != "VN":
        return None

    housenumber = props.get("housenumber")
    street = props.get("street")
    name_part = props.get("name")
    district = props.get("district") or props.get("suburb") or props.get("county")
    city = props.get("city") or props.get("state") or ""
    p_type = str(props.get("type") or "").lower()

    if p_type == "house" or housenumber:
        r_type = "building"
    elif p_type == "street":
        r_type = "street"
    elif p_type in ("district", "locality", "suburb"):
        r_type = "suburb"
    elif p_type == "city":
        r_type = "city"
    elif p_type == "state":
        r_type = "state"
    else:
        r_type = "amenity" if name_part else "street"

    formatted_parts = [
        name_part if name_part and name_part != street else None,
        " ".join(str(x).strip() for x in (housenumber, street) if x).strip() or None,
        district,
        city,
        "Việt Nam",
    ]
    formatted = ", ".join(dict.fromkeys(str(p).strip() for p in formatted_parts if p))

    precision, precision_label, is_exact = _classify_precision(
        result_type=r_type,
        housenumber=str(housenumber) if housenumber else None,
        street=str(street) if street else None,
        confidence=0.85 if housenumber else (0.72 if street else 0.55),
        confidence_building=None,
        confidence_street=None,
        query_info=query_info,
        is_street_fallback=is_street_fallback,
    )

    admin_meta = _normalize_admin_in_address(formatted, str(city))
    street_line = " ".join(str(x).strip() for x in (housenumber, street) if x).strip()
    if is_street_fallback and query_info.get("requested_housenumber") and street:
        title = f"{query_info['requested_housenumber']} {street}".strip()
    else:
        title = ", ".join(p for p in (name_part if name_part and name_part != street_line else None, street_line) if p) or str(name_part or district or city)
    subtitle_loc = ", ".join(dict.fromkeys(str(p).strip() for p in (district, admin_meta["province_name"] or city) if p)) or "Việt Nam"

    osm_id = f"{props.get('osm_type', 'N')}{props.get('osm_id', '')}"
    return {
        "id": f"photon:{osm_id}",
        "name": title,
        "display_name": f"{title}, {subtitle_loc}" if subtitle_loc and fold_vi(subtitle_loc) not in fold_vi(title) else title,
        "address": formatted,
        "subtitle": f"{precision_label} · {subtitle_loc}",
        "location_type": "address" if precision == "exact_address" else "street",
        "group_key": "address",
        "group_label": "Địa chỉ & Đường phố",
        "admin_code": admin_meta["admin_code"],
        "province_name": admin_meta["province_name"],
        "canonical_name": admin_meta["canonical_name"],
        "is_historical_alias": admin_meta["is_historical_alias"],
        "lat": round(float(lat), 6),
        "lng": round(float(lon), 6),
        "precision": precision,
        "precision_label": precision_label,
        "is_exact": is_exact,
        "confidence": 0.85 if is_exact else 0.65,
        "source": "photon",
        "attribution": PHOTON_ATTRIBUTION,
        "match_tier": 4 if is_exact else 5,
    }


def _call_geoapify_endpoint(
    url: str,
    params: Dict[str, Any],
    *,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
) -> Tuple[Optional[List[Dict[str, Any]]], str]:
    """Call a Geoapify v1 geocoding endpoint with key rotation & quota cooldown."""
    if _is_geoapify_in_cooldown():
        return None, "quota_cooldown"

    keys = _get_geoapify_keys()
    if not keys:
        return None, "no_api_key"

    last_status = "error"
    for key in keys:
        req_params = {**params, "apiKey": key}
        try:
            resp = requests.get(url, params=req_params, headers=_DEFAULT_HEADERS, timeout=timeout)
            if resp.status_code in (402, 429):
                logger.warning("Geoapify quota/rate-limit hit (HTTP %s)", resp.status_code)
                last_status = "quota_exhausted"
                continue
            if resp.status_code in (401, 403):
                logger.warning("Geoapify auth rejected (HTTP %s)", resp.status_code)
                last_status = "auth_error"
                continue
            resp.raise_for_status()
            payload = resp.json()
            results = payload.get("results") if isinstance(payload, dict) else None
            if isinstance(results, list):
                return results, "ok"
            return [], "ok"
        except requests.Timeout:
            logger.warning("Geoapify request timed out after %.1fs", timeout)
            return None, "timeout"
        except Exception as exc:
            logger.debug("Geoapify request failed: %s", exc)
            last_status = "error"

    if last_status == "quota_exhausted":
        _trigger_geoapify_cooldown(10.0)
    elif last_status == "auth_error":
        _trigger_geoapify_cooldown(120.0)
    return None, last_status


def _call_photon_search(query: str, *, limit: int = 6, timeout: float = DEFAULT_TIMEOUT_SECONDS) -> Tuple[Optional[List[Dict[str, Any]]], str]:
    try:
        resp = requests.get(
            PHOTON_SEARCH_URL,
            params={"q": query, "bbox": VN_PHOTON_BBOX, "limit": limit},
            headers=_DEFAULT_HEADERS,
            timeout=timeout,
        )
        if resp.status_code == 429:
            return None, "quota_exhausted"
        resp.raise_for_status()
        payload = resp.json()
        feats = payload.get("features") if isinstance(payload, dict) else None
        return (feats if isinstance(feats, list) else []), "ok"
    except requests.Timeout:
        return None, "timeout"
    except Exception as exc:
        logger.debug("Photon search failed: %s", exc)
        return None, "error"


def _deduplicate_address_items(items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    deduped: List[Dict[str, Any]] = []
    for cand in items:
        f_cand = fold_vi(cand.get("display_name", ""))
        duplicate = False
        for existing in deduped:
            if fold_vi(existing.get("display_name", "")) == f_cand:
                duplicate = True
                break
            dist_km = haversine_km(cand["lat"], cand["lng"], existing["lat"], existing["lng"])
            if dist_km < 0.035 and fold_vi(cand.get("name", "")) == fold_vi(existing.get("name", "")):
                duplicate = True
                break
        if not duplicate:
            deduped.append(cand)
    return deduped


def autocomplete_addresses(
    query: str,
    *,
    limit: int = 6,
    mode: str = "autocomplete",
) -> Dict[str, Any]:
    """
    Search Vietnamese street/house/alley addresses using Geoapify (primary) and Photon (fallback).
    Caches results for 6 hours and enforces deterministic Vietnam normalization.
    """
    q_info = analyze_address_query(query)
    norm_q = q_info["normalized_query"]
    if not norm_q or len(q_info["folded"]) < 3:
        return {"items": [], "provider": "none", "status": "skipped", "attribution": ""}

    safe_limit = max(1, min(int(limit or 6), 12))
    cache_key = generate_cache_key("addr_ac_v1", mode, q_info["folded"], norm_q, safe_limit)
    cached = cache_get(cache_key)
    if isinstance(cached, dict) and "items" in cached:
        return cached

    endpoint = GEOAPIFY_SEARCH_URL if mode == "search" else GEOAPIFY_AUTOCOMPLETE_URL
    geo_params = {
        "text": norm_q,
        "filter": "countrycode:vn",
        "lang": "vi",
        "limit": safe_limit,
        "format": "json",
    }
    raw_results, geo_status = _call_geoapify_endpoint(endpoint, geo_params)

    normalized_items: List[Dict[str, Any]] = []
    used_provider = "geoapify"
    status_tag = geo_status

    if raw_results is not None:
        for raw_item in raw_results:
            norm_item = _normalize_geoapify_result(raw_item, q_info, is_street_fallback=False)
            if norm_item is not None:
                normalized_items.append(norm_item)

        # Alley / unknown house number fallback: retry street-level without house/alley prefix
        has_exact_or_good_street = any(it.get("is_exact") or (it.get("confidence", 0) >= 0.75 and it.get("precision") == "street") for it in normalized_items)
        if not has_exact_or_good_street and q_info.get("street_fallback_query"):
            fb_results, fb_status = _call_geoapify_endpoint(
                endpoint,
                {**geo_params, "text": q_info["street_fallback_query"], "limit": min(4, safe_limit)},
            )
            if fb_results:
                for raw_item in fb_results:
                    norm_item = _normalize_geoapify_result(raw_item, q_info, is_street_fallback=True)
                    if norm_item is not None:
                        normalized_items.append(norm_item)
    else:
        # Failover to Photon when Geoapify is unconfigured, timed out, or quota-exhausted
        used_provider = "photon"
        ph_feats, ph_status = _call_photon_search(norm_q, limit=safe_limit)
        if ph_feats is not None:
            status_tag = f"fallback_photon ({geo_status})"
            for feat in ph_feats:
                norm_item = _normalize_photon_feature(feat, q_info, is_street_fallback=False)
                if norm_item is not None:
                    normalized_items.append(norm_item)
            if not normalized_items and q_info.get("street_fallback_query"):
                fb_feats, _ = _call_photon_search(q_info["street_fallback_query"], limit=min(4, safe_limit))
                for feat in (fb_feats or []):
                    norm_item = _normalize_photon_feature(feat, q_info, is_street_fallback=True)
                    if norm_item is not None:
                        normalized_items.append(norm_item)
        else:
            used_provider = "none"
            status_tag = f"degraded_internal_only ({geo_status}/{ph_status})"

    # Alley mismatch guard: drop results on a completely unrelated street when user asked for a specific street + alley
    if q_info.get("is_alley") and q_info.get("street_fallback_query"):
        expected_street = fold_vi(q_info["street_fallback_query"].split(",")[0])
        expected_street = re.sub(r"^(?:duong|pho)\s+", "", expected_street).strip()
        expected_tokens = [t for t in expected_street.split() if len(t) >= 2]
        if expected_tokens:
            def _matches_expected_street(it: Dict[str, Any]) -> bool:
                hay = fold_vi(f"{it.get('name', '')} {it.get('address', '')}")
                return all(tok in hay for tok in expected_tokens)

            matched = [it for it in normalized_items if _matches_expected_street(it)]
            if matched:
                normalized_items = matched
            else:
                normalized_items = []
                if used_provider == "geoapify":
                    fb_results, _ = _call_geoapify_endpoint(
                        endpoint,
                        {**geo_params, "text": q_info["street_fallback_query"], "limit": min(4, safe_limit)},
                    )
                    for raw_item in (fb_results or []):
                        ni = _normalize_geoapify_result(raw_item, q_info, is_street_fallback=True)
                        if ni is not None and _matches_expected_street(ni):
                            normalized_items.append(ni)
                elif used_provider == "photon":
                    fb_feats, _ = _call_photon_search(q_info["street_fallback_query"], limit=min(4, safe_limit))
                    for feat in (fb_feats or []):
                        ni = _normalize_photon_feature(feat, q_info, is_street_fallback=True)
                        if ni is not None and _matches_expected_street(ni):
                            normalized_items.append(ni)

    deduped = _deduplicate_address_items(normalized_items)
    # Deterministic sort: exact first, then higher confidence, then street over coarse area
    precision_rank = {
        "exact_address": 0,
        "poi": 1,
        "alley_approximate": 2,
        "street": 3,
        "district_ward": 4,
        "city": 5,
        "province": 6,
        "unknown": 7,
    }
    deduped.sort(
        key=lambda it: (
            0 if it.get("is_exact") else 1,
            precision_rank.get(it.get("precision", "unknown"), 7),
            -float(it.get("confidence") or 0.0),
            fold_vi(it.get("display_name", "")),
        )
    )
    final_items = deduped[:safe_limit]
    attribution = GEOAPIFY_ATTRIBUTION if used_provider == "geoapify" and final_items else (PHOTON_ATTRIBUTION if used_provider == "photon" and final_items else "")

    result = {
        "items": final_items,
        "provider": used_provider,
        "status": status_tag,
        "attribution": attribution,
    }
    if status_tag == "ok" or status_tag.startswith("fallback_photon"):
        cache_set(cache_key, result, ttl=GEOAPIFY_CACHE_TTL_SECONDS)
    return result


def geocode_address(query: str) -> Optional[Dict[str, Any]]:
    """
    One-shot forward geocoding for an address (Geoapify search primary -> Photon fallback).
    Returns Step-1 compatible dict with lat, lon, formatted_address, precision, is_exact, confidence, source.
    """
    res = autocomplete_addresses(query, limit=3, mode="search")
    items = res.get("items") or []
    if not items:
        return None
    best = items[0]
    return {
        "lat": float(best["lat"]),
        "lon": float(best["lng"]),
        "formatted_address": best.get("address") or best.get("display_name") or query,
        "precision": best.get("precision", "unknown"),
        "precision_label": best.get("precision_label", ""),
        "is_exact": bool(best.get("is_exact", False)),
        "confidence": float(best.get("confidence") or 0.0),
        "source": best.get("source", "geoapify"),
        "attribution": best.get("attribution", ""),
    }


def reverse_geocode(lat: float, lon: float) -> Dict[str, Any]:
    """
    Reverse geocode coordinates inside Vietnam via Geoapify Reverse (primary),
    Photon Reverse (fallback), and local canonical province centroid fallback.
    """
    valid, err = validate_coordinates(lat, lon)
    if not valid:
        return {
            "address": f"Vị trí ({lat:.5f}, {lon:.5f})",
            "location": "Vị trí ngoài phạm vi Việt Nam",
            "lat": lat,
            "lng": lon,
            "precision": "unknown",
            "source": "invalid_bounds",
            "error": err,
        }

    r_lat, r_lon = round(float(lat), 5), round(float(lon), 5)
    cache_key = generate_cache_key("addr_rev_v1", r_lat, r_lon)
    cached = cache_get(cache_key)
    if isinstance(cached, dict) and cached.get("address"):
        return cached

    # 1. Geoapify Reverse
    raw_results, geo_status = _call_geoapify_endpoint(
        GEOAPIFY_REVERSE_URL,
        {"lat": r_lat, "lon": r_lon, "lang": "vi", "format": "json"},
    )
    if raw_results:
        top = raw_results[0]
        formatted = _dedupe_comma_segments(top.get("formatted") or "")
        if formatted:
            admin_meta = _normalize_admin_in_address(formatted, str(top.get("state") or top.get("city") or ""))
            payload = {
                "status": "success",
                "address": formatted,
                "location": formatted,
                "lat": round(float(lat), 6),
                "lng": round(float(lon), 6),
                "province_name": admin_meta["province_name"],
                "admin_code": admin_meta["admin_code"],
                "precision": "exact_address" if top.get("housenumber") else ("street" if top.get("street") else "district_ward"),
                "source": "geoapify",
                "attribution": GEOAPIFY_ATTRIBUTION,
            }
            cache_set(cache_key, payload, ttl=REVERSE_CACHE_TTL_SECONDS)
            return payload

    # 2. Photon Reverse fallback
    try:
        resp = requests.get(
            PHOTON_REVERSE_URL,
            params={"lat": r_lat, "lon": r_lon},
            headers=_DEFAULT_HEADERS,
            timeout=DEFAULT_TIMEOUT_SECONDS,
        )
        if resp.ok:
            feats = (resp.json() or {}).get("features") or []
            if feats:
                norm = _normalize_photon_feature(feats[0], {"requested_housenumber": None, "is_alley": False})
                if norm:
                    payload = {
                        "status": "success",
                        "address": norm["address"],
                        "location": norm["address"],
                        "lat": round(float(lat), 6),
                        "lng": round(float(lon), 6),
                        "province_name": norm["province_name"],
                        "admin_code": norm["admin_code"],
                        "precision": norm["precision"],
                        "source": "photon",
                        "attribution": PHOTON_ATTRIBUTION,
                    }
                    cache_set(cache_key, payload, ttl=REVERSE_CACHE_TTL_SECONDS)
                    return payload
    except Exception as exc:
        logger.debug("Photon reverse geocode failed (%s): %s", geo_status, exc)

    # 3. Deterministic local province centroid fallback (zero external failure)
    nearest_unit = min(
        CANONICAL_ADMIN_UNITS,
        key=lambda u: haversine_km(r_lat, r_lon, u.centroid[0], u.centroid[1]),
    )
    fallback_addr = f"Vị trí ({r_lat:.4f}, {r_lon:.4f}) · {nearest_unit.official_name}"
    return {
        "status": "success",
        "address": fallback_addr,
        "location": nearest_unit.official_name,
        "lat": round(float(lat), 6),
        "lng": round(float(lon), 6),
        "province_name": nearest_unit.official_name,
        "admin_code": nearest_unit.code,
        "precision": "approximate_pin",
        "source": "local_fallback",
        "attribution": "",
    }
