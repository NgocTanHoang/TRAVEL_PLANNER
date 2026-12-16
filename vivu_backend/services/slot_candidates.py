"""Nationwide 3-Tier Context-Aware Slot Candidates Service."""
from __future__ import annotations

import logging
import math
import re
from typing import Any, Dict, List, Optional, Sequence, Tuple

from django.db.models import Q

from agents.utils.spatial_routing import haversine_km
from apps.places.models import DiaDiem, HinhAnhDiaDiem, TinhThanh
from services.admin_normalization import resolve_province_name, validate_coordinates
from services.poi_eligibility import assess_poi_eligibility
from services.pricing_config import format_vnd, to_vnd_int, to_vnd_int_or_none
from services.search_quota_guard import get_search_quota_guard, normalize_search_cache_text

logger = logging.getLogger(__name__)

SLOT_TYPE_TO_CATEGORIES: Dict[str, List[str]] = {
    "hotel_checkin": ["khach_san"],
    "meal": ["nha_hang"],
    "cafe": ["nha_hang"],
    "attraction": ["dia_danh", "giai_tri"],
    "shopping": ["mua_sam"],
}

ADAPTIVE_RADII_KM: Tuple[int, ...] = (5, 15, 25)
TARGET_MIN_ELIGIBLE = 6
LAZY_EXTERNAL_THRESHOLD = 3


def _valid_lat_lon(lat: Any, lon: Any) -> Optional[Tuple[float, float]]:
    ok, _ = validate_coordinates(lat, lon)
    if not ok:
        return None
    return float(lat), float(lon)


def _resolve_tinh_thanh_row(area_name: str) -> Optional[TinhThanh]:
    resolved = resolve_province_name(area_name)
    if not resolved:
        return None
    unit = resolved[0]
    for cand_name in (unit.official_name, unit.short_name):
        if not cand_name:
            continue
        row = TinhThanh.objects.filter(tenTinhThanh__iexact=cand_name).first()
        if row is not None:
            return row
    return TinhThanh.objects.filter(tenTinhThanh__icontains=unit.short_name).first()


def _parse_coords(raw: Any) -> Optional[Tuple[float, float]]:
    if isinstance(raw, (list, tuple)) and len(raw) >= 2:
        return _valid_lat_lon(raw[0], raw[1])
    if isinstance(raw, dict):
        lat = raw.get("lat") if raw.get("lat") is not None else raw.get("latitude")
        lon = raw.get("lng") if raw.get("lng") is not None else raw.get("lon")
        if lon is None:
            lon = raw.get("longitude")
        return _valid_lat_lon(lat, lon)
    return None


def _resolve_anchor_coords(
    slot_context: Dict[str, Any],
    area_name: str,
) -> Optional[Tuple[float, float]]:
    for key in ("anchor_coords", "prev_stop_coords", "next_stop_coords"):
        pt = _parse_coords(slot_context.get(key))
        if pt is not None:
            return pt
    if area_name:
        prov_row = _resolve_tinh_thanh_row(area_name)
        if prov_row is not None:
            pt = _valid_lat_lon(prov_row.viDo, prov_row.kinhDo)
            if pt is not None:
                return pt
        poi_row = (
            DiaDiem.objects.filter(
                trangThai="active",
                viDo__isnull=False,
                kinhDo__isnull=False,
            )
            .filter(Q(tenDiaDiem__icontains=area_name) | Q(diaChi__icontains=area_name))
            .values("viDo", "kinhDo")
            .first()
        )
        if poi_row:
            pt = _valid_lat_lon(poi_row["viDo"], poi_row["kinhDo"])
            if pt is not None:
                return pt
    return None


def _bbox_for_radius(lat: float, lon: float, radius_km: float) -> Tuple[float, float, float, float]:
    lat_delta = radius_km / 111.0
    cos_lat = max(0.2, abs(math.cos(math.radians(lat))))
    lon_delta = radius_km / (111.0 * cos_lat)
    return lat - lat_delta, lat + lat_delta, lon - lon_delta, lon + lon_delta


