"""
Budget Tools - Công cụ quản lý ngân sách
=========================================
- Phân tích ngân sách
- Tính tổng chi phí
- Đề xuất ngân sách phù hợp
- Phân bổ ngân sách theo hạng mục
- Hỗ trợ 14+ phong cách du lịch với cost mapping riêng
"""
import logging
from typing import Dict, Any, Optional, List, Union

logger = logging.getLogger(__name__)

# Import travel styles
try:
    from tools.travel_styles import get_style_profile, get_combined_profile, TravelStyle
    TRAVEL_STYLES_AVAILABLE = True
except ImportError:
    TRAVEL_STYLES_AVAILABLE = False
    logger.warning("Travel styles module not available")


class BudgetTools:
    """Công cụ ngân sách cho Budget Agent"""
    
    # Tỷ lệ phân bổ ngân sách mặc định (%)
    DEFAULT_BUDGET_ALLOCATION = {
        'transport': 30,       # Vận chuyển (bao gồm vé máy bay)
        'accommodation': 35,   # Lưu trú
        'dining': 20,          # Ăn uống
        'activities': 10,      # Hoạt động/giải trí
        'shopping': 3,         # Mua sắm
        'misc': 2              # Chi phí khác
    }
    
    # Travel style multipliers (accommodation & dining)
    TRAVEL_STYLE_MULTIPLIERS = {
        # Core styles
        'budget': 0.7,      # Tiết kiệm: giảm 30%
        'standard': 1.0,   # Trung bình: giữ nguyên
        'luxury': 1.8,     # Cao cấp: tăng 80%
        
        # Extended styles
        'adventure': 0.9,      # Gần standard, nhưng ưu tiên equipment
        'cultural': 0.85,      # Gần standard, ưu tiên guide
        'gastronomy': 1.3,     # Tăng dining cost
        'eco': 0.8,            # Homestay, sustainable
        'wellness': 1.5,       # Spa, retreat cao cấp
        'family': 1.1,         # Family rooms, activities
        'romantic': 1.6,       # Resort, fine dining
        'slow': 0.75,          # Long stay discount
        'digital_nomad': 0.9,  # Workspace, cafe
        'shop_leisure': 1.2,   # Shopping, nightlife
        'photography': 1.0,    # Standard
        'religious': 0.7,      # Budget-friendly
        'festival': 1.1,       # Event pricing
        'extreme': 1.2         # Equipment, guide
    }
    
    # Chi phí ăn uống ước tính (VNĐ/người/ngày)
    DINING_COST_PER_DAY = {
        # Core styles
        'budget': 200000,      # 200k/người/ngày
        'standard': 400000,    # 400k/người/ngày
        'luxury': 800000,      # 800k/người/ngày
        
        # Extended styles
        'adventure': 300000,   # Camping, local food
        'cultural': 350000,    # Traditional, local
        'gastronomy': 600000, # Food tours, fine dining
        'eco': 250000,        # Organic, local
        'wellness': 500000,   # Healthy, organic
        'family': 350000,     # Family-friendly
        'romantic': 700000,    # Fine dining, romantic
        'slow': 300000,       # Local, affordable
        'digital_nomad': 300000, # Cafe, quick meals
        'shop_leisure': 450000, # Casual, nightlife
        'photography': 350000,  # Quick meals
        'religious': 200000,    # Vegetarian, simple
        'festival': 400000,      # Festival food
        'extreme': 300000        # High energy, camping
    }
    
    # Budget allocation per style (%)
    STYLE_BUDGET_ALLOCATION = {
        'budget': {
            'transport': 35, 'accommodation': 30, 'dining': 20,
            'activities': 10, 'shopping': 3, 'misc': 2
        },
        'standard': {
            'transport': 30, 'accommodation': 35, 'dining': 20,
            'activities': 10, 'shopping': 3, 'misc': 2
        },
        'luxury': {
            'transport': 25, 'accommodation': 40, 'dining': 25,
            'activities': 7, 'shopping': 2, 'misc': 1
        },
        'gastronomy': {
            'transport': 25, 'accommodation': 30, 'dining': 35,  # Higher dining
            'activities': 7, 'shopping': 2, 'misc': 1
        },
        'wellness': {
            'transport': 20, 'accommodation': 45, 'dining': 25,  # Higher accommodation
            'activities': 7, 'shopping': 2, 'misc': 1
        },
        'romantic': {
            'transport': 25, 'accommodation': 40, 'dining': 28,
            'activities': 5, 'shopping': 1, 'misc': 1
        },
        'adventure': {
            'transport': 30, 'accommodation': 25, 'dining': 20,
            'activities': 20, 'shopping': 3, 'misc': 2  # Higher activities
        },
        'family': {
            'transport': 30, 'accommodation': 35, 'dining': 22,
            'activities': 10, 'shopping': 2, 'misc': 1
        },
        'shop_leisure': {
            'transport': 25, 'accommodation': 30, 'dining': 20,
            'activities': 5, 'shopping': 18, 'misc': 2  # Higher shopping
        }
    }
    
    def _get_style_multiplier(self, travel_style: Union[str, List[str]]) -> float:
        """
        Lấy multiplier cho travel style (có thể là string hoặc list)
        
        Args:
            travel_style: String hoặc list các phong cách
            
        Returns:
            Multiplier (float)
        """
        # Handle string that might be comma-separated
        if isinstance(travel_style, str) and ',' in travel_style:
            travel_style = [s.strip() for s in travel_style.split(',')]
        
        if isinstance(travel_style, list):
            if len(travel_style) == 1:
                return self.TRAVEL_STYLE_MULTIPLIERS.get(travel_style[0], 1.0)
            else:
                # For combined styles, use weighted average or specific combination rules
                # Special combinations
                style_set = set(s.lower() for s in travel_style)
                if 'romantic' in style_set and 'wellness' in style_set:
                    # Romantic + Wellness: premium combination (1.6 * 1.15 = 1.84)
                    return 1.84
                elif 'romantic' in style_set and 'luxury' in style_set:
                    # Romantic + Luxury: very premium (1.6 * 1.2 = 1.92)
                    return 1.92
                elif 'wellness' in style_set and 'luxury' in style_set:
                    # Wellness + Luxury: premium (1.5 * 1.2 = 1.8)
                    return 1.8
                else:
                    # Average multipliers for other combinations
                    multipliers = [self.TRAVEL_STYLE_MULTIPLIERS.get(s, 1.0) for s in travel_style]
                    return sum(multipliers) / len(multipliers)
        else:
            return self.TRAVEL_STYLE_MULTIPLIERS.get(travel_style, 1.0)
    
    def _get_dining_cost(self, travel_style: Union[str, List[str]]) -> float:
        """
        Lấy chi phí ăn uống cho travel style
        
        Args:
            travel_style: String hoặc list các phong cách
            
        Returns:
            Chi phí ăn uống (VNĐ/người/ngày)
        """
        # Handle string that might be comma-separated
        if isinstance(travel_style, str) and ',' in travel_style:
            travel_style = [s.strip() for s in travel_style.split(',')]
        
        if isinstance(travel_style, list):
            if len(travel_style) == 1:
                return self.DINING_COST_PER_DAY.get(travel_style[0], 400000)
            else:
                # For combined styles, use weighted average or specific combination rules
                style_set = set(s.lower() for s in travel_style)
                if 'romantic' in style_set and 'wellness' in style_set:
                    # Romantic + Wellness: premium dining (average of 700k + 500k = 600k, but premium = 650k)
                    return 650000
                elif 'romantic' in style_set and 'gastronomy' in style_set:
                    # Romantic + Gastronomy: very premium (700k + 600k = 650k, but very premium = 750k)
                    return 750000
                elif 'wellness' in style_set and 'gastronomy' in style_set:
                    # Wellness + Gastronomy: premium healthy dining (500k + 600k = 550k)
                    return 550000
                else:
                    # Average dining cost for other combinations
                    costs = [self.DINING_COST_PER_DAY.get(s, 400000) for s in travel_style]
                    return sum(costs) / len(costs)
        else:
            return self.DINING_COST_PER_DAY.get(travel_style, 400000)
    
    def calculate_total_budget(
        self,
        transport_cost: float,
        accommodation_cost: float,
        dining_cost: Optional[float] = None,
        activities_cost: Optional[float] = None,
        days: int = 1,
        travelers: int = 1,
        travel_style: Union[str, List[str]] = 'standard',
        is_actual_accommodation_price: bool = False,
        budget_limit: Optional[float] = None,
        verified_cost: Optional[int] = None,
        estimated_cost: Optional[int] = None,
        unknown_cost_items: Optional[List[Any]] = None,
        price_source: Optional[str] = None,
        children_count: int = 0,
        preferred_transport: str = "auto",
        distance_km: Optional[float] = None,
    ) -> Dict[str, Any]:
        """Tính tổng ngân sách 4 hạng mục không tính trùng (transport, accommodation, food, entrance_fees)."""
        from services.pricing_config import (
            CHILD_DINING_RATIO,
            CHILD_ENTRANCE_RATIO,
            DEFAULT_ENTRANCE_FEE_ESTIMATE_VND,
            estimate_personal_car_roundtrip_vnd,
            normalize_price_source,
            to_vnd_int,
        )

        multiplier = self._get_style_multiplier(travel_style)
        days = max(1, int(days or 1))
        travelers = max(1, int(travelers or 1))
        children = min(max(0, int(children_count or 0)), max(0, travelers - 1))
        adults = max(1, travelers - children)
        effective_dining_pax = adults + children * CHILD_DINING_RATIO
        effective_entrance_pax = adults + children * CHILD_ENTRANCE_RATIO
        norm_transport = str(preferred_transport or "auto").strip().lower()

        transport_val = to_vnd_int(transport_cost, default=0)
        if norm_transport == "personal_car" and transport_val <= 0 and distance_km and float(distance_km) > 0:
            transport_val = estimate_personal_car_roundtrip_vnd(float(distance_km))["total_vnd"]
        accommodation_raw = float(accommodation_cost or 0)
        if not is_actual_accommodation_price and accommodation_raw > 0:
            accommodation_val = to_vnd_int(accommodation_raw * multiplier, default=0)
        else:
            accommodation_val = to_vnd_int(accommodation_raw, default=0)

        # Dining cost already encodes travel style via DINING_COST_PER_DAY
        if dining_cost is None:
            base_dining = self._get_dining_cost(travel_style)
            food_val = to_vnd_int(base_dining * days * effective_dining_pax, default=0)
        else:
            food_val = to_vnd_int(dining_cost, default=0)

        # Entrance fees / activities: never double-count restaurant POIs
        if activities_cost is None:
            entrance_val = to_vnd_int(DEFAULT_ENTRANCE_FEE_ESTIMATE_VND * days * effective_entrance_pax, default=0)
        else:
            entrance_val = to_vnd_int(activities_cost, default=0)

        total_cost = transport_val + accommodation_val + food_val + entrance_val
        cost_per_person = to_vnd_int(total_cost / travelers, default=0)

        limit_val = to_vnd_int(budget_limit, default=0) if budget_limit is not None and float(budget_limit) > 0 else 0
        is_within_budget = True if limit_val <= 0 else total_cost <= limit_val
        over_budget_vnd = max(0, total_cost - limit_val) if limit_val > 0 else 0
        remaining_budget = (limit_val - total_cost) if limit_val > 0 else None

        unknown_items = list(unknown_cost_items or [])
        if verified_cost is None and estimated_cost is None:
            verified_val = accommodation_val if is_actual_accommodation_price else 0
            estimated_val = max(0, total_cost - verified_val)
        else:
            verified_val = to_vnd_int(verified_cost, default=0)
            estimated_val = to_vnd_int(estimated_cost, default=max(0, total_cost - verified_val))

        if total_cost <= 0 or unknown_items:
            budget_confidence = "low" if len(unknown_items) >= 2 or verified_val == 0 else "medium"
        elif verified_val >= total_cost * 0.6:
            budget_confidence = "high"
        elif verified_val > 0:
            budget_confidence = "medium"
        else:
            budget_confidence = "low"

        canonical_source = normalize_price_source(
            price_source or ("verified" if is_actual_accommodation_price else "estimated")
        )

        suggestions: List[str] = []
        if not is_within_budget:
            suggestions.append(
                f"Tổng chi phí ({total_cost:,} ₫) vượt ngân sách ({limit_val:,} ₫) khoảng {over_budget_vnd:,} ₫."
            )
            if accommodation_val > limit_val * 0.45:
                suggestions.append("Cân nhắc chuyển sang khách sạn tiêu chuẩn/homestay hoặc giảm số phòng để tiết kiệm 25–40% chi phí lưu trú.")
            if transport_val > limit_val * 0.35:
                suggestions.append("Ưu tiên xe khách/tàu hỏa hoặc đi chung xe thay vì vé máy bay/taxi riêng để giảm chi phí di chuyển.")
            if food_val > limit_val * 0.30:
                suggestions.append("Kết hợp ẩm thực địa phương bình dân (~200.000 ₫/người/ngày) để cân đối ngân sách.")
            if entrance_val > 0:
                suggestions.append("Ưu tiên các điểm tham quan miễn phí (công viên, bãi biển, quảng trường) trong một số khung giờ.")
        if unknown_items:
            suggestions.append(
                f"Có {len(unknown_items)} điểm tham quan chưa có giá vé xác thực (không tự mặc định miễn phí)."
            )

        return {
            'total_vnd': total_cost,
            'total_cost': total_cost,
            'cost_per_person': cost_per_person,
            'budget_limit': limit_val,
            'remaining_budget': remaining_budget,
            'is_within_budget': is_within_budget,
            'over_budget_vnd': over_budget_vnd,
            'verified_cost': verified_val,
            'estimated_cost': estimated_val,
            'unknown_cost_items': unknown_items,
            'budget_confidence': budget_confidence,
            'price_source': canonical_source,
            'budget_suggestions': suggestions,
            'breakdown': {
                'transport': transport_val,
                'accommodation': accommodation_val,
                'food': food_val,
                'dining': food_val,
                'entrance_fees': entrance_val,
                'activities': entrance_val,
            },
            'per_person': cost_per_person,
            'per_day': to_vnd_int(total_cost / days, default=0),
            'travel_style': travel_style,
            'days': days,
            'travelers': travelers,
            'adults_count': adults,
            'children_count': children,
            'preferred_transport': norm_transport,
        }

    def suggest_budget(
        self,
        destination: str,
        days: int,
        travelers: int,
        travel_style: Union[str, List[str]] = 'standard'
    ) -> Dict[str, Any]:
        """
        Đề xuất ngân sách dựa trên điểm đến và số ngày với style-aware calculation
        
        Args:
            destination: Điểm đến
            days: Số ngày
            travelers: Số người
            travel_style: String hoặc list các phong cách
            
        Returns:
            Dict với ngân sách đề xuất
        """
        # Ước tính chi phí cơ bản (VNĐ/người/ngày) - không hardcode theo thành phố
        # Tính toán động dựa trên loại địa điểm (thành phố lớn, biển, núi, v.v.)
        # Mặc định cho mọi địa điểm
        base_transport = 500000  # Chi phí di chuyển trong thành phố/địa phương
        base_accommodation = 500000  # Chi phí lưu trú trung bình
        base_activities = 200000  # Chi phí hoạt động trung bình
        
        # Điều chỉnh dựa trên loại địa điểm (nếu có thông tin)
        # Có thể mở rộng sau bằng cách query từ database để xác định loại địa điểm
        costs = {
            'transport': base_transport,
            'accommodation': base_accommodation,
            'activities': base_activities
        }
        
        # Tính tổng với style-aware multiplier
        multiplier = self._get_style_multiplier(travel_style)
        
        transport_cost = costs['transport'] * travelers
        accommodation_cost = costs['accommodation'] * days * travelers * multiplier
        activities_cost = costs['activities'] * days * travelers * multiplier
        
        return self.calculate_total_budget(
            transport_cost=transport_cost,
            accommodation_cost=accommodation_cost,
            activities_cost=activities_cost,
            days=days,
            travelers=travelers,
            travel_style=travel_style,
            is_actual_accommodation_price=False  # suggest_budget luôn là ước tính
        )
    
    def analyze_budget_allocation(
        self,
        total_budget: float,
        breakdown: Dict[str, float]
    ) -> Dict[str, Any]:
        """
        Phân tích phân bổ ngân sách
        
        Args:
            total_budget: Tổng ngân sách (VNĐ)
            breakdown: Breakdown chi phí
            
        Returns:
            Dict với phân tích và đề xuất
        """
        if total_budget <= 0:
            zero_allocation = {
                key: 0.0
                for key in breakdown.keys()
            }
            return {
                'allocation_percent': zero_allocation,
                'recommendations': ['Tong ngan sach bang 0, bo qua phan tich ty trong chi phi.'],
                'is_balanced': False
            }

        allocation = {}
        for key, value in breakdown.items():
            allocation[key] = round((value / total_budget * 100), 1)
        
        # Đánh giá
        issues = []
        if allocation.get('accommodation', 0) > 50:
            issues.append('Chi phí lưu trú quá cao (>50%)')
        if allocation.get('transport', 0) > 40:
            issues.append('Chi phí vận chuyển quá cao (>40%)')
        if allocation.get('dining', 0) < 10:
            issues.append('Chi phí ăn uống có thể quá thấp (<10%)')
        
        return {
            'allocation_percent': allocation,
            'recommendations': issues,
            'is_balanced': len(issues) == 0
        }


