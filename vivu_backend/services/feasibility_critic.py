"""Deterministic Route Feasibility Critic & Smarter Alternative Generator."""
from __future__ import annotations

import math
from typing import Any, Dict, List, Optional

from services.pricing_config import format_vnd, to_vnd_int

COMFORT_FAMILY_STYLES = frozenset({"wellness", "slow", "family", "nghỉ dưỡng", "nghi_duong"})
HIGHLAND_MOUNTAIN_TOKENS = (
    "đà lạt", "da lat", "măng đen", "mang den", "sa pa", "sapa", "hà giang", "ha giang",
    "pleiku", "kon tum", "buôn ma thuột", "bảo lộc", "tây nguyên", "điện biên", "sơn la", "mộc châu",
)


def _is_highland_leg(leg: Dict[str, Any]) -> bool:
    blob = f"{leg.get('from', '')} {leg.get('to', '')}".lower()
    return any(tok in blob for tok in HIGHLAND_MOUNTAIN_TOKENS)


def evaluate_route_feasibility(
    legs: List[Dict[str, Any]],
    days: int,
    *,
    children_count: int = 0,
    travel_style: str = "standard",
    budget_total: int = 0,
    travelers: int = 2,
    preferred_transport: str = "auto",
    include_return_leg: Optional[bool] = None,
) -> Dict[str, Any]:
    """Evaluate route transit fatigue vs comfort thresholds without extra LLM calls."""
    valid_legs = [leg for leg in (legs or []) if isinstance(leg, dict)]
    days_int = max(1, int(days or 1))
    children_int = max(0, int(children_count or 0))
    style_norm = str(travel_style or "standard").strip().lower()
    transport_norm = str(preferred_transport or "auto").strip().lower()

    route_distance_km = round(sum(float(leg.get("distance_km") or 0.0) for leg in valid_legs), 1)
    total_transit_hours = 0.0
    for leg in valid_legs:
        dist = float(leg.get("distance_km") or 0.0)
        dur_h = leg.get("duration_hours")
        if dur_h is None:
            dur_h = float(leg.get("duration_minutes") or 0.0) / 60.0
        terrain_factor = 1.25 if _is_highland_leg(leg) else 1.0
        rest_buffer_h = 0.5 if dist > 180.0 else 0.0
        total_transit_hours += (float(dur_h) * terrain_factor) + rest_buffer_h

    # Include return leg to origin for multi-leg road-trip itineraries
    first_from = str(valid_legs[0].get("from") or "").strip().lower() if valid_legs else ""
    last_to = str(valid_legs[-1].get("to") or "").strip().lower() if valid_legs else ""
    should_add_return = (
        include_return_leg
        if include_return_leg is not None
        else (
            len(valid_legs) >= 2
            and transport_norm in {"personal_car", "car", "o_to", "auto"}
            and bool(first_from and last_to and first_from != last_to)
        )
    )
    if should_add_return and valid_legs:
        ret_dist = round(route_distance_km * 0.85, 1)
        ret_factor = 1.25 if any(_is_highland_leg(l) for l in valid_legs) else 1.0
        ret_hours = (ret_dist / 50.0) * ret_factor + (0.5 if ret_dist > 180.0 else 0.0)
        route_distance_km = round(route_distance_km + ret_dist, 1)
        total_transit_hours += ret_hours

    total_transit_hours = round(total_transit_hours, 2)
    avg_transit_hours_per_day = round(total_transit_hours / days_int, 2)

    threshold = 4.0 if (children_int > 0 or style_norm in COMFORT_FAMILY_STYLES) else 5.0
    metrics = {
        "total_distance_km": route_distance_km,
        "total_transit_hours": total_transit_hours,
        "avg_transit_hours_per_day": avg_transit_hours_per_day,
        "threshold_hours_per_day": threshold,
        "leg_count": len(valid_legs),
        "days": days_int,
    }

    if avg_transit_hours_per_day <= threshold:
        return {
            "triggered": False,
            "metrics": metrics,
            "feasibility_warning": None,
            "comparison_alternative": None,
        }

    reason_parts = [
        f"Tổng thời gian di chuyển ước tính khoảng {total_transit_hours:.1f} giờ "
        f"(trung bình {avg_transit_hours_per_day:.1f} giờ/ngày cho {days_int} ngày), "
        f"vượt ngưỡng thoải mái {threshold:.1f} giờ/ngày"
    ]
    if children_int > 0:
        reason_parts.append("khi đi cùng trẻ nhỏ")
    reason_text = " ".join(reason_parts) + ", dễ gây mệt mỏi và giảm thời gian tham quan."

    feasibility_warning = {
        "severity": "warning",
        "title": "Cảnh báo lịch trình di chuyển dày",
        "reason": reason_text,
        **metrics,
    }

    base_budget = to_vnd_int(budget_total, default=0)
    if base_budget <= 0:
        base_budget = days_int * max(1, int(travelers or 2)) * 1200000

    recommended_min_days_all = max(
        days_int + 1,
        int(math.ceil(total_transit_hours / threshold)) + max(0, len(valid_legs) - 1),
    )

    if len(valid_legs) >= 2:
        # Suggest dropping the farthest leg (or final leg if tied)
        farthest_idx = max(
            range(len(valid_legs)),
            key=lambda i: (float(valid_legs[i].get("distance_km") or 0.0), i),
        )
        dropped_leg = valid_legs[farthest_idx]
        dropped_stop = str(dropped_leg.get("to") or "").strip()

        # Keep stops up to the dropped leg's origin, or remove the farthest stop
        relaxed_legs = [leg for idx, leg in enumerate(valid_legs) if idx != farthest_idx]
        relaxed_dist = round(sum(float(l.get("distance_km") or 0.0) for l in relaxed_legs), 1)
        relaxed_hours = round(
            sum(
                (float(l.get("duration_hours") or (float(l.get("duration_minutes") or 0.0) / 60.0)))
                + (0.5 if float(l.get("distance_km") or 0.0) > 180.0 else 0.0)
                for l in relaxed_legs
            ),
            2,
        )
        relaxed_avg = round(relaxed_hours / days_int, 2)
        stops_sequence = [str(valid_legs[0].get("from") or "")] + [str(l.get("to") or "") for l in valid_legs]
        kept_stops = [s for s in stops_sequence if s and s != dropped_stop]
        new_destination = kept_stops[-1] if len(kept_stops) >= 2 else str(valid_legs[0].get("to") or "")
        remaining_waypoints = kept_stops[1:-1] if len(kept_stops) > 2 else []
        relaxed_budget_low = int(round(base_budget * 0.78 / 100000) * 100000)
        relaxed_budget_high = int(round(base_budget * 0.90 / 100000) * 100000)
        action_summary = f"Bỏ chặng xa nhất ({dropped_stop}) để tập trung nghỉ dưỡng tại {new_destination}."
    else:
        dropped_stop = ""
        remaining_waypoints = []
        new_destination = str(valid_legs[0].get("to") or "") if valid_legs else ""
        relaxed_dist = route_distance_km
        relaxed_hours = total_transit_hours
        relaxed_avg = round(total_transit_hours / max(1, recommended_min_days_all), 2)
        relaxed_budget_low = base_budget
        relaxed_budget_high = int(round(base_budget * 1.15 / 100000) * 100000)
        action_summary = f"Tăng thời lượng lên {recommended_min_days_all} ngày hoặc ưu tiên đường bay thẳng."

    cur_budget_low = int(round(base_budget * 0.95 / 100000) * 100000)
    cur_budget_high = int(round(base_budget * 1.10 / 100000) * 100000)

    comparison_alternative = {
        "title": "Phương án thư thả hơn",
        "action_summary": action_summary,
        "dropped_stop": dropped_stop,
        "new_destination": new_destination,
        "remaining_waypoints": remaining_waypoints,
        "recommended_min_days_all_stops": recommended_min_days_all,
        "current": {
            "label": "Phương án hiện tại",
            "total_distance_km": route_distance_km,
            "total_transit_hours": total_transit_hours,
            "avg_transit_hours_per_day": avg_transit_hours_per_day,
            "child_friendliness": "Căng thẳng" if children_int > 0 else "Dày đặc",
            "estimated_budget_range": f"{format_vnd(cur_budget_low)} – {format_vnd(cur_budget_high)}",
            "recommended_min_days": f"{recommended_min_days_all} ngày (nếu giữ đủ điểm)",
        },
        "relaxed": {
            "label": "Phương án thư thả hơn",
            "total_distance_km": relaxed_dist,
            "total_transit_hours": relaxed_hours,
            "avg_transit_hours_per_day": relaxed_avg,
            "child_friendliness": "Phù hợp gia đình" if children_int > 0 else "Thoải mái",
            "estimated_budget_range": f"{format_vnd(relaxed_budget_low)} – {format_vnd(relaxed_budget_high)}",
            "recommended_min_days": f"{days_int} ngày (vừa vặn)",
        },
    }

    return {
        "triggered": True,
        "metrics": metrics,
        "feasibility_warning": feasibility_warning,
        "comparison_alternative": comparison_alternative,
    }
