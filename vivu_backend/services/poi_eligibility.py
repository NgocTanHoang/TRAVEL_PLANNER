"""Deterministic POI Semantic Eligibility, Complex Grouping, and Weather-Aware Scoring.

Preserves the 5 canonical `loaiDiaDiem` database categories:
`dia_danh`, `nha_hang`, `khach_san`, `giai_tri`, `mua_sam`.
"""
from __future__ import annotations

import re
import unicodedata
from typing import Any, Dict, List, Optional, Tuple

CANONICAL_PLACE_CATEGORIES = frozenset(
    {"dia_danh", "nha_hang", "khach_san", "giai_tri", "mua_sam"}
)

NON_TOURISM_KEYWORDS = (
    "showroom",
    "salon o to",
    "salon xe",
    "dai ly xe",
    "toyota",
    "honda",
    "hyundai",
    "kia ",
    "ford ",
    "mercedes",
    "vinfast showroom",
    "gara",
    "garage",
    "sua xe",
    "sua chua",
    "rua xe",
    "benh vien",
    "phong kham",
    "nha khoa",
    "ngan hang",
    "atm ",
    "truong hoc",
    "ubnd",
    "cong ty tnhh",
    "van phong cong chung",
    "sieu thi dien may",
)

DELIVERY_OR_TAKEAWAY_ONLY_KEYWORDS = (
    "delivery only",
    "takeaway only",
    "take-away only",
    "chi giao hang",
    "chi mang ve",
    "chi mang di",
    "ban mang di",
    "cloud kitchen",
)

LIGHT_SNACK_DESSERT_KEYWORDS = (
    "banh kem",
    "tiem banh",
    "bakery",
    "tra sua",
    "coffee",
    "cafe",
    "ca phe",
    "kem ",
    "che ",
    "sinh to",
    "nuoc ep",
    "dessert",
    "pastry",
)

FULL_MEAL_KEYWORDS = (
    "nha hang",
    "quan an",
    "com ",
    "pho ",
    "bun ",
    "hai san",
    "lau ",
    "nuong",
    "buffet",
    "bistro",
    "kitchen",
    "quan nhau",
    "dac san",
    "restaurant",
)

INDOOR_KEYWORDS = (
    "bao tang",
    "museum",
    "gallery",
    "trien lam",
    "trung tam thuong mai",
    "mall",
    "nha hat",
    "rap ",
    "cinema",
    "spa",
    "aquarium",
    "thuy cung",
    "ham ruou",
    "nha hang",
    "restaurant",
    "cafe",
    "ca phe",
    "coffee",
    "khach san",
    "resort",
    "indoor",
    "trong nha",
)

OUTDOOR_KEYWORDS = (
    "bai bien",
    "beach",
    "thac",
    "waterfall",
    "nui ",
    "doi ",
    "deo ",
    "cong vien",
    "park",
    "dao ",
    "vinh ",
    "cau ",
    "bridge",
    "quang truong",
    "vuon hoa",
    "ho ",
    "dinh ",
    "rung ",
    "trekking",
    "outdoor",
    "ngoai troi",
    "bai sau",
    "bai truoc",
)

MIXED_COMPLEX_KEYWORDS = (
    "khu du lich",
    "ba na hills",
    "sun world",
    "vinwonders",
    "pho co",
    "cho dem",
    "di tich",
    "ho may",
    "dai noi",
)

COMPLEX_GROUPS: Dict[str, Dict[str, Tuple[str, ...]]] = {
    "ba_na_hills": {
        "parent": ("ba na hills", "sun world ba na", "khu du lich ba na"),
        "children": (
            "cau vang",
            "golden bridge",
            "lang phap",
            "french village",
            "fantasy park",
            "ham ruou debay",
            "vuon hoa le jardin",
        ),
    },
    "vinwonders_phu_quoc": {
        "parent": ("vinwonders phu quoc", "grand world phu quoc"),
        "children": ("cung dien hai vuong", "vinpearl safari"),
    },
    "vinwonders_nha_trang": {
        "parent": ("vinwonders nha trang", "hon tre"),
        "children": ("cap treo vinpearl", "tata show"),
    },
    "ho_may_vung_tau": {
        "parent": ("ho may park", "khu du lich ho may"),
        "children": ("cap treo vung tau", "cap treo ho may"),
    },
    "imperial_city_hue": {
        "parent": ("dai noi hue", "hoang thanh hue", "kinh thanh hue"),
        "children": ("ngo mon", "dien thai hoa", "tu cam thanh"),
    },
    "fansipan_sapa": {
        "parent": ("fansipan legend", "sun world fansipan"),
        "children": ("dinh fansipan", "cap treo fansipan", "chua kim son bao thang"),
    },
}


