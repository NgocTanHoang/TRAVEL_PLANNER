"""
Deterministic Vietnamese Location Search, Normalization & Ranking Service.
Shared by both departure and destination autocomplete and Step 1 coordinate resolution.
Reuses authoritative datasets from services.admin_normalization (no duplicated mappings,
no LLM calls, and no vector search for administrative autocomplete).
"""
from __future__ import annotations

import difflib
import re
from typing import Any, Dict, List, Optional, Tuple

from services.admin_normalization import (
    CANONICAL_ADMIN_UNITS,
    TOURISM_DESTINATIONS,
    UNITS_BY_CODE,
    CanonicalAdminUnit,
    TourismDestination,
    fold_vi,
    haversine_km,
    resolve_province_name,
    resolve_tourism_destination,
    validate_coordinates,
)
from services.address_geocoder import analyze_address_query, autocomplete_addresses

# Prominence ordering for centrally governed municipalities (9 total in vn_admin_2026_09_v1)
MUNICIPALITY_PROMINENCE: Tuple[str, ...] = ("79", "01", "48", "31", "92", "46", "75", "22", "24")
_PROMINENCE_RANK: Dict[str, int] = {code: idx for idx, code in enumerate(MUNICIPALITY_PROMINENCE)}

_PURE_MUNICIPALITY_PREFIXES = {"tp", "tp.", "thanh pho", "tpho", "thanhpho"}
_PURE_PROVINCE_PREFIXES = {"tinh"}

_COMPACT_ALIAS_TO_CODE: Dict[str, str] = {
    "tphcm": "79",
    "tphochiminh": "79",
    "hcm": "79",
    "hochiminh": "79",
    "hochiminhcity": "79",
    "saigon": "79",
    "sg": "79",
    "hn": "01",
    "hanoi": "01",
    "tphanoi": "01",
    "dn": "48",
    "danang": "48",
    "tpdanang": "48",
    "hp": "31",
    "haiphong": "31",
    "tphaiphong": "31",
    "ct": "92",
    "cantho": "92",
    "tpcantho": "92",
    "hue": "46",
    "tphue": "46",
    "tthue": "46",
    "thuathienhue": "46",
    "dongnai": "75",
    "quangninh": "22",
    "bacninh": "24",
}

_EXCLUDED_POI_RETAIL_KEYWORDS = (
    "phu kien",
    "rem cua",
    "dien may",
    "giat ui",
    "sua xe",
    "vest nam",
    "shop hoa",
    "ban buon",
    "cho thue tu",
    "tap hoa",
    "cua hang",
    "showroom",
    "mua ban o to",
    "dai ly son",
)

_POI_CATEGORY_PRIORITY: Dict[str, int] = {
    "dia_danh": 0,
    "giai_tri": 1,
    "khach_san": 2,
    "nha_hang": 3,
    "mua_sam": 4,
    "khac": 5,
}

_POI_CATEGORY_LABELS: Dict[str, str] = {
    "dia_danh": "Địa danh",
    "giai_tri": "Giải trí",
    "khach_san": "Lưu trú",
    "nha_hang": "Ẩm thực",
    "mua_sam": "Mua sắm",
    "khac": "Địa điểm",
}


def _compact_folded(text: str) -> str:
    return re.sub(r"[\s.\-_,/()]+", "", text or "")


def _strip_admin_prefix(folded: str) -> str:
    return re.sub(r"^(tinh|thanh pho|tp\.?)\s+", "", folded or "").strip()


def _prominence_key(code: str) -> int:
    return _PROMINENCE_RANK.get(code, 50 + int(code) if code.isdigit() else 99)


def _normalize_context(context: Optional[str]) -> str:
    raw = (context or "both").strip().lower()
    if raw in ("origin", "departure"):
        return "departure"
    if raw == "destination":
        return "destination"
    return "both"


