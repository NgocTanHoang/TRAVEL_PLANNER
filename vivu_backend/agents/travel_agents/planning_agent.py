"""
Planning Agent - Agent lap ke hoach.

Chiu trach nhiem:
- Tao lich trinh hang ngay chi tiet.
- Dong goi ket qua cuoi cung theo structured output nghiem ngat.
- Su dung LLM voi Pydantic schema neu kha dung.
"""
import copy
import json
import logging
import math
import re
import asyncio
import os
import time
from asgiref.sync import sync_to_async
from django.conf import settings
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

from pydantic import ValidationError

from ..base_agent import BaseAgent
from ..state import CompactChunkEnrichmentOutput, FullTravelPlanOutput
from ..utils.spatial_routing import (
    cluster_items_by_coordinates,
    estimate_transport_profile,
    extract_coordinates,
    haversine_km,
    two_opt_route,
)
from tools.budget_tools import reconcile_post_planning_budget
from tools.planning_tools import (
    get_llm,
    get_llm_candidates,
    get_planning_tools,
    invoke_candidate_structured,
)
from utils.itinerary_formatter import generate_itinerary_description
from utils.location_resolver import normalize_location_text
from utils.semantic_place_classifier import understand_place_semantics

logger = logging.getLogger(__name__)


def _planning_llm_usage(candidate, prompt, output):
    # A coarse estimate of application prompt and returned JSON, excluding provider overhead.
    input_tokens = math.ceil(len(prompt.encode('utf-8')) / 4)
    output_tokens = math.ceil(len(output.model_dump_json().encode('utf-8')) / 4)
    cost = None
    try:
        rates = json.loads(os.getenv('PLANNING_LLM_USD_PER_MTOK', '{}'))
        price = rates.get(f"{candidate.get('name')}/{candidate.get('model')}")
        if price is not None:
            input_rate, output_rate = map(float, (price['input'], price['output']))
            if all(math.isfinite(rate) and rate >= 0 for rate in (input_rate, output_rate)):
                cost = round((input_tokens * input_rate + output_tokens * output_rate) / 1_000_000, 8)
    except (AttributeError, KeyError, TypeError, ValueError):
        logger.warning("Invalid PLANNING_LLM_USD_PER_MTOK; omitting cost estimate.")
    return {
        'unit': 'token', 'input_count': input_tokens, 'output_count': output_tokens,
        'total_count': input_tokens + output_tokens, 'estimated_cost_usd': cost,
    }