def _poi_to_dict(poi: DiaDiem) -> Dict[str, Any]:
    return {
        "maDiaDiem": poi.maDiaDiem,
        "place_id": str(poi.maDiaDiem),
        "tenDiaDiem": poi.tenDiaDiem,
        "name": poi.tenDiaDiem,
        "loaiDiaDiem": poi.loaiDiaDiem,
        "category": poi.loaiDiaDiem,
        "diaChi": poi.diaChi or "",
        "address": poi.diaChi or "",
        "viDo": float(poi.viDo) if poi.viDo is not None else None,
        "kinhDo": float(poi.kinhDo) if poi.kinhDo is not None else None,
        "moTa": poi.moTa or "",
        "description": poi.moTa or "",
        "giaVe": poi.giaVe,
        "gioMoCua": poi.gioMoCua or "",
        "gioDongCua": poi.gioDongCua or "",
        "danhGiaTrungBinh": float(poi.danhGiaTrungBinh) if poi.danhGiaTrungBinh is not None else None,
        "soLuotDanhGia": int(poi.soLuotDanhGia or 0),
        "dacDiem": poi.dacDiem or "",
        "tienNghi": poi.tienNghi or "",
    }


def _collect_local_tier1(
    *,
    slot_type: str,
    categories: List[str],
    anchor: Optional[Tuple[float, float]],
    area_name: str,
    exclude_ids: set[int],
    limit: int,
) -> Tuple[List[Dict[str, Any]], int]:
    """Tier 1 adaptive radius search (5 -> 15 -> 25 km + area/province fallback) with zero quota cost."""
    elig_slot_type = "meal" if slot_type in {"meal", "cafe"} else "activity"
    seen_pks: set[int] = set(exclude_ids)
    collected: List[Dict[str, Any]] = []
    radius_used_km = ADAPTIVE_RADII_KM[0]

    base_qs = DiaDiem.objects.filter(
        trangThai="active",
        loaiDiaDiem__in=categories,
        viDo__isnull=False,
        kinhDo__isnull=False,
    )

    if anchor is not None:
        a_lat, a_lon = anchor
        for r_km in ADAPTIVE_RADII_KM:
            radius_used_km = r_km
            min_lat, max_lat, min_lon, max_lon = _bbox_for_radius(a_lat, a_lon, r_km)
            rows = (
                base_qs.filter(
                    viDo__gte=min_lat,
                    viDo__lte=max_lat,
                    kinhDo__gte=min_lon,
                    kinhDo__lte=max_lon,
                )
                .exclude(pk__in=seen_pks)
                .order_by("-danhGiaTrungBinh", "-soLuotDanhGia")[: max(80, limit * 12)]
            )
            for poi in rows:
                if poi.pk in seen_pks:
                    continue
                pt = _valid_lat_lon(poi.viDo, poi.kinhDo)
                if pt is None:
                    continue
                dist = haversine_km(anchor, pt)
                if dist > r_km:
                    continue
                poi_dict = _poi_to_dict(poi)
                elig = assess_poi_eligibility(poi_dict, slot_type=elig_slot_type)
                if not elig.get("is_eligible_for_slot", True):
                    continue
                seen_pks.add(poi.pk)
                poi_dict["_distance_km"] = dist
                poi_dict["_eligibility"] = elig
                collected.append(poi_dict)
            if len(collected) >= max(TARGET_MIN_ELIGIBLE, limit):
                break

    # Area/province fallback if adaptive radius still returned fewer than TARGET_MIN_ELIGIBLE
    if len(collected) < max(TARGET_MIN_ELIGIBLE, limit) and area_name:
        prov_row = _resolve_tinh_thanh_row(area_name)
        fallback_qs = base_qs.exclude(pk__in=seen_pks)
        if prov_row is not None:
            area_rows = fallback_qs.filter(
                Q(diaChi__icontains=area_name) | Q(tenDiaDiem__icontains=area_name)
            ).order_by("-danhGiaTrungBinh", "-soLuotDanhGia")[:40]
            rows_list = list(area_rows)
            if len(rows_list) < TARGET_MIN_ELIGIBLE:
                prov_rows = fallback_qs.filter(maTinhThanh_id=prov_row.pk).order_by(
                    "-danhGiaTrungBinh", "-soLuotDanhGia"
                )[:40]
                rows_list.extend(list(prov_rows))
        else:
            rows_list = list(
                fallback_qs.filter(
                    Q(diaChi__icontains=area_name) | Q(tenDiaDiem__icontains=area_name)
                ).order_by("-danhGiaTrungBinh", "-soLuotDanhGia")[:50]
            )

        for poi in rows_list:
            if poi.pk in seen_pks:
                continue
            pt = _valid_lat_lon(poi.viDo, poi.kinhDo)
            if pt is None:
                continue
            poi_dict = _poi_to_dict(poi)
            elig = assess_poi_eligibility(poi_dict, slot_type=elig_slot_type)
            if not elig.get("is_eligible_for_slot", True):
                continue
            seen_pks.add(poi.pk)
            poi_dict["_distance_km"] = haversine_km(anchor, pt) if anchor else None
            poi_dict["_eligibility"] = elig
            collected.append(poi_dict)

    return collected, radius_used_km