def normalize_location_query(query: Optional[str]) -> Dict[str, Any]:
    """Normalize a Vietnamese location query into folded, compact, and prefix tokens."""
    raw = (query or "").strip()
    folded = fold_vi(raw)
    # Normalize punctuation like "tp.hcm" -> "tp hcm"
    spaced = re.sub(r"[.\-_,/]+", " ", folded)
    spaced = " ".join(spaced.split())
    compact = _compact_folded(folded)

    prefix_kind: Optional[str] = None
    remainder = ""
    if folded in _PURE_MUNICIPALITY_PREFIXES or spaced in _PURE_MUNICIPALITY_PREFIXES:
        prefix_kind = "municipality_only"
    elif folded in _PURE_PROVINCE_PREFIXES or spaced in _PURE_PROVINCE_PREFIXES:
        prefix_kind = "province_only"
    else:
        m_muni = re.match(r"^(?:tp\.?|thanh pho)\s+(.+)$", spaced)
        if m_muni:
            prefix_kind = "municipality"
            remainder = m_muni.group(1).strip()
        else:
            m_prov = re.match(r"^tinh\s+(.+)$", spaced)
            if m_prov:
                prefix_kind = "province"
                remainder = m_prov.group(1).strip()

    return {
        "raw": raw,
        "folded": spaced,
        "compact": compact,
        "prefix_kind": prefix_kind,
        "remainder": remainder,
    }


def _unit_to_item(unit: CanonicalAdminUnit, *, match_tier: int) -> Dict[str, Any]:
    is_muni = unit.administrative_type == "thanh_pho_trung_uong"
    return {
        "id": f"admin:{unit.code}",
        "name": unit.official_name,
        "display_name": unit.official_name,
        "address": f"{unit.official_name}, Việt Nam",
        "subtitle": "Đơn vị hành chính cấp tỉnh",
        "location_type": "municipality" if is_muni else "province",
        "group_key": "municipality" if is_muni else "admin",
        "group_label": "Thành phố trực thuộc Trung ương" if is_muni else "Đơn vị hành chính",
        "admin_code": unit.code,
        "province_name": unit.official_name,
        "canonical_name": unit.official_name,
        "is_historical_alias": False,
        "lat": round(float(unit.centroid[0]), 6),
        "lng": round(float(unit.centroid[1]), 6),
        "precision": "province",
        "precision_label": "Đơn vị hành chính cấp tỉnh",
        "is_exact": False,
        "confidence": 1.0,
        "source": "internal_admin",
        "match_tier": match_tier,
    }


def _historical_to_item(
    hist_name: str,
    unit: CanonicalAdminUnit,
    *,
    match_tier: int,
) -> Dict[str, Any]:
    # Prefer tourism destination coordinates when a matching historical hub exists (e.g. Bình Dương, Vũng Tàu)
    lat, lng = unit.centroid
    f_hist = fold_vi(hist_name)
    for dest in TOURISM_DESTINATIONS:
        if fold_vi(dest.display_name) == f_hist or fold_vi(dest.historical_province) == f_hist:
            lat, lng = dest.center
            break

    display = f"{hist_name} (thuộc {unit.official_name})"
    return {
        "id": f"hist:{unit.code}:{_compact_folded(f_hist)}",
        "name": hist_name,
        "display_name": display,
        "address": f"{display}, Việt Nam",
        "subtitle": f"Trước đây · thuộc {unit.official_name}",
        "location_type": "historical_province",
        "group_key": "admin",
        "group_label": "Đơn vị hành chính",
        "admin_code": unit.code,
        "province_name": unit.official_name,
        "canonical_name": unit.official_name,
        "is_historical_alias": True,
        "lat": round(float(lat), 6),
        "lng": round(float(lng), 6),
        "precision": "province",
        "precision_label": "Đơn vị hành chính lịch sử",
        "is_exact": False,
        "confidence": 0.95,
        "source": "internal_admin",
        "match_tier": match_tier,
    }


