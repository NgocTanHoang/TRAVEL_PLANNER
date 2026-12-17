"""Deterministic Itinerary Validator & Safe Auto-Repair Service.

Classifies findings into ERROR | WARNING | UNKNOWN | VALID across 9 constraints:
1. Time overlaps
2. Road / Haversine travel-time feasibility between consecutive stops
3. Known opening hours vs unknown opening hours
4. Minimum visit duration by POI subtype
5. Cross-day POI duplicates
6. Parent-child complex splits (e.g. Ba Na Hills & Golden Bridge)
7. Tourist & dine-in meal eligibility
8. Realistic hotel check-in (>= 14:00) / check-out (<= 12:00)
9. Airport / train station departure buffers
"""
from __future__ import annotations

import copy
import re
import unicodedata
from typing import Any, Dict, List, Optional, Tuple

from agents.utils.spatial_routing import extract_coordinates, haversine_km
from services.poi_eligibility import assess_poi_eligibility, detect_complex_group

STATUS_ERROR = "ERROR"
STATUS_WARNING = "WARNING"
STATUS_UNKNOWN = "UNKNOWN"
STATUS_VALID = "VALID"


def _parse_hhmm(value: Any) -> Optional[int]:
    text = str(value or "").strip()
    m = re.match(r"^(\d{1,2}):(\d{2})$", text)
    if not m:
        return None
    hour, minute = int(m.group(1)), int(m.group(2))
    if 0 <= hour <= 23 and 0 <= minute <= 59:
        return hour * 60 + minute
    return None


def _fmt_hhmm(minutes: int) -> str:
    clamped = max(0, min(23 * 60 + 59, int(minutes)))
    return f"{clamped // 60:02d}:{clamped % 60:02d}"