def _compute_detour_km(
    cand_pt: Optional[Tuple[float, float]],
    prev_pt: Optional[Tuple[float, float]],
    next_pt: Optional[Tuple[float, float]],
    anchor_pt: Optional[Tuple[float, float]],
) -> Optional[float]:
    if cand_pt is None:
        return None
    if prev_pt is not None and next_pt is not None:
        direct = haversine_km(prev_pt, next_pt)
        via = haversine_km(prev_pt, cand_pt) + haversine_km(cand_pt, next_pt)
        return round(max(0.0, via - direct), 2)
    ref = prev_pt or next_pt or anchor_pt
    if ref is not None:
        return round(haversine_km(ref, cand_pt), 2)
    return None


def _score_and_format_local(
    candidates: List[Dict[str, Any]],
    *,
    slot_type: str,
    slot_context: Dict[str, Any],
    limit: int,
) -> List[Dict[str, Any]]:
    if not candidates:
        return []

    anchor_pt = _parse_coords(slot_context.get("anchor_coords"))
    prev_pt = _parse_coords(slot_context.get("prev_stop_coords"))
    next_pt = _parse_coords(slot_context.get("next_stop_coords"))
    budget_vnd = to_vnd_int(slot_context.get("allocated_budget_vnd"), default=0)
    party = slot_context.get("party") if isinstance(slot_context.get("party"), dict) else {}
    required_traits = [str(t).strip() for t in (slot_context.get("required_traits") or []) if str(t).strip()]

    trait_tokens = [normalize_search_cache_text(t) for t in required_traits if normalize_search_cache_text(t)]
    if int(party.get("children") or 0) > 0:
        trait_tokens.extend(["gia dinh", "tre em", "family"])
    if party.get("has_car"):
        trait_tokens.extend(["dau xe", "bai xe", "o to", "parking"])
    if slot_type == "cafe":
        trait_tokens.extend(["ca phe", "cafe", "coffee", "tra", "banh"])

    # Batch fetch primary images
    pks = [int(c["maDiaDiem"]) for c in candidates if str(c.get("maDiaDiem") or "").isdigit()]
    image_map: Dict[int, str] = {}
    if pks:
        for img in HinhAnhDiaDiem.objects.filter(maDiaDiem_id__in=pks).order_by("-laChinh", "maHinhAnh"):
            if img.maDiaDiem_id not in image_map and img.urlHinhAnh:
                image_map[img.maDiaDiem_id] = img.urlHinhAnh

    scored: List[Dict[str, Any]] = []
    for c in candidates:
        cand_pt = _valid_lat_lon(c.get("viDo"), c.get("kinhDo"))
        detour_km = _compute_detour_km(cand_pt, prev_pt, next_pt, anchor_pt)

        # 1. Detour score (0..1)
        if detour_km is None:
            detour_score = 0.5
        else:
            detour_score = max(0.0, 1.0 - (detour_km / 20.0))

        # 2. Budget & honest pricing
        price_val = to_vnd_int_or_none(c.get("giaVe"))
        if price_val is None:
            price_source = "unknown"
            price_display = "Chưa rõ giá"
            budget_score = 0.55
        elif price_val == 0:
            if slot_type in {"hotel_checkin", "meal", "cafe"}:
                price_source = "unknown"
                price_display = "Chưa rõ giá"
                budget_score = 0.55
            else:
                price_source = "verified"
                price_display = "Miễn phí"
                budget_score = 0.85
        else:
            price_source = "verified"
            price_display = format_vnd(price_val)
            if budget_vnd > 0:
                ratio_diff = abs(price_val - budget_vnd) / max(1, budget_vnd)
                if ratio_diff <= 0.25:
                    budget_score = 1.0
                else:
                    budget_score = max(0.15, 1.0 - ratio_diff * 0.6)
            else:
                budget_score = 0.75

        # 3. Party & trait fit
        text_norm = normalize_search_cache_text(
            f"{c.get('tenDiaDiem', '')} {c.get('moTa', '')} {c.get('dacDiem', '')} {c.get('tienNghi', '')}"
        )
        matched_tokens = [tok for tok in trait_tokens if tok and tok in text_norm]
        trait_score = min(1.0, len(matched_tokens) / max(1, min(3, len(trait_tokens)))) if trait_tokens else 0.5

        if slot_type == "cafe":
            is_cafe_match = any(k in text_norm for k in ("ca phe", "cafe", "coffee", "tra sua", "bakery", "tiem banh"))
            if is_cafe_match:
                trait_score = min(1.0, trait_score + 0.35)

        # 4. Rating signal
        rating = c.get("danhGiaTrungBinh")
        rating_score = (float(rating) / 5.0) if rating and float(rating) > 0 else 0.6

        total_score = round(
            0.38 * detour_score + 0.24 * budget_score + 0.24 * trait_score + 0.14 * rating_score,
            4,
        )

        badges: List[str] = []
        if detour_km is not None:
            if detour_km <= 2.5:
                badges.append(f"Đúng tuyến (+{detour_km:.1f} km)")
            else:
                badges.append(f"Cách tuyến +{detour_km:.1f} km")
        if budget_vnd > 0 and price_val is not None and price_val > 0:
            if abs(price_val - budget_vnd) / max(1, budget_vnd) <= 0.25:
                badges.append("Phù hợp ngân sách")
        if int(party.get("children") or 0) > 0 and any(k in text_norm for k in ("gia dinh", "tre em", "family")):
            badges.append("Phù hợp gia đình")
        if party.get("has_car") and any(k in text_norm for k in ("dau xe", "bai xe", "o to", "parking")):
            badges.append("Có chỗ đỗ ô tô")

        pid = int(c["maDiaDiem"])
        img_url = image_map.get(pid, "")
        if img_url:
            badges.append("Có ảnh thực tế")

        scored.append({
            "place_id": str(pid),
            "name": c["tenDiaDiem"],
            "address": c.get("diaChi") or "",
            "category": c.get("loaiDiaDiem") or "",
            "slot_type": slot_type,
            "lat": c.get("viDo"),
            "lng": c.get("kinhDo"),
            "detour_km": detour_km,
            "cost": price_val if price_val is not None else None,
            "price_source": price_source,
            "price_display": price_display,
            "rating": float(rating) if rating and float(rating) > 0 else None,
            "reviews_count": c.get("soLuotDanhGia") or 0,
            "description": (c.get("moTa") or "")[:220],
            "image_url": img_url,
            "fit_badges": badges[:3],
            "score": total_score,
            "source": "sqlite_db",
            "is_grounded_db": True,
        })

    scored.sort(key=lambda item: (-float(item["score"]), item["detour_km"] if item["detour_km"] is not None else 999.0))
    return scored[:limit]