def _tourism_to_item(dest: TourismDestination, *, match_tier: int) -> Dict[str, Any]:
    unit = UNITS_BY_CODE.get(dest.current_province_code)
    province_name = unit.official_name if unit else dest.historical_province
    return {
        "id": f"dest:{dest.key}",
        "name": dest.display_name,
        "display_name": dest.display_name,
        "address": f"{dest.display_name}, {province_name}, Việt Nam",
        "subtitle": province_name,
        "location_type": "tourism_destination",
        "group_key": "tourism_destination",
        "group_label": "Địa điểm du lịch",
        "admin_code": dest.current_province_code,
        "province_name": province_name,
        "canonical_name": province_name,
        "is_historical_alias": False,
        "lat": round(float(dest.center[0]), 6),
        "lng": round(float(dest.center[1]), 6),
        "precision": "city",
        "precision_label": "Khu vực / Điểm du lịch",
        "is_exact": False,
        "confidence": 0.95,
        "source": "internal_tourism",
        "match_tier": match_tier,
    }


def _poi_to_item(place: Any, *, match_tier: int) -> Optional[Dict[str, Any]]:
    valid, _ = validate_coordinates(place.viDo, place.kinhDo)
    if not valid:
        return None
    province_name = place.maTinhThanh.tenTinhThanh if getattr(place, "maTinhThanh", None) else ""
    cat_label = _POI_CATEGORY_LABELS.get(getattr(place, "loaiDiaDiem", ""), "Địa điểm")
    subtitle = f"{cat_label} · {province_name}" if province_name else cat_label
    admin_res = resolve_province_name(province_name) if province_name else None
    admin_code = admin_res[0].code if admin_res else ""
    canonical_name = admin_res[0].official_name if admin_res else province_name
    display_name = f"{place.tenDiaDiem} ({province_name})" if province_name else place.tenDiaDiem
    raw_addr = (getattr(place, "diaChi", "") or "").strip()
    full_addr = raw_addr or (f"{place.tenDiaDiem}, {province_name}" if province_name else place.tenDiaDiem)
    return {
        "id": f"poi:{place.maDiaDiem}",
        "name": place.tenDiaDiem,
        "display_name": display_name,
        "address": full_addr,
        "subtitle": subtitle,
        "location_type": "poi",
        "group_key": "poi",
        "group_label": "Địa điểm nổi bật",
        "admin_code": admin_code,
        "province_name": province_name,
        "canonical_name": canonical_name,
        "is_historical_alias": False,
        "lat": round(float(place.viDo), 6),
        "lng": round(float(place.kinhDo), 6),
        "precision": "poi",
        "precision_label": "Địa điểm đã xác minh",
        "is_exact": True,
        "confidence": 0.9,
        "source": "internal_poi",
        "match_tier": match_tier,
    }


def _iter_merged_historical_entries() -> List[Tuple[str, CanonicalAdminUnit]]:
    entries: List[Tuple[str, CanonicalAdminUnit]] = []
    for unit in CANONICAL_ADMIN_UNITS:
        f_short = fold_vi(unit.short_name)
        for hist in unit.historical_provinces:
            if fold_vi(hist) != f_short:
                entries.append((hist, unit))
    return entries


_MERGED_HISTORICAL_ENTRIES = _iter_merged_historical_entries()


def _dedup_key(item: Dict[str, Any]) -> Tuple[str, str]:
    loc_type = item.get("location_type", "")
    if loc_type in ("municipality", "province"):
        return ("admin", item.get("admin_code", ""))
    if loc_type == "historical_province":
        return ("hist", _compact_folded(fold_vi(item.get("name", ""))))
    if loc_type == "tourism_destination":
        return ("dest", _compact_folded(fold_vi(item.get("name", ""))))
    return ("poi", str(item.get("id", "")))


