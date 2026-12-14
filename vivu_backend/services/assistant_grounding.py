"""
Retrieve-First, Candidate-Set ID Verification & SQLite ID Hydration for Vivu AI (/assistant).

Prevents POI hallucination by:
1. Extracting structured query constraints (province, destination, category, max_price_vnd, radius_km)
   into a Pydantic schema before retrieval.
2. Retrieving active POIs via HybridSearchService.
3. Short-circuiting zero-result queries without invoking the LLM.
4. Validating LLM structured outputs (`reply_text` + `selected_place_ids`) via Pydantic,
   intersecting `selected_place_ids` against retrieved candidate IDs, and computing real
   `poi_grounding_rate = valid_candidate_ids / total_llm_proposed_ids`.
5. Hydrating all frontend card fields (`name`, `address`, `lat`, `lng`, `estimated_cost_vnd`, `image`)
   directly from SQLite `DIADIEM`.
"""

from __future__ import annotations

import concurrent.futures
import json
import re
from typing import Any, Callable, Dict, List, Optional, Set, TypeVar

from django.conf import settings
from pydantic import BaseModel, Field, StrictInt, ValidationError

from services.admin_normalization import (
    HISTORICAL_TO_CANONICAL,
    UNITS_BY_CODE,
    fold_vi,
    resolve_province_name,
    resolve_tourism_destination,
)

T = TypeVar("T")

ASSISTANT_MAX_ITERATIONS = 3

_SORTED_PROVINCE_KEYS: tuple[str, ...] = tuple(
    sorted(
        (k for k in HISTORICAL_TO_CANONICAL.keys() if len(k) >= 3),
        key=len,
        reverse=True,
    )
)

CATEGORY_KEYWORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("khach_san", ("khách sạn", "khach san", "hotel", "homestay", "resort", "nhà nghỉ", "nha nghi", "lưu trú", "luu tru")),
    ("nha_hang", ("nhà hàng", "nha hang", "quán ăn", "quan an", "ẩm thực", "am thuc", "đặc sản", "dac san", "hải sản", "hai san", "cà phê", "ca phe", "cafe", "coffee", "ăn uống", "an uong", "bún", "phở", "cơm")),
    ("mua_sam", ("mua sắm", "mua sam", "chợ", "cho dem", "trung tâm thương mại", "shopping", "mall")),
    ("giai_tri", ("giải trí", "giai tri", "vui chơi", "vui choi", "công viên giải trí", "bar", "pub", "club", "karaoke")),
    ("dia_diem", ("địa điểm", "dia diem", "tham quan", "thăm quan", "du lịch", "du lich", "bảo tàng", "bao tang", "di tích", "di tich", "chùa", "chua", "thác", "thac", "biển", "bien", "núi", "nui", "vườn quốc gia")),
)

_PRICE_MILLION_RE = re.compile(
    r"(?:dưới|duoi|tối đa|toi da|<=|không quá|khong qua|tầm|tam|khoảng|khoang)?\s*"
    r"(\d+(?:[.,]\d+)?)\s*(?:triệu|trieu|tr|củ|cu)\b",
    re.IGNORECASE,
)
_PRICE_THOUSAND_RE = re.compile(
    r"(?:dưới|duoi|tối đa|toi da|<=|không quá|khong qua|tầm|tam|khoảng|khoang)?\s*"
    r"(\d+(?:[.,]\d+)?)\s*(?:k|nghìn|nghin|ngàn|ngan)\b",
    re.IGNORECASE,
)
_PRICE_VND_RE = re.compile(
    r"(?:dưới|duoi|tối đa|toi da|<=|không quá|khong qua)?\s*"
    r"(\d{1,3}(?:[.,]\d{3})+)\s*(?:đ|vnd|vnđ|dong)?\b",
    re.IGNORECASE,
)
_RADIUS_RE = re.compile(
    r"(?:bán kính|ban kinh|trong vòng|trong vong|cách|cach|gần|gan)\s*(\d+(?:[.,]\d+)?)\s*km\b",
    re.IGNORECASE,
)


class AssistantQueryConstraints(BaseModel):
    """Structured constraints extracted prior to retrieval."""

    province: Optional[str] = None
    destination: Optional[str] = None
    category: Optional[str] = None
    max_price_vnd: Optional[int] = None
    radius_km: Optional[float] = None
    clean_query: str = ""


class GroundedAssistantResponse(BaseModel):
    """Strict Pydantic schema expected from grounded LLM selection."""

    reply_text: str = Field(..., min_length=1)
    selected_place_ids: List[StrictInt] = Field(..., strict=True)