def _lazy_external_enrichment(
    *,
    slot_type: str,
    area_name: str,
    slot_context: Dict[str, Any],
    limit: int = 4,
) -> Tuple[List[Dict[str, Any]], bool, str]:
    """Tier 3: Lazy external lookup guarded by SearchQuotaGuard (never writes to DiaDiem)."""
    guard = get_search_quota_guard()
    required_traits = [str(t).strip() for t in (slot_context.get("required_traits") or []) if str(t).strip()]
    party = slot_context.get("party") if isinstance(slot_context.get("party"), dict) else {}
    budget_vnd = to_vnd_int(slot_context.get("allocated_budget_vnd"), default=0)

    trait_str = " ".join(required_traits[:2])
    if int(party.get("children") or 0) > 0 and "gia đình" not in trait_str.lower():
        trait_str = f"{trait_str} phù hợp gia đình".strip()

    external_items: List[Dict[str, Any]] = []
    notice = ""

    if slot_type == "hotel_checkin":
        try:
            from tools.serpapi_tools import get_serpapi_tools

            serpapi = get_serpapi_tools()
            hotels = serpapi.search_hotels(
                destination=area_name or "Việt Nam",
                adults=max(1, int(party.get("adults") or 2)),
                max_results=limit,
            )
            for idx, h in enumerate(hotels or []):
                price_vnd = to_vnd_int_or_none(h.get("price_per_night_vnd") or h.get("price"))
                external_items.append({
                    "place_id": f"ext_hotel_{idx + 1}",
                    "name": h.get("name") or "Khách sạn đề xuất",
                    "address": h.get("address") or area_name,
                    "category": "khach_san",
                    "slot_type": "hotel_checkin",
                    "lat": h.get("lat") or h.get("latitude"),
                    "lng": h.get("lng") or h.get("longitude"),
                    "detour_km": None,
                    "cost": price_vnd,
                    "price_source": "live" if price_vnd else "unknown",
                    "price_display": format_vnd(price_vnd) if price_vnd else (f"Mục tiêu ~{format_vnd(budget_vnd)}" if budget_vnd > 0 else "Chưa rõ giá"),
                    "rating": h.get("rating"),
                    "reviews_count": h.get("reviews") or 0,
                    "description": (h.get("description") or "")[:200],
                    "image_url": h.get("thumbnail") or "",
                    "fit_badges": ["Nguồn trực tuyến · Tham khảo"],
                    "score": 0.45,
                    "source": "serpapi_hotels",
                    "is_grounded_db": False,
                    "url": h.get("link") or "",
                })
        except Exception as exc:
            logger.debug("Lazy SerpAPI hotel lookup failed: %s", exc)

        if not external_items:
            external_items, notice = _query_tavily_slots(
                query=f"khách sạn tốt tại {area_name} {trait_str}".strip(),
                area_name=area_name,
                slot_type=slot_type,
                budget_vnd=budget_vnd,
                limit=limit,
            )
    else:
        type_label = {
            "meal": "nhà hàng quán ăn ngon",
            "cafe": "quán cà phê đẹp yên tĩnh",
            "shopping": "chợ đặc sản mua sắm",
        }.get(slot_type, "địa điểm tham quan nổi bật")
        query = f"{type_label} tại {area_name} {trait_str}".strip()
        external_items, notice = _query_tavily_slots(
            query=query,
            area_name=area_name,
            slot_type=slot_type,
            budget_vnd=budget_vnd,
            limit=limit,
        )
        if not external_items:
            try:
                from tools.serpapi_tools import get_serpapi_tools

                web_hits = get_serpapi_tools().search_web(
                    query=query,
                    destination=area_name,
                    max_results=limit,
                    endpoint="/api/v1/itineraries/slot-candidates/",
                )
                for idx, item in enumerate(web_hits or []):
                    external_items.append({
                        "place_id": f"ext_serp_{idx + 1}",
                        "name": item.get("title") or item.get("name") or "Gợi ý trực tuyến",
                        "address": area_name,
                        "category": (SLOT_TYPE_TO_CATEGORIES.get(slot_type) or ["dia_danh"])[0],
                        "slot_type": slot_type,
                        "lat": None,
                        "lng": None,
                        "detour_km": None,
                        "cost": None,
                        "price_source": "unknown",
                        "price_display": f"Mục tiêu ~{format_vnd(budget_vnd)}" if budget_vnd > 0 else "Chưa rõ giá",
                        "rating": None,
                        "reviews_count": 0,
                        "description": (item.get("snippet") or item.get("content") or "")[:200],
                        "image_url": "",
                        "fit_badges": ["Nguồn trực tuyến · Tham khảo"],
                        "score": 0.4,
                        "source": "serpapi_web",
                        "is_grounded_db": False,
                        "url": item.get("url") or item.get("link") or "",
                    })
            except Exception as exc:
                logger.debug("Lazy SerpAPI web fallback failed: %s", exc)

    if not external_items and not notice:
        tav_ok, tav_reason = guard.can_consume("tavily", purpose="web_search")
        serp_ok, serp_reason = guard.can_consume("serpapi", purpose="web_search")
        if not tav_ok or not serp_ok or tav_reason in {"quota_exceeded", "blocked_in_tests"} or serp_reason in {"quota_exceeded", "blocked_in_tests"}:
            notice = "Đang hiển thị dữ liệu nội bộ Vi Vu"

    return external_items[:limit], bool(external_items), notice