def _query_matching_pois(raw_query: str, q_folded: str, limit: int) -> List[Dict[str, Any]]:
    """Query active POIs in SQLite and rank with word-boundary & category heuristics."""
    if limit <= 0 or len(q_folded) < 3:
        return []
    try:
        from apps.places.models import DiaDiem
    except Exception:
        return []

    qs = list(
        DiaDiem.objects.filter(trangThai="active", tenDiaDiem__icontains=raw_query)
        .select_related("maTinhThanh")
        .order_by("-danhGiaTrungBinh", "-soLuotDanhGia", "tenDiaDiem")[:40]
    )
    q_tokens = q_folded.split()
    if not qs and len(q_folded) >= 4:
        # Accent-insensitive fallback in SQLite: filter by longest ASCII token, then verify full folded name in Python
        longest_tok = max(q_tokens, key=len) if q_tokens else q_folded
        if len(longest_tok) >= 4:
            qs = list(
                DiaDiem.objects.filter(trangThai="active", tenDiaDiem__icontains=longest_tok)
                .select_related("maTinhThanh")
                .order_by("-danhGiaTrungBinh", "-soLuotDanhGia", "tenDiaDiem")[:40]
            )
    candidates: List[Tuple[Tuple[int, int, float, int, str], Dict[str, Any]]] = []

    for place in qs:
        f_name = fold_vi(place.tenDiaDiem)
        if not f_name:
            continue
        if any(bad in f_name for bad in _EXCLUDED_POI_RETAIL_KEYWORDS):
            continue

        # Require prefix or word-boundary token match so "tp" never matches "hotpot"
        name_tokens = re.split(r"[\s\-_,/()]+", f_name)
        starts_with_q = f_name.startswith(q_folded)
        token_starts_with_q = any(tok.startswith(q_folded) for tok in name_tokens if tok)
        phrase_boundary = f" {q_folded}" in f" {f_name}"
        if not (starts_with_q or token_starts_with_q or phrase_boundary or (len(q_tokens) >= 2 and q_folded in f_name)):
            continue

        item = _poi_to_item(place, match_tier=6)
        if item is None:
            continue

        match_rank = 0 if f_name == q_folded else (1 if starts_with_q else (2 if token_starts_with_q else 3))
        cat_rank = _POI_CATEGORY_PRIORITY.get(getattr(place, "loaiDiaDiem", ""), 5)
        rating = float(place.danhGiaTrungBinh or 0.0)
        reviews = int(place.soLuotDanhGia or 0)
        sort_key = (match_rank, cat_rank, -rating, -reviews, f_name)
        candidates.append((sort_key, item))

    candidates.sort(key=lambda pair: pair[0])
    return [pair[1] for pair in candidates[:limit]]