def _extract_category(text: str) -> Optional[str]:
    lowered = text.lower()
    for canonical_category, keywords in CATEGORY_KEYWORDS:
        if any(kw in lowered for kw in keywords):
            return canonical_category
    return None


def _extract_max_price_vnd(text: str) -> Optional[int]:
    lowered = text.lower()
    if any(tok in lowered for tok in ("miễn phí", "mien phi", "free", "0 đồng", "0đ")):
        return 0
    match = _PRICE_MILLION_RE.search(lowered)
    if match:
        return int(float(match.group(1).replace(",", ".")) * 1_000_000)
    match = _PRICE_THOUSAND_RE.search(lowered)
    if match:
        return int(float(match.group(1).replace(",", ".")) * 1_000)
    match = _PRICE_VND_RE.search(lowered)
    if match:
        digits = match.group(1).replace(".", "").replace(",", "")
        if digits.isdigit():
            return int(digits)
    return None


def _extract_radius_km(text: str) -> Optional[float]:
    match = _RADIUS_RE.search(text.lower())
    if match:
        return float(match.group(1).replace(",", "."))
    return None


def _extract_province_from_text(text: str) -> Optional[str]:
    direct = resolve_province_name(text)
    if direct is not None:
        return direct[0].official_name
    folded = fold_vi(text)
    if not folded:
        return None
    for key in _SORTED_PROVINCE_KEYS:
        if re.search(rf"(?<!\w){re.escape(key)}(?!\w)", folded):
            code = HISTORICAL_TO_CANONICAL[key][0]
            return UNITS_BY_CODE[code].official_name
    return None


def extract_query_constraints(
    message: str,
    explicit_destination: Optional[str] = None,
) -> AssistantQueryConstraints:
    """Extract province, tourism destination, category, budget, and radius before retrieval."""
    raw_message = (message or "").strip()
    dest_str = (explicit_destination or "").strip() or None

    destination: Optional[str] = None
    province: Optional[str] = None

    if dest_str:
        dest_hit = resolve_tourism_destination(dest_str)
        if dest_hit is not None:
            destination = dest_hit.display_name
            province = UNITS_BY_CODE[dest_hit.current_province_code].official_name
        else:
            prov_hit = resolve_province_name(dest_str)
            province = prov_hit[0].official_name if prov_hit else dest_str

    if not destination:
        msg_dest = resolve_tourism_destination(raw_message)
        if msg_dest is not None:
            destination = msg_dest.display_name
            if not province:
                province = UNITS_BY_CODE[msg_dest.current_province_code].official_name

    if not province and raw_message:
        province = _extract_province_from_text(raw_message)

    return AssistantQueryConstraints(
        province=province,
        destination=destination,
        category=_extract_category(raw_message),
        max_price_vnd=_extract_max_price_vnd(raw_message),
        radius_km=_extract_radius_km(raw_message),
        clean_query=raw_message,
    )


def _radius_center(constraints: AssistantQueryConstraints):
    from apps.places.models import TinhThanh

    destination = resolve_tourism_destination(constraints.destination)
    if destination is not None:
        return destination.center
    if constraints.province:
        return (
            TinhThanh.objects.filter(
                tenTinhThanh__iexact=constraints.province, viDo__isnull=False, kinhDo__isnull=False
            ).values_list("viDo", "kinhDo").first()
        )
    return None


def clean_duplicate_address_prefix(name: str, address: str) -> str:
    """Strip a leading '<tenDiaDiem>, ' prefix when address repeats the place name."""
    clean_name = (name or "").strip()
    clean_addr = (address or "").strip()
    if not clean_name or not clean_addr:
        return clean_addr
    prefix = f"{clean_name},"
    if clean_addr.lower().startswith(prefix.lower()):
        stripped = clean_addr[len(prefix):].strip()
        if stripped:
            return stripped
    return clean_addr