def _query_tavily_slots(
    *,
    query: str,
    area_name: str,
    slot_type: str,
    budget_vnd: int,
    limit: int,
) -> Tuple[List[Dict[str, Any]], str]:
    try:
        from services.tavily_grounding import search_tavily_web

        hits = search_tavily_web(
            query=query,
            destination=area_name,
            max_results=min(4, limit),
            module="slot_candidates",
            endpoint="/api/v1/itineraries/slot-candidates/",
            allow_serpapi_fallback=False,
        )
    except Exception as exc:
        logger.debug("Lazy Tavily slot lookup failed: %s", exc)
        return [], ""

    out: List[Dict[str, Any]] = []
    for idx, hit in enumerate(hits or []):
        title = str(hit.get("title") or "").strip()
        if not title:
            continue
        out.append({
            "place_id": f"ext_tavily_{idx + 1}",
            "name": re.sub(r"\s*[-|–]\s*(Tripadvisor|Traveloka|Booking|Foody|Google).*$", "", title, flags=re.IGNORECASE).strip() or title,
            "address": area_name,
            "category": (SLOT_TYPE_TO_CATEGORIES.get(slot_type) or ["dia_danh"])[0],
            "slot_type": slot_type,
            "lat": None,
            "lng": None,
            "detour_km": None,
            "cost": None,
            "price_source": "unknown",
            "price_display": f"Mục tiêu ~{format_vnd(budget_vnd)}" if budget_vnd > 0 else "Chưa rõ giá",
            "rating": None,
            "reviews_count": 0,
            "description": str(hit.get("content") or "")[:200],
            "image_url": "",
            "fit_badges": ["Nguồn trực tuyến · Tham khảo"],
            "score": 0.42,
            "source": "tavily",
            "is_grounded_db": False,
            "url": hit.get("url") or "",
        })
    return out, ""