def search_locations(
    query: str,
    *,
    context: str = "both",
    limit: int = 10,
) -> Dict[str, Any]:
    """
    Execute deterministic 7-tier Vietnamese location search and ranking.
    Returns both backward-compatible `suggestions: [str]` and structured `items: [dict]`.
    """
    norm_context = _normalize_context(context)
    safe_limit = max(1, min(int(limit or 10), 25))
    q_info = normalize_location_query(query)
    raw = q_info["raw"]
    q_folded = q_info["folded"]
    q_compact = q_info["compact"]
    prefix_kind = q_info["prefix_kind"]
    remainder = q_info["remainder"]

    results: List[Dict[str, Any]] = []
    seen_keys: set[Tuple[str, str]] = set()
    emitted_tourism_folded: set[str] = set()

    def _add(item: Dict[str, Any]) -> bool:
        if len(results) >= safe_limit:
            return False
        key = _dedup_key(item)
        if key in seen_keys:
            return False
        # Avoid duplicate historical_province + tourism_destination with identical short name (e.g. Bình Dương)
        f_item_name = fold_vi(item.get("name", ""))
        if item.get("location_type") == "tourism_destination" and ("hist", _compact_folded(f_item_name)) in seen_keys:
            return False
        seen_keys.add(key)
        if item.get("location_type") == "tourism_destination":
            emitted_tourism_folded.add(f_item_name)
        results.append(item)
        return True

    # Empty query: return prominent administrative units
    if not q_folded:
        ordered_units = sorted(
            CANONICAL_ADMIN_UNITS,
            key=lambda u: (0 if u.administrative_type == "thanh_pho_trung_uong" else 1, _prominence_key(u.code), u.short_name),
        )
        for u in ordered_units:
            if not _add(_unit_to_item(u, match_tier=2)):
                break
        return {
            "query": raw,
            "context": norm_context,
            "suggestions": [it["display_name"] for it in results],
            "items": results,
        }

    # Tier 2 (Pure administrative prefix): "TP", "TP.", "Thành phố" or "Tỉnh"
    if prefix_kind == "municipality_only":
        munis = [u for u in CANONICAL_ADMIN_UNITS if u.administrative_type == "thanh_pho_trung_uong"]
        munis.sort(key=lambda u: (_prominence_key(u.code), u.short_name))
        for u in munis:
            _add(_unit_to_item(u, match_tier=2))
        return {
            "query": raw,
            "context": norm_context,
            "suggestions": [it["display_name"] for it in results],
            "items": results,
        }

    if prefix_kind == "province_only":
        provs = [u for u in CANONICAL_ADMIN_UNITS if u.administrative_type == "tinh"]
        provs.sort(key=lambda u: (_prominence_key(u.code), u.short_name))
        for u in provs:
            if not _add(_unit_to_item(u, match_tier=2)):
                break
        return {
            "query": raw,
            "context": norm_context,
            "suggestions": [it["display_name"] for it in results],
            "items": results,
        }

    # Tier 1: Exact administrative name or alias match
    if q_compact in _COMPACT_ALIAS_TO_CODE:
        unit = UNITS_BY_CODE[_COMPACT_ALIAS_TO_CODE[q_compact]]
        _add(_unit_to_item(unit, match_tier=1))

    for u in CANONICAL_ADMIN_UNITS:
        if fold_vi(u.short_name) == q_folded or fold_vi(u.official_name) == q_folded:
            _add(_unit_to_item(u, match_tier=1))

    for hist_name, unit in _MERGED_HISTORICAL_ENTRIES:
        f_hist = fold_vi(hist_name)
        if f_hist == q_folded or f"tinh {f_hist}" == q_folded or _compact_folded(f_hist) == q_compact:
            _add(_historical_to_item(hist_name, unit, match_tier=1))
            _add(_unit_to_item(unit, match_tier=1))

    for u in CANONICAL_ADMIN_UNITS:
        if any(fold_vi(al) == q_folded or _compact_folded(fold_vi(al)) == q_compact for al in u.aliases):
            _add(_unit_to_item(u, match_tier=1))

    # Exact tourism destination match (e.g. "Vũng Tàu", "Đà Lạt", "Phú Quốc", "Hội An")
    for dest in TOURISM_DESTINATIONS:
        f_disp = fold_vi(dest.display_name)
        if f_disp == q_folded or any(fold_vi(al) == q_folded for al in dest.aliases):
            _add(_tourism_to_item(dest, match_tier=1))
            if dest.historical_province and fold_vi(dest.historical_province) != fold_vi(UNITS_BY_CODE[dest.current_province_code].short_name):
                _add(_historical_to_item(dest.historical_province, UNITS_BY_CODE[dest.current_province_code], match_tier=3))

    # Tier 2 (Compound prefix): e.g. "tp h", "thanh pho d", "tinh d"
    if prefix_kind in ("municipality", "province") and remainder:
        target_type = "thanh_pho_trung_uong" if prefix_kind == "municipality" else "tinh"
        matching_units = [
            u
            for u in CANONICAL_ADMIN_UNITS
            if u.administrative_type == target_type
            and (
                fold_vi(u.short_name).startswith(remainder)
                or any(fold_vi(al).startswith(remainder) for al in u.aliases)
            )
        ]
        matching_units.sort(key=lambda u: (_prominence_key(u.code), fold_vi(u.short_name)))
        for u in matching_units:
            _add(_unit_to_item(u, match_tier=2))

    # Tier 3: Province / city short-name prefix match (e.g. "Đồng" -> Đồng Nai, Đồng Tháp)
    tier3_units: List[CanonicalAdminUnit] = []
    for u in CANONICAL_ADMIN_UNITS:
        f_short = fold_vi(u.short_name)
        f_off = fold_vi(u.official_name)
        if f_short.startswith(q_folded) or f_off.startswith(q_folded) or any(fold_vi(al).startswith(q_folded) for al in u.aliases):
            tier3_units.append(u)
    tier3_units.sort(key=lambda u: (0 if fold_vi(u.short_name).startswith(q_folded) else 1, _prominence_key(u.code), fold_vi(u.short_name)))
    for u in tier3_units:
        _add(_unit_to_item(u, match_tier=3))

    # Historical province prefix matches
    tier3_hist: List[Tuple[str, CanonicalAdminUnit]] = []
    for hist_name, unit in _MERGED_HISTORICAL_ENTRIES:
        if fold_vi(hist_name).startswith(q_folded):
            tier3_hist.append((hist_name, unit))
    tier3_hist.sort(key=lambda pair: (_prominence_key(pair[1].code), fold_vi(pair[0])))
    for hist_name, unit in tier3_hist:
        _add(_historical_to_item(hist_name, unit, match_tier=3))

    # Tier 4: Administrative substring match (word-boundary token prioritized over mid-word, e.g. "Lâm Đồng")
    tier4_units: List[Tuple[int, int, str, CanonicalAdminUnit]] = []
    for u in CANONICAL_ADMIN_UNITS:
        f_short = fold_vi(u.short_name)
        f_off = fold_vi(u.official_name)
        tokens = f_short.split()
        word_boundary = any(tok.startswith(q_folded) for tok in tokens)
        if word_boundary or q_folded in f_short or q_folded in f_off:
            wb_rank = 0 if word_boundary else 1
            tier4_units.append((wb_rank, _prominence_key(u.code), f_short, u))
    tier4_units.sort(key=lambda x: (x[0], x[1], x[2]))
    for _, _, _, u in tier4_units:
        _add(_unit_to_item(u, match_tier=4))

    tier4_hist: List[Tuple[int, int, str, str, CanonicalAdminUnit]] = []
    for hist_name, unit in _MERGED_HISTORICAL_ENTRIES:
        f_hist = fold_vi(hist_name)
        tokens = f_hist.split()
        word_boundary = any(tok.startswith(q_folded) for tok in tokens)
        if word_boundary or q_folded in f_hist:
            wb_rank = 0 if word_boundary else 1
            tier4_hist.append((wb_rank, _prominence_key(unit.code), f_hist, hist_name, unit))
    tier4_hist.sort(key=lambda x: (x[0], x[1], x[2]))
    for _, _, _, hist_name, unit in tier4_hist:
        _add(_historical_to_item(hist_name, unit, match_tier=4))

    # Tier 5: Tourism destinations match (e.g. "Đồng" -> Đồng Xoài)
    tier5_dests: List[Tuple[int, str, TourismDestination]] = []
    for dest in TOURISM_DESTINATIONS:
        f_disp = fold_vi(dest.display_name)
        tokens = f_disp.split()
        if f_disp.startswith(q_folded):
            tier5_dests.append((0, f_disp, dest))
        elif any(tok.startswith(q_folded) for tok in tokens):
            tier5_dests.append((1, f_disp, dest))
        elif q_folded in f_disp:
            tier5_dests.append((2, f_disp, dest))
        elif len(q_folded) >= 5 and any(q_folded in fold_vi(al) for al in dest.aliases):
            tier5_dests.append((3, f_disp, dest))
    tier5_dests.sort(key=lambda x: (x[0], x[1]))
    for _, _, dest in tier5_dests:
        _add(_tourism_to_item(dest, match_tier=5))

    # Tier 6: POI name match (only when appropriate and remaining slots exist)
    remaining = safe_limit - len(results)
    addr_info = analyze_address_query(raw)
    allow_poi = remaining > 0 and len(q_folded) >= 3 and prefix_kind is None
    if norm_context == "departure" and len(results) >= 2 and not addr_info["is_address_like"]:
        allow_poi = False
    if allow_poi:
        poi_cap = min(remaining, 3) if norm_context == "departure" else remaining
        for poi_item in _query_matching_pois(raw, q_folded, poi_cap):
            _add(poi_item)

    # External Address Geocoding (Geoapify primary -> Photon fallback)
    # Triggered for house numbers, alleys, street/ward queries, or unresolved multi-token queries.
    has_strong_internal_admin_or_tourism = any(it.get("match_tier", 9) <= 3 for it in results)
    has_strong_internal_poi = any(
        it.get("location_type") == "poi" and fold_vi(it.get("name", "")).startswith(q_folded)
        for it in results
    )
    should_query_external = (
        len(q_folded) >= 4
        and prefix_kind is None
        and (
            addr_info["is_address_like"]
            or (not has_strong_internal_admin_or_tourism and not has_strong_internal_poi and len(results) < 2)
        )
    )

    attribution = ""
    provider_status = "internal"
    if should_query_external:
        ext_res = autocomplete_addresses(raw, limit=min(6, safe_limit))
        attribution = ext_res.get("attribution", "")
        provider_status = ext_res.get("status", "ok")
        for ext_item in ext_res.get("items") or []:
            # Deduplicate against nearby internal items of same name
            near_dup = any(
                haversine_km(ext_item["lat"], ext_item["lng"], existing["lat"], existing["lng"]) < 0.04
                and fold_vi(ext_item.get("name", "")) == fold_vi(existing.get("name", ""))
                for existing in results
            )
            if near_dup:
                continue
            if not _add(ext_item):
                break

    # Tier 7: Fuzzy fallback when Tiers 1-6 + external produced fewer than 3 matches
    if len(results) < 3 and len(q_folded) >= 3 and not addr_info["is_address_like"]:
        fuzzy_candidates: List[Tuple[float, int, str, Dict[str, Any]]] = []
        for u in CANONICAL_ADMIN_UNITS:
            f_short = fold_vi(u.short_name)
            ratio = difflib.SequenceMatcher(None, q_folded, f_short).ratio()
            for al in u.aliases:
                ratio = max(ratio, difflib.SequenceMatcher(None, q_folded, fold_vi(al)).ratio())
            if ratio >= 0.72:
                fuzzy_candidates.append((-ratio, _prominence_key(u.code), f_short, _unit_to_item(u, match_tier=7)))

        for dest in TOURISM_DESTINATIONS:
            f_disp = fold_vi(dest.display_name)
            ratio = difflib.SequenceMatcher(None, q_folded, f_disp).ratio()
            if ratio >= 0.72:
                fuzzy_candidates.append((-ratio, _prominence_key(dest.current_province_code), f_disp, _tourism_to_item(dest, match_tier=7)))

        fuzzy_candidates.sort(key=lambda x: (x[0], x[1], x[2]))
        for _, _, _, item in fuzzy_candidates:
            if not _add(item):
                break

    return {
        "query": raw,
        "context": norm_context,
        "suggestions": [it["display_name"] for it in results],
        "items": results,
        "attribution": attribution,
        "provider_status": provider_status,
    }


