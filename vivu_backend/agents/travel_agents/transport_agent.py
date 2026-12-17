"""
Transport Agent - Agent vận chuyển
===================================
Chịu trách nhiệm:
- Tính khoảng cách và thời gian di chuyển
- Đề xuất phương tiện phù hợp
- Tính chi phí vận chuyển nội địa
"""
import logging
from typing import Dict, Any, Optional
from ..base_agent import BaseAgent
from tools.transport_tools import get_transport_tools
from tools.geo_tools import get_geo_tools

logger = logging.getLogger(__name__)


class TransportAgent(BaseAgent):
    """Agent xử lý vận chuyển"""
    
    def __init__(self):
        super().__init__(
            agent_name="transport_agent",
            description="Handles transportation calculations and suggestions"
        )
        self.transport_tools = get_transport_tools()
        self.geo_tools = get_geo_tools()
    
    async def execute(self, state: Dict[str, Any]) -> Dict[str, Any]:
        """
        Xử lý yêu cầu vận chuyển
        
        Args:
            state: State dictionary với:
                - origin: Điểm xuất phát
                - destination: Điểm đến
                
        Returns:
            Updated state với thông tin vận chuyển
        """
        self.log_input(state)
        
        try:
            origin = state.get('origin')
            destination = state.get('destination')
            
            if not origin or not destination:
                state['transport_error'] = 'Missing origin or destination'
                return state

            from services.feasibility_critic import evaluate_route_feasibility
            from services.pricing_config import normalize_distance_source

            raw_waypoints = state.get('waypoints') or []
            waypoints = [str(w).strip() for w in raw_waypoints if str(w).strip()][:3] if isinstance(raw_waypoints, list) else []
            stops = [origin] + waypoints + [destination]

            total_days = max(1, int(state.get('days') or 1))
            total_nights = max(1, total_days - 1)
            dest_count = max(1, len(stops) - 1)
            base_nights = total_nights // dest_count
            rem_nights = total_nights % dest_count

            legs = []
            total_distance_km = 0.0
            total_duration_minutes = 0.0
            for idx in range(len(stops) - 1):
                leg_from = stops[idx]
                leg_to = stops[idx + 1]
                leg_route = self.geo_tools.calculate_distance_time(leg_from, leg_to)
                if not leg_route:
                    state['transport_error'] = 'Cannot calculate route'
                    return state
                l_dist = round(float(leg_route.get('distance_km') or 0.0), 2)
                l_mins = round(float(leg_route.get('duration_minutes') or 0.0), 1)
                l_source = normalize_distance_source(leg_route.get('source'))
                leg_nights = base_nights + (1 if idx < rem_nights else 0)
                total_distance_km += l_dist
                total_duration_minutes += l_mins
                legs.append({
                    'from': leg_from,
                    'to': leg_to,
                    'from_coords': leg_route.get('origin_coords'),
                    'to_coords': leg_route.get('destination_coords'),
                    'nights': leg_nights,
                    'distance_km': l_dist,
                    'duration_minutes': l_mins,
                    'duration_hours': round(l_mins / 60.0, 2),
                    'distance_source': l_source,
                })

            route_info = {
                'distance_km': round(total_distance_km, 2),
                'duration_minutes': round(total_duration_minutes, 1),
                'source': legs[0]['distance_source'] if legs else 'haversine_estimated',
                'legs': legs,
            }
            state['legs'] = legs
            
            preferred = str(
                state.get('preferred_transport')
                or (state.get('selected_transport') or {}).get('method')
                or ''
            ).strip().lower()

            if preferred in {'car', 'personal_car', 'auto', 'o_to'}:
                car_est = self.transport_tools.estimate_intercity_personal_car_cost(
                    route_info['distance_km'],
                    round_trip=True,
                )
                suggestion = {
                    'method': 'car',
                    'estimated_cost_vnd': car_est['cost_vnd'],
                    'breakdown': car_est,
                }
            else:
                # Đề xuất phương tiện
                suggestion = self.transport_tools.suggest_transport(
                    origin, destination, route_info['distance_km']
                )
            
            # Thêm thông tin vào state
            state['transport'] = {
                'origin': origin,
                'destination': destination,
                'waypoints': waypoints,
                'legs': legs,
                'distance_km': route_info['distance_km'],
                'duration_minutes': route_info['duration_minutes'],
                'suggested_method': suggestion['method'],
                'estimated_cost_vnd': suggestion.get('estimated_cost_vnd'),
                'route_info': route_info
            }
            
            # Set transport_cost vào state (quan trọng cho budget calculation)
            transport_cost = suggestion.get('estimated_cost_vnd', 0)
            if transport_cost:
                state['transport_cost'] = transport_cost
            elif suggestion['method'] == 'flight':
                # Nếu là máy bay, để Flight Agent tính sau
                state['transport_cost'] = 0  # Sẽ được cập nhật bởi Flight Agent
            else:
                # Fallback: Tính dựa trên distance
                state['transport_cost'] = self.transport_tools._calculate_ground_transport_cost(
                    route_info['distance_km'],
                    suggestion['method']
                )

            critique = evaluate_route_feasibility(
                legs=legs,
                days=total_days,
                children_count=int(state.get('children_count', state.get('children', 0)) or 0),
                travel_style=str(state.get('travel_style') or 'standard'),
                budget_total=int(float(state.get('max_budget') or state.get('budget_limit') or 0)),
                travelers=int(state.get('travelers') or 2),
                preferred_transport=preferred or 'auto',
            )
            state['feasibility_warning'] = critique.get('feasibility_warning')
            state['comparison_alternative'] = critique.get('comparison_alternative')
            
            self.log_output(state)
            return state
            
        except Exception as e:
            self.log_error(e, context={'state': state})
            state['transport_error'] = str(e)
            return state