class PlanningAgent(BaseAgent):
    """Agent xu ly lap ke hoach va dong goi output cuoi cung."""

    def __init__(self):
        super().__init__(
            agent_name="planning_agent",
            description="Creates detailed daily itineraries with strict structured output",
        )
        self.planning_tools = get_planning_tools()

    async def execute(self, state: Dict[str, Any]) -> Dict[str, Any]:
        """
        Tao lich trinh day du va ep output theo FullTravelPlanOutput.

        Args:
            state: State dictionary chua thong tin tong hop tu cac agent truoc.

        Returns:
            Updated state voi:
                - itinerary: raw itinerary tu planning tools
                - itinerary_json: dict tuan thu FullTravelPlanOutput
                - itinerary_description: mo ta tong quan neu tao duoc
        """
        self.log_input(state)

        try:
            start_date = state.get("start_date")
            days = state.get("days", 1)
            destination = state.get("destination")
            hotels = state.get("hotels", [])
            restaurants = state.get("restaurants", [])
            activities = state.get("activities", [])

            if not start_date or not destination:
                state["planning_error"] = "Missing start_date or destination"
                return state

            if days < 1:
                state["planning_error"] = "Days must be at least 1"
                return state

            hard_max_days = int(getattr(settings, 'PLANNER_HARD_MAX_DAYS', 14))
            if days > hard_max_days:
                state["planning_error"] = (
                    f"Hệ thống hiện hỗ trợ tối đa {hard_max_days} ngày cho mỗi lịch trình để đảm bảo "
                    "chất lượng địa điểm và tốc độ xử lý."
                )
                return state

            try:
                datetime.strptime(start_date, "%Y-%m-%d")
            except ValueError:
                state["planning_error"] = (
                    f"Invalid date format: {start_date}. Expected YYYY-MM-DD"
                )
                return state

            travel_style = self._normalize_travel_style(state.get("travel_style", "standard"))
            selected_hotel = state.get("selected_hotel")

            enhanced_activities = self._enhance_activities(activities)
            daily_weather_hint = state.get("daily_weather") or (state.get("weather") or {}).get("daily_forecast")
            if isinstance(daily_weather_hint, list) and daily_weather_hint:
                enhanced_activities = self.rank_candidates_for_day_weather(
                    enhanced_activities,
                    daily_weather_hint[0],
                )

            itinerary = self.planning_tools.create_full_itinerary(
                start_date=start_date,
                days=days,
                destination=destination,
                hotels=hotels,
                restaurants=restaurants,
                activities=enhanced_activities,
                travel_style=travel_style,
                selected_hotel=selected_hotel,
            )
            itinerary, route_opt_metrics = self._optimize_raw_itinerary(itinerary, state)
            state["itinerary"] = itinerary
            state["route_optimization_metrics"] = route_opt_metrics

            state.setdefault("pre_planning_budget", copy.deepcopy(state.get("budget")))

            try:
                plan_output = await self._build_structured_output(state=state, itinerary=itinerary)
                itinerary_json = await sync_to_async(self._enrich_itinerary_slots, thread_sensitive=True)(
                    self._model_dump(plan_output), state
                )
                reconciled_budget, itinerary_json = reconcile_post_planning_budget(itinerary_json, state)
                state["budget"] = reconciled_budget
                state["itinerary_json"] = itinerary_json

                plan_metrics = (state.get("agent_metrics") or {}).get("planning_agent") or {}
                skip_extra_desc_llm = (
                    int(days or 1) >= 4
                    and plan_metrics.get("status") == "degraded"
                    and int(plan_metrics.get("succeeded_chunks") or 0) == 0
                )
                if skip_extra_desc_llm:
                    state["itinerary_description"] = None
                else:
                    # Tao mo ta tu output da duoc validate de tranh lech schema.
                    description = generate_itinerary_description(
                        itinerary_json,
                        llm=get_llm(),
                        force_llm=True,
                    )
                    state["itinerary_description"] = description
            except ValidationError as exc:
                self.log_error(exc, context={"stage": "planning_output_validation", "state": state})
                fallback_output = await asyncio.to_thread(
                    self._build_fail_safe_structured_output,
                    state,
                    itinerary,
                )
                state["planning_error"] = f"Structured output validation failed, fallback payload used: {exc}"
                itinerary_json = await sync_to_async(self._enrich_itinerary_slots, thread_sensitive=True)(
                    self._model_dump(fallback_output), state
                )
                reconciled_budget, itinerary_json = reconcile_post_planning_budget(itinerary_json, state)
                state["budget"] = reconciled_budget
                state["itinerary_json"] = itinerary_json
                state["itinerary_description"] = None
            except Exception as exc:
                self.log_error(exc, context={"stage": "planning_output_generation", "state": state})
                fallback_output = await asyncio.to_thread(
                    self._build_fail_safe_structured_output,
                    state,
                    itinerary,
                )
                state["planning_error"] = f"Failed to generate structured itinerary output, fallback payload used: {exc}"
                itinerary_json = await sync_to_async(self._enrich_itinerary_slots, thread_sensitive=True)(
                    self._model_dump(fallback_output), state
                )
                reconciled_budget, itinerary_json = reconcile_post_planning_budget(itinerary_json, state)
                state["budget"] = reconciled_budget
                state["itinerary_json"] = itinerary_json
                state["itinerary_description"] = None

            self.log_output(state)
            return state

        except Exception as exc:
            self.log_error(exc, context={"state": state})
            state["planning_error"] = str(exc)
            return state

    def _enrich_itinerary_slots(
        self,
        itinerary_json: Dict[str, Any],
        state: Dict[str, Any],
    ) -> Dict[str, Any]:
        """Attach backward-compatible slot_id, slot_type, editable, and slot_context to timeline items."""
        if not isinstance(itinerary_json, dict):
            return itinerary_json
        itinerary_json = self._apply_phase2_rhythm_and_highlights(itinerary_json, state)
        daily = itinerary_json.get("daily_itinerary")
        if not isinstance(daily, list) or not daily:
            return itinerary_json

        # Attach per-day Open-Meteo weather forecast on the dumped dict (outside strict LLM schema)
        daily_weather_list: List[Dict[str, Any]] = []
        try:
            import os
            if os.getenv("VIVU_OFFLINE_TESTS") != "1":
                from apps.places.models import TinhThanh
                from tools.weather_tools import get_weather_tools

                lat_lon = None
                resolved_prov = state.get("resolved_destination_province") or {}
                anchor = resolved_prov.get("anchor_coords")
                if isinstance(anchor, (list, tuple)) and len(anchor) >= 2:
                    lat_lon = (float(anchor[0]), float(anchor[1]))
                dest_name = str(state.get("destination") or "").strip()
                if lat_lon is None and dest_name:
                    from services.admin_normalization import resolve_tourism_destination
                    td = resolve_tourism_destination(dest_name)
                    if td and td.center:
                        lat_lon = (float(td.center[0]), float(td.center[1]))
                if lat_lon is None and dest_name:
                    prov = (
                        TinhThanh.objects.filter(tenTinhThanh__iexact=dest_name).first()
                        or TinhThanh.objects.filter(tenTinhThanh__icontains=dest_name).first()
                    )
                    if prov and prov.viDo is not None and prov.kinhDo is not None:
                        lat_lon = (float(prov.viDo), float(prov.kinhDo))
                if lat_lon is not None:
                    daily_weather_list = get_weather_tools().get_daily_forecast(
                        lat_lon[0],
                        lat_lon[1],
                        start_date=state.get("start_date"),
                        days=len(daily) or int(state.get("days") or 1),
                    )
        except Exception:
            daily_weather_list = []

        if daily_weather_list:
            for day_idx, day_obj in enumerate(daily):
                if isinstance(day_obj, dict) and not day_obj.get("weather") and day_idx < len(daily_weather_list):
                    day_obj["weather"] = daily_weather_list[day_idx]

        from agents.utils.spatial_routing import extract_coordinates
        from services.pricing_config import to_vnd_int

        coord_by_id: Dict[str, List[float]] = {}
        coord_by_name: Dict[str, List[float]] = {}
        cat_by_id: Dict[str, str] = {}
        cat_by_name: Dict[str, str] = {}

        def _register_place(place: Any, default_cat: str = "") -> None:
            if not isinstance(place, dict):
                return
            pid = str(place.get("maDiaDiem") or place.get("place_id") or place.get("id") or "").strip()
            pname = str(place.get("tenDiaDiem") or place.get("name") or "").strip().lower()
            cat = str(place.get("loaiDiaDiem") or place.get("category") or default_cat or "").strip().lower()
            pt = extract_coordinates(place)
            if pt is not None:
                coords = [round(float(pt[0]), 6), round(float(pt[1]), 6)]
                if pid:
                    coord_by_id[pid] = coords
                if pname:
                    coord_by_name[pname] = coords
            if cat:
                if pid:
                    cat_by_id[pid] = cat
                if pname:
                    cat_by_name[pname] = cat

        selected_hotel = state.get("selected_hotel")
        _register_place(selected_hotel, "khach_san")
        for h in (state.get("hotels") or []):
            _register_place(h, "khach_san")
        for r in (state.get("restaurants") or []):
            _register_place(r, "nha_hang")
        for a in (state.get("activities") or []):
            _register_place(a, "")

        hotel_coords = None
        if isinstance(selected_hotel, dict):
            hp = extract_coordinates(selected_hotel)
            if hp is not None:
                hotel_coords = [round(float(hp[0]), 6), round(float(hp[1]), 6)]
        if hotel_coords is None and isinstance(state.get("hotels"), list):
            for h in state.get("hotels"):
                hp = extract_coordinates(h)
                if hp is not None:
                    hotel_coords = [round(float(hp[0]), 6), round(float(hp[1]), 6)]
                    break

        transport_mode = str(
            state.get("preferred_transport")
            or state.get("transport_preference")
            or state.get("transport_mode")
            or (state.get("transport") or {}).get("mode")
            or (state.get("transport") or {}).get("method")
            or ""
        ).strip().lower()
        has_car = transport_mode in {"car", "personal_car", "o_to", "ô tô", "self_drive"}
        try:
            total_travelers = max(1, int(state.get("travelers") or 2))
        except (TypeError, ValueError):
            total_travelers = 2
        try:
            raw_children = int(state.get("children_count", state.get("children", 0)) or 0)
        except (TypeError, ValueError):
            raw_children = 0
        children = min(max(0, raw_children), max(0, total_travelers - 1))
        adults = max(1, total_travelers - children)

        party = {"adults": adults, "children": children, "has_car": has_car}
        area_name = str(state.get("destination") or "").strip()
        raw_traits = state.get("interests") or []
        required_traits = [str(t).strip() for t in raw_traits if str(t).strip()][:6]

        for day_idx, day_obj in enumerate(daily):
            if not isinstance(day_obj, dict):
                continue
            day_num = day_obj.get("day") or (day_idx + 1)
            timeline = day_obj.get("timeline")
            if not isinstance(timeline, list):
                continue

            resolved_coords: List[Optional[List[float]]] = []
            for item in timeline:
                if not isinstance(item, dict):
                    resolved_coords.append(None)
                    continue
                pt = extract_coordinates(item)
                if pt is not None:
                    resolved_coords.append([round(float(pt[0]), 6), round(float(pt[1]), 6)])
                    continue
                pid = str(item.get("place_id") or item.get("maDiaDiem") or "").strip()
                pname = str(item.get("activity_name") or item.get("name") or "").strip().lower()
                resolved_coords.append(coord_by_id.get(pid) or coord_by_name.get(pname))

            for item_idx, item in enumerate(timeline):
                if not isinstance(item, dict):
                    continue
                pid = str(item.get("place_id") or item.get("maDiaDiem") or "").strip()
                pname = str(item.get("activity_name") or item.get("name") or "").strip().lower()
                hint = str(item.get("local_hint") or item.get("description") or "").strip().lower()
                text_blob = f"{pname} {hint}"
                cat = cat_by_id.get(pid) or cat_by_name.get(pname) or str(item.get("category") or "").strip().lower()

                slot_type = str(item.get("slot_type") or "").strip().lower()
                if slot_type not in {"hotel_checkin", "meal", "cafe", "attraction", "shopping", "transit", "rest"}:
                    if cat == "khach_san" or any(k in text_blob for k in ("khách sạn", "check-in", "nhận phòng", "trả phòng", "resort", "homestay", "hotel")):
                        slot_type = "hotel_checkin"
                    elif any(k in text_blob for k in ("cà phê", "cafe", "coffee", "trà sữa", "tiệm bánh")):
                        slot_type = "cafe"
                    elif cat == "nha_hang" or any(k in text_blob for k in ("ăn sáng", "ăn trưa", "ăn tối", "bữa sáng", "bữa trưa", "bữa tối", "nhà hàng", "quán ăn", "ẩm thực")):
                        slot_type = "meal"
                    elif cat == "mua_sam" or any(k in text_blob for k in ("mua sắm", "chợ đêm", "đặc sản", "trung tâm thương mại")):
                        slot_type = "shopping"
                    elif any(k in text_blob for k in ("di chuyển", "khởi hành", "sân bay", "bến xe", "tàu hỏa")):
                        slot_type = "transit"
                    elif any(k in text_blob for k in ("nghỉ ngơi", "nghỉ trưa", "tự do", "ngủ")):
                        slot_type = "rest"
                    else:
                        slot_type = "attraction"

                editable = item.get("editable")
                if not isinstance(editable, bool):
                    editable = slot_type in {"hotel_checkin", "meal", "cafe", "attraction", "shopping"}

                cur_coords = resolved_coords[item_idx]
                prev_coords = next((c for c in reversed(resolved_coords[:item_idx]) if c is not None), None)
                next_coords = next((c for c in resolved_coords[item_idx + 1:] if c is not None), None)

                item["slot_id"] = item.get("slot_id") or f"d{day_num}_s{item_idx + 1}"
                item["slot_type"] = slot_type
                item["editable"] = editable
                item["slot_context"] = {
                    "area_name": area_name,
                    "anchor_coords": cur_coords or hotel_coords,
                    "prev_stop_coords": prev_coords,
                    "next_stop_coords": next_coords,
                    "allocated_budget_vnd": max(0, to_vnd_int(item.get("cost"), default=0)),
                    "party": dict(party),
                    "required_traits": list(required_traits),
                }
        return itinerary_json

    def _apply_phase2_rhythm_and_highlights(
        self,
        itinerary_json: Dict[str, Any],
        state: Dict[str, Any],
    ) -> Dict[str, Any]:
        """Apply road-trip midpoint stops (>180km), family pacing, and SQLite-first food/specialty highlights."""
        from django.db.models import Q
        from apps.places.models import DiaDiem, HinhAnhDiaDiem, TinhThanh
        from services.admin_normalization import resolve_province_name
        from services.pricing_config import format_vnd, to_vnd_int, to_vnd_int_or_none

        daily = itinerary_json.get("daily_itinerary")
        if not isinstance(daily, list):
            daily = []

        destination = str(state.get("destination") or itinerary_json.get("destination") or "").strip()
        origin = str(state.get("origin") or "").strip()
        pref_transport = str(
            state.get("preferred_transport")
            or state.get("transport_preference")
            or state.get("transport_mode")
            or (state.get("transport") or {}).get("method")
            or (state.get("transport") or {}).get("mode")
            or "auto"
        ).strip().lower()
        distance_km = self._to_float((state.get("transport") or {}).get("distance_km"), 0.0)
        is_road_leg = pref_transport not in {"flight", "may_bay", "máy bay", "train", "tau_hoa", "tàu hỏa"}

        # 1. Road-trip midpoint en-route stops (> 180 km)
        if daily and distance_km > 180.0 and is_road_leg:
            day1 = daily[0] if isinstance(daily[0], dict) else None
            timeline = day1.get("timeline") if day1 else None
            if isinstance(timeline, list):
                has_transit = any(
                    isinstance(it, dict) and str(it.get("slot_type") or "") in {"transit", "transit_rest", "transit_meal"}
                    for it in timeline
                )
                if not has_transit:
                    def _lookup_city_pt(name: str) -> Optional[Tuple[float, float]]:
                        if not name:
                            return None
                        resolved = resolve_province_name(name)
                        if resolved:
                            unit = resolved[0]
                            row = (
                                TinhThanh.objects.filter(
                                    Q(tenTinhThanh__iexact=unit.official_name) | Q(tenTinhThanh__iexact=unit.short_name)
                                )
                                .values("viDo", "kinhDo")
                                .first()
                            )
                            if row and row["viDo"] is not None and row["kinhDo"] is not None:
                                return float(row["viDo"]), float(row["kinhDo"])
                            return float(unit.centroid[0]), float(unit.centroid[1])
                        return None

                    o_pt = _lookup_city_pt(origin)
                    d_pt = _lookup_city_pt(destination)
                    mid_rest_item: Optional[Dict[str, Any]] = None
                    mid_meal_item: Optional[Dict[str, Any]] = None
                    if o_pt and d_pt:
                        mid_lat = (o_pt[0] + d_pt[0]) / 2.0
                        mid_lon = (o_pt[1] + d_pt[1]) / 2.0
                        mid_qs = DiaDiem.objects.filter(
                            trangThai="active",
                            viDo__gte=mid_lat - 0.35,
                            viDo__lte=mid_lat + 0.35,
                            kinhDo__gte=mid_lon - 0.35,
                            kinhDo__lte=mid_lon + 0.35,
                        ).order_by("-danhGiaTrungBinh", "-soLuotDanhGia")
                        rest_poi = mid_qs.filter(loaiDiaDiem__in=["dia_danh", "nha_hang"]).first()
                        meal_poi = mid_qs.filter(loaiDiaDiem="nha_hang").exclude(
                            pk=rest_poi.pk if rest_poi else -1
                        ).first()
                        if rest_poi:
                            mid_rest_item = {
                                "time_start": "09:45",
                                "time_end": "10:15",
                                "place_id": str(rest_poi.maDiaDiem),
                                "activity_name": f"Dừng chân giữa chặng: {rest_poi.tenDiaDiem}",
                                "slot_type": "transit",
                                "editable": True,
                                "cost": max(0, to_vnd_int(rest_poi.giaVe, default=30000)),
                                "lat": float(rest_poi.viDo),
                                "lng": float(rest_poi.kinhDo),
                                "transport_to_next": {"mode": "Ô tô", "duration_mins": 45, "distance_km": 35.0},
                                "local_hint": "Nghỉ ngơi, kiểm tra xe và nạp năng lượng giữa chặng đường dài.",
                                "plan_b_fallback": {"place_id": None, "name": "Trạm dừng chân cao tốc", "reason": "Tiện đường"},
                            }
                        if meal_poi:
                            mid_meal_item = {
                                "time_start": "11:45",
                                "time_end": "12:45",
                                "place_id": str(meal_poi.maDiaDiem),
                                "activity_name": f"Ăn trưa giữa chặng: {meal_poi.tenDiaDiem}",
                                "slot_type": "meal",
                                "editable": True,
                                "cost": max(80000, to_vnd_int(meal_poi.giaVe, default=150000)),
                                "lat": float(meal_poi.viDo),
                                "lng": float(meal_poi.kinhDo),
                                "transport_to_next": {"mode": "Ô tô", "duration_mins": 60, "distance_km": 50.0},
                                "local_hint": "Dùng bữa trưa dọc tuyến trước khi tiếp tục hành trình.",
                                "plan_b_fallback": {"place_id": None, "name": "Quán ăn địa phương dọc tuyến", "reason": "Đông khách"},
                            }

                    if mid_rest_item is None:
                        mid_rest_item = {
                            "time_start": "09:45",
                            "time_end": "10:15",
                            "place_id": "transit_rest_midpoint",
                            "activity_name": "Trạm dừng nghỉ giữa chặng",
                            "slot_type": "transit",
                            "editable": True,
                            "cost": 30000,
                            "transport_to_next": {"mode": "Ô tô", "duration_mins": 45, "distance_km": 35.0},
                            "local_hint": "Nghỉ giải lao khoảng 20–30 phút cho chặng đường dài > 180 km.",
                            "plan_b_fallback": {"place_id": None, "name": "Cửa hàng tiện lợi dọc tuyến", "reason": "Linh hoạt"},
                        }
                    if mid_meal_item is None:
                        mid_meal_item = {
                            "time_start": "11:45",
                            "time_end": "12:45",
                            "place_id": "transit_meal_midpoint",
                            "activity_name": "Nghỉ & ăn trưa tại thị trấn giữa chặng",
                            "slot_type": "meal",
                            "editable": True,
                            "cost": 150000,
                            "transport_to_next": {"mode": "Ô tô", "duration_mins": 60, "distance_km": 50.0},
                            "local_hint": "Chọn quán cơm gia đình hoặc đặc sản địa phương dọc quốc lộ.",
                            "plan_b_fallback": {"place_id": None, "name": "Khu ẩm thực trạm dừng", "reason": "Nhanh gọn"},
                        }
                    timeline.insert(0, mid_meal_item)
                    timeline.insert(0, mid_rest_item)
                    self._cascade_timeline_overlaps(timeline, max_end_mins=23 * 60 + 45)

        # 2. Family-friendly pacing (children_count > 0)
        try:
            children_count = max(0, int(state.get("children_count", state.get("children", 0)) or 0))
        except (TypeError, ValueError):
            children_count = 0

        if children_count > 0 and daily:
            strenuous_kws = ("trekking", "leo núi", "chinh phục đỉnh", "vượt thác", "mạo hiểm")
            gentle_pool = [
                a for a in (state.get("activities") or [])
                if isinstance(a, dict)
                and not any(kw in str(a.get("tenDiaDiem") or a.get("name") or "").lower() for kw in strenuous_kws)
            ]
            for day_obj in daily:
                if not isinstance(day_obj, dict):
                    continue
                timeline = day_obj.get("timeline")
                if not isinstance(timeline, list) or not timeline:
                    continue

                # Replace strenuous trekking if gentler alternative exists
                used_names = {str(it.get("activity_name") or "").lower() for it in timeline if isinstance(it, dict)}
                for it in timeline:
                    if not isinstance(it, dict):
                        continue
                    aname = str(it.get("activity_name") or "").lower()
                    if any(kw in aname for kw in strenuous_kws) and gentle_pool:
                        alt = next(
                            (g for g in gentle_pool if str(g.get("tenDiaDiem") or g.get("name") or "").lower() not in used_names),
                            None,
                        )
                        if alt:
                            alt_name = str(alt.get("tenDiaDiem") or alt.get("name") or "")
                            it["place_id"] = str(alt.get("maDiaDiem") or alt.get("place_id") or it.get("place_id"))
                            it["activity_name"] = alt_name
                            used_names.add(alt_name.lower())

                # Cap daily end time at 21:30
                capped: List[Dict[str, Any]] = []
                for it in timeline:
                    if not isinstance(it, dict):
                        continue
                    t_start = str(it.get("time_start") or "")
                    t_end = str(it.get("time_end") or "")
                    if len(t_start) == 5 and t_start >= "21:30":
                        continue
                    if len(t_end) == 5 and t_end > "21:30":
                        it["time_end"] = "21:30"
                    capped.append(it)
                timeline[:] = capped

                # Insert optional midday rest (12:45-14:15) on full sightseeing days (>= 3 items)
                if len(timeline) >= 3:
                    has_midday_rest = any(
                        str(it.get("slot_type") or "") == "rest"
                        and "12:00" <= str(it.get("time_start") or "") <= "15:00"
                        for it in timeline
                    )
                    if not has_midday_rest:
                        rest_slot = {
                            "time_start": "12:45",
                            "time_end": "14:15",
                            "place_id": "family_midday_rest",
                            "activity_name": "Nghỉ trưa & hồi sức cho gia đình",
                            "slot_type": "rest",
                            "editable": True,
                            "cost": 0,
                            "transport_to_next": {"mode": "Nghỉ tại chỗ", "duration_mins": 0, "distance_km": 0.0},
                            "local_hint": "Dành thời gian nghỉ ngơi buổi trưa để trẻ nhỏ giữ sức cho buổi chiều.",
                            "plan_b_fallback": {"place_id": None, "name": "Quán cà phê yên tĩnh", "reason": "Thư giãn"},
                        }
                        insert_idx = next(
                            (idx for idx, it in enumerate(timeline) if str(it.get("time_start") or "") >= "12:45"),
                            len(timeline),
                        )
                        timeline.insert(insert_idx, rest_slot)
                        self._cascade_timeline_overlaps(timeline, max_end_mins=21 * 60 + 30)

        # 3. Local Food & Specialty Highlights (SQLite first, Tavily basic only if < 3)
        if not itinerary_json.get("local_food_highlights") and destination:
            food_qs = DiaDiem.objects.filter(
                trangThai="active",
                loaiDiaDiem="nha_hang",
            ).filter(
                Q(diaChi__icontains=destination) | Q(tenDiaDiem__icontains=destination)
            ).order_by("-danhGiaTrungBinh", "-soLuotDanhGia")[:5]
            food_rows = list(food_qs)
            if len(food_rows) < 3:
                resolved = resolve_province_name(destination)
                if resolved:
                    unit = resolved[0]
                    prov_row = TinhThanh.objects.filter(
                        Q(tenTinhThanh__iexact=unit.official_name) | Q(tenTinhThanh__iexact=unit.short_name)
                    ).first()
                    if prov_row:
                        seen_food_pks = {r.pk for r in food_rows}
                        extra_rows = list(
                            DiaDiem.objects.filter(
                                trangThai="active",
                                loaiDiaDiem="nha_hang",
                                maTinhThanh=prov_row,
                            )
                            .exclude(pk__in=seen_food_pks)
                            .order_by("-danhGiaTrungBinh", "-soLuotDanhGia")[: 5 - len(food_rows)]
                        )
                        food_rows.extend(extra_rows)

            food_pks = [r.pk for r in food_rows]
            food_img_map: Dict[int, str] = {}
            if food_pks:
                for img in HinhAnhDiaDiem.objects.filter(maDiaDiem_id__in=food_pks).order_by("-laChinh", "maHinhAnh"):
                    if img.maDiaDiem_id not in food_img_map and img.urlHinhAnh:
                        food_img_map[img.maDiaDiem_id] = img.urlHinhAnh

            food_highlights: List[Dict[str, Any]] = []
            for r in food_rows:
                p_val = to_vnd_int_or_none(r.giaVe)
                food_highlights.append({
                    "place_id": str(r.maDiaDiem),
                    "name": r.tenDiaDiem,
                    "address": r.diaChi or destination,
                    "price_display": format_vnd(p_val) if p_val and p_val > 0 else "Chưa rõ giá",
                    "rating": round(float(r.danhGiaTrungBinh), 1) if r.danhGiaTrungBinh is not None else None,
                    "image_url": food_img_map.get(r.pk, ""),
                    "source": "database",
                })

            if len(food_highlights) < 3:
                try:
                    from services.tavily_grounding import search_tavily_web

                    tav_hits = search_tavily_web(
                        query=f"đặc sản quán ăn ngon {destination}",
                        destination=destination,
                        max_results=3,
                        module="planning_agent",
                        endpoint="planning_agent.local_food_highlights",
                        allow_serpapi_fallback=False,
                    )
                    for idx, hit in enumerate(tav_hits or []):
                        title = str(hit.get("title") or "").strip()
                        if not title:
                            continue
                        food_highlights.append({
                            "place_id": f"ext_food_{idx + 1}",
                            "name": title,
                            "address": destination,
                            "price_display": "Tham khảo trực tuyến",
                            "rating": None,
                            "image_url": "",
                            "source": "tavily",
                            "url": hit.get("url") or "",
                        })
                except Exception as exc:
                    logger.debug("Tavily food highlight fallback skipped: %s", exc)

            itinerary_json["local_food_highlights"] = food_highlights[:5]

        if not itinerary_json.get("specialty_shopping_budget") and destination:
            shop_rows = list(
                DiaDiem.objects.filter(
                    trangThai="active",
                    loaiDiaDiem="mua_sam",
                )
                .filter(Q(diaChi__icontains=destination) | Q(tenDiaDiem__icontains=destination))
                .order_by("-danhGiaTrungBinh", "-soLuotDanhGia")[:3]
            )
            try:
                pax = max(1, int(state.get("travelers") or 2))
            except (TypeError, ValueError):
                pax = 2
            itinerary_json["specialty_shopping_budget"] = {
                "suggested_vnd": 300000 * pax,
                "items": [
                    {
                        "place_id": str(s.maDiaDiem),
                        "name": s.tenDiaDiem,
                        "address": s.diaChi or destination,
                    }
                    for s in shop_rows
                ],
            }

        # 4. Route legs & Feasibility Critic metadata
        legs = state.get("legs") or (state.get("transport") or {}).get("legs") or []
        if isinstance(legs, list) and legs:
            itinerary_json["route_legs"] = legs
            feas_warn = state.get("feasibility_warning")
            comp_alt = state.get("comparison_alternative")
            if feas_warn is None and comp_alt is None:
                from services.feasibility_critic import evaluate_route_feasibility

                critique = evaluate_route_feasibility(
                    legs=legs,
                    days=max(1, len(daily) or int(state.get("days") or 1)),
                    children_count=children_count,
                    travel_style=str(state.get("travel_style") or "standard"),
                    budget_total=int(float(state.get("max_budget") or state.get("budget_limit") or 0)),
                    travelers=int(state.get("travelers") or 2),
                    preferred_transport=pref_transport,
                )
                feas_warn = critique.get("feasibility_warning")
                comp_alt = critique.get("comparison_alternative")
            if feas_warn:
                itinerary_json["feasibility_warning"] = feas_warn
            if comp_alt:
                itinerary_json["comparison_alternative"] = comp_alt

        return itinerary_json

    @staticmethod
    def _cascade_timeline_overlaps(timeline: List[Dict[str, Any]], max_end_mins: int = 23 * 60 + 45) -> None:
        """Ensure timeline slots remain monotonically non-overlapping after slot insertions."""
        def _hhmm_to_m(v: Any) -> int:
            parts = str(v or "").strip().split(":")
            return int(parts[0]) * 60 + int(parts[1]) if len(parts) == 2 and parts[0].isdigit() and parts[1].isdigit() else -1

        def _m_to_hhmm(m: int) -> str:
            clamped = max(0, min(23 * 60 + 45, m))
            return f"{clamped // 60:02d}:{clamped % 60:02d}"

        prev_e = -1
        for it in timeline:
            if not isinstance(it, dict):
                continue
            s_m, e_m = _hhmm_to_m(it.get("time_start")), _hhmm_to_m(it.get("time_end"))
            if s_m < 0 or e_m < 0:
                continue
            dur = max(30, e_m - s_m)
            if s_m < prev_e:
                s_m = min(23 * 60 + 15, prev_e)
                e_m = min(max_end_mins, s_m + dur)
                if e_m <= s_m:
                    e_m = min(23 * 60 + 45, s_m + 30)
                it["time_start"] = _m_to_hhmm(s_m)
                it["time_end"] = _m_to_hhmm(e_m)
            prev_e = max(prev_e, e_m)

    def _normalize_travel_style(self, travel_style: Any) -> Any:
        """Ho tro travel_style dang string, list hoac JSON string."""
        if isinstance(travel_style, str):
            try:
                parsed = json.loads(travel_style)
                return parsed
            except (json.JSONDecodeError, ValueError):
                return travel_style
        return travel_style

    def _optimize_raw_itinerary(
        self,
        itinerary: Dict[str, Any],
        state: Dict[str, Any],
    ) -> tuple[Dict[str, Any], Dict[str, Any]]:
        """Run KNN day clustering + 2-opt TSP on candidate POIs before LLM time-slot assignment."""
        from services.route_optimizer import get_route_optimization_service

        raw_days = itinerary.get("itinerary") if isinstance(itinerary, dict) else None
        if not isinstance(raw_days, list) or not raw_days:
            return itinerary, {"days_optimized": 0, "distance_before_km": 0.0, "distance_after_km": 0.0, "distance_saved_km": 0.0, "distance_saved_pct": 0.0, "optimization_ms": 0.0}

        hotel = state.get("selected_hotel") or (state.get("hotels")[0] if state.get("hotels") else None)
        anchor_coord = extract_coordinates(hotel) if hotel else None

        def _entry_coord(entry: Any):
            if not isinstance(entry, dict):
                return None
            return (
                extract_coordinates(entry)
                or extract_coordinates(entry.get("activity_details"))
                or extract_coordinates(entry.get("restaurant"))
                or extract_coordinates(entry.get("activity"))
            )

        all_entries: List[Dict[str, Any]] = []
        for day_obj in raw_days:
            if not isinstance(day_obj, dict):
                continue
            for entry in day_obj.get("timeline", []) or []:
                if isinstance(entry, dict):
                    all_entries.append(entry)

        if not all_entries:
            return itinerary, {"days_optimized": len(raw_days), "distance_before_km": 0.0, "distance_after_km": 0.0, "distance_saved_km": 0.0, "distance_saved_pct": 0.0, "optimization_ms": 0.0}

        optimizer = get_route_optimization_service()
        opt_result = optimizer.optimize_multi_day_itinerary(
            all_entries,
            num_days=len(raw_days),
            anchor_coord=anchor_coord,
            coord_getter=_entry_coord,
        )

        updated_days: List[Dict[str, Any]] = []
        for day_obj, day_res in zip(raw_days, opt_result.days):
            new_day = dict(day_obj) if isinstance(day_obj, dict) else {}
            new_day["timeline"] = day_res.ordered_pois
            updated_days.append(new_day)

        updated_itinerary = dict(itinerary)
        updated_itinerary["itinerary"] = updated_days
        metrics = {
            "days_optimized": len(updated_days),
            "distance_before_km": opt_result.distance_before_km,
            "distance_after_km": opt_result.distance_after_km,
            "distance_saved_km": opt_result.distance_saved_km,
            "distance_saved_pct": opt_result.distance_saved_pct,
            "optimization_ms": opt_result.optimization_ms,
        }
        return updated_itinerary, metrics

    def rank_candidates_for_day_weather(
        self,
        candidates: List[Dict[str, Any]],
        day_weather: Optional[Dict[str, Any]],
    ) -> List[Dict[str, Any]]:
        """Rank activity candidates by base score + smooth weather-aware adjustment."""
        if not candidates or not isinstance(day_weather, dict):
            return list(candidates or [])
        from services.poi_eligibility import score_candidate_for_weather

        scored = []
        for idx, item in enumerate(candidates):
            if not isinstance(item, dict):
                continue
            base_score = float(item.get("similarity_score") or item.get("rating") or 0.0)
            if base_score > 1.0:
                base_score = min(1.0, base_score / 5.0)
            w_meta = score_candidate_for_weather(item, day_weather)
            enriched = dict(item)
            enriched["weather_score_adjustment"] = w_meta["adjustment"]
            enriched["weather_severity"] = w_meta["severity"]
            enriched["indoor_outdoor"] = w_meta["indoor_outdoor"]
            scored.append((base_score + w_meta["adjustment"], -idx, enriched))
        scored.sort(key=lambda pair: (pair[0], pair[1]), reverse=True)
        return [entry[2] for entry in scored]

    def _enhance_activities(self, activities: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Bo sung semantic features & loc eligibility cho activities."""
        from services.poi_eligibility import filter_eligible_activities

        filtered_source = filter_eligible_activities([a for a in (activities or []) if isinstance(a, dict)])
        working_activities = filtered_source if filtered_source else [a for a in (activities or []) if isinstance(a, dict)]

        enhanced_activities: List[Dict[str, Any]] = []

        for activity in working_activities:
            enhanced_activity = dict(activity)

            if "semantic_features" not in enhanced_activity:
                semantics = understand_place_semantics(
                    name=enhanced_activity.get("name", ""),
                    description=enhanced_activity.get("description", ""),
                    type_hint=enhanced_activity.get("type", ""),
                    category=enhanced_activity.get("category", ""),
                )
                enhanced_activity["semantic_features"] = semantics["features"]
                enhanced_activity["semantic_confidence"] = semantics["confidence"]

                if "duration_hours" not in enhanced_activity:
                    enhanced_activity["duration_hours"] = semantics["features"].get(
                        "duration_hours", 2.0
                    )
                if "best_time" not in enhanced_activity:
                    enhanced_activity["best_time"] = semantics["features"].get(
                        "best_time", ["anytime"]
                    )

            enhanced_activities.append(enhanced_activity)

        return enhanced_activities

    async def _build_structured_output(
        self,
        state: Dict[str, Any],
        itinerary: Dict[str, Any],
    ) -> FullTravelPlanOutput:
        """
        Tao structured output bang structured LLM that.
        Su dung hybrid skeleton + chunked enrichment cho hanh trinh >= 4 ngay.
        """
        days_count = max(1, int(state.get("days") or len(itinerary.get("itinerary") or []) or 1))
        if days_count >= 4:
            return await self._build_chunked_structured_output(state=state, itinerary=itinerary)

        draft = self._build_fallback_structured_payload(state, itinerary)
        prompt = self._build_structured_prompt(state=state, itinerary=itinerary, draft_payload=draft)
        provider_timeout = float(getattr(settings, 'PLANNER_LLM_TIMEOUT_SECONDS', 25.0))
        total_budget = float(getattr(settings, 'PLANNER_LLM_TOTAL_BUDGET_SECONDS', 24.0))
        candidates = get_llm_candidates()
        if not candidates:
            raise RuntimeError("Planning LLM is not configured. Check API key and PLANNING_USE_LLM.")
        deadline = time.monotonic() + total_budget if total_budget > 0 else None

        errors: List[str] = []
        for candidate in candidates[:3]:
            if deadline is not None:
                remaining = deadline - time.monotonic()
                if remaining <= 0.5:
                    errors.append(f"total_budget_exhausted_after_{total_budget:.1f}s")
                    break
                effective_timeout = min(provider_timeout, remaining, 14.0)
            else:
                effective_timeout = provider_timeout
            candidate_name = candidate.get("name", "unknown")
            try:
                logger.info("Trying structured planning output with provider: %s", candidate_name)
                if candidate.get("type") == "langchain" and candidate_name != "nvidia":
                    client = candidate.get("client")
                    if client is None or not hasattr(client, "with_structured_output"):
                        raise RuntimeError(
                            f"Provider '{candidate_name}' does not support structured output"
                        )
                    structured_llm = client.with_structured_output(FullTravelPlanOutput)
                    if hasattr(structured_llm, "ainvoke"):
                        result = await asyncio.wait_for(
                            structured_llm.ainvoke(prompt),
                            timeout=effective_timeout,
                        )
                    else:
                        result = await asyncio.wait_for(
                            asyncio.to_thread(structured_llm.invoke, prompt),
                            timeout=effective_timeout,
                        )
                    validated = (
                        result
                        if isinstance(result, FullTravelPlanOutput)
                        else FullTravelPlanOutput.model_validate(result)
                    )
                else:
                    validated = await asyncio.wait_for(
                        asyncio.to_thread(
                            invoke_candidate_structured,
                            candidate,
                            prompt,
                            FullTravelPlanOutput,
                        ),
                        timeout=effective_timeout,
                    )

                processed = await asyncio.to_thread(
                    self._post_process_structured_output,
                    validated,
                    state,
                    draft,
                )
                state.setdefault("agent_metrics", {}).setdefault("planning_agent", {}).update({
                    'llm_provider': candidate_name,
                    'llm_model': candidate.get('model'),
                    'estimated_structured_llm_usage': _planning_llm_usage(candidate, prompt, validated),
                })
                logger.info("Structured planning output succeeded with provider: %s", candidate_name)
                return processed
            except asyncio.TimeoutError:
                logger.warning(
                    "Structured planning output timed out with provider %s after %.1fs",
                    candidate_name,
                    effective_timeout,
                )
                errors.append(f"{candidate_name}: timeout after {effective_timeout:.1f}s")
            except Exception as exc:
                logger.warning("Structured planning output failed with provider %s: %s", candidate_name, exc)
                errors.append(f"{candidate_name}: {exc}")

        raise RuntimeError(
            "All planning LLM providers failed: " + " | ".join(errors)
        )

    async def _invoke_compact_chunk_llm(
        self,
        candidate: Dict[str, Any],
        prompt: str,
        timeout_seconds: float,
    ) -> CompactChunkEnrichmentOutput:
        candidate_name = candidate.get("name", "unknown")
        if candidate.get("type") == "langchain" and candidate_name != "nvidia":
            client = candidate.get("client")
            if client is None or not hasattr(client, "with_structured_output"):
                raise RuntimeError(f"Provider '{candidate_name}' does not support structured output")
            structured_llm = client.with_structured_output(CompactChunkEnrichmentOutput)
            if hasattr(structured_llm, "ainvoke"):
                result = await asyncio.wait_for(
                    structured_llm.ainvoke(prompt),
                    timeout=timeout_seconds,
                )
            else:
                result = await asyncio.wait_for(
                    asyncio.to_thread(structured_llm.invoke, prompt),
                    timeout=timeout_seconds,
                )
            return (
                result
                if isinstance(result, CompactChunkEnrichmentOutput)
                else CompactChunkEnrichmentOutput.model_validate(result)
            )
        return await asyncio.wait_for(
            asyncio.to_thread(
                invoke_candidate_structured,
                candidate,
                prompt,
                CompactChunkEnrichmentOutput,
            ),
            timeout=timeout_seconds,
        )

    async def _build_chunked_structured_output(
        self,
        state: Dict[str, Any],
        itinerary: Dict[str, Any],
    ) -> FullTravelPlanOutput:
        """Build deterministic grounded skeleton first, then enrich in compact 3-day chunks."""
        skeleton = await asyncio.to_thread(
            self._build_fail_safe_structured_output,
            state,
            itinerary,
        )
        skeleton_dict = self._model_dump(skeleton)
        daily_list = skeleton_dict.get("daily_itinerary") or []
        chunk_size = 3
        chunks = [daily_list[i:i + chunk_size] for i in range(0, len(daily_list), chunk_size)]

        provider_timeout = float(getattr(settings, 'PLANNER_LLM_TIMEOUT_SECONDS', 25.0))
        total_budget = float(getattr(settings, 'PLANNER_LLM_TOTAL_BUDGET_SECONDS', 24.0))
        candidates = get_llm_candidates()
        deadline = time.monotonic() + total_budget if total_budget > 0 else None

        succeeded_chunks = 0
        fallback_chunks: List[str] = []
        used_provider: Optional[str] = None
        used_model: Optional[str] = None

        for chunk in chunks:
            if not chunk:
                continue
            chunk_label = f"days_{chunk[0]['day']}_{chunk[-1]['day']}"
            if not candidates:
                fallback_chunks.append(chunk_label)
                continue

            compact_days = [
                {
                    "day": d.get("day"),
                    "date": d.get("date"),
                    "theme": d.get("theme"),
                    "slots": [
                        {
                            "place_id": str(s.get("place_id") or ""),
                            "activity_name": s.get("activity_name"),
                            "time_start": s.get("time_start"),
                            "time_end": s.get("time_end"),
                        }
                        for s in (d.get("timeline") or [])
                    ],
                }
                for d in chunk
            ]
            chunk_prompt = (
                "Ban la chuyen gia du lich Viet Nam. Hay viet theme ngan gon, activity_name tu nhien "
                "va local_hint thuc te bang tieng Viet co dau cho cac ngay/dia diem da chon san ben duoi. "
                "KHONG thay doi place_id hoac them/xoa slot.\n"
                + json.dumps(
                    {
                        "destination": state.get("destination"),
                        "travel_style": state.get("travel_style") or "standard",
                        "children_count": int(state.get("children_count") or 0),
                        "days": compact_days,
                    },
                    ensure_ascii=False,
                )
            )

            enriched: Optional[CompactChunkEnrichmentOutput] = None
            for candidate in candidates[:3]:
                if deadline is not None:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0.5:
                        break
                    effective_timeout = min(provider_timeout, remaining, 18.0)
                else:
                    effective_timeout = min(provider_timeout, 18.0)
                candidate_name = candidate.get("name", "unknown")
                try:
                    enriched = await self._invoke_compact_chunk_llm(
                        candidate=candidate,
                        prompt=chunk_prompt,
                        timeout_seconds=effective_timeout,
                    )
                    used_provider = candidate_name
                    used_model = candidate.get("model")
                    break
                except asyncio.TimeoutError:
                    logger.warning(
                        "Chunked planning %s timed out with %s after %.1fs",
                        chunk_label,
                        candidate_name,
                        effective_timeout,
                    )
                except Exception as exc:
                    logger.warning(
                        "Chunked planning %s failed with %s: %s",
                        chunk_label,
                        candidate_name,
                        exc,
                    )

            if enriched is None:
                fallback_chunks.append(chunk_label)
                continue

            day_map = {int(d.day): d for d in enriched.days}
            for day_obj in chunk:
                d_num = int(day_obj.get("day") or 0)
                patch_day = day_map.get(d_num)
                if patch_day is None:
                    continue
                if patch_day.theme and patch_day.theme.strip():
                    day_obj["theme"] = patch_day.theme.strip()[:160]
                slot_map = {str(s.place_id).strip(): s for s in patch_day.slots if str(s.place_id).strip()}
                for slot_obj in (day_obj.get("timeline") or []):
                    pid = str(slot_obj.get("place_id") or "").strip()
                    patch_slot = slot_map.get(pid)
                    if patch_slot is None:
                        continue
                    if patch_slot.activity_name and patch_slot.activity_name.strip():
                        slot_obj["activity_name"] = patch_slot.activity_name.strip()[:160]
                    if patch_slot.local_hint and patch_slot.local_hint.strip():
                        slot_obj["local_hint"] = patch_slot.local_hint.strip()[:300]
            succeeded_chunks += 1

        total_chunks = len(chunks)
        metrics_entry = state.setdefault("agent_metrics", {}).setdefault("planning_agent", {})
        metrics_entry.update({
            "enrichment_mode": "hybrid_chunked",
            "total_chunks": total_chunks,
            "succeeded_chunks": succeeded_chunks,
            "fallback_chunks": fallback_chunks,
            "status": "success" if succeeded_chunks == total_chunks and total_chunks > 0 else "degraded",
        })
        if used_provider:
            metrics_entry["llm_provider"] = used_provider
            metrics_entry["llm_model"] = used_model

        return FullTravelPlanOutput.model_validate(skeleton_dict)

    def _build_structured_prompt(self, state: Dict[str, Any], itinerary: Dict[str, Any], draft_payload=None) -> str:
        """Tao prompt gon nhung du du lieu de LLM dong goi ket qua theo schema."""
        if draft_payload is None:
            draft_payload = self._build_fallback_structured_payload(state=state, itinerary=itinerary)
        context = {
            "trip_request": {
                "origin": state.get("origin"),
                "destination": state.get("destination"),
                "start_date": state.get("start_date"),
                "days": state.get("days"),
                "travelers": state.get("travelers"),
                "travel_style": state.get("travel_style"),
                "max_budget": state.get("max_budget"),
                "interests": state.get("interests"),
            },
            "transport": self._compact_transport_context(state.get("transport")),
            "transport_cost": state.get("transport_cost"),
            "flight": state.get("flight"),
            "hotels": self._compact_places(state.get("hotels"), limit=4),
            "selected_hotel": self._compact_place(state.get("selected_hotel")),
            "accommodation_cost": state.get("accommodation_cost"),
            "activities": self._compact_places(state.get("activities"), limit=6),
            "restaurants": self._compact_places(state.get("restaurants"), limit=4),
            "activities_cost": state.get("activities_cost"),
            "dining_cost": state.get("dining_cost"),
            "budget": state.get("budget"),
            "budget_allocation": state.get("budget_allocation"),
            "itinerary": self._compact_itinerary(itinerary),
            "draft_payload": draft_payload,
        }

        prompt = (
            "Ban la Planning Agent cua he thong Vi Vu.\n"
            "Hay dong goi du lieu du lich thanh mot object tuan thu chinh xac schema Pydantic "
            "FullTravelPlanOutput.\n"
            "Bat buoc:\n"
            "- Chi su dung thong tin duoc cung cap ben duoi lam can cu.\n"
            "- Khong bo sot field nao trong schema va khong them field la.\n"
            "- Neu thieu du lieu, suy luan tu thong tin da co trong state, khong duoc che tao dia diem moi.\n"
            "- Khong tra ve text giai thich ngoai schema.\n"
            "- HAY XEM draft_payload ben duoi la khung hop le can giu nguyen. Bao toan so ngay, so timeline item, place_id, route_flow, khung gio, cost, transport_to_next va cau truc object y nguyen.\n"
            "- Chi duoc lam giau noi dung cho theme, local_hint, plan_b_fallback.reason, packing_checklist va cac chuoi mo ta can thiet. Khong duoc them item 'thuc day', 'chuan bi', hoac bat ky timeline item moi ngoai draft_payload.\n"
            "- route_flow phai theo thu tu di chuyen toi uu trong ngay.\n"
            "- Chi duoc dung place_id da ton tai trong hotells, restaurants, activities hoac itinerary raw.\n"
            "- Tuyet doi khong dua dia diem o tinh thanh khac voi destination.\n"
            "- local_hint phai ca nhan hoa theo tung dia diem, phai bam sat mo ta, dia chi, khung gio, category, tags hoac dac tinh co san cua chinh dia diem do.\n"
            "- Khong duoc viet local_hint theo mot khuon mau lap lai chung chung. Moi local_hint phai co chi tiet rieng cua dia diem dang xet.\n"
            "- plan_b_fallback phai la phuong an du phong thuc te, uu tien indoor hoac che mua che nang gan khu vuc cua dia diem dang xet, va ly do phai noi ro no giai quyet rui ro gi cua dia diem goc.\n"
            "- transport_to_next phai logic theo distance_km. Neu mode la Di bo/Walking thi duration_mins phai tuong ung toc do 4-5 km/h.\n"
            "- Neu khong co can cu de di bo thi uu tien Taxi/Grab thay vi gan nhan walking sai thuc te.\n\n"
            "Du lieu tong hop:\n"
            f"{json.dumps(context, ensure_ascii=False, default=str, indent=2)}"
        )
        return prompt

    def _compact_transport_context(self, transport: Any) -> Any:
        if not isinstance(transport, dict):
            return transport
        keep_keys = [
            "origin",
            "destination",
            "distance_km",
            "duration_minutes",
            "suggested_method",
            "estimated_cost_vnd",
        ]
        return {key: transport.get(key) for key in keep_keys if key in transport}

    def _compact_places(self, places: Any, limit: int = 5) -> List[Dict[str, Any]]:
        compacted: List[Dict[str, Any]] = []
        for place in (places or [])[:limit]:
            compacted.append(self._compact_place(place))
        return compacted

    def _compact_place(self, place: Any) -> Dict[str, Any]:
        if not isinstance(place, dict):
            return {}
        compact = {
            "maDiaDiem": place.get("maDiaDiem") or place.get("place_id") or place.get("id"),
            "name": place.get("name") or place.get("tenDiaDiem"),
            "category": place.get("category") or place.get("type"),
            "address": place.get("address") or place.get("diaChi"),
            "price": place.get("price_per_night", place.get("price")),
            "rating": place.get("rating"),
            "description": self._truncate_sentence(
                place.get("description") or place.get("moTa") or "",
                max_words=18,
            ),
        }
        coords = extract_coordinates(place)
        if coords:
            compact["coords"] = [coords[0], coords[1]]
        return {key: value for key, value in compact.items() if value not in (None, "", [], {})}

    def _compact_itinerary(self, itinerary: Any) -> Dict[str, Any]:
        if not isinstance(itinerary, dict):
            return {}
        compact_days: List[Dict[str, Any]] = []
        for day in (itinerary.get("itinerary") or [])[:7]:
            compact_timeline: List[Dict[str, Any]] = []
            for item in (day.get("timeline") or [])[:6]:
                source_place = self._extract_source_place(item) if isinstance(item, dict) else {}
                compact_timeline.append(
                    {
                        "time": item.get("time"),
                        "type": item.get("type"),
                        "label": item.get("label"),
                        "travel_time_minutes": item.get("travel_time_minutes"),
                        "activity_name": (
                            source_place.get("name")
                            or item.get("activity")
                            or item.get("label")
                        ),
                        "place": self._compact_place(source_place),
                    }
                )
            compact_days.append(
                {
                    "day": day.get("day"),
                    "date": day.get("date"),
                    "summary": day.get("summary") or day.get("theme"),
                    "timeline": compact_timeline,
                }
            )
        return {"itinerary": compact_days}

    def _post_process_structured_output(
        self,
        plan_output: FullTravelPlanOutput,
        state: Dict[str, Any],
        draft: Optional[Dict[str, Any]] = None,
    ) -> FullTravelPlanOutput:
        """Chuan hoa cac rang buoc logic sau khi LLM tra ket qua."""
        source_index = self._build_source_place_index(state)
        province_place_context = self._build_destination_place_context(state)
        payload = self._model_dump(plan_output)
        poi_ids = province_place_context.get("place_ids") or set()
        proposed_count = candidate_matches = None
        if draft is not None:
            proposed = [
                str(item["place_id"]) for day in payload["daily_itinerary"] for item in day["timeline"]
                if item["place_id"]
            ]
            allowed_ids = {
                str(item["place_id"]) for day in draft["daily_itinerary"] for item in day["timeline"]
                if str(item["place_id"]) in poi_ids
            }
            proposed_count = len(proposed)
            candidate_matches = sum(pid in allowed_ids for pid in proposed)
            for index, day in enumerate(draft["daily_itinerary"]):
                if index < len(payload["daily_itinerary"]):
                    day = {**day, "theme": payload["daily_itinerary"][index]["theme"]}
                payload["daily_itinerary"][index:index + 1] = [day]
            del payload["daily_itinerary"][len(draft["daily_itinerary"]):]

        total = direct_matches = fallback_picks = raw_id_matches = 0
        used_restaurant_ids: set[str] = set()
        restaurant_pool = [
            r for r in (state.get("restaurants") or [])
            if isinstance(r, dict) and r.get("maDiaDiem") not in (None, "")
            and not str(r.get("name") or "").lower().startswith("nhà hàng địa phương")
        ]
        if not restaurant_pool:
            restaurant_pool = list((province_place_context.get("category_candidates") or {}).get("restaurant") or [])

        for day_idx, day in enumerate(payload.get("daily_itinerary", [])):
            for item in day.get("timeline", []):
                place_id = str(item.get("place_id", "") or "")
                source_place = source_index.get(place_id, {})
                total += 1
                raw_id_matches += place_id in poi_ids

                norm_act_name = normalize_location_text(
                    str(item.get("activity_name") or "").replace("đ", "d").replace("Đ", "D")
                )
                is_generic_meal = any(
                    tok in norm_act_name
                    for tok in ("nha hang dia phuong", "bua trua tai nha hang", "bua toi tai nha hang", "bua sang tai nha hang")
                )
                if is_generic_meal and restaurant_pool:
                    picked_rest = next(
                        (r for r in restaurant_pool if str(r.get("maDiaDiem")) not in used_restaurant_ids),
                        restaurant_pool[0],
                    )
                    used_restaurant_ids.add(str(picked_rest.get("maDiaDiem")))
                    resolved_place_id = str(picked_rest.get("maDiaDiem"))
                    resolved_place = picked_rest
                    match_kind = 'fallback'
                else:
                    resolved_place_id, resolved_place, match_kind = self._resolve_grounded_place(
                        item=item,
                        source_place=source_place,
                        province_place_context=province_place_context,
                    )

                direct_matches += match_kind == 'matched'
                fallback_picks += match_kind == 'fallback'
                item["place_id"] = resolved_place_id or ""
                if resolved_place:
                    source_place = resolved_place
                    item["activity_name"] = resolved_place.get("name") or resolved_place.get("tenDiaDiem") or item.get("activity_name") or ""

                item["transport_to_next"] = self._normalize_transport_to_next(
                    item.get("transport_to_next") or {}
                )
                raw_hint = self._ensure_specific_local_hint(
                    item.get("local_hint", ""),
                    source_place,
                    state,
                )
                item["local_hint"] = self._sanitize_time_of_day_hint(
                    raw_hint,
                    item.get("time_start", ""),
                    item.get("activity_name", ""),
                )
                item["plan_b_fallback"] = self._ensure_specific_plan_b(
                    item.get("plan_b_fallback") or {},
                    source_place,
                    state,
                )
            route_flow = [
                str(timeline_item.get("place_id"))
                for timeline_item in day.get("timeline", [])
                if timeline_item.get("place_id") not in (None, "")
            ]
            day["route_flow"] = route_flow

        try:
            from services.itinerary_validator import ItineraryValidator

            validation_report = ItineraryValidator().validate_and_repair(
                payload.get("daily_itinerary") or [],
                source_index=source_index,
                trip_context={
                    "transport_mode": state.get("transport_preference") or state.get("preferred_transport"),
                },
                auto_repair=True,
            )
            payload["daily_itinerary"] = validation_report["repaired_itinerary"]
            state["itinerary_validation"] = {
                "status": validation_report["status"],
                "summary": validation_report["summary"],
                "findings": validation_report["findings"],
            }
        except Exception as val_exc:
            logger.debug("ItineraryValidator skipped: %s", val_exc)

        validated = FullTravelPlanOutput.model_validate(payload)
        state.setdefault('agent_metrics', {}).setdefault('planning_agent', {}).update({
            'poi_items': total,
            'poi_llm_candidate_rate': candidate_matches / proposed_count if proposed_count else None,
            'poi_input_matches': raw_id_matches,
            'poi_input_match_rate': raw_id_matches / total if total else None,
            'poi_direct_matches': direct_matches,
            'poi_fallback_picks': fallback_picks,
            'poi_unmatched': total - direct_matches - fallback_picks,
            'poi_grounding_match_rate': direct_matches / total if total else None,
            'poi_db_coverage_rate': (direct_matches + fallback_picks) / total if total else None,
        })
        return validated

    def _build_source_place_index(self, state: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
        """Lap index place_id -> source place de enrich hint/fallback grounded."""
        indexed: Dict[str, Dict[str, Any]] = {}

        def register(place: Dict[str, Any]) -> None:
            if not isinstance(place, dict):
                return
            for key in ("maDiaDiem", "place_id", "id", "ma_dia_diem"):
                value = place.get(key)
                if value not in (None, ""):
                    indexed[str(value)] = place

        for group_key in ("activities", "restaurants", "hotels"):
            for place in state.get(group_key, []) or []:
                register(place)

        selected_hotel = state.get("selected_hotel")
        if isinstance(selected_hotel, dict):
            register(selected_hotel)

        return indexed

    def _build_fail_safe_structured_output(
        self,
        state: Dict[str, Any],
        itinerary: Dict[str, Any],
    ) -> FullTravelPlanOutput:
        """Dung payload rule-based da duoc ground ve DB that neu LLM schema that bai."""
        fallback_payload = self._build_fallback_structured_payload(state=state, itinerary=itinerary)
        fallback_plan = FullTravelPlanOutput.model_validate(fallback_payload)
        return self._post_process_structured_output(fallback_plan, state)

    def _build_destination_place_context(self, state: Dict[str, Any]) -> Dict[str, Any]:
        """Tai map POI cua tinh dich de ep place_id cua structured output ve DB that."""
        destination = str(state.get("destination") or "").strip()
        if not destination:
            return {
                "province_id": None,
                "place_ids": set(),
                "by_id": {},
                "by_name": {},
                "by_name_contains": [],
            }

        try:
            from apps.places.models import DiaDiem, TinhThanh
        except Exception:
            logger.warning("Khong import duoc apps.places.models trong planning post-process", exc_info=True)
            return {
                "province_id": None,
                "place_ids": set(),
                "by_id": {},
                "by_name": {},
                "by_name_contains": [],
            }

        province = None
        resolved_prov = state.get("resolved_destination_province") or {}
        if resolved_prov.get("maTinhThanh"):
            province = TinhThanh.objects.filter(maTinhThanh=resolved_prov["maTinhThanh"]).first()
        if province is None:
            from services.admin_normalization import UNITS_BY_CODE, resolve_tourism_destination
            td = resolve_tourism_destination(destination)
            if td:
                unit = UNITS_BY_CODE.get(td.current_province_code)
                parent_name = unit.official_name if unit else td.historical_province
                if parent_name:
                    province = (
                        TinhThanh.objects.filter(tenTinhThanh__iexact=parent_name).first()
                        or TinhThanh.objects.filter(tenTinhThanh__icontains=parent_name).first()
                    )
        if province is None:
            province = (
                TinhThanh.objects.filter(tenTinhThanh__iexact=destination).first()
                or TinhThanh.objects.filter(tenTinhThanh__icontains=destination).first()
            )
        if province is None:
            return {
                "province_id": None,
                "place_ids": set(),
                "by_id": {},
                "by_name": {},
                "by_name_contains": [],
            }

        base_qs = DiaDiem.objects.filter(maTinhThanh=province, trangThai='active').only(
            "maDiaDiem", "tenDiaDiem", "diaChi", "loaiDiaDiem", "moTa", "dacDiem"
        )
        sub_area = str(resolved_prov.get("sub_area") or "").strip()
        anchor = resolved_prov.get("anchor_coords")
        if not sub_area or not anchor:
            from services.admin_normalization import resolve_tourism_destination
            td_sub = resolve_tourism_destination(destination)
            if td_sub:
                sub_area = sub_area or td_sub.display_name
                anchor = anchor or list(td_sub.center)

        places = []
        if sub_area and sub_area.lower() not in str(province.tenTinhThanh or "").lower():
            from django.db.models import Q
            area_q = Q(diaChi__icontains=sub_area) | Q(tenDiaDiem__icontains=sub_area)
            if isinstance(anchor, (list, tuple)) and len(anchor) >= 2:
                a_lat, a_lon = float(anchor[0]), float(anchor[1])
                area_q = area_q | Q(
                    viDo__gte=a_lat - 0.25,
                    viDo__lte=a_lat + 0.25,
                    kinhDo__gte=a_lon - 0.25,
                    kinhDo__lte=a_lon + 0.25,
                )
            places = list(base_qs.filter(area_q))
        if not places:
            places = list(base_qs)
        by_id: Dict[str, Dict[str, Any]] = {}
        by_name: Dict[str, Dict[str, Any]] = {}
        by_name_contains: List[Tuple[str, Dict[str, Any]]] = []
        category_candidates: Dict[str, List[Dict[str, Any]]] = {
            "restaurant": [],
            "hotel": [],
            "activity": [],
        }

        for place in places:
            place_payload = {
                "maDiaDiem": place.maDiaDiem,
                "name": place.tenDiaDiem,
                "tenDiaDiem": place.tenDiaDiem,
                "address": place.diaChi,
                "diaChi": place.diaChi,
                "category": place.loaiDiaDiem,
                "type": place.loaiDiaDiem,
                "description": place.moTa or place.dacDiem or "",
                "moTa": place.moTa or place.dacDiem or "",
            }
            by_id[str(place.maDiaDiem)] = place_payload
            normalized_name = normalize_location_text(place.tenDiaDiem)
            if normalized_name and normalized_name not in by_name:
                by_name[normalized_name] = place_payload
                by_name_contains.append((normalized_name, place_payload))

            normalized_type = normalize_location_text(place.loaiDiaDiem)
            if normalized_type == "nha hang":
                category_candidates["restaurant"].append(place_payload)
            elif normalized_type == "khach san":
                category_candidates["hotel"].append(place_payload)
            else:
                category_candidates["activity"].append(place_payload)

        def append_state_candidates(group_key: str, target_key: str) -> None:
            for place in state.get(group_key, []) or []:
                if not isinstance(place, dict):
                    continue
                candidate_id = place.get("maDiaDiem") or place.get("place_id") or place.get("id")
                candidate_key = str(candidate_id) if candidate_id not in (None, "") else ""
                if candidate_key and candidate_key in by_id:
                    category_candidates[target_key].insert(0, by_id[candidate_key])

        append_state_candidates("restaurants", "restaurant")
        append_state_candidates("hotels", "hotel")
        append_state_candidates("activities", "activity")

        return {
            "province_id": province.maTinhThanh,
            "place_ids": set(by_id.keys()),
            "by_id": by_id,
            "by_name": by_name,
            "by_name_contains": by_name_contains,
            "category_candidates": category_candidates,
        }

    def _resolve_grounded_place(
        self,
        item: Dict[str, Any],
        source_place: Dict[str, Any],
        province_place_context: Dict[str, Any],
    ) -> Tuple[Optional[str], Dict[str, Any], str]:
        """Co gang resolve timeline item ve place_id that cua tinh dich."""
        province_ids = province_place_context.get("place_ids") or set()
        by_id = province_place_context.get("by_id") or {}
        by_name = province_place_context.get("by_name") or {}
        by_name_contains = province_place_context.get("by_name_contains") or []
        category_candidates = province_place_context.get("category_candidates") or {}

        def resolve_candidate_id(value: Any) -> Optional[Tuple[str, Dict[str, Any]]]:
            if value in (None, ""):
                return None
            candidate_id = str(value)
            if candidate_id in province_ids:
                return candidate_id, by_id.get(candidate_id, {})
            return None

        for candidate in (
            item.get("place_id"),
            source_place.get("maDiaDiem"),
            source_place.get("place_id"),
            source_place.get("id"),
            source_place.get("ma_dia_diem"),
        ):
            resolved = resolve_candidate_id(candidate)
            if resolved:
                return *resolved, 'matched'

        name_candidates = [
            item.get("activity_name"),
            source_place.get("name"),
            source_place.get("tenDiaDiem"),
        ]
        for name in name_candidates:
            normalized_name = normalize_location_text(str(name or ""))
            if not normalized_name:
                continue
            matched_place = by_name.get(normalized_name)
            if matched_place:
                return str(matched_place["maDiaDiem"]), matched_place, 'matched'

            contains_matches = [
                place_payload
                for place_name, place_payload in by_name_contains
                if normalized_name in place_name or place_name in normalized_name
            ]
            if len(contains_matches) == 1:
                matched_place = contains_matches[0]
                return str(matched_place["maDiaDiem"]), matched_place, 'matched'

        normalized_activity_name = normalize_location_text(str(item.get("activity_name") or ""))
        if normalized_activity_name:
            candidate_bucket = "activity"
            if "nha hang" in normalized_activity_name or "hai san" in normalized_activity_name or "an " in normalized_activity_name:
                candidate_bucket = "restaurant"
            elif "khach san" in normalized_activity_name or "hotel" in normalized_activity_name or "resort" in normalized_activity_name:
                candidate_bucket = "hotel"

            bucket_items = category_candidates.get(candidate_bucket) or category_candidates.get("activity") or []
            if bucket_items:
                matched_place = bucket_items[0]
                return str(matched_place["maDiaDiem"]), matched_place, 'fallback'

        return (
            str(item.get("place_id")) if item.get("place_id") not in (None, "") else None,
            source_place,
            'unmatched',
        )

    def _normalize_transport_to_next(self, transport: Dict[str, Any]) -> Dict[str, Any]:
        """Siết logic thời gian di bo ve dung 4-5 km/h."""
        normalized = {
            "mode": str(transport.get("mode") or "Taxi"),
            "duration_mins": self._to_int(transport.get("duration_mins"), default=15),
            "distance_km": self._to_float(transport.get("distance_km"), default=0.0),
        }

        mode_normalized = normalize_location_text(normalized["mode"])
        distance_km = max(normalized["distance_km"], 0.0)
        is_walking = mode_normalized in {"di bo", "walking", "walk", "foot"}

        if is_walking and distance_km > 0:
            min_duration = math.ceil((distance_km / 5.0) * 60)
            max_duration = math.ceil((distance_km / 4.0) * 60)
            expected_duration = max(1, round((distance_km / 4.5) * 60))

            if normalized["duration_mins"] < min_duration or normalized["duration_mins"] > max_duration:
                normalized["duration_mins"] = expected_duration
                normalized["mode"] = "Di bo"

        return normalized

    def _ensure_specific_local_hint(
        self,
        local_hint: str,
        source_place: Dict[str, Any],
        state: Dict[str, Any],
    ) -> str:
        """Buoc local_hint bam sat dac tinh that cua dia diem."""
        if self._looks_specific_enough(local_hint, source_place):
            return str(local_hint).strip()

        place_name = source_place.get("name") or source_place.get("tenDiaDiem") or "dia diem nay"
        address = source_place.get("address") or source_place.get("diaChi") or state.get("destination", "")
        description = self._truncate_sentence(
            source_place.get("description") or source_place.get("moTa") or ""
        )
        category = source_place.get("category") or source_place.get("type") or "tham quan"

        details: List[str] = [f"{place_name} thuoc nhom {category}"]
        if address:
            details.append(f"nam o {address}")
        if description:
            details.append(description)

        return "; ".join(details)

    def _ensure_specific_plan_b(
        self,
        fallback: Dict[str, Any],
        source_place: Dict[str, Any],
        state: Dict[str, Any],
    ) -> Dict[str, Any]:
        """Buoc plan B co ly do ca nhan hoa theo dia diem goc."""
        name = str(fallback.get("name") or "").strip()
        reason = str(fallback.get("reason") or "").strip()
        if name and self._looks_specific_enough(reason, source_place):
            return {
                "place_id": None if fallback.get("place_id") in ("", None) else str(fallback.get("place_id")),
                "name": name,
                "reason": reason,
            }

        place_name = source_place.get("name") or source_place.get("tenDiaDiem") or "dia diem goc"
        address = source_place.get("address") or source_place.get("diaChi") or state.get("destination", "")
        category = source_place.get("category") or source_place.get("type") or "ngoai troi"
        normalized_category = normalize_location_text(str(category))
        if any(keyword in normalized_category for keyword in ("bien", "sightseeing", "entertainment", "giai tri", "dia danh")):
            fallback_name = name or f"Quan ca phe hoac bao tang gan {place_name}"
            fallback_reason = (
                f"Neu {place_name} bi anh huong boi mua nang hoac dong khach, chuyen sang diem indoor gan {address} "
                f"de van giu duoc chu de tham quan quanh khu vuc."
            )
        else:
            fallback_name = name or f"Dia diem trong nha gan {place_name}"
            fallback_reason = (
                f"Phuong an du phong giu lich trinh trong cung khu vuc {address} neu {place_name} tam ngung phuc vu "
                f"hoac dieu kien tai cho khong phu hop."
            )

        return {
            "place_id": None if fallback.get("place_id") in ("", None) else str(fallback.get("place_id")),
            "name": fallback_name,
            "reason": fallback_reason,
        }

    def _looks_specific_enough(self, text: str, source_place: Dict[str, Any]) -> bool:
        if not text:
            return False

        normalized_text = normalize_location_text(text)
        if not normalized_text:
            return False

        generic_patterns = [
            "kiem tra thoi tiet truoc khi di chuyen",
            "uu tien di som hon gio cao diem",
            "du phong neu troi mua",
            "diem indoor du phong",
            "quan cafe hoac bao tang gan",
        ]
        if any(pattern in normalized_text for pattern in generic_patterns):
            return False

        source_tokens = self._extract_specific_tokens(source_place)
        if not source_tokens:
            return True
        return any(token in normalized_text for token in source_tokens)

    def _extract_specific_tokens(self, source_place: Dict[str, Any]) -> List[str]:
        values = [
            source_place.get("name"),
            source_place.get("tenDiaDiem"),
            source_place.get("address"),
            source_place.get("diaChi"),
            source_place.get("category"),
            source_place.get("type"),
        ]
        description = source_place.get("description") or source_place.get("moTa") or ""
        values.extend(re.split(r"[,.!;:()\n]+", str(description)))

        tokens: List[str] = []
        for value in values:
            normalized = normalize_location_text(str(value or ""))
            if len(normalized) >= 4:
                tokens.append(normalized)
        return tokens

    def _truncate_sentence(self, text: str, max_words: int = 14) -> str:
        words = str(text or "").split()
        if not words:
            return ""
        shortened = " ".join(words[:max_words]).strip()
        return shortened.rstrip(".,;: ")

    def _build_fallback_structured_payload(
        self,
        state: Dict[str, Any],
        itinerary: Dict[str, Any],
    ) -> Dict[str, Any]:
        """Dong goi schema cuoi cung theo rule-based de giu fail-safe cho monolith."""
        budget_section = self._build_budget_analytics(state)
        daily_itinerary = self._build_daily_itinerary(itinerary, state)
        total_distance_km = self._estimate_total_distance_km(state, daily_itinerary)
        total_estimated_cost = self._estimate_total_cost(state, budget_section)

        payload = {
            "trip_overview": {
                "total_distance_km": total_distance_km,
                "total_estimated_cost": total_estimated_cost,
                "fitness_level_required": self._estimate_fitness_level(state, daily_itinerary),
            },
            "daily_itinerary": daily_itinerary,
            "budget_analytics": budget_section,
            "packing_checklist": self._build_packing_checklist(state),
        }
        return payload

    def _build_budget_analytics(self, state: Dict[str, Any]) -> Dict[str, int]:
        """Tong hop budget theo schema output cuoi."""
        accommodation_total = self._to_int(state.get("accommodation_cost"))

        flight_data = state.get("flight") or {}
        flight_total = self._extract_price(flight_data)
        # The workflow's transport_cost already includes the ticket price.
        transportation_total = self._to_int(state["transport_cost"]) if state.get("transport_cost") is not None else flight_total

        activities_total = self._to_int(state.get("activities_cost"))
        food_total = self._to_int(state.get("dining_cost"))

        budget = state.get("budget") or {}
        budget_breakdown = budget.get("breakdown") if isinstance(budget, dict) else {}
        if isinstance(budget_breakdown, dict):
            accommodation_total = max(
                accommodation_total,
                self._to_int(budget_breakdown.get("accommodation")),
            )
            transportation_total = max(
                transportation_total,
                self._to_int(budget_breakdown.get("transport")),
            )
            activities_total = max(
                activities_total,
                self._to_int(budget_breakdown.get("activities")),
            )
            food_total = max(
                food_total,
                self._to_int(budget_breakdown.get("dining")),
            )

        subtotal = accommodation_total + transportation_total + food_total + activities_total
        emergency_buffer = max(self._to_int(subtotal * 0.12), 50000 if subtotal > 0 else 0)

        return {
            "accommodation_total": accommodation_total,
            "transportation_total": transportation_total,
            "food_total": food_total,
            "activities_total": activities_total,
            "emergency_buffer": emergency_buffer,
        }

    def _build_daily_itinerary(
        self,
        itinerary: Dict[str, Any],
        state: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        """Chuyen raw itinerary thanh daily_itinerary theo schema moi."""
        itinerary_days = itinerary.get("itinerary", []) if isinstance(itinerary, dict) else []
        normalized_days: List[Dict[str, Any]] = []

        for day_index, day_plan in enumerate(itinerary_days, start=1):
            if not isinstance(day_plan, dict):
                continue

            timeline_items = self._build_timeline_items(day_plan, day_index, state)
            normalized_days.append(
                {
                    "day": self._to_int(day_plan.get("day"), default=day_index),
                    "date": day_plan.get("date") or self._estimate_date(state, day_index),
                    "theme": day_plan.get("theme") or day_plan.get("summary") or f"Ngay {day_index}",
                    "timeline": timeline_items,
                }
            )

        return self._optimize_spatial_daily_itinerary(normalized_days, state)

    def _build_timeline_items(
        self,
        day_plan: Dict[str, Any],
        day_index: int,
        state: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        """Chuan hoa timeline tung ngay sang schema FullTravelPlanOutput."""
        raw_timeline = day_plan.get("timeline", []) or []
        normalized_items: List[Dict[str, Any]] = []

        filtered_items = [
            item
            for item in raw_timeline
            if isinstance(item, dict) and item.get("type") in {"activity", "meal", "free_time"}
        ]

        if not filtered_items:
            # Fallback neu timeline trong planning tools khong co du lieu phu hop.
            filtered_items = self._build_items_from_activities(day_plan)

        for index, item in enumerate(filtered_items):
            source_place = self._extract_source_place(item)
            place_id = self._extract_place_id(source_place, day_index=day_index, item_index=index + 1)
            next_item = filtered_items[index + 1] if index + 1 < len(filtered_items) else None

            time_start = item.get("time") or item.get("time_start") or self._estimate_time_start(index)
            time_end = self._estimate_time_end(time_start, next_item, source_place=source_place, item=item)

            activity_name = (
                source_place.get("name")
                or item.get("activity")
                or item.get("label")
                or f"Hoat dong {index + 1}"
            )
            cost = self._estimate_item_cost(source_place, item, time_start=time_start)
            raw_hint = self._build_local_hint(item, source_place, state)
            sanitized_hint = self._sanitize_time_of_day_hint(raw_hint, time_start, activity_name)

            normalized_items.append(
                {
                    "time_start": time_start,
                    "time_end": time_end,
                    "place_id": place_id,
                    "activity_name": activity_name,
                    "cost": cost,
                    "transport_to_next": self._build_transport_to_next(item, source_place),
                    "local_hint": sanitized_hint,
                    "plan_b_fallback": self._build_plan_b_fallback(source_place, item),
                    "_coordinates": extract_coordinates(source_place) or extract_coordinates(item),
                    "_original_day": day_index,
                    "_original_index": index,
                }
            )

        return normalized_items

    def _optimize_spatial_daily_itinerary(
        self,
        normalized_days: List[Dict[str, Any]],
        state: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        """Redistribute and reorder routeable POIs using K-means and 2-opt."""
        if not normalized_days:
            return []

        target_day_count = max(
            1,
            self._to_int(state.get("days"), default=len(normalized_days)) or len(normalized_days),
        )
        all_items: List[Dict[str, Any]] = []
        day_shells: List[Dict[str, Any]] = []

        for day_index in range(target_day_count):
            source_day = normalized_days[day_index] if day_index < len(normalized_days) else {}
            day_shells.append(
                {
                    "day": day_index + 1,
                    "date": source_day.get("date") or self._estimate_date(state, day_index + 1),
                    "theme": source_day.get("theme") or f"Ngay {day_index + 1}",
                    "timeline": [],
                }
            )

        seen_attraction_ids: set[str] = set()
        for fallback_day_index, day in enumerate(normalized_days, start=1):
            for item_index, item in enumerate(day.get("timeline", [])):
                pid = str(item.get("place_id") or "").strip()
                act_lower = str(item.get("activity_name") or "").lower()
                hint_lower = str(item.get("local_hint") or "").lower()
                is_meal_or_rest = (
                    pid.startswith("day")
                    or pid.startswith("transit_")
                    or pid.startswith("family_")
                    or any(tok in hint_lower for tok in ("bữa sáng", "bữa trưa", "bữa tối"))
                    or any(tok in act_lower for tok in ("nghỉ trưa", "tự chọn", "trạm dừng"))
                )
                if pid.isdigit() and not is_meal_or_rest:
                    if pid in seen_attraction_ids:
                        continue
                    seen_attraction_ids.add(pid)
                item.setdefault("_original_day", fallback_day_index)
                item.setdefault("_original_index", item_index)
                item["_time_slot_key"] = self._time_sort_key(item.get("time_start"))
                all_items.append(item)

        routeable_items = [item for item in all_items if item.get("_coordinates")]
        non_routeable_items = [item for item in all_items if not item.get("_coordinates")]

        if routeable_items:
            from services.route_optimizer import get_route_optimization_service

            clustered_routeables = get_route_optimization_service().cluster_pois_by_days(
                routeable_items,
                num_days=target_day_count,
                coord_getter=lambda item: item.get("_coordinates"),
            )
        else:
            clustered_routeables = [[] for _ in range(target_day_count)]

        for day_index, clustered_items in enumerate(clustered_routeables):
            day_shells[day_index]["timeline"].extend(clustered_items)

        for item in non_routeable_items:
            original_day_index = min(
                max(self._to_int(item.get("_original_day"), default=1), 1),
                target_day_count,
            ) - 1
            day_shells[original_day_index]["timeline"].append(item)

        finalized_days: List[Dict[str, Any]] = []
        for day in day_shells:
            timeline = self._finalize_day_route(day.get("timeline", []))
            route_flow = [
                str(item.get("place_id"))
                for item in timeline
                if item.get("place_id") not in (None, "")
            ]
            finalized_days.append(
                {
                    "day": day["day"],
                    "date": day["date"],
                    "theme": day["theme"],
                    "route_flow": route_flow,
                    "timeline": timeline,
                }
            )

        return finalized_days

    def _finalize_day_route(self, items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        if not items:
            return []

        ordered_items = sorted(
            items,
            key=lambda item: (
                self._to_int(item.get("_time_slot_key"), default=0),
                self._to_int(item.get("_original_day"), default=0),
                self._to_int(item.get("_original_index"), default=0),
            ),
        )
        routeable_positions = [
            index for index, item in enumerate(ordered_items) if item.get("_coordinates")
        ]
        routeable_items = [ordered_items[index] for index in routeable_positions]

        from services.route_optimizer import get_route_optimization_service

        opt_day = get_route_optimization_service().optimize_day_route_2opt(
            routeable_items,
            coord_getter=lambda item: item.get("_coordinates"),
        )
        for slot_index, route_item in zip(routeable_positions, opt_day.ordered_pois):
            ordered_items[slot_index] = route_item

        finalized: List[Dict[str, Any]] = []
        for index, item in enumerate(ordered_items):
            next_item = ordered_items[index + 1] if index + 1 < len(ordered_items) else None
            updated_item = dict(item)
            updated_item["transport_to_next"] = self._rebuild_transport_segment(item, next_item)
            finalized.append(self._strip_internal_timeline_fields(updated_item))

        return finalized

    def _rebuild_transport_segment(
        self,
        current_item: Dict[str, Any],
        next_item: Optional[Dict[str, Any]],
    ) -> Dict[str, Any]:
        current_coords = current_item.get("_coordinates")
        next_coords = next_item.get("_coordinates") if next_item else None
        if current_coords and next_coords:
            distance_km = haversine_km(current_coords, next_coords)
            return estimate_transport_profile(distance_km)
        if not next_item:
            return estimate_transport_profile(0.0)
        return self._normalize_transport_to_next(current_item.get("transport_to_next") or {})

    def _strip_internal_timeline_fields(self, item: Dict[str, Any]) -> Dict[str, Any]:
        return {
            key: value
            for key, value in item.items()
            if not str(key).startswith("_")
        }

    def _time_sort_key(self, time_value: Any) -> int:
        if isinstance(time_value, str) and ":" in time_value:
            try:
                parsed_time = datetime.strptime(time_value, "%H:%M")
                return parsed_time.hour * 60 + parsed_time.minute
            except ValueError:
                return 0
        return 0

    def _build_items_from_activities(self, day_plan: Dict[str, Any]) -> List[Dict[str, Any]]:
        """Dung activities phan bo theo ngay neu timeline goc khong du tot de map."""
        items: List[Dict[str, Any]] = []
        for activity_entry in day_plan.get("activities", []) or []:
            if not isinstance(activity_entry, dict):
                continue
            activity_details = activity_entry.get("activity") if isinstance(activity_entry.get("activity"), dict) else activity_entry
            items.append(
                {
                    "type": "activity",
                    "time": activity_entry.get("time") or "09:00",
                    "activity": activity_details.get("name", "Hoat dong"),
                    "activity_details": activity_details,
                    "description": activity_entry.get("description", ""),
                    "travel_time_minutes": activity_entry.get("travel_time_minutes", 15),
                }
            )
        return items

    def _extract_source_place(self, item: Dict[str, Any]) -> Dict[str, Any]:
        """Lay dict dia diem goc tu timeline item."""
        if isinstance(item.get("activity_details"), dict):
            return item["activity_details"]
        if isinstance(item.get("restaurant"), dict):
            return item["restaurant"]
        if isinstance(item.get("activity"), dict):
            return item["activity"]
        return {}

    def _extract_place_id(
        self,
        source_place: Dict[str, Any],
        day_index: int,
        item_index: int,
    ) -> str:
        """Lay ma dia diem uu tien tu DB, neu khong co thi tao id on dinh de khong rong."""
        candidate_fields = [
            "maDiaDiem",
            "place_id",
            "id",
            "ma_dia_diem",
        ]
        for field in candidate_fields:
            value = source_place.get(field)
            if value not in (None, ""):
                return str(value)

        name = str(source_place.get("name", "")).strip()
        if name:
            slug = "_".join(name.lower().split())
            return f"fallback_{slug}"

        return f"day{day_index}_item{item_index}"

    def _estimate_time_start(self, index: int) -> str:
        """Fallback gio bat dau neu timeline goc khong co time."""
        base_hour = 8 + index * 2
        return f"{min(base_hour, 22):02d}:00"

    def _estimate_time_end(
        self,
        time_start: str,
        next_item: Optional[Dict[str, Any]],
        source_place: Optional[Dict[str, Any]] = None,
        item: Optional[Dict[str, Any]] = None,
    ) -> str:
        """Tinh gio ket thuc theo gioi han thoi luong hop ly cua tung loai POI."""
        from services.poi_eligibility import assess_poi_eligibility

        merged = {**(source_place or {}), **(item or {})}
        slot_type = "meal" if (item and item.get("type") == "meal") else "activity"
        elig = assess_poi_eligibility(merged, slot_type=slot_type)
        min_m = int(elig.get("min_duration_mins") or 60)
        rec_m = int(elig.get("recommended_duration_mins") or 90)
        max_m = int(elig.get("max_duration_mins") or 150)

        try:
            start_dt = datetime.strptime(time_start, "%H:%M")
        except ValueError:
            return "23:00"

        chosen_mins = rec_m
        if next_item:
            next_time = next_item.get("time") or next_item.get("time_start")
            if isinstance(next_time, str) and ":" in next_time:
                try:
                    next_dt = datetime.strptime(next_time, "%H:%M")
                    gap_mins = int((next_dt - start_dt).total_seconds() // 60)
                    if min_m <= gap_mins <= max_m:
                        chosen_mins = gap_mins
                    elif gap_mins > max_m:
                        chosen_mins = rec_m
                except ValueError:
                    pass

        return (start_dt + timedelta(minutes=chosen_mins)).strftime("%H:%M")

    def _sanitize_time_of_day_hint(self, hint: str, time_start: str, activity_name: str) -> str:
        """Dam bao mo ta khop khung gio thuc te, khong ghi 'Bat dau ngay moi' vao buoi chieu/toi."""
        text = str(hint or "").strip()
        if not text:
            return text
        try:
            hour = int(str(time_start or "09:00").split(":")[0])
        except (ValueError, IndexError):
            hour = 9

        lowered = normalize_location_text(text.replace("đ", "d").replace("Đ", "D"))
        if hour >= 12 and ("bat dau ngay moi" in lowered or "bua sang" in lowered):
            period_phrase = "Khám phá buổi chiều tại" if hour < 17 else "Trải nghiệm buổi tối tại"
            if "bat dau ngay moi" in lowered:
                return f"{period_phrase} {activity_name}".strip()
            if "bua sang" in lowered and hour < 16:
                return f"Thưởng thức bữa trưa tại {activity_name}".strip()
            if "bua sang" in lowered:
                return f"Thưởng thức bữa tối tại {activity_name}".strip()
        return text

    def _build_transport_to_next(
        self,
        item: Dict[str, Any],
        source_place: Dict[str, Any],
    ) -> Dict[str, Any]:
        """Dong goi thong tin di chuyen chang tiep theo."""
        duration_mins = self._to_int(item.get("travel_time_minutes"), default=15)
        distance_km = self._to_float(
            source_place.get("distance_km", item.get("distance_km", 0.0)),
            default=0.0,
        )
        mode = source_place.get("transport_mode") or item.get("transport_mode") or "Taxi"
        return {
            "mode": str(mode),
            "duration_mins": duration_mins,
            "distance_km": distance_km,
        }

    def _build_local_hint(
        self,
        item: Dict[str, Any],
        source_place: Dict[str, Any],
        state: Dict[str, Any],
    ) -> str:
        """Tao local_hint tu description/tips co san, neu khong co thi chen huong dan an toan."""
        existing_hint = (
            source_place.get("local_hint")
            or item.get("local_hint")
            or item.get("description")
        )
        if existing_hint:
            return str(existing_hint)

        destination = state.get("destination", "diem den")
        item_type = item.get("type", "activity")
        if item_type == "meal":
            return (
                f"Tai {destination}, nen hoi gia truoc khi goi mon va uu tien quan dong "
                "nguoi dia phuong de tranh phu thu bat ngo."
            )
        return (
            f"Kiem tra thoi tiet truoc khi di chuyen tai {destination}, di som hon gio cao diem "
            "neu diem nay nam ngoai troi hoac thu hut dong khach."
        )

    def _build_plan_b_fallback(
        self,
        source_place: Dict[str, Any],
        item: Dict[str, Any],
    ) -> Dict[str, Any]:
        """Tao plan B indoor an toan neu du lieu nguon chua tra ve san."""
        fallback = source_place.get("plan_b_fallback")
        if isinstance(fallback, dict):
            return {
                "place_id": None if fallback.get("place_id") in ("", None) else str(fallback.get("place_id")),
                "name": str(fallback.get("name") or "Diem indoor du phong"),
                "reason": str(
                    fallback.get("reason")
                    or "Du phong neu thoi tiet xau hoac lich trinh ngoai troi khong phu hop."
                ),
            }

        name = source_place.get("name") or item.get("activity") or "khu vuc tham quan"
        return {
            "place_id": None,
            "name": f"Quan cafe hoac bao tang gan {name}",
            "reason": "Du phong neu troi mua lon, qua nang hoac diem ngoai troi tam dong cua.",
        }

    def _estimate_item_cost(
        self,
        source_place: Dict[str, Any],
        item: Dict[str, Any],
        time_start: str = "12:00",
    ) -> int:
        """Uoc tinh chi phi tai diem tu cac field gia pho bien."""
        candidate_values = [
            item.get("cost"),
            source_place.get("giaVe"),
            source_place.get("price"),
            source_place.get("estimated_cost"),
            source_place.get("price_avg_vnd"),
        ]
        for value in candidate_values:
            result = self._to_int(value, default=-1)
            if result > 0:
                return result
        is_meal = (
            item.get("type") == "meal"
            or item.get("slot_type") == "meal"
            or str(source_place.get("category") or source_place.get("loaiDiaDiem") or "").lower() == "nha_hang"
        )
        if is_meal:
            try:
                hour = int(str(time_start or "12:00").split(":")[0])
            except (ValueError, IndexError):
                hour = 12
            if hour < 10:
                return 100000
            if hour < 16:
                return 180000
            return 220000
        for value in candidate_values:
            result = self._to_int(value, default=-1)
            if result == 0:
                return 0
        return 0

    def _estimate_total_distance_km(
        self,
        state: Dict[str, Any],
        daily_itinerary: List[Dict[str, Any]],
    ) -> float:
        """Tinh tong quang duong noi do uoc tinh."""
        transport = state.get("transport") or {}
        for key in ("distance_km", "total_distance_km"):
            if transport.get(key) is not None:
                return round(self._to_float(transport.get(key), default=0.0), 2)

        total_distance = 0.0
        for day in daily_itinerary:
            for item in day.get("timeline", []):
                total_distance += self._to_float(
                    item.get("transport_to_next", {}).get("distance_km"),
                    default=0.0,
                )
        return round(total_distance, 2)

    def _estimate_total_cost(
        self,
        state: Dict[str, Any],
        budget_section: Dict[str, int],
    ) -> int:
        """Lay tong chi phi uu tien tu budget agent, fallback sang tong cac nhom."""
        budget = state.get("budget") or {}
        candidate_values = [
            budget.get("total_vnd") if isinstance(budget, dict) else None,
            budget.get("total") if isinstance(budget, dict) else None,
            state.get("total_cost"),
            state.get("max_budget"),
        ]
        for value in candidate_values:
            result = self._to_int(value, default=-1)
            if result >= 0:
                return result

        return sum(budget_section.values())

    def _estimate_fitness_level(
        self,
        state: Dict[str, Any],
        daily_itinerary: List[Dict[str, Any]],
    ) -> str:
        """Uoc tinh muc do van dong tu so moc hoat dong va phong cach."""
        travel_style = str(state.get("travel_style", "standard")).lower()
        total_items = sum(len(day.get("timeline", [])) for day in daily_itinerary)
        days = max(self._to_int(state.get("days"), default=1), 1)
        average_items_per_day = total_items / days if days else total_items

        if "adventure" in travel_style or average_items_per_day >= 5:
            return "Cao"
        if average_items_per_day >= 3:
            return "Trung binh"
        return "Thap"

    def _build_packing_checklist(self, state: Dict[str, Any]) -> Dict[str, List[str]]:
        """Tao packing list fail-safe dua tren diem den, so ngay va phong cach."""
        destination = str(state.get("destination", "")).lower()
        interests = [str(item).lower() for item in (state.get("interests") or [])]

        documents = [
            "CCCD hoac ho chieu con hieu luc",
            "Thong tin dat phong va ma dat dich vu",
            "The thanh toan va mot it tien mat menh gia nho",
        ]
        clothing = [
            "Quan ao thoang nhe phu hop thoi tiet diem den",
            "Giay di bo em chan hoac giay chong truot",
            "Ao khoac mong de dung khi di chuyen som hoac toi",
        ]
        medical = [
            "Thuoc dau bung, ha sot va di ung co ban",
            "Kem chong nang va xit chong con trung",
            "Bang ca nhan va dung dich sat khuan mini",
        ]

        coastal_keywords = ["bien", "dao", "phu quoc", "nha trang", "da nang", "vung tau"]
        mountain_keywords = ["sapa", "ha giang", "tay bac", "cao bang", "da lat", "moc chau"]
        spiritual_keywords = {"religious", "cultural", "temple", "pagoda"}

        if any(keyword in destination for keyword in coastal_keywords):
            clothing.append("Do nhanh kho va mu rong vanh cho lich trinh ven bien")
            medical.append("Goi dien giai va thuoc say song neu co di tau")

        if any(keyword in destination for keyword in mountain_keywords):
            clothing.append("Ao giu am nhe va tat day hon neu di vung cao")
            medical.append("Thuoc chong say xe neu cung duong deo dai")

        if spiritual_keywords.intersection(interests):
            clothing.append("Trang phuc kin dao neu co ghe chua, den hoac diem tam linh")

        return {
            "documents": documents,
            "clothing": clothing,
            "medical": medical,
        }

    def _estimate_date(self, state: Dict[str, Any], day_index: int) -> str:
        """Tinh ngay fallback tu start_date va so thu tu ngay."""
        start_date = state.get("start_date")
        if not start_date:
            return "1970-01-01"
        try:
            start_dt = datetime.strptime(start_date, "%Y-%m-%d")
            return (start_dt + timedelta(days=day_index - 1)).strftime("%Y-%m-%d")
        except ValueError:
            return "1970-01-01"

    def _extract_price(self, data: Dict[str, Any]) -> int:
        """Lay gia tu dict theo mot so ten field thuong gap."""
        if not isinstance(data, dict):
            return 0
        for field in ("price", "total_price", "amount", "price_vnd", "min_price"):
            if data.get(field) is not None:
                return self._to_int(data.get(field))
        return 0

    def _to_float(self, value: Any, default: float = 0.0) -> float:
        """Chuyen doi float an toan."""
        if value is None:
            return default
        try:
            if isinstance(value, str):
                value = value.strip().replace(",", "")
            return float(value)
        except (TypeError, ValueError, AttributeError):
            return default

    def _to_int(self, value: Any, default: int = 0) -> int:
        """Chuyen doi int an toan."""
        if value is None:
            return default
        try:
            if isinstance(value, str):
                value = value.strip().replace(",", "")
            return int(float(value))
        except (TypeError, ValueError, AttributeError):
            return default

    def _model_dump(self, model: FullTravelPlanOutput) -> Dict[str, Any]:
        """Tuong thich giua Pydantic v1 va v2."""
        if hasattr(model, "model_dump"):
            return model.model_dump()
        return model.dict()