def resolve_known_location(location_str: Optional[str]) -> Optional[Dict[str, Any]]:
    """
    Deterministically resolve a known Vietnamese administrative unit, historical province
    ("Bình Dương (thuộc Thành phố Hồ Chí Minh)"), or tourism destination to coordinates.
    """
    raw = (location_str or "").strip()
    if not raw:
        return None

    # Strip "(thuộc ...)" historical wrapper if present
    cleaned = re.sub(r"\s*\(thuộc\s+[^)]+\)\s*$", "", raw, flags=re.IGNORECASE).strip()

    # Check exact/close tourism destination first (e.g. "Vũng Tàu", "Đà Lạt", "Phú Quốc")
    dest = resolve_tourism_destination(cleaned)
    if dest is not None:
        unit = UNITS_BY_CODE.get(dest.current_province_code)
        province_name = unit.official_name if unit else dest.historical_province
        return {
            "lat": float(dest.center[0]),
            "lon": float(dest.center[1]),
            "formatted_address": f"{dest.display_name}, {province_name}" if dest.display_name != province_name else province_name,
            "confidence": 1.0,
        }

    # Check canonical or historical province name
    prov_res = resolve_province_name(cleaned) or resolve_province_name(raw)
    if prov_res is not None:
        unit, legacy = prov_res
        lat, lon = unit.centroid
        if legacy:
            f_leg = fold_vi(legacy)
            for d in TOURISM_DESTINATIONS:
                if fold_vi(d.display_name) == f_leg or fold_vi(d.historical_province) == f_leg:
                    lat, lon = d.center
                    break
        return {
            "lat": float(lat),
            "lon": float(lon),
            "formatted_address": raw if legacy else unit.official_name,
            "confidence": 1.0,
        }

    return None
