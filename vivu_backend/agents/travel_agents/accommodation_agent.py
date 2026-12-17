"""
Accommodation Agent - Agent lưu trú
====================================
Chịu trách nhiệm:
- Tìm kiếm khách sạn
- Tính giá phòng
- Lọc theo tiêu chí (giá, sao, vị trí)
"""
import logging
import json
from typing import Dict, Any, Optional, List
from ..base_agent import BaseAgent
from tools.accommodation_tools import get_accommodation_tools
from utils.cache import cache_get, cache_set, generate_cache_key
from utils.location_resolver import resolve_best_province, text_matches_province

logger = logging.getLogger(__name__)


class AccommodationAgent(BaseAgent):
    """Agent xử lý lưu trú"""
    
    PROVINCE_CACHE_TTL = 24 * 3600
    HOTELS_CACHE_TTL = 3600

    def __init__(self):
        super().__init__(
            agent_name="accommodation_agent",
            description="Handles hotel search and pricing"
        )
        self.accommodation_tools = get_accommodation_tools()
    
    async def execute(self, state: Dict[str, Any]) -> Dict[str, Any]:
        """
        Xử lý yêu cầu tìm khách sạn
        
        Args:
            state: State dictionary với:
                - destination: Điểm đến
                - check_in: Ngày nhận phòng (YYYY-MM-DD)
                - check_out: Ngày trả phòng (YYYY-MM-DD)
                - guests: Số khách (default: 2)
                - rooms: Số phòng (default: 1)
                - min_price: Giá tối thiểu (optional)
                - max_price: Giá tối đa (optional)
                - stars: Số sao (optional)
                
        Returns:
            Updated state với danh sách khách sạn
        """
        self.log_input(state)
        
        try:
            destination = state.get('destination')
            check_in = state.get('check_in')
            check_out = state.get('check_out')
            guests = state.get('guests', 2)
            rooms = state.get('rooms', 1)
            min_price = state.get('min_price')
            max_price = state.get('max_price')
            stars = state.get('stars')
            
            if not destination:
                state['accommodation_error'] = 'Missing destination'
                return state

            resolved_province = await self._resolve_destination_province(destination)
            if not resolved_province:
                await self._populate_leg_hotels(state)
                state['accommodation_error'] = f"Khong the map destination '{destination}' vao TINHTHANH."
                state['hotels'] = []
                return state
            state['resolved_destination_province'] = resolved_province
            
            hotels = await self._query_hotels_from_db(resolved_province)

            # Tìm kiếm khách sạn từ tools nhưng vẫn khóa cứng theo tỉnh thành
            tool_hotels = self.accommodation_tools.search_hotels(
                city=resolved_province['tenTinhThanh'],
                check_in=check_in,
                check_out=check_out,
                guests=guests,
                rooms=rooms,
                min_price=min_price,
                max_price=max_price,
                stars=stars
            )
            hotels = self._merge_hotel_results(hotels, tool_hotels, resolved_province)
            await self._populate_leg_hotels(state)
            
            # Tính tổng chi phí nếu đã chọn khách sạn
            selected_hotel = state.get('selected_hotel')
            if selected_hotel and check_in and check_out:
                from datetime import datetime
                start = datetime.strptime(check_in, '%Y-%m-%d')
                end = datetime.strptime(check_out, '%Y-%m-%d')
                # Use standardized nights calculation
                nights = max(1, (end - start).days)
                if nights != (end - start).days:
                    logger.warning(f"Nights calculation adjusted: {(end - start).days} -> {nights} (ensuring minimum 1 night)")
                
                total_cost = self.accommodation_tools.calculate_total_accommodation_cost(
                    price_per_night=selected_hotel.get('price_per_night', 0),
                    nights=nights,
                    rooms=rooms
                )
                state['accommodation_total_cost'] = total_cost
                state['accommodation_cost'] = total_cost
                # Đánh dấu rằng giá này đến từ hotel đã chọn (giá thực tế)
                state['accommodation_cost_from_actual_hotel'] = True
                _h = locals().get('selected_hotel') or locals().get('suitable_hotel') or {}
                state['accommodation_price_source'] = _h.get('price_source') or _h.get('source') or 'estimated'
            elif hotels and check_in and check_out:
                # Tính chi phí ước tính từ hotels phù hợp với travel_style
                from datetime import datetime
                start = datetime.strptime(check_in, '%Y-%m-%d')
                end = datetime.strptime(check_out, '%Y-%m-%d')
                # Use standardized nights calculation
                nights = max(1, (end - start).days)
                
                travel_style = state.get('travel_style', 'standard')
                
                # Tìm hotel phù hợp với travel_style
                if travel_style == 'budget':
                    # Lấy hotel giá thấp nhất
                    suitable_hotel = min(hotels, key=lambda h: h.get('price_per_night', float('inf')))
                elif travel_style == 'luxury':
                    # Lấy hotel giá cao nhất hoặc có nhiều sao nhất
                    suitable_hotel = max(hotels, key=lambda h: (h.get('stars', 0), h.get('price_per_night', 0)))
                else:  # standard
                    # Lấy hotel giá trung bình
                    if len(hotels) >= 3:
                        sorted_hotels = sorted(hotels, key=lambda h: h.get('price_per_night', 0))
                        suitable_hotel = sorted_hotels[len(sorted_hotels) // 2]  # Lấy hotel ở giữa
                    else:
                        suitable_hotel = hotels[0] if hotels else None
                
                if suitable_hotel:
                    estimated_price = suitable_hotel.get('price_per_night', 0)
                    if estimated_price > 0:
                        total_cost = self.accommodation_tools.calculate_total_accommodation_cost(
                            price_per_night=estimated_price,
                            nights=nights,
                            rooms=rooms
                        )
                        state['accommodation_cost'] = total_cost
                        state['suggested_hotel'] = suitable_hotel  # Đề xuất hotel này
                        # Đánh dấu rằng giá này đến từ hotel thực tế (từ API), không phải ước tính
                        # Nên KHÔNG nên nhân multiplier trong BudgetAgent
                        state['accommodation_cost_from_actual_hotel'] = True
                        state['accommodation_price_source'] = suitable_hotel.get('price_source') or suitable_hotel.get('source') or 'estimated'
                    else:
                        # Fallback: Ước tính giá theo travel_style và địa điểm
                        state['accommodation_cost'] = self._estimate_accommodation_cost(
                            destination, nights, rooms, travel_style
                        )
                else:
                    # Fallback: Ước tính giá theo travel_style và địa điểm
                    state['accommodation_cost'] = self._estimate_accommodation_cost(
                        destination, nights, rooms, travel_style
                    )
            else:
                # Fallback: Ước tính giá theo travel_style và địa điểm
                if check_in and check_out:
                    from datetime import datetime
                    start = datetime.strptime(check_in, '%Y-%m-%d')
                    end = datetime.strptime(check_out, '%Y-%m-%d')
                    nights = (end - start).days
                    travel_style = state.get('travel_style', 'standard')
                    state['accommodation_cost'] = self._estimate_accommodation_cost(
                        destination, nights, rooms, travel_style
                    )
                else:
                    # Nếu không có check_in/check_out, vẫn ước tính dựa trên days
                    days = state.get('days', 1)
                    nights = max(1, days - 1)  # Standardize nights calculation
                    travel_style = state.get('travel_style', 'standard')
                    state['accommodation_cost'] = self._estimate_accommodation_cost(
                        destination, nights, rooms, travel_style
                    )
                    logger.warning(f"No hotels found: using fallback estimate: days={days} nights={nights} rooms={rooms} travel_style={travel_style}")
            
            state['hotels'] = hotels
            state['accommodation_count'] = len(hotels)
            
            state.setdefault('accommodation_price_source', 'estimated')
            self.log_output(state)
            return state
            
        except Exception as e:
            self.log_error(e, context={'state': state})
            state['accommodation_error'] = str(e)
            state['hotels'] = []
            return state

    async def _populate_leg_hotels(self, state: Dict[str, Any]) -> None:
        """Query SQLite hotels strictly scoped to each additional leg destination (zero external calls)."""
        legs = state.get('legs') or []
        if not isinstance(legs, list) or len(legs) <= 1:
            return
        from asgiref.sync import sync_to_async
        from django.db.models import Q
        from apps.places.models import DiaDiem

        def _query_leg_hotels_sync(leg_dest_name: str) -> List[Dict[str, Any]]:
            rows = (
                DiaDiem.objects.filter(trangThai='active', loaiDiaDiem='khach_san')
                .filter(Q(diaChi__icontains=leg_dest_name) | Q(tenDiaDiem__icontains=leg_dest_name))
                .order_by('-danhGiaTrungBinh', '-soLuotDanhGia')[:5]
            )
            return [
                {
                    'maDiaDiem': r.maDiaDiem,
                    'name': r.tenDiaDiem,
                    'address': r.diaChi or leg_dest_name,
                    'price_per_night': int(float(r.giaVe or 0)) if r.giaVe else None,
                    'rating': float(r.danhGiaTrungBinh) if r.danhGiaTrungBinh is not None else None,
                    'source': 'sqlite_db',
                    'leg_destination': leg_dest_name,
                }
                for r in rows
            ]

        leg_hotels: Dict[str, List[Dict[str, Any]]] = {}
        for leg in legs:
            leg_dest = str(leg.get('to') or '').strip()
            if not leg_dest or leg_dest in leg_hotels:
                continue
            leg_hotels[leg_dest] = await sync_to_async(_query_leg_hotels_sync)(leg_dest)
        state['leg_hotels'] = leg_hotels

    async def _resolve_destination_province(self, destination: str) -> Optional[Dict[str, Any]]:
        """Resolve destination ve tinh thanh chuan trong DB."""
        try:
            from asgiref.sync import sync_to_async
            from apps.places.models import TinhThanh

            cache_key = generate_cache_key(
                'agent:accommodation:province',
                destination.strip().lower(),
            )
            cached_result = cache_get(cache_key)
            if cached_result is not None:
                return cached_result

            def _resolve_sync(dest: str) -> Optional[Dict[str, Any]]:
                from services.admin_normalization import UNITS_BY_CODE, resolve_province_name, resolve_tourism_destination
                from services.location_search import resolve_known_location

                provinces = list(TinhThanh.objects.values_list("maTinhThanh", "tenTinhThanh"))
                match = resolve_best_province(dest, provinces)
                if match:
                    return {
                        "maTinhThanh": int(match[0]),
                        "tenTinhThanh": str(match[1]),
                        "match_score": float(match[2]),
                        "sub_area": dest.strip(),
                    }

                td = resolve_tourism_destination(dest)
                if td:
                    unit = UNITS_BY_CODE.get(td.current_province_code)
                    parent_name = unit.official_name if unit else td.historical_province
                    parent_match = resolve_best_province(parent_name, provinces)
                    if parent_match:
                        return {
                            "maTinhThanh": int(parent_match[0]),
                            "tenTinhThanh": str(parent_match[1]),
                            "match_score": 0.9,
                            "sub_area": td.display_name,
                            "anchor_coords": list(td.center),
                        }

                known = resolve_known_location(dest)
                if known:
                    prov_hint = known.get("province") or known.get("formatted_address") or ""
                    resolved_u = resolve_province_name(prov_hint)
                    target_name = resolved_u[0].official_name if resolved_u else prov_hint
                    parent_match = resolve_best_province(target_name, provinces)
                    if parent_match:
                        return {
                            "maTinhThanh": int(parent_match[0]),
                            "tenTinhThanh": str(parent_match[1]),
                            "match_score": 0.85,
                            "sub_area": dest.strip(),
                            "anchor_coords": [float(known["lat"]), float(known["lon"])],
                        }
                return None

            resolved = await sync_to_async(_resolve_sync)(destination)
            if resolved is not None:
                cache_set(cache_key, resolved, ttl=self.PROVINCE_CACHE_TTL)
            return resolved
        except Exception as e:
            logger.warning(f"Failed to resolve destination province for accommodation search: {e}")
            return None

    async def _query_hotels_from_db(self, resolved_province: Dict[str, Any]) -> List[Dict[str, Any]]:
        """Lay khách sạn ground truth từ SQLite/Django ORM."""
        try:
            from asgiref.sync import sync_to_async
            from apps.places.models import DiaDiem

            def _query_sync(province: Dict[str, Any]) -> List[Dict[str, Any]]:
                from django.db.models import Q

                province_id = province["maTinhThanh"]
                province_name = province["tenTinhThanh"]
                sub_area = str(province.get("sub_area") or "").strip()
                anchor = province.get("anchor_coords")
                cache_key = generate_cache_key(
                    'agent:accommodation:province_hotels',
                    province_id,
                    province_name,
                    sub_area.lower(),
                )
                cached_result = cache_get(cache_key)
                if cached_result is not None:
                    return cached_result

                base_qs = DiaDiem.objects.filter(
                    maTinhThanh_id=province_id,
                    trangThai='active',
                    loaiDiaDiem='khach_san',
                )
                scoped_qs = base_qs
                if sub_area and sub_area.lower() not in province_name.lower():
                    area_q = Q(diaChi__icontains=sub_area) | Q(tenDiaDiem__icontains=sub_area)
                    if isinstance(anchor, (list, tuple)) and len(anchor) >= 2:
                        a_lat, a_lon = float(anchor[0]), float(anchor[1])
                        area_q = area_q | Q(
                            viDo__gte=a_lat - 0.25,
                            viDo__lte=a_lat + 0.25,
                            kinhDo__gte=a_lon - 0.25,
                            kinhDo__lte=a_lon + 0.25,
                        )
                    local_hits = list(
                        base_qs.filter(area_q)
                        .order_by('-danhGiaTrungBinh', '-soLuotDanhGia')
                        .values(
                            'maDiaDiem', 'tenDiaDiem', 'moTa', 'diaChi',
                            'danhGiaTrungBinh', 'giaVe', 'viDo', 'kinhDo', 'dacDiem',
                        )[:20]
                    )
                else:
                    local_hits = []

                queryset = local_hits if local_hits else list(
                    scoped_qs
                    .order_by('-danhGiaTrungBinh', '-soLuotDanhGia')
                    .values(
                        'maDiaDiem',
                        'tenDiaDiem',
                        'moTa',
                        'diaChi',
                        'danhGiaTrungBinh',
                        'giaVe',
                        'viDo',
                        'kinhDo',
                        'dacDiem',
                    )[:20]
                )

                hotels: List[Dict[str, Any]] = []
                for dia_diem in queryset:
                    try:
                        dac_diem = json.loads(dia_diem['dacDiem']) if dia_diem['dacDiem'] else {}
                    except (json.JSONDecodeError, TypeError):
                        dac_diem = {}

                    hotels.append({
                        'maDiaDiem': dia_diem['maDiaDiem'],
                        'name': dia_diem['tenDiaDiem'] or '',
                        'description': dia_diem['moTa'] or '',
                        'address': dia_diem['diaChi'] or province_name,
                        'city': province_name,
                        'province': province_name,
                        'rating': float(dia_diem['danhGiaTrungBinh'] or 0),
                        'price_per_night': float(dia_diem['giaVe'] or 0),
                        'price': float(dia_diem['giaVe'] or 0),
                        'latitude': float(dia_diem['viDo']) if dia_diem['viDo'] is not None else None,
                        'longitude': float(dia_diem['kinhDo']) if dia_diem['kinhDo'] is not None else None,
                        'amenities': dac_diem.get('amenities', []),
                        'source': 'database',
                    })

                cache_set(cache_key, hotels, ttl=self.HOTELS_CACHE_TTL)
                return hotels

            hotels = await sync_to_async(_query_sync)(resolved_province)
            if hotels:
                logger.info(f"Found {len(hotels)} hotels from database for {resolved_province['tenTinhThanh']}")
            return hotels
        except Exception as e:
            logger.warning(f"Failed to query hotels from database: {e}")
            return []

    def _hotel_belongs_to_province(self, hotel: Dict[str, Any], resolved_province: Dict[str, Any]) -> bool:
        province_name = resolved_province.get("tenTinhThanh", "")
        candidates = [
            hotel.get("province"),
            hotel.get("city"),
            hotel.get("address"),
            hotel.get("description"),
            hotel.get("location"),
        ]
        return text_matches_province(candidates, province_name)

    def _merge_hotel_results(
        self,
        db_hotels: List[Dict[str, Any]],
        tool_hotels: List[Dict[str, Any]],
        resolved_province: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        """Ghep DB-first voi tool results da qua filter tỉnh thành."""
        merged: List[Dict[str, Any]] = list(db_hotels)
        existing_names = {str(hotel.get('name', '')).strip().lower() for hotel in merged}

        for hotel in tool_hotels or []:
            hotel_name = str(hotel.get('name', '')).strip()
            if not hotel_name:
                continue
            if hotel_name.lower() in existing_names:
                continue
            if not self._hotel_belongs_to_province(hotel, resolved_province):
                continue
            hotel['city'] = hotel.get('city') or resolved_province['tenTinhThanh']
            hotel['province'] = hotel.get('province') or resolved_province['tenTinhThanh']
            merged.append(hotel)
            existing_names.add(hotel_name.lower())

        return merged
    
    def _estimate_accommodation_cost(
        self,
        destination: str,
        nights: int,
        rooms: int,
        travel_style: str
    ) -> float:
        """
        Ước tính chi phí lưu trú khi không có dữ liệu thực tế
        Dựa trên travel_style và loại địa điểm
        """
        # Handle comma-separated travel_style (e.g., "romantic,wellness")
        if isinstance(travel_style, str) and ',' in travel_style:
            travel_styles = [s.strip() for s in travel_style.split(',')]
        elif isinstance(travel_style, list):
            travel_styles = travel_style
        else:
            travel_styles = [travel_style]
        
        # Map extended styles về base styles
        style_mapping = {
            'budget': 'budget',
            'standard': 'standard',
            'luxury': 'luxury',
            'religious': 'budget',
            'eco': 'budget',
            'adventure': 'standard',
            'cultural': 'standard',
            'family': 'standard',
            'slow': 'standard',
            'digital_nomad': 'standard',
            'photography': 'standard',
            'extreme': 'standard',
            'festival': 'standard',
            'gastronomy': 'luxury',
            'wellness': 'luxury',
            'romantic': 'luxury',
            'shop_leisure': 'luxury',
        }
        
        # Determine base style from combined styles
        # If any style is luxury, use luxury; else if any is budget, use budget; else standard
        base_styles = [style_mapping.get(s.lower(), 'standard') for s in travel_styles]
        if 'luxury' in base_styles:
            base_style = 'luxury'
        elif 'budget' in base_styles:
            base_style = 'budget'
        else:
            base_style = 'standard'
        
        # Giá một đêm theo travel_style (VNĐ/phòng)
        if base_style == 'budget':
            base_price_per_night = 300000  # 300k/đêm
        elif base_style == 'luxury':
            # For combined premium styles (romantic+wellness), use higher multiplier
            style_set = set(s.lower() for s in travel_styles)
            if 'romantic' in style_set and 'wellness' in style_set:
                # Romantic + Wellness: premium (1.84 multiplier from budget_tools)
                base_price_per_night = 800000 * 1.84  # ~1.47M/đêm
            else:
                base_price_per_night = 2000000  # 2M/đêm
        else:  # standard
            base_price_per_night = 800000  # 800k/đêm
        
        # Điều chỉnh theo thành phố lớn
        major_cities = ['Hà Nội', 'TP. Hồ Chí Minh', 'Đà Nẵng', 'Hồ Chí Minh', 'Hanoi', 'Ho Chi Minh City', 'Da Nang']
        if any(city.lower() in destination.lower() for city in major_cities):
            base_price_per_night *= 1.3  # Tăng 30% cho thành phố lớn
        
        total_cost = base_price_per_night * nights * rooms
        logger.info(f"Accommodation fallback estimate: {base_price_per_night:,.0f} VNĐ/night × {nights} nights × {rooms} rooms = {total_cost:,.0f} VNĐ (travel_style={travel_style}, base_style={base_style})")
        return round(total_cost)