def _strip_accents_lower(text: Any) -> str:
    raw = str(text or "").strip()
    if not raw:
        return ""
    raw = raw.replace("đ", "d").replace("Đ", "D")
    nfkd = unicodedata.normalize("NFKD", raw)
    no_marks = "".join(c for c in nfkd if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", no_marks.lower()).strip()


def _extract_poi_text(poi: Dict[str, Any]) -> Tuple[str, str, str]:
    name = poi.get("name") or poi.get("tenDiaDiem") or poi.get("activity_name") or ""
    desc = poi.get("description") or poi.get("moTa") or poi.get("local_hint") or ""
    addr = poi.get("address") or poi.get("diaChi") or ""
    return _strip_accents_lower(name), _strip_accents_lower(desc), _strip_accents_lower(addr)


def detect_complex_group(name: Any, address: Any = "") -> Tuple[Optional[str], Optional[str]]:
    """Return `(complex_group_id, role)` where role is 'parent', 'child', or None."""
    norm = f"{_strip_accents_lower(name)} {_strip_accents_lower(address)}".strip()
    if not norm:
        return None, None
    for group_id, spec in COMPLEX_GROUPS.items():
        if any(kw in norm for kw in spec["parent"]):
            return group_id, "parent"
        if any(kw in norm for kw in spec["children"]):
            return group_id, "child"
    return None, None


def _resolve_verified_flag(poi: Dict[str, Any], *keys: str) -> Any:
    for key in keys:
        if key in poi and poi[key] not in (None, "", "unknown"):
            val = poi[key]
            if isinstance(val, bool):
                return val
            token = str(val).strip().lower()
            if token in {"true", "1", "yes", "co"}:
                return True
            if token in {"false", "0", "no", "khong"}:
                return False
    return "unknown"


def _resolve_opening_hours_status(poi: Dict[str, Any]) -> str:
    open_time = str(poi.get("gioMoCua") or poi.get("open_time") or "").strip()
    close_time = str(poi.get("gioDongCua") or poi.get("close_time") or "").strip()
    opening_hours = str(poi.get("opening_hours") or "").strip()
    if opening_hours and opening_hours.lower() != "unknown":
        return "confirmed"
    if open_time and close_time and not (open_time == "00:00" and close_time == "23:59"):
        return "confirmed"
    return "unknown"


def assess_poi_eligibility(poi: Dict[str, Any], slot_type: str = "activity") -> Dict[str, Any]:
    """Deterministically evaluate POI tourist/dine-in eligibility, duration bounds, suitability, and metadata."""
    name_norm, desc_norm, addr_norm = _extract_poi_text(poi)
    combined = f"{name_norm} {desc_norm}".strip()
    category = str(poi.get("category") or poi.get("loaiDiaDiem") or "").strip().lower()

    tourist_eligible = True
    rejection_reasons: List[str] = []

    if any(kw in name_norm for kw in NON_TOURISM_KEYWORDS) or any(
        kw in combined for kw in ("showroom o to", "salon o to", "dai ly xe", "delivery only", "takeaway only")
    ):
        if any(kw in combined for kw in NON_TOURISM_KEYWORDS):
            tourist_eligible = False
            rejection_reasons.append("non_tourism_commercial")

    dine_in_eligible = True
    if any(kw in combined for kw in DELIVERY_OR_TAKEAWAY_ONLY_KEYWORDS):
        dine_in_eligible = False
        rejection_reasons.append("delivery_or_takeaway_only")

    has_light_kw = any(kw in combined for kw in LIGHT_SNACK_DESSERT_KEYWORDS)
    has_full_meal_kw = any(kw in combined for kw in FULL_MEAL_KEYWORDS)
    meal_tier = "light_snack_dessert" if (has_light_kw and not has_full_meal_kw) else "full_meal"

    # Indoor / outdoor suitability
    if any(kw in combined for kw in MIXED_COMPLEX_KEYWORDS):
        indoor_outdoor = "mixed"
    elif any(kw in combined for kw in INDOOR_KEYWORDS):
        indoor_outdoor = "indoor"
    elif any(kw in combined for kw in OUTDOOR_KEYWORDS):
        indoor_outdoor = "outdoor"
    elif category in {"nha_hang", "khach_san", "mua_sam"}:
        indoor_outdoor = "indoor"
    else:
        indoor_outdoor = "unknown"

    # Duration bounds (minutes)
    is_meal_slot = (
        slot_type == "meal"
        or category == "nha_hang"
        or any(kw in combined for kw in ("bua sang", "bua trua", "bua toi", "nha hang", "quan an"))
    )
    if any(kw in combined for kw in ("ba na hills", "sun world", "vinwonders", "ho may", "dai noi", "trang an", "suoi tien", "dam sen")):
        min_duration_mins, rec_duration_mins, max_duration_mins = 180, 240, 300
    elif meal_tier == "light_snack_dessert" or any(kw in combined for kw in ("gallery", "coffee", "ca phe", "cafe", "bakery", "tra sua")):
        min_duration_mins, rec_duration_mins, max_duration_mins = 45, 60, 90
    elif is_meal_slot:
        min_duration_mins, rec_duration_mins, max_duration_mins = 45, 60, 90
    elif any(kw in combined for kw in ("bao tang", "museum", "thuy cung", "aquarium", "dinh doc lap", "di tich")):
        min_duration_mins, rec_duration_mins, max_duration_mins = 60, 90, 150
    elif any(kw in combined for kw in ("chua", "den ", "nha tho", "thanh that", "pagoda", "temple")):
        min_duration_mins, rec_duration_mins, max_duration_mins = 45, 60, 120
    else:
        min_duration_mins, rec_duration_mins, max_duration_mins = 60, 90, 150

    complex_group, complex_role = detect_complex_group(name_norm, addr_norm)

    child_friendly = _resolve_verified_flag(poi, "child_friendly", "phuHopTreEm")
    pet_friendly = _resolve_verified_flag(poi, "pet_friendly", "choPhepThuCung")
    opening_hours_status = _resolve_opening_hours_status(poi)

    is_eligible_for_slot = tourist_eligible
    if slot_type == "meal":
        is_eligible_for_slot = dine_in_eligible and tourist_eligible

    return {
        "tourist_eligible": tourist_eligible,
        "dine_in_eligible": dine_in_eligible,
        "meal_tier": meal_tier,
        "is_eligible_for_slot": is_eligible_for_slot,
        "rejection_reasons": rejection_reasons,
        "indoor_outdoor": indoor_outdoor,
        "min_duration_mins": min_duration_mins,
        "recommended_duration_mins": rec_duration_mins,
        "max_duration_mins": max_duration_mins,
        "complex_group": complex_group,
        "complex_role": complex_role,
        "child_friendly": child_friendly,
        "pet_friendly": pet_friendly,
        "opening_hours_status": opening_hours_status,
    }


def filter_eligible_activities(activities: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Filter out non-tourism commercial POIs from sightseeing/activity candidates."""
    eligible: List[Dict[str, Any]] = []
    for item in activities or []:
        if not isinstance(item, dict):
            continue
        meta = assess_poi_eligibility(item, slot_type="activity")
        if meta["tourist_eligible"]:
            enriched = dict(item)
            enriched.setdefault("eligibility", meta)
            enriched.setdefault("indoor_outdoor", meta["indoor_outdoor"])
            enriched.setdefault("min_duration_mins", meta["min_duration_mins"])
            eligible.append(enriched)
    return eligible


def filter_eligible_restaurants(
    restaurants: List[Dict[str, Any]],
    meal_slot: str = "lunch",
) -> List[Dict[str, Any]]:
    """Exclude delivery/takeaway-only eateries and prefer full-meal spots for lunch/dinner."""
    dine_in: List[Dict[str, Any]] = []
    full_meals: List[Dict[str, Any]] = []
    for item in restaurants or []:
        if not isinstance(item, dict):
            continue
        meta = assess_poi_eligibility(item, slot_type="meal")
        if not meta["tourist_eligible"] or not meta["dine_in_eligible"]:
            continue
        enriched = dict(item)
        enriched.setdefault("eligibility", meta)
        enriched.setdefault("meal_tier", meta["meal_tier"])
        dine_in.append(enriched)
        if meta["meal_tier"] == "full_meal":
            full_meals.append(enriched)

    if meal_slot in {"lunch", "dinner"} and full_meals:
        return full_meals
    return dine_in


def score_candidate_for_weather(
    poi: Dict[str, Any],
    day_weather: Optional[Dict[str, Any]],
) -> Dict[str, Any]:
    """Compute a smooth weather-aware score adjustment without hard-banning outdoor POIs on light rain."""
    meta = poi.get("eligibility") if isinstance(poi.get("eligibility"), dict) else assess_poi_eligibility(poi)
    suitability = meta.get("indoor_outdoor") or "unknown"

    if not isinstance(day_weather, dict) or not day_weather:
        return {"adjustment": 0.0, "severity": "unknown", "indoor_outdoor": suitability}

    rain_prob = float(day_weather.get("rain_probability_pct") or 0.0)
    precip_mm = float(day_weather.get("precipitation_mm") or 0.0)
    wind_kmh = float(day_weather.get("wind_speed_kmh") or 0.0)
    wcode = int(day_weather.get("weather_code") or 1)

    if precip_mm >= 10.0 or (rain_prob >= 70 and wcode >= 63) or wcode >= 81 or wind_kmh >= 40.0:
        severity = "heavy"
        if suitability == "indoor":
            adjustment = 0.35
        elif suitability == "outdoor":
            adjustment = -0.45
        elif suitability == "mixed":
            adjustment = -0.15
        else:
            adjustment = 0.0
    elif precip_mm >= 4.0 or rain_prob >= 60:
        severity = "moderate"
        if suitability == "indoor":
            adjustment = 0.20
        elif suitability == "outdoor":
            adjustment = -0.22
        elif suitability == "mixed":
            adjustment = -0.05
        else:
            adjustment = 0.0
    elif rain_prob >= 35 or (51 <= wcode <= 55):
        severity = "light"
        if suitability == "indoor":
            adjustment = 0.05
        elif suitability == "outdoor":
            adjustment = -0.08
        else:
            adjustment = 0.0
    else:
        severity = "clear"
        adjustment = 0.10 if suitability == "outdoor" else 0.0

    return {
        "adjustment": round(adjustment, 3),
        "severity": severity,
        "indoor_outdoor": suitability,
    }