def _norm_name(text: Any) -> str:
    raw = str(text or "").strip().replace("đ", "d").replace("Đ", "D")
    nfkd = unicodedata.normalize("NFKD", raw)
    no_marks = "".join(c for c in nfkd if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", " ", no_marks.lower()).strip()


def _is_locked(item: Dict[str, Any]) -> bool:
    return bool(item.get("user_locked") or item.get("locked"))


def _parse_opening_window(source_place: Dict[str, Any], item: Dict[str, Any]) -> Optional[Tuple[int, int]]:
    for container in (source_place, item):
        if not isinstance(container, dict):
            continue
        oh = str(container.get("opening_hours") or "").strip()
        if oh and "-" in oh:
            parts = [p.strip() for p in oh.split("-", 1)]
            o_min, c_min = _parse_hhmm(parts[0]), _parse_hhmm(parts[1])
            if o_min is not None and c_min is not None and c_min > o_min:
                return o_min, c_min
        o_raw = container.get("gioMoCua") or container.get("open_time")
        c_raw = container.get("gioDongCua") or container.get("close_time")
        o_min, c_min = _parse_hhmm(o_raw), _parse_hhmm(c_raw)
        if o_min is not None and c_min is not None and c_min > o_min:
            if not (o_min == 0 and c_min == 23 * 60 + 59):
                return o_min, c_min
    return None


def _infer_slot_type(item: Dict[str, Any], source_place: Dict[str, Any]) -> str:
    raw_type = str(item.get("slot_type") or item.get("type") or "").strip().lower()
    if raw_type in {"meal", "dining"}:
        return "meal"
    cat = str(source_place.get("category") or source_place.get("loaiDiaDiem") or item.get("category") or "").strip().lower()
    name_norm = _norm_name(item.get("activity_name") or source_place.get("name") or "")
    hint_norm = _norm_name(item.get("local_hint") or "")
    combined = f"{name_norm} {hint_norm}"
    if cat == "nha_hang" or any(kw in combined for kw in ("bua sang", "bua trua", "bua toi", "an trua", "an toi", "nha hang", "quan an")):
        return "meal"
    return "activity"


def _required_travel_minutes(
    curr_item: Dict[str, Any],
    next_item: Dict[str, Any],
    curr_source: Dict[str, Any],
    next_source: Dict[str, Any],
) -> int:
    transport = curr_item.get("transport_to_next") or {}
    reported = int(transport.get("duration_mins") or 0) if isinstance(transport, dict) else 0
    c1 = extract_coordinates(curr_source) or extract_coordinates(curr_item)
    c2 = extract_coordinates(next_source) or extract_coordinates(next_item)
    if c1 and c2:
        dist_km = haversine_km(c1, c2) * 1.3
        est_mins = max(5, int(round((dist_km / 28.0) * 60))) if dist_km > 0.3 else 5
        return max(reported, est_mins)
    return max(0, reported)


class ItineraryValidator:
    """Reusable deterministic validator and safe auto-repair engine for daily itineraries."""

    DEPARTURE_BUFFERS_MINS = {
        "flight": 120,
        "may bay": 120,
        "train": 45,
        "tau hoa": 45,
        "bus": 30,
        "xe khach": 30,
    }

    def validate_and_repair(
        self,
        daily_itinerary: List[Dict[str, Any]],
        *,
        source_index: Optional[Dict[str, Dict[str, Any]]] = None,
        trip_context: Optional[Dict[str, Any]] = None,
        auto_repair: bool = True,
    ) -> Dict[str, Any]:
        days = copy.deepcopy(list(daily_itinerary or []))
        source_map = source_index or {}
        context = trip_context or {}
        findings: List[Dict[str, Any]] = []

        def record(
            code: str,
            severity: str,
            day_num: int,
            item_index: Optional[int],
            item_name: str,
            message: str,
            auto_repaired: bool = False,
        ) -> None:
            findings.append(
                {
                    "code": code,
                    "severity": severity,
                    "day": day_num,
                    "item_index": item_index,
                    "item_name": item_name,
                    "message": message,
                    "auto_repaired": auto_repaired,
                }
            )

        # 1. Same-day & cross-day POI duplicates (skipping hotel/rest/midpoint slots)
        seen_places: Dict[str, int] = {}
        for day_idx, day in enumerate(days):
            day_num = int(day.get("day") or (day_idx + 1))
            cleaned_timeline: List[Dict[str, Any]] = []
            for item_idx, item in enumerate(day.get("timeline") or []):
                slot_type = str(item.get("slot_type") or "").strip().lower()
                if slot_type in {"hotel_checkin", "hotel_checkout", "rest", "road_midpoint"}:
                    cleaned_timeline.append(item)
                    continue
                pid = str(item.get("place_id") or "").strip()
                name = str(item.get("activity_name") or item.get("name") or "")
                key = f"id:{pid}" if pid and not pid.startswith(("fallback_", "day")) else f"name:{_norm_name(name)}"
                if key in seen_places:
                    same_day = seen_places[key] == day_num
                    can_repair = auto_repair and not _is_locked(item)
                    record(
                        "SAME_DAY_DUPLICATE" if same_day else "CROSS_DAY_DUPLICATE",
                        STATUS_ERROR,
                        day_num,
                        item_idx,
                        name,
                        (
                            f"'{name}' bị lặp lại trong Ngày {day_num}."
                            if same_day
                            else f"'{name}' bị lặp lại từ Ngày {seen_places[key]} sang Ngày {day_num}."
                        ),
                        auto_repaired=can_repair,
                    )
                    if can_repair:
                        continue
                else:
                    seen_places[key] = day_num
                cleaned_timeline.append(item)
            day["timeline"] = cleaned_timeline

        # 2. Parent-child complex grouping across days (e.g. Ba Na Hills & Golden Bridge)
        complex_anchor_day: Dict[str, int] = {}
        for day_idx, day in enumerate(days):
            day_num = int(day.get("day") or (day_idx + 1))
            for item in day.get("timeline") or []:
                pid = str(item.get("place_id") or "").strip()
                src = source_map.get(pid, {})
                name = str(item.get("activity_name") or src.get("name") or "")
                addr = str(src.get("address") or src.get("diaChi") or "")
                group_id, role = detect_complex_group(name, addr)
                if group_id:
                    if role == "parent":
                        complex_anchor_day[group_id] = day_idx
                    elif group_id not in complex_anchor_day:
                        complex_anchor_day[group_id] = day_idx

        for day_idx, day in enumerate(days):
            day_num = int(day.get("day") or (day_idx + 1))
            kept_items: List[Dict[str, Any]] = []
            for item_idx, item in enumerate(day.get("timeline") or []):
                pid = str(item.get("place_id") or "").strip()
                src = source_map.get(pid, {})
                name = str(item.get("activity_name") or src.get("name") or "")
                addr = str(src.get("address") or src.get("diaChi") or "")
                group_id, _ = detect_complex_group(name, addr)
                if group_id and group_id in complex_anchor_day and complex_anchor_day[group_id] != day_idx:
                    target_idx = complex_anchor_day[group_id]
                    target_day_num = int(days[target_idx].get("day") or (target_idx + 1))
                    can_repair = auto_repair and not _is_locked(item)
                    record(
                        "COMPLEX_SPLIT_ACROSS_DAYS",
                        STATUS_ERROR,
                        day_num,
                        item_idx,
                        name,
                        f"'{name}' thuộc quần thể cùng nhóm với Ngày {target_day_num} nhưng đang bị tách sang Ngày {day_num}.",
                        auto_repaired=can_repair,
                    )
                    if can_repair:
                        days[target_idx].setdefault("timeline", []).append(item)
                        continue
                kept_items.append(item)
            day["timeline"] = kept_items

        # 3. Per-day checks: eligibility, duration, opening hours, travel-time, overlaps
        for day_idx, day in enumerate(days):
            day_num = int(day.get("day") or (day_idx + 1))
            timeline = day.get("timeline") or []
            for item_idx, item in enumerate(timeline):
                pid = str(item.get("place_id") or "").strip()
                src = source_map.get(pid, {})
                merged = {**src, **item}
                name = str(item.get("activity_name") or src.get("name") or f"Mục {item_idx + 1}")
                slot_type = _infer_slot_type(item, src)
                elig = assess_poi_eligibility(merged, slot_type=slot_type)

                if slot_type == "activity" and not elig["tourist_eligible"]:
                    record(
                        "INELIGIBLE_TOURIST_POI",
                        STATUS_ERROR,
                        day_num,
                        item_idx,
                        name,
                        f"'{name}' không phù hợp làm điểm tham quan du lịch.",
                        auto_repaired=False,
                    )
                if slot_type == "meal" and not elig["dine_in_eligible"]:
                    record(
                        "INELIGIBLE_MEAL_POI",
                        STATUS_ERROR,
                        day_num,
                        item_idx,
                        name,
                        f"'{name}' chỉ giao hàng/mang về, không phù hợp dùng bữa tại chỗ.",
                        auto_repaired=False,
                    )

                # Opening hours
                window = _parse_opening_window(src, item)
                start_min = _parse_hhmm(item.get("time_start"))
                end_min = _parse_hhmm(item.get("time_end"))
                if window is None:
                    record(
                        "OPENING_HOURS_UNKNOWN",
                        STATUS_UNKNOWN,
                        day_num,
                        item_idx,
                        name,
                        f"Chưa có dữ liệu giờ mở cửa xác thực cho '{name}'.",
                        auto_repaired=False,
                    )
                elif start_min is not None and end_min is not None:
                    open_min, close_min = window
                    if start_min < open_min or end_min > close_min:
                        can_repair = auto_repair and not _is_locked(item)
                        dur = max(elig["min_duration_mins"], max(15, end_min - start_min))
                        repaired_flag = False
                        if can_repair and (open_min + dur <= close_min):
                            new_start = max(start_min, open_min)
                            if new_start + dur > close_min:
                                new_start = max(open_min, close_min - dur)
                            item["time_start"] = _fmt_hhmm(new_start)
                            item["time_end"] = _fmt_hhmm(new_start + dur)
                            repaired_flag = True
                        record(
                            "OUTSIDE_OPENING_HOURS",
                            STATUS_ERROR,
                            day_num,
                            item_idx,
                            name,
                            f"'{name}' được xếp ngoài giờ mở cửa ({_fmt_hhmm(open_min)}–{_fmt_hhmm(close_min)}).",
                            auto_repaired=repaired_flag,
                        )

                # Minimum and maximum visit duration
                start_min = _parse_hhmm(item.get("time_start"))
                end_min = _parse_hhmm(item.get("time_end"))
                if start_min is not None and end_min is not None:
                    scheduled_mins = end_min - start_min
                    min_req = elig["min_duration_mins"]
                    max_allowed = elig.get("max_duration_mins", 150)
                    rec_mins = elig.get("recommended_duration_mins", min_req)
                    if scheduled_mins < min_req:
                        can_repair = auto_repair and not _is_locked(item) and (start_min + min_req <= 23 * 60 + 30)
                        if can_repair:
                            item["time_end"] = _fmt_hhmm(start_min + min_req)
                        record(
                            "VISIT_DURATION_TOO_SHORT",
                            STATUS_ERROR,
                            day_num,
                            item_idx,
                            name,
                            f"Thời lượng tham quan '{name}' ({scheduled_mins} phút) ngắn hơn mức tối thiểu {min_req} phút.",
                            auto_repaired=can_repair,
                        )
                    elif scheduled_mins > max_allowed:
                        can_repair = auto_repair and not _is_locked(item)
                        if can_repair:
                            item["time_end"] = _fmt_hhmm(start_min + rec_mins)
                        record(
                            "VISIT_DURATION_TOO_LONG",
                            STATUS_WARNING,
                            day_num,
                            item_idx,
                            name,
                            f"Thời lượng tại '{name}' ({scheduled_mins} phút) vượt ngưỡng hợp lý {max_allowed} phút; đã rút gọn về {rec_mins} phút.",
                            auto_repaired=can_repair,
                        )

            # Consecutive overlap & travel-time feasibility
            for item_idx in range(len(timeline) - 1):
                curr_item = timeline[item_idx]
                next_item = timeline[item_idx + 1]
                c_end = _parse_hhmm(curr_item.get("time_end"))
                n_start = _parse_hhmm(next_item.get("time_start"))
                n_end = _parse_hhmm(next_item.get("time_end"))
                if c_end is None or n_start is None:
                    continue

                curr_name = str(curr_item.get("activity_name") or f"Mục {item_idx + 1}")
                next_name = str(next_item.get("activity_name") or f"Mục {item_idx + 2}")
                curr_src = source_map.get(str(curr_item.get("place_id") or "").strip(), {})
                next_src = source_map.get(str(next_item.get("place_id") or "").strip(), {})
                req_travel = _required_travel_minutes(curr_item, next_item, curr_src, next_src)

                if c_end > n_start:
                    can_repair = auto_repair and not _is_locked(next_item)
                    if can_repair:
                        dur = max(30, (n_end - n_start) if n_end and n_end > n_start else 60)
                        candidate_start = c_end + max(5, req_travel)
                        shifted_start = (
                            candidate_start
                            if candidate_start <= 23 * 60 + 30
                            else min(23 * 60 + 45, c_end)
                        )
                        next_item["time_start"] = _fmt_hhmm(shifted_start)
                        next_item["time_end"] = _fmt_hhmm(min(23 * 60 + 55, shifted_start + dur))
                    record(
                        "TIME_OVERLAP",
                        STATUS_ERROR,
                        day_num,
                        item_idx + 1,
                        next_name,
                        f"'{curr_name}' (kết thúc {_fmt_hhmm(c_end)}) chồng lấn thời gian với '{next_name}' (bắt đầu {_fmt_hhmm(n_start)}).",
                        auto_repaired=can_repair,
                    )
                elif (n_start - c_end) < req_travel:
                    can_repair = auto_repair and not _is_locked(next_item)
                    if can_repair:
                        dur = max(30, (n_end - n_start) if n_end and n_end > n_start else 60)
                        shifted_start = min(22 * 60 + 30, c_end + req_travel)
                        next_item["time_start"] = _fmt_hhmm(shifted_start)
                        next_item["time_end"] = _fmt_hhmm(min(23 * 60 + 45, shifted_start + dur))
                    record(
                        "INSUFFICIENT_TRAVEL_TIME",
                        STATUS_ERROR,
                        day_num,
                        item_idx + 1,
                        next_name,
                        f"Khoảng trống {n_start - c_end} phút giữa '{curr_name}' và '{next_name}' không đủ di chuyển ({req_travel} phút).",
                        auto_repaired=can_repair,
                    )

            day["route_flow"] = [
                str(it.get("place_id")) for it in timeline if it.get("place_id") not in (None, "")
            ]

        # 4. Hotel check-in / check-out & departure buffer
        check_in_min = _parse_hhmm(context.get("hotel_check_in_time"))
        if check_in_min is not None and check_in_min < 14 * 60:
            record(
                "UNREALISTIC_HOTEL_TIME",
                STATUS_WARNING,
                1,
                None,
                "Check-in khách sạn",
                f"Giờ nhận phòng ({_fmt_hhmm(check_in_min)}) sớm hơn chuẩn 14:00; cần xác nhận early check-in.",
            )
        check_out_min = _parse_hhmm(context.get("hotel_check_out_time"))
        if check_out_min is not None and check_out_min > 12 * 60:
            record(
                "UNREALISTIC_HOTEL_TIME",
                STATUS_WARNING,
                len(days) or 1,
                None,
                "Check-out khách sạn",
                f"Giờ trả phòng ({_fmt_hhmm(check_out_min)}) muộn hơn chuẩn 12:00; có thể phát sinh phụ phí.",
            )

        dep_time_min = _parse_hhmm(context.get("departure_time"))
        dep_mode = _norm_name(context.get("departure_mode") or context.get("transport_mode") or "")
        if dep_time_min is not None and days and days[-1].get("timeline"):
            buf_mins = self.DEPARTURE_BUFFERS_MINS.get(dep_mode, 60)
            last_item = days[-1]["timeline"][-1]
            last_end = _parse_hhmm(last_item.get("time_end"))
            if last_end is not None and (dep_time_min - last_end) < buf_mins:
                record(
                    "INSUFFICIENT_DEPARTURE_BUFFER",
                    STATUS_ERROR,
                    int(days[-1].get("day") or len(days)),
                    len(days[-1]["timeline"]) - 1,
                    str(last_item.get("activity_name") or "Hoạt động cuối"),
                    f"Hoạt động cuối kết thúc lúc {_fmt_hhmm(last_end)}, không đủ buffer {buf_mins} phút trước giờ khởi hành {_fmt_hhmm(dep_time_min)}.",
                )

        errors = sum(1 for f in findings if f["severity"] == STATUS_ERROR)
        warnings = sum(1 for f in findings if f["severity"] == STATUS_WARNING)
        unknowns = sum(1 for f in findings if f["severity"] == STATUS_UNKNOWN)
        repaired_count = sum(1 for f in findings if f["auto_repaired"])

        if errors > 0 and repaired_count < errors:
            overall = STATUS_ERROR
        elif warnings > 0 or errors > 0:
            overall = STATUS_WARNING
        else:
            overall = STATUS_VALID

        return {
            "status": overall,
            "repaired_itinerary": days,
            "findings": findings,
            "summary": {
                "errors": errors,
                "warnings": warnings,
                "unknown": unknowns,
                "repaired": repaired_count,
            },
        }