def find_slot_candidates(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Find ranked replacement candidates for an itinerary slot across Vietnam."""
    slot_id = str(payload.get("slot_id") or "").strip()
    slot_type = str(payload.get("slot_type") or "attraction").strip().lower()
    if slot_type not in {"hotel_checkin", "meal", "cafe", "attraction", "shopping"}:
        slot_type = "attraction"

    slot_context = payload.get("slot_context") if isinstance(payload.get("slot_context"), dict) else {}
    area_name = str(slot_context.get("area_name") or payload.get("area_name") or "").strip()
    categories = SLOT_TYPE_TO_CATEGORIES.get(slot_type, ["dia_danh", "giai_tri"])

    try:
        limit = max(1, min(12, int(payload.get("limit") or 8)))
    except (TypeError, ValueError):
        limit = 8

    exclude_ids: set[int] = set()
    raw_excludes: List[Any] = list(payload.get("exclude_place_ids") or [])
    if payload.get("current_place_id"):
        raw_excludes.append(payload.get("current_place_id"))
    for raw_id in raw_excludes:
        s = str(raw_id or "").strip()
        if s.isdigit():
            exclude_ids.add(int(s))

    anchor = _parse_coords(slot_context.get("anchor_coords"))
    if anchor is None:
        anchor = _resolve_anchor_coords(slot_context, area_name)

    local_raw, radius_used_km = _collect_local_tier1(
        slot_type=slot_type,
        categories=categories,
        anchor=anchor,
        area_name=area_name,
        exclude_ids=exclude_ids,
        limit=limit,
    )
    local_candidates = _score_and_format_local(
        local_raw,
        slot_type=slot_type,
        slot_context=slot_context,
        limit=limit,
    )

    force_external = bool(payload.get("force_external"))
    external_candidates: List[Dict[str, Any]] = []
    external_used = False
    notice = ""

    if len(local_candidates) < LAZY_EXTERNAL_THRESHOLD or force_external:
        ext_limit = max(1, min(4, limit - len(local_candidates) if not force_external else 4))
        external_candidates, external_used, notice = _lazy_external_enrichment(
            slot_type=slot_type,
            area_name=area_name,
            slot_context=slot_context,
            limit=ext_limit,
        )

    combined = (local_candidates + external_candidates)[:limit]
    if not notice and (len(local_candidates) < LAZY_EXTERNAL_THRESHOLD or force_external) and not external_used:
        notice = "Đang hiển thị dữ liệu nội bộ Vi Vu"

    return {
        "status": "success",
        "slot_id": slot_id,
        "slot_type": slot_type,
        "area_name": area_name,
        "radius_used_km": radius_used_km,
        "local_count": len(local_candidates),
        "external_used": external_used,
        "notice": notice,
        "candidates": combined,
    }
