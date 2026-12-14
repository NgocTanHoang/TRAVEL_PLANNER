"""Transparent Vi Vu Recommendation Score (0-100) & Data Completeness Q/Tiering."""
from __future__ import annotations

import json
from typing import Any, Dict, Optional

RECOMMENDATION_LABEL = "Độ phù hợp đề xuất"

_TEMPLATE_MARKERS = (
    "là địa danh nổi tiếng tại",
    "là nhà hàng tại",
    "là khách sạn tại",
)


def _parse_meta(raw: Any) -> Dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    if not raw or not str(raw).strip():
        return {}
    try:
        parsed = json.loads(str(raw))
        return parsed if isinstance(parsed, dict) else {}
    except (json.JSONDecodeError, TypeError, ValueError):
        return {}


def _get_field(poi: Any, *keys: str, default: Any = None) -> Any:
    if isinstance(poi, dict):
        for k in keys:
            val = poi.get(k)
            if val not in (None, ""):
                return val
        return default
    for k in keys:
        val = getattr(poi, k, None)
        if val not in (None, ""):
            return val
    return default


def is_rich_description(text: Optional[str]) -> bool:
    if not text or not str(text).strip():
        return False
    low = str(text).strip().lower()
    if len(low) < 20:
        return False
    return not any(marker in low for marker in _TEMPLATE_MARKERS)


def compute_data_completeness_q(poi: Any) -> float:
    """Compute Vi Vu Data Quality Score Q (0-100) from verified field completeness."""
    name = _get_field(poi, "name", "tenDiaDiem", default="")
    lat = _get_field(poi, "lat", "viDo")
    lng = _get_field(poi, "lng", "lon", "kinhDo")
    has_coords = False
    try:
        if lat is not None and lng is not None:
            flat, flng = float(lat), float(lng)
            has_coords = (8.0 <= flat <= 24.0) and (102.0 <= flng <= 110.5)
    except (TypeError, ValueError):
        has_coords = False

    score = 20 if (name and has_coords) else (10 if name else 0)
    if _get_field(poi, "address", "diaChi"):
        score += 20
    cat = str(_get_field(poi, "category_code", "loaiDiaDiem", "category", default="khac")).strip().lower()
    if cat and cat != "khac":
        score += 15
    if _get_field(poi, "website"):
        score += 20
    if _get_field(poi, "phone", "dienThoai"):
        score += 15
    desc = _get_field(poi, "description", "moTa", default="")
    if is_rich_description(desc):
        score += 10
    return float(min(score, 100))


def assign_data_tier(quality_score: float, category: str = "khac") -> int:
    """
    Tier 1 (75-100): High completeness -> RAG & Top Recommendations.
    Tier 2 (50-74): Valid tourism category + address -> Itinerary Planner.
    Tier 3 (<50): Basic map search POI -> Explore Map.
    """
    cat = (category or "khac").strip().lower()
    if quality_score >= 75 and cat in ("dia_danh", "nha_hang", "khach_san", "giai_tri"):
        return 1
    if quality_score >= 50 and cat != "khac":
        return 2
    return 3


def compute_freshness_f(dac_diem_or_meta: Any) -> float:
    """Compute data freshness score F (0-100) from provenance timestamps."""
    meta = _parse_meta(dac_diem_or_meta)
    if not meta:
        return 60.0

    if meta.get("jsonld_crawled_at"):
        return 95.0
    open_enr = meta.get("open_enrichment")
    if isinstance(open_enr, dict) and open_enr.get("enriched_at"):
        return 92.0
    last_verified = str(meta.get("last_verified_at") or "").strip()
    if last_verified.startswith(("2025", "2026", "2027")):
        return 90.0
    if meta.get("description_source") in ("wikipedia", "official_website_jsonld"):
        return 85.0
    return 60.0


def _clamp100(val: float) -> float:
    return max(0.0, min(100.0, float(val)))


def compute_recommendation_score(
    *,
    relevance_r: float,
    completeness_q: float,
    preference_p: float = 50.0,
    accessibility_a: float = 70.0,
    freshness_f: float = 60.0,
    category: str = "khac",
) -> Dict[str, Any]:
    """
    Compute transparent Vi Vu Recommendation Score (0-100):
    S = 0.30*R + 0.25*Q + 0.20*P + 0.15*A + 0.10*F
    """
    r = _clamp100(relevance_r)
    q = _clamp100(completeness_q)
    p = _clamp100(preference_p)
    a = _clamp100(accessibility_a)
    f = _clamp100(freshness_f)
    score = _clamp100(0.30 * r + 0.25 * q + 0.20 * p + 0.15 * a + 0.10 * f)
    tier = assign_data_tier(q, category)
    return {
        "score": round(score, 1),
        "label": RECOMMENDATION_LABEL,
        "tier": tier,
        "quality_score": round(q, 1),
        "components": {
            "R": round(r, 1),
            "Q": round(q, 1),
            "P": round(p, 1),
            "A": round(a, 1),
            "F": round(f, 1),
        },
    }