def resolve_price_semantics(
    category: str,
    gia_ve: Any,
    dac_diem: Any,
) -> tuple[Optional[int], str]:
    """
    Distinguish explicit free attractions from unpriced OSM POIs (NULL or <= 0).
    Never return 'Ước tính 0 ₫' for unknown prices.
    """
    meta: Dict[str, Any] = {}
    if isinstance(dac_diem, dict):
        meta = dac_diem
    elif isinstance(dac_diem, str) and dac_diem.strip().startswith("{"):
        try:
            parsed = json.loads(dac_diem)
            if isinstance(parsed, dict):
                meta = parsed
        except (json.JSONDecodeError, TypeError):
            try:
                import ast
                parsed = ast.literal_eval(dac_diem.strip())
                if isinstance(parsed, dict):
                    meta = parsed
            except (ValueError, SyntaxError):
                meta = {}

    free_categories = {"dia_diem", "dia_danh"}
    cat_norm = (category or "").strip().lower()
    raw_meta_cost = meta.get("estimated_cost_vnd")

    if meta.get("is_free") is True or (cat_norm in free_categories and raw_meta_cost == 0):
        return 0, "Miễn phí"

    cost: Optional[int] = None
    if raw_meta_cost is not None:
        try:
            val = int(float(raw_meta_cost))
            if val > 0:
                cost = val
        except (TypeError, ValueError):
            cost = None

    if cost is None and gia_ve is not None:
        try:
            val = int(float(gia_ve))
            if val > 0:
                cost = val
        except (TypeError, ValueError):
            cost = None

    if cost is not None and cost > 0:
        return cost, f"Ước tính {cost:,} ₫".replace(",", ".")

    return None, "Chưa có thông tin giá"


def retrieve_grounded_candidates(
    query: str,
    constraints: AssistantQueryConstraints,
    limit: int = 8,
) -> List[Dict[str, Any]]:
    """Retrieve active POIs from HybridSearchService using extracted constraints."""
    from services.hybrid_search import get_hybrid_search_service

    effective_location = constraints.destination or constraints.province
    center = _radius_center(constraints) if constraints.radius_km is not None else None
    if constraints.radius_km is not None and center is None:
        return []
    hits = get_hybrid_search_service().search(
        query=query,
        province=effective_location,
        category=constraints.category,
        max_price_vnd=constraints.max_price_vnd,
        radius_km=constraints.radius_km,
        **(dict(lat=center[0], lng=center[1]) if center else {}),
        top_k=limit,
        force_mode="hybrid_rerank",
        skip_rerank=True,
    )
    items = [
        {
            "place_id": int(hit.place_id),
            "name": hit.name,
            "address": clean_duplicate_address_prefix(hit.name, hit.address or ""),
            "city": hit.province,
            "category": hit.category_code,
            "description": hit.description or "",
            "rating": hit.rating,
            "price": hit.price if (hit.price is not None and float(hit.price) > 0) else None,
            "retrieval_mode": hit.retrieval_mode,
            "match_reason": hit.match_reason,
            "rerank_score": hit.rerank_score,
            "sources": hit.sources,
        }
        for hit in hits
    ]
    if constraints.max_price_vnd is not None and constraints.max_price_vnd > 0:
        items.sort(key=lambda item: 0 if (item["price"] is not None and 0 < item["price"] <= constraints.max_price_vnd) else 1)
    return items


def build_zero_result_response(
    query: str,
    constraints: AssistantQueryConstraints,
) -> str:
    """Return a helpful Vietnamese no-results response with relaxed-filter suggestions."""
    active_filters: List[str] = []
    if constraints.destination:
        active_filters.append(f"điểm đến **{constraints.destination}**")
    elif constraints.province:
        active_filters.append(f"tỉnh/thành **{constraints.province}**")
    if constraints.category:
        active_filters.append(f"loại hình **{constraints.category}**")
    if constraints.max_price_vnd is not None:
        active_filters.append(f"mức giá tối đa **{constraints.max_price_vnd:,} VNĐ**")
    if constraints.radius_km is not None:
        active_filters.append(f"bán kính **{constraints.radius_km:g} km**")

    filter_summary = ", ".join(active_filters) if active_filters else f"từ khóa \"{query}\""
    suggestions = [
        "Bỏ hoặc nới lỏng giới hạn ngân sách (nếu đang lọc giá).",
        "Mở rộng khu vực sang tỉnh/thành phố lân cận hoặc bỏ lọc loại hình cụ thể.",
        "Thử dùng tên địa danh phổ biến hơn (ví dụ: Hà Nội, Đà Nẵng, Phú Quốc, Đà Lạt).",
    ]
    bullet_lines = "\n".join(f"- {item}" for item in suggestions)
    return (
        f"Hiện chưa tìm thấy địa điểm phù hợp trong cơ sở dữ liệu với bộ lọc ({filter_summary}).\n\n"
        f"Bạn có thể thử điều chỉnh tìm kiếm theo gợi ý sau:\n{bullet_lines}"
    )


def _strip_json_fences(raw_text: str) -> str:
    cleaned = raw_text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    return cleaned.strip()


