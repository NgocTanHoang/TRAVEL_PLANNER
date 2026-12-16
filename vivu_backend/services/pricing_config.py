"""Dedicated fallback rate tables, Decimal-safe VND formatting, and canonical provenance helpers."""
from __future__ import annotations

from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any, Dict, Optional

CANONICAL_PRICE_SOURCES = frozenset({"verified", "live", "estimated", "unknown"})
CANONICAL_DISTANCE_SOURCES = frozenset({"road_api", "haversine_estimated"})

LOCAL_TRANSPORT_RATES_VND_PER_KM: Dict[str, Any] = {
    "personal_car": {"rate_vnd_per_km": 2500, "label": "Ô tô cá nhân (xăng)"},
    "pax_1_2": {"rate_vnd_per_km": 5000, "label": "Xe máy / xăng"},
    "pax_3_4": {"rate_vnd_per_km": 15000, "label": "Taxi / Grab 4 chỗ"},
    "pax_5_plus": {"rate_vnd_per_km": 12000, "label": "Xe 7 chỗ"},
}

INTERCITY_PERSONAL_CAR_RATES: Dict[str, int] = {
    "fuel_vnd_per_km": 2500,
    "toll_vnd_per_km": 1500,
    "toll_min_one_way_km": 50,
}

DINING_COST_PER_DAY_VND: Dict[str, int] = {
    "budget": 200000,
    "standard": 400000,
    "luxury": 800000,
    "adventure": 300000,
    "cultural": 350000,
    "gastronomy": 600000,
    "eco": 250000,
    "wellness": 500000,
    "family": 350000,
    "romantic": 700000,
    "slow": 300000,
    "digital_nomad": 300000,
    "shop_leisure": 450000,
    "photography": 350000,
    "religious": 200000,
    "festival": 400000,
    "extreme": 300000,
}

DEFAULT_ENTRANCE_FEE_ESTIMATE_VND = 50000
CHILD_DINING_RATIO = 0.6
CHILD_ENTRANCE_RATIO = 0.5


def estimate_personal_car_roundtrip_vnd(one_way_distance_km: float) -> Dict[str, int]:
    """Estimate roundtrip fuel + expressway toll cost in VND for personal car travel."""
    dist = max(0.0, float(one_way_distance_km or 0.0))
    if dist <= 0.0:
        return {"fuel_vnd": 0, "toll_vnd": 0, "total_vnd": 0}
    roundtrip_km = dist * 2.0
    fuel_vnd = to_vnd_int(roundtrip_km * INTERCITY_PERSONAL_CAR_RATES["fuel_vnd_per_km"], default=0)
    toll_vnd = 0
    if dist >= INTERCITY_PERSONAL_CAR_RATES["toll_min_one_way_km"]:
        toll_vnd = to_vnd_int(roundtrip_km * INTERCITY_PERSONAL_CAR_RATES["toll_vnd_per_km"], default=0)
    return {
        "fuel_vnd": fuel_vnd,
        "toll_vnd": toll_vnd,
        "total_vnd": fuel_vnd + toll_vnd,
    }


def to_vnd_int(value: Any, default: int = 0) -> int:
    """Convert any numeric/string value to an exact integer VND using Decimal ROUND_HALF_UP."""
    if value is None or value == "":
        return default
    try:
        cleaned = str(value).strip().replace(",", "").replace(" ", "")
        dec = Decimal(cleaned)
        return int(dec.quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    except (InvalidOperation, ValueError, TypeError):
        return default


def to_vnd_int_or_none(value: Any) -> Optional[int]:
    """Convert numeric value to integer VND or preserve None when price is unknown."""
    if value is None or value == "":
        return None
    try:
        cleaned = str(value).strip().replace(",", "").replace(" ", "")
        dec = Decimal(cleaned)
        return int(dec.quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    except (InvalidOperation, ValueError, TypeError):
        return None


def format_vnd(amount: Any, unknown_label: str = "Chưa rõ giá") -> str:
    """Format integer VND cleanly with dot thousands separator and zero float artifacts."""
    if amount is None or amount == "":
        return unknown_label
    val = to_vnd_int(amount, default=0)
    return f"{val:,}".replace(",", ".") + " ₫"


def normalize_price_source(raw_source: Optional[str]) -> str:
    """Map provider/internal price source into canonical verified | live | estimated | unknown."""
    token = str(raw_source or "").strip().lower()
    if not token or token in {"unknown", "none", "null", "n/a"}:
        return "unknown"
    if token in {"verified", "verified_free", "database", "db", "manual", "official"}:
        return "verified"
    if token in {"live", "serpapi", "amadeus", "api", "realtime"}:
        return "live"
    return "estimated"


def normalize_distance_source(raw_source: Optional[str]) -> str:
    """Map routing provider source into canonical road_api | haversine_estimated."""
    token = str(raw_source or "").strip().lower()
    if token in {"road_api", "osrm", "ors", "vietmap", "google_directions"}:
        return "road_api"
    return "haversine_estimated"