# Singleton instance
_budget_tools = None

def get_budget_tools() -> BudgetTools:
    """Get singleton BudgetTools instance"""
    global _budget_tools
    if _budget_tools is None:
        _budget_tools = BudgetTools()
    return _budget_tools


def reconcile_post_planning_budget(
    itinerary_json: Dict[str, Any],
    state: Dict[str, Any],
) -> tuple[Dict[str, Any], Dict[str, Any]]:
    """Reconcile final itinerary budget deterministically from the finalized schedule.

    Ensures category totals sum exactly to total_estimated_cost without double counting
    and preserves honest unknown-price tracking.
    """
    from services.pricing_config import (
        CHILD_ENTRANCE_RATIO,
        normalize_price_source,
        to_vnd_int,
        to_vnd_int_or_none,
    )

    if not isinstance(itinerary_json, dict):
        return (state.get("budget") or {}), itinerary_json

    daily = itinerary_json.get("daily_itinerary") or []
    actual_days = max(1, len(daily) or int(state.get("days") or 1))
    nights = max(0, actual_days - 1)
    travelers = max(1, int(state.get("travelers") or 1))
    children_count = min(max(0, int(state.get("children_count") or 0)), max(0, travelers - 1))
    adults_count = max(1, travelers - children_count)
    rooms = max(1, int(state.get("rooms") or 1))
    travel_style = state.get("travel_style") or "standard"
    preferred_transport = (
        state.get("preferred_transport")
        or state.get("transport_preference")
        or (state.get("transport") or {}).get("suggested_method")
        or "auto"
    )

    # 1. Accommodation across legs or single selected_hotel
    unknown_cost_items: List[str] = []
    acc_cost = 0
    has_actual_hotel_price = False
    acc_price_source = state.get("accommodation_price_source") or "estimated"

    legs = state.get("legs") or (state.get("transport") or {}).get("legs") or []
    leg_hotels = state.get("leg_hotels") or {}
    if isinstance(legs, list) and legs and isinstance(leg_hotels, dict) and leg_hotels:
        for leg in legs:
            if not isinstance(leg, dict):
                continue
            leg_nights = max(0, int(leg.get("nights") or 0))
            if leg_nights <= 0:
                continue
            dest_name = str(leg.get("to") or "").strip()
            candidates = leg_hotels.get(dest_name) or []
            top_hotel = candidates[0] if candidates and isinstance(candidates[0], dict) else None
            if top_hotel:
                rate = to_vnd_int_or_none(top_hotel.get("price_per_night") or top_hotel.get("price"))
                if rate is not None and rate > 0:
                    acc_cost += rate * leg_nights * rooms
                    has_actual_hotel_price = True
                    acc_price_source = normalize_price_source(top_hotel.get("source") or "verified")
                else:
                    unknown_cost_items.append(str(top_hotel.get("name") or f"Lưu trú tại {dest_name}"))
        if not has_actual_hotel_price and state.get("accommodation_cost"):
            acc_cost = to_vnd_int(state.get("accommodation_cost"), default=0)
    elif isinstance(state.get("selected_hotel"), dict):
        sel_hotel = state["selected_hotel"]
        rate = to_vnd_int_or_none(sel_hotel.get("price_per_night") or sel_hotel.get("price"))
        if rate is not None and rate > 0:
            acc_cost = rate * nights * rooms
            has_actual_hotel_price = True
            acc_price_source = normalize_price_source(sel_hotel.get("source") or "live")
        else:
            acc_cost = to_vnd_int(state.get("accommodation_cost"), default=0)
            has_actual_hotel_price = bool(state.get("accommodation_cost_from_actual_hotel", False))
    else:
        acc_cost = to_vnd_int(state.get("accommodation_cost"), default=0)
        has_actual_hotel_price = bool(state.get("accommodation_cost_from_actual_hotel", False))

    if nights > 0 and acc_cost <= 0:
        unknown_cost_items.append("Lưu trú")

    # 2. Transport
    flight = state.get("flight")
    if isinstance(flight, dict) and to_vnd_int(flight.get("price_vnd"), default=0) > 0:
        transport_cost = float(to_vnd_int(flight.get("price_vnd"), default=0))
    else:
        transport_cost = float(
            state.get("transport_cost")
            or (state.get("transport") or {}).get("estimated_cost_vnd")
            or 0
        )
    distance_km = (state.get("transport") or {}).get("distance_km")

    # 3. Entrance fees across finalized timeline items (honest unknown handling)
    effective_entrance_pax = adults_count + children_count * CHILD_ENTRANCE_RATIO
    seen_slots: set[str] = set()
    entrance_total = 0
    verified_activities_cost = 0
    known_entrance_slots = 0

    skip_slot_types = {"meal", "hotel_checkin", "hotel_checkout", "rest", "road_midpoint"}
    for day_obj in daily:
        if not isinstance(day_obj, dict):
            continue
        for item in (day_obj.get("timeline") or []):
            if not isinstance(item, dict):
                continue
            slot_type = str(item.get("slot_type") or "").strip().lower()
            if slot_type in skip_slot_types:
                continue
            pid = str(item.get("place_id") or "").strip()
            act_name = str(item.get("activity_name") or "Địa điểm").strip()
            dedup_key = pid or act_name.lower()
            if dedup_key in seen_slots:
                continue
            seen_slots.add(dedup_key)

            raw_cost = item.get("cost")
            p_status = str(item.get("price_status") or "").strip().lower()
            p_source = normalize_price_source(item.get("price_source"))
            if p_status == "unknown" or p_source == "unknown" or raw_cost is None:
                unknown_cost_items.append(act_name)
                continue

            known_entrance_slots += 1
            unit_fee = max(0, to_vnd_int(raw_cost, default=0))
            slot_fee = to_vnd_int(unit_fee * effective_entrance_pax, default=0)
            entrance_total += slot_fee
            if p_status in {"verified", "verified_free"} or p_source == "verified":
                verified_activities_cost += slot_fee

    if known_entrance_slots == 0 and state.get("activities_cost") is not None:
        activities_cost_arg: Optional[float] = float(to_vnd_int(state.get("activities_cost"), default=0))
    elif known_entrance_slots > 0:
        activities_cost_arg = float(entrance_total)
    else:
        activities_cost_arg = None

    raw_dining = state.get("dining_cost")
    dining_cost_arg: Optional[float] = (
        float(to_vnd_int(raw_dining, default=0))
        if raw_dining is not None and to_vnd_int(raw_dining, default=0) > 0
        else None
    )

    budget_limit = state.get("budget_limit") or state.get("max_budget") or state.get("budget")
    if isinstance(budget_limit, dict):
        budget_limit = budget_limit.get("total_vnd") or budget_limit.get("total")
    try:
        budget_limit_val = float(budget_limit) if budget_limit is not None and float(budget_limit) > 0 else None
    except (TypeError, ValueError):
        budget_limit_val = None

    verified_acc = acc_cost if (has_actual_hotel_price and acc_price_source in {"verified", "live"}) else 0
    verified_total = verified_activities_cost + verified_acc

    dedup_unknown = list(dict.fromkeys(unknown_cost_items))
    budget_tools = get_budget_tools()
    reconciled = budget_tools.calculate_total_budget(
        transport_cost=transport_cost,
        accommodation_cost=float(acc_cost),
        dining_cost=dining_cost_arg,
        activities_cost=activities_cost_arg,
        days=actual_days,
        travelers=travelers,
        travel_style=travel_style,
        is_actual_accommodation_price=has_actual_hotel_price,
        budget_limit=budget_limit_val,
        verified_cost=verified_total,
        unknown_cost_items=dedup_unknown,
        price_source=acc_price_source,
        children_count=children_count,
        preferred_transport=str(preferred_transport),
        distance_km=float(distance_km) if distance_km is not None else None,
    )

    # 4. Include specialty_shopping_budget if present so category sum == total_estimated_cost
    specialty_budget = itinerary_json.get("specialty_shopping_budget") or {}
    specialty_total = max(0, to_vnd_int(specialty_budget.get("suggested_vnd"), default=0))
    if specialty_total > 0:
        reconciled["breakdown"]["specialty_shopping"] = specialty_total
        reconciled["total_vnd"] = int(reconciled["total_vnd"]) + specialty_total
        reconciled["total_cost"] = int(reconciled["total_cost"]) + specialty_total
        reconciled["per_person"] = to_vnd_int(reconciled["total_cost"] / travelers, default=0)
        reconciled["cost_per_person"] = reconciled["per_person"]
        reconciled["per_day"] = to_vnd_int(reconciled["total_cost"] / actual_days, default=0)
        reconciled["estimated_cost"] = max(0, int(reconciled["total_cost"]) - int(reconciled["verified_cost"]))
        limit_val = int(reconciled.get("budget_limit") or 0)
        if limit_val > 0:
            reconciled["is_within_budget"] = reconciled["total_cost"] <= limit_val
            reconciled["over_budget_vnd"] = max(0, reconciled["total_cost"] - limit_val)
            reconciled["remaining_budget"] = limit_val - reconciled["total_cost"]

    reconciled["unknown_cost_items_count"] = len(dedup_unknown)

    breakdown = reconciled.get("breakdown") or {}
    emergency_buffer = 0
    itinerary_json["budget_analytics"] = {
        "accommodation_total": to_vnd_int(breakdown.get("accommodation"), default=0),
        "transportation_total": to_vnd_int(breakdown.get("transport"), default=0),
        "food_total": to_vnd_int(breakdown.get("dining"), default=0),
        "activities_total": to_vnd_int(breakdown.get("entrance_fees"), default=0),
        "specialty_shopping_total": specialty_total,
        "emergency_buffer": emergency_buffer,
        "total_cost": to_vnd_int(reconciled.get("total_cost"), default=0),
        "cost_per_person": to_vnd_int(reconciled.get("cost_per_person"), default=0),
        "budget_limit": to_vnd_int(reconciled.get("budget_limit"), default=0) or None,
        "is_within_budget": reconciled.get("is_within_budget"),
        "over_budget_vnd": to_vnd_int(reconciled.get("over_budget_vnd"), default=0),
        "budget_suggestions": list(reconciled.get("budget_suggestions") or []),
        "price_source": reconciled.get("price_source"),
        "unknown_cost_items": dedup_unknown,
        "unknown_cost_items_count": len(dedup_unknown),
    }
    overview = itinerary_json.setdefault("trip_overview", {})
    if isinstance(overview, dict):
        overview["total_estimated_cost"] = to_vnd_int(reconciled.get("total_cost"), default=0)

    return reconciled, itinerary_json