def parse_and_verify_llm_output(raw_output: Any, candidate_ids: Set[int]) -> Dict[str, Any]:
    """Accept only structured selections and verify them against this retrieval."""
    try:
        payload = raw_output
        if isinstance(payload, dict) and "reply_text" not in payload and "selected_place_ids" not in payload:
            payload = payload.get("response") or payload.get("message")
        if isinstance(payload, str):
            payload = json.loads(_strip_json_fences(payload.strip()))
        parsed = GroundedAssistantResponse.model_validate(payload)
    except (json.JSONDecodeError, ValidationError, TypeError):
        return {
            "ok": False, "reply_text": "", "verified_ids": [], "proposed_ids": [],
            "grounding_rate": None, "error": "malformed_json",
        }

    proposed_ids = parsed.selected_place_ids
    matching = [pid for pid in proposed_ids if pid in candidate_ids]
    return {
        "ok": not proposed_ids or bool(matching),
        "reply_text": parsed.reply_text,
        "verified_ids": list(dict.fromkeys(matching)),
        "proposed_ids": proposed_ids,
        "grounding_rate": len(matching) / len(proposed_ids) if proposed_ids else None,
        "error": "unverified_place_ids" if proposed_ids and not matching else None,
    }


def hydrate_places_from_sqlite(
    place_ids: List[int],
    candidate_meta_by_id: Optional[Dict[int, Dict[str, Any]]] = None,
) -> List[Dict[str, Any]]:
    """Hydrate canonical card fields directly from SQLite DIADIEM for verified place_ids."""
    if not place_ids:
        return []

    from apps.places.models import DiaDiem

    qs = (
        DiaDiem.objects.select_related("maTinhThanh")
        .prefetch_related("hinh_anhs")
        .filter(maDiaDiem__in=place_ids, trangThai="active")
    )
    by_id: Dict[int, DiaDiem] = {obj.maDiaDiem: obj for obj in qs}
    meta_map = candidate_meta_by_id or {}

    hydrated: List[Dict[str, Any]] = []
    for pid in place_ids:
        place = by_id.get(pid)
        if place is None:
            continue

        images = list(place.hinh_anhs.all())
        primary_img = next((img.urlHinhAnh for img in images if getattr(img, "laChinh", False) and img.urlHinhAnh), None)
        if not primary_img and images:
            primary_img = next((img.urlHinhAnh for img in images if img.urlHinhAnh), None)

        estimated_cost_vnd, price_display = resolve_price_semantics(
            place.loaiDiaDiem or "",
            place.giaVe,
            place.dacDiem,
        )

        rating = float(place.danhGiaTrungBinh or 0.0)
        cand_meta = meta_map.get(pid, {})

        hydrated.append(
            {
                "place_id": place.maDiaDiem,
                "name": place.tenDiaDiem,
                "description": place.moTa or "",
                "address": clean_duplicate_address_prefix(place.tenDiaDiem, place.diaChi or ""),
                "city": place.maTinhThanh.tenTinhThanh if place.maTinhThanh else "",
                "category": place.loaiDiaDiem or "",
                "lat": float(place.viDo) if place.viDo is not None else None,
                "lng": float(place.kinhDo) if place.kinhDo is not None else None,
                "estimated_cost_vnd": estimated_cost_vnd,
                "price_display": price_display,
                "image": primary_img or "",
                "rating": rating,
                "rating_display": f"{rating:.1f}/5" if rating > 0 else "Chưa có đánh giá",
                "retrieval_mode": cand_meta.get("retrieval_mode", "hybrid_rerank"),
                "match_reason": cand_meta.get("match_reason", ""),
                "sources": cand_meta.get("sources", []),
            }
        )

    return hydrated


def run_with_timeout(
    fn: Callable[..., T],
    *args: Any,
    timeout_seconds: float = 5,
    **kwargs: Any,
) -> T:
    """Execute a blocking LLM/tool call with a hard timeout (<= 5s)."""
    return run_llm_with_timeout(fn, *args, timeout_seconds=min(timeout_seconds, settings.TOOL_TIMEOUT_SECONDS), **kwargs)


def run_llm_with_timeout(fn: Callable[..., T], *args: Any, timeout_seconds: float, **kwargs: Any) -> T:
    """Bound the caller wait without waiting for a timed-out provider thread."""
    executor = concurrent.futures.ThreadPoolExecutor(max_workers=1)
    future = executor.submit(fn, *args, **kwargs)
    try:
        return future.result(timeout=timeout_seconds)
    finally:
        executor.shutdown(wait=False, cancel_futures=True)
