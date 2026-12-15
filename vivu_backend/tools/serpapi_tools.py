"""
SerpAPI Tools - Công cụ search Google qua SerpAPI
==================================================
- Tìm kiếm chuyến bay (Google Flights)
- Tìm kiếm khách sạn (Google Hotels)
- Tìm kiếm nhà hàng (Google Search)
"""

import os
import logging
from typing import Dict, Any, Optional, List, Tuple
from datetime import datetime, timedelta
import concurrent.futures
from unittest.mock import NonCallableMock

from services.search_quota_guard import (
    get_search_quota_guard,
    normalize_canonical_location,
    normalize_search_cache_text,
)

logger = logging.getLogger(__name__)
EXTERNAL_API_TIMEOUT_SECONDS = 5.0
SERPAPI_CACHE_TTL_SECONDS = 86400  # 24 hours
SERPAPI_NOISE_KEYS = frozenset(
    {"immersive_products", "related_questions", "refine_search_filters", "pagination", "perspectives"}
)
_CANONICAL_CATEGORIES = frozenset({"dia_danh", "nha_hang", "khach_san", "giai_tri", "mua_sam"})

_HOTEL_KEYWORDS = (
    "hotel", "resort", "homestay", "hostel", "motel", "villa", "lodging",
    "guest house", "apartment", "khach san", "nha nghi", "luu tru",
)
_RESTAURANT_KEYWORDS = (
    "restaurant", "cafe", "coffee", "bistro", "bakery", "bar", "pub", "seafood",
    "dining", "food", "eatery", "bbq", "buffet", "nha hang", "quan an", "ca phe",
    "am thuc", "hai san", "pho", "bun", "com", "lau", "nuong",
)
_SHOPPING_KEYWORDS = (
    "mall", "market", "shopping", "store", "boutique", "supermarket", "souvenir",
    "cho", "trung tam thuong mai", "mua sam", "cua hang",
)
_ENTERTAINMENT_KEYWORDS = (
    "amusement", "theme park", "water park", "cinema", "theater", "zoo",
    "aquarium", "club", "karaoke", "spa", "wellness", "giai tri", "cong vien nuoc",
    "khu vui choi", "cap treo", "sun world", "vinwonders",
)
_LANDMARK_KEYWORDS = (
    "landmark", "tourist attraction", "museum", "temple", "pagoda", "beach",
    "mountain", "park", "historical", "monument", "bridge", "waterfall", "cave",
    "bay", "island", "bao tang", "chua", "den", "bai bien", "nui", "thac",
    "di tich", "danh lam", "cau",
)


def validate_vietnam_coordinates(lat: Any, lon: Any) -> Tuple[Optional[float], Optional[float]]:
    """Return validated (lat, lon) within Vietnam bounds, else (None, None)."""
    try:
        if lat is None or lon is None or lat == "" or lon == "":
            return None, None
        lat_f = float(lat)
        lon_f = float(lon)
    except (TypeError, ValueError):
        return None, None
    if 8.0 <= lat_f <= 24.0 and 102.0 <= lon_f <= 110.5:
        return lat_f, lon_f
    return None, None


def map_serpapi_type_to_category(
    raw_type: Any,
    title: Any = "",
    description: Any = "",
    default_category: str = "dia_danh",
) -> str:
    """Deterministically map SerpAPI place type/metadata into Vi Vu's 5 canonical categories."""
    fallback = default_category if default_category in _CANONICAL_CATEGORIES else "dia_danh"
    candidates = [
        normalize_search_cache_text(raw_type),
        normalize_search_cache_text(f"{title or ''} {description or ''}"),
    ]
    for text in candidates:
        if not text:
            continue
        padded = f" {text} "
        if any(f" {kw} " in padded or kw in text for kw in _HOTEL_KEYWORDS):
            return "khach_san"
        if any(f" {kw} " in padded or kw in text for kw in _SHOPPING_KEYWORDS):
            return "mua_sam"
        if any(f" {kw} " in padded or kw in text for kw in _RESTAURANT_KEYWORDS):
            return "nha_hang"
        if any(f" {kw} " in padded or kw in text for kw in _ENTERTAINMENT_KEYWORDS):
            return "giai_tri"
        if any(f" {kw} " in padded or kw in text for kw in _LANDMARK_KEYWORDS):
            return "dia_danh"
    return fallback

# Lazy import để tránh lỗi nếu chưa cài đặt
try:
    from serpapi import GoogleSearch
    SERPAPI_AVAILABLE = True
except ImportError:
    SERPAPI_AVAILABLE = False
    logger.warning("serpapi not installed. Install with: pip install google-search-results")

# Import cache utility
try:
    from utils.cache import cache_get, cache_set, generate_cache_key
    CACHE_AVAILABLE = True
except ImportError:
    CACHE_AVAILABLE = False
    logger.warning("Cache utility not available, SerpAPI calls will not be cached")


class SerpAPITools:
    """Công cụ sử dụng SerpAPI để search Google"""
    
    def __init__(self):
        self.api_key = os.getenv('SERPAPI_API_KEY', '').strip()
        
        if not self.api_key:
            logger.warning("SERPAPI_API_KEY not set. SerpAPI tools will be disabled.")
        
        if not SERPAPI_AVAILABLE:
            logger.warning("serpapi package not installed. SerpAPI tools will be disabled.")

    def _get_api_key(self) -> str:
        return (self.api_key or os.getenv('SERPAPI_API_KEY', '')).strip()

    def _get_live_target(self) -> Any:
        if isinstance(self._run_search_with_timeout, NonCallableMock):
            return self._run_search_with_timeout
        return GoogleSearch if SERPAPI_AVAILABLE else None

    @staticmethod
    def extract_local_places(
        payload: Dict[str, Any],
        target_location: str = "",
        default_category: str = "dia_danh",
    ) -> List[Dict[str, Any]]:
        """Extract local_results.places into Vi Vu DIADIEM-compatible dicts without crawling."""
        if not isinstance(payload, dict):
            return []
        raw_local = payload.get("local_results")
        if isinstance(raw_local, dict):
            places_raw = raw_local.get("places") or []
        elif isinstance(raw_local, list):
            places_raw = raw_local
        else:
            places_raw = []

        target_clean = str(target_location or "").strip()
        target_canon = normalize_canonical_location(target_clean)
        extracted: List[Dict[str, Any]] = []

        for place in places_raw:
            if not isinstance(place, dict):
                continue
            title = str(place.get("title") or "").strip()
            if not title:
                continue

            description = str(place.get("description") or place.get("snippet") or "").strip()
            raw_addr = str(place.get("address") or "").strip()
            if raw_addr and target_clean and target_canon and target_canon not in normalize_search_cache_text(raw_addr):
                full_addr = f"{raw_addr}, {target_clean}"
            else:
                full_addr = raw_addr or target_clean

            gps = place.get("gps_coordinates") if isinstance(place.get("gps_coordinates"), dict) else {}
            lat, lon = validate_vietnam_coordinates(gps.get("latitude"), gps.get("longitude"))

            rating_val = place.get("rating")
            try:
                rating = float(rating_val) if rating_val is not None and rating_val != "" else None
            except (TypeError, ValueError):
                rating = None

            reviews_val = place.get("reviews")
            try:
                reviews = int(reviews_val) if reviews_val is not None and reviews_val != "" else None
            except (TypeError, ValueError):
                reviews = None

            category = map_serpapi_type_to_category(
                place.get("type"),
                title=title,
                description=description,
                default_category=default_category,
            )
            price_tier = str(place.get("price") or place.get("price_level") or "").strip()

            extracted.append({
                "tenDiaDiem": title,
                "name": title,
                "loaiDiaDiem": category,
                "category": category,
                "diaChi": full_addr,
                "address": full_addr,
                "viDo": lat,
                "kinhDo": lon,
                "latitude": lat,
                "longitude": lon,
                "moTa": description,
                "description": description,
                "danhGiaTrungBinh": rating,
                "rating": rating,
                "soLuotDanhGia": reviews,
                "reviews": reviews,
                "giaVe": None,
                "price_status": "unknown",
                "price_tier": price_tier,
                "price_level": price_tier,
                "gioMoCua": "",
                "gioDongCua": "",
                "dienThoai": "",
                "website": "",
                "link": "",
                "thumbnail": str(place.get("thumbnail") or "").strip(),
                "source": "serpapi_local",
                "is_grounded_db": False,
                "place_id": None,
                "maDiaDiem": None,
            })

        return extracted

    @staticmethod
    def extract_organic_results(payload: Dict[str, Any], num_results: int = 4) -> List[Dict[str, Any]]:
        """Extract top organic_results into citation-backed snippets, ignoring noise blocks."""
        if not isinstance(payload, dict):
            return []
        bounded_num = max(1, min(10, int(num_results or 4)))
        organic_raw = payload.get("organic_results") or []
        if not isinstance(organic_raw, list):
            return []

        items: List[Dict[str, Any]] = []
        for item in organic_raw:
            if len(items) >= bounded_num:
                break
            if not isinstance(item, dict):
                continue
            title = str(item.get("title") or "").strip()
            link = str(item.get("link") or "").strip()
            snippet = str(item.get("snippet") or "").strip()
            if not title or not link:
                continue
            items.append({
                "title": title,
                "url": link,
                "link": link,
                "citation_url": link,
                "snippet": snippet[:320],
                "source": "serpapi_web",
                "search_source": "serpapi",
                "place_id": None,
                "maDiaDiem": None,
            })
        return items

    def _run_search_with_timeout(self, params: Dict[str, Any]) -> Dict[str, Any]:
        def _execute() -> Dict[str, Any]:
            search = GoogleSearch(params)
            return search.get_dict()

        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as executor:
            future = executor.submit(_execute)
            return future.result(timeout=EXTERNAL_API_TIMEOUT_SECONDS)
    
    def search_flights(
        self,
        origin: str,
        destination: str,
        departure_date: str,
        return_date: Optional[str] = None,
        currency: str = "VND",
        language: str = "vi",
        country: str = "vn"
    ) -> Dict[str, Any]:
        """
        Tìm kiếm chuyến bay qua Google Flights (SerpAPI)
        
        Args:
            origin: Mã sân bay đi (IATA code, e.g., 'SGN', 'HAN')
            destination: Mã sân bay đến (IATA code)
            departure_date: Ngày đi (YYYY-MM-DD)
            return_date: Ngày về (YYYY-MM-DD, optional)
            currency: Tiền tệ (default: VND)
            language: Ngôn ngữ (default: vi)
            country: Quốc gia (default: vn)
            
        Returns:
            Dict với flights data từ SerpAPI
        """
        origin_norm = str(origin or '').strip().upper()
        dest_norm = str(destination or '').strip().upper()
        dep_norm = str(departure_date or '').strip()
        ret_norm = str(return_date or '').strip()

        # Check cache first (24h TTL -> 0 quota cost on repeat/step switch)
        cache_key = None
        if CACHE_AVAILABLE:
            cache_key = generate_cache_key('serpapi_flights', origin_norm, dest_norm, dep_norm, ret_norm)
            cached_result = cache_get(cache_key)
            if cached_result:
                logger.debug(f"Cache hit for flights: {origin_norm} -> {dest_norm} on {dep_norm}")
                return cached_result

        api_key = self._get_api_key()
        if not api_key or not SERPAPI_AVAILABLE:
            return {
                'status': 'fallback',
                'error': 'SerpAPI not configured',
                'flights': [],
                'price_source': 'estimated',
                'search_source': 'internal_fallback',
            }

        allowed, quota_reason = get_search_quota_guard().consume(
            'serpapi',
            purpose='pricing',
            target_callable=self._get_live_target(),
        )
        if not allowed:
            logger.info("SerpAPI flights skipped (%s); using fallback estimate.", quota_reason)
            return {
                'status': 'fallback',
                'error': quota_reason,
                'flights': [],
                'price_source': 'estimated',
                'search_source': 'internal_fallback',
            }

        try:
            params = {
                "engine": "google_flights",
                "departure_id": origin_norm,
                "arrival_id": dest_norm,
                "outbound_date": dep_norm,
                "currency": currency,
                "hl": language,
                "gl": country,
                "api_key": api_key
            }
            
            if return_date:
                params["return_date"] = return_date
            
            results = self._run_search_with_timeout(params)
            
            # Parse results
            flights_data = {
                'best_flights': results.get('best_flights', []),
                'other_flights': results.get('other_flights', []),
                'price_insights': results.get('price_insights', {}),
                'airports': results.get('airports', []),
                'search_metadata': results.get('search_metadata', {})
            }
            
            # Extract best flight info (fallback to other_flights if best_flights is empty)
            raw_best_flights = flights_data.get('best_flights') or []
            raw_other_flights = flights_data.get('other_flights') or []
            candidate_flights = raw_best_flights or raw_other_flights

            best_flights = []
            for flight in candidate_flights[:5]:  # Top 5
                # Extract airline name - có thể là string hoặc dict
                airline = flight.get('airline', 'Unknown')
                if isinstance(airline, dict):
                    airline = airline.get('name', airline.get('title', 'Unknown'))
                elif not airline or airline == 'Unknown':
                    # Thử lấy từ flights segments
                    flights_list = flight.get('flights', [])
                    if flights_list:
                        first_flight = flights_list[0]
                        airline = first_flight.get('airline', {}).get('name', 'Unknown') if isinstance(first_flight.get('airline'), dict) else first_flight.get('airline', 'Unknown')
                
                # Nếu vẫn Unknown, thử nhận diện từ flight number
                if airline == 'Unknown' or not airline:
                    flights_list = flight.get('flights', [])
                    if flights_list:
                        first_flight = flights_list[0]
                        flight_number = first_flight.get('flight_number', '')
                        if flight_number:
                            # Nhận diện từ mã IATA airline code
                            airline_codes = {
                                'VJ': 'VietJet',
                                'VN': 'Vietnam Airlines',
                                'QH': 'Bamboo Airways',
                                'BL': 'Pacific Airlines',
                                'JQ': 'Jetstar Pacific'
                            }
                            # Lấy 2 ký tự đầu của flight number (có thể có space: "VJ 312" -> "VJ")
                            code = flight_number.replace(' ', '')[:2].upper()
                            if code in airline_codes:
                                airline = airline_codes[code]
                
                # Extract flight number
                flight_number = ''
                flights_list = flight.get('flights', [])
                if flights_list:
                    first_flight = flights_list[0]
                    flight_number = first_flight.get('flight_number', '')
                
                # Extract departure/arrival info
                dep_airport = {}
                arr_airport = {}
                if flights_list:
                    first_flight = flights_list[0]
                    dep_airport = first_flight.get('departure_airport', {})
                    arr_airport = first_flight.get('arrival_airport', {})
                
                best_flights.append({
                    'price': flight.get('price', 0),
                    'airline': airline,
                    'airline_logo': flight.get('airline_logo', ''),
                    'duration': flight.get('total_duration', 0),
                    'flight_number': flight_number,
                    'departure_time': dep_airport.get('time', ''),
                    'arrival_time': arr_airport.get('time', ''),
                    'departure_airport': dep_airport,
                    'arrival_airport': arr_airport,
                    'type': flight.get('type', 'Round trip'),
                    'carbon_emissions': flight.get('carbon_emissions', {}),
                    'source': 'serpapi',
                    'raw_flight': flight  # Lưu raw để parse thêm nếu cần
                })
            
            result = {
                'status': 'success',
                'flights': best_flights,
                'lowest_price': flights_data.get('price_insights', {}).get('lowest_price', 0),
                'typical_price_range': flights_data.get('price_insights', {}).get('typical_price_range', []),
                'price_source': 'live',
                'search_source': 'serpapi',
                'raw_data': flights_data
            }
            
            # Cache result for 24 hours
            if CACHE_AVAILABLE and cache_key:
                cache_set(cache_key, result, ttl=SERPAPI_CACHE_TTL_SECONDS)
            
            return result
            
        except concurrent.futures.TimeoutError:
            logger.error("SerpAPI flights timeout sau %.1f giây", EXTERNAL_API_TIMEOUT_SECONDS)
            return {
                'status': 'fallback',
                'error': f'SerpAPI timeout sau {EXTERNAL_API_TIMEOUT_SECONDS:.1f} giây',
                'flights': [],
                'price_source': 'estimated',
                'search_source': 'internal_fallback',
            }
        except Exception as e:
            logger.error(f"SerpAPI flights search error: {e}", exc_info=True)
            return {
                'status': 'fallback',
                'error': str(e),
                'flights': [],
                'price_source': 'estimated',
                'search_source': 'internal_fallback',
            }
    
    def search_hotels(
        self,
        location: str,
        check_in: str,
        check_out: str,
        adults: int = 2,
        currency: str = "VND",
        language: str = "vi",
        country: str = "vn"
    ) -> Dict[str, Any]:
        """
        Tìm kiếm khách sạn qua Google Hotels (SerpAPI)
        
        Args:
            location: Địa điểm (tên thành phố hoặc địa chỉ)
            check_in: Ngày nhận phòng (YYYY-MM-DD)
            check_out: Ngày trả phòng (YYYY-MM-DD)
            adults: Số người lớn (default: 2)
            currency: Tiền tệ (default: VND)
            language: Ngôn ngữ (default: vi)
            country: Quốc gia (default: vn)
            
        Returns:
            Dict với hotels data từ SerpAPI
        """
        loc_norm = normalize_canonical_location(location)
        checkin_norm = str(check_in or '').strip()
        checkout_norm = str(check_out or '').strip()
        adults_norm = max(1, int(adults or 2))

        # Check cache first (24h TTL -> 0 quota cost on repeat/step switch)
        cache_key = None
        if CACHE_AVAILABLE:
            cache_key = generate_cache_key('serpapi_hotels', loc_norm, checkin_norm, checkout_norm, adults_norm)
            cached_result = cache_get(cache_key)
            if cached_result:
                logger.debug(f"Cache hit for hotels: {loc_norm} from {checkin_norm} to {checkout_norm}")
                return cached_result

        api_key = self._get_api_key()
        if not api_key or not SERPAPI_AVAILABLE:
            return {
                'status': 'fallback',
                'error': 'SerpAPI not configured',
                'hotels': [],
                'price_source': 'estimated',
                'search_source': 'internal_fallback',
            }

        allowed, quota_reason = get_search_quota_guard().consume(
            'serpapi',
            purpose='pricing',
            target_callable=self._get_live_target(),
        )
        if not allowed:
            logger.info("SerpAPI hotels skipped (%s); using fallback data.", quota_reason)
            return {
                'status': 'fallback',
                'error': quota_reason,
                'hotels': [],
                'price_source': 'estimated',
                'search_source': 'internal_fallback',
            }
        
        try:
            params = {
                "engine": "google_hotels",
                "q": location,
                "check_in_date": checkin_norm,
                "check_out_date": checkout_norm,
                "adults": adults_norm,
                "currency": currency,
                "hl": language,
                "gl": country,
                "api_key": api_key
            }
            
            results = self._run_search_with_timeout(params)
            
            # Debug: Log available keys in first hotel to see what data is available
            hotels_list = results.get('properties', [])
            if hotels_list and len(hotels_list) > 0:
                first_hotel = hotels_list[0]
                logger.debug(f"SerpAPI hotel data keys: {list(first_hotel.keys())}")
                logger.debug(f"Sample hotel data: {first_hotel}")
            
            # Parse hotels from results
            
            hotels = []
            for idx, hotel in enumerate(hotels_list[:10]):  # Top 10
                price_info = hotel.get('rate_per_night', {}) or {}

                # SerpAPI schema có thể dùng các key khác nhau cho tên khách sạn
                # Ưu tiên title -> name -> property_name, sau đó mới fallback sang các field khác
                hotel_name = (
                    hotel.get('title')
                    or hotel.get('name')
                    or hotel.get('property_name')
                    or hotel.get('address')
                    or hotel.get('link')
                )

                # Nếu vẫn không có tên rõ ràng, log lại để debug và dùng tên fallback thân thiện
                if not hotel_name:
                    try:
                        logger.warning(
                            "SerpAPI hotel without name fields: keys=%s", list(hotel.keys())
                        )
                    except Exception:
                        # Tránh làm hỏng response nếu logger gặp vấn đề
                        pass
                    hotel_name = f"Khách sạn {idx + 1} - {location}"

                # Giá phòng: ưu tiên extracted_lowest (numeric), fallback parse từ lowest (string)
                price_per_night = 0
                if isinstance(price_info, dict):
                    extracted_lowest = price_info.get('extracted_lowest')
                    if isinstance(extracted_lowest, (int, float)):
                        price_per_night = extracted_lowest
                    else:
                        lowest_str = price_info.get('lowest')
                        if isinstance(lowest_str, str):
                            digits = ''.join(ch for ch in lowest_str if ch.isdigit())
                            if digits:
                                try:
                                    price_per_night = int(digits)
                                except ValueError:
                                    price_per_night = 0

                # Rating: docs dùng overall_rating, fallback về rating nếu có
                rating_value = hotel.get('overall_rating')
                if rating_value is None:
                    rating_value = hotel.get('rating', 0)

                # Ảnh thumbnail: ưu tiên field thumbnail, fallback ảnh đầu tiên trong images
                thumbnail = hotel.get('thumbnail', '')
                images = hotel.get('images') or []
                if not thumbnail and images and isinstance(images, list):
                    first_image = images[0] or {}
                    thumbnail = first_image.get('thumbnail') or first_image.get('original_image', '')
                
                # Lấy tất cả ảnh (nếu có)
                all_images = []
                if images and isinstance(images, list):
                    for img in images:
                        if isinstance(img, dict):
                            img_url = img.get('original_image') or img.get('thumbnail') or img.get('image')
                            if img_url:
                                all_images.append(img_url)
                        elif isinstance(img, str):
                            all_images.append(img)
                if thumbnail and thumbnail not in all_images:
                    all_images.insert(0, thumbnail)

                gps = hotel.get('gps_coordinates') or {}
                
                # Lấy thông tin bổ sung từ SerpAPI
                # Phone có thể ở trong hotel data hoặc trong extensions
                phone = hotel.get('phone') or hotel.get('phone_number') or ''
                if not phone:
                    extensions = hotel.get('extensions') or []
                    for ext in extensions:
                        if isinstance(ext, str) and any(char.isdigit() for char in ext):
                            # Có thể là số điện thoại
                            phone = ext
                            break
                
                # Website/URL
                website = hotel.get('website') or hotel.get('link') or ''
                
                # Description
                description = hotel.get('description') or hotel.get('snippet') or ''
                
                # Email (thường không có trong SerpAPI do privacy)
                email = hotel.get('email') or ''

                hotels.append({
                    'name': hotel_name,
                    'price_per_night': price_per_night,
                    'rating': rating_value or 0,
                    'reviews': hotel.get('reviews', 0),
                    'address': hotel.get('address', ''),
                    'thumbnail': thumbnail,
                    'images': all_images,  # Tất cả ảnh
                    'link': hotel.get('link', ''),
                    'website': website,
                    'phone': phone,
                    'email': email,
                    'description': description,
                    'amenities': hotel.get('amenities', []),
                    'hotel_class': hotel.get('extracted_hotel_class') or hotel.get('hotel_class'),
                    'latitude': gps.get('latitude'),
                    'longitude': gps.get('longitude'),
                    'source': 'serpapi'
                })
            
            result = {
                'status': 'success',
                'hotels': hotels,
                'location': location,
                'price_source': 'live',
                'search_source': 'serpapi',
                'raw_data': results
            }
            
            # Cache result for 24 hours
            if CACHE_AVAILABLE and cache_key:
                cache_set(cache_key, result, ttl=SERPAPI_CACHE_TTL_SECONDS)
            
            return result
            
        except concurrent.futures.TimeoutError:
            logger.error("SerpAPI hotels timeout sau %.1f giây", EXTERNAL_API_TIMEOUT_SECONDS)
            return {
                'status': 'fallback',
                'error': f'SerpAPI timeout sau {EXTERNAL_API_TIMEOUT_SECONDS:.1f} giây',
                'hotels': [],
                'price_source': 'estimated',
                'search_source': 'internal_fallback',
            }
        except Exception as e:
            logger.error(f"SerpAPI hotels search error: {e}", exc_info=True)
            return {
                'status': 'fallback',
                'error': str(e),
                'hotels': [],
                'price_source': 'estimated',
                'search_source': 'internal_fallback',
            }
    
    def search_restaurants(
        self,
        location: str,
        query: Optional[str] = None,
        language: str = "vi",
        country: str = "vn",
        num_results: int = 10
    ) -> Dict[str, Any]:
        """
        Tìm kiếm nhà hàng qua Google Search (SerpAPI)
        
        Args:
            location: Địa điểm (tên thành phố)
            query: Từ khóa tìm kiếm (optional, default: "nhà hàng")
            language: Ngôn ngữ (default: vi)
            country: Quốc gia (default: vn)
            num_results: Số kết quả (default: 10)
            
        Returns:
            Dict với restaurants data từ SerpAPI
        """
        if not query:
            search_query = f"nhà hàng quán ăn ẩm thực {location}"
        else:
            query_lower = query.lower()
            if not any(keyword in query_lower for keyword in ['nhà hàng', 'quán', 'ăn', 'ẩm thực', 'restaurant', 'food']):
                search_query = f"nhà hàng {query} {location}"
            else:
                search_query = f"{query} {location}"

        # Check cache first (24h TTL)
        cache_key = None
        if CACHE_AVAILABLE:
            cache_key = generate_cache_key(
                'serpapi_restaurants',
                normalize_canonical_location(location),
                normalize_search_cache_text(query or 'default'),
                num_results,
            )
            cached_result = cache_get(cache_key)
            if cached_result:
                logger.debug(f"Cache hit for restaurants: {location} - {search_query}")
                return cached_result

        api_key = self._get_api_key()
        if not api_key or not SERPAPI_AVAILABLE:
            return {
                'status': 'fallback',
                'error': 'SerpAPI not configured',
                'restaurants': [],
                'price_source': 'estimated',
                'search_source': 'internal_fallback',
            }

        allowed, quota_reason = get_search_quota_guard().consume(
            'serpapi',
            purpose='general',
            target_callable=self._get_live_target(),
        )
        if not allowed:
            logger.info("SerpAPI restaurants skipped (%s); using internal fallback.", quota_reason)
            return {
                'status': 'fallback',
                'error': quota_reason,
                'restaurants': [],
                'price_source': 'estimated',
                'search_source': 'internal_fallback',
            }
        
        try:
            # Từ khóa cần loại bỏ (bệnh viện, cơ sở y tế, v.v.)
            exclude_keywords = [
                'bệnh viện', 'hospital', 'phòng khám', 'clinic', 'y tế', 'medical',
                'nhà thuốc', 'pharmacy', 'dược', 'drugstore',
                'trường học', 'school', 'đại học', 'university',
                'ngân hàng', 'bank', 'atm',
                'công ty', 'company', 'doanh nghiệp', 'enterprise'
            ]
            
            params = {
                "engine": "google",
                "q": search_query,
                "location": location,
                "hl": language,
                "gl": country,
                "api_key": api_key,
                "num": num_results * 2  # Lấy nhiều hơn để filter
            }
            
            results = self._run_search_with_timeout(params)
            
            restaurants = []

            # Prefer local_results.places (or list) extracted via clean schema mapper
            for local_place in self.extract_local_places(results, target_location=location, default_category='nha_hang'):
                if len(restaurants) >= num_results:
                    break
                title_lower = local_place['tenDiaDiem'].lower()
                desc_lower = local_place['moTa'].lower()
                if any(exclude in title_lower or exclude in desc_lower for exclude in exclude_keywords):
                    logger.debug(f"Filtered out non-restaurant result: {local_place['tenDiaDiem']}")
                    continue
                restaurants.append(local_place)

            # Parse restaurants from organic results as secondary source
            existing_names = {r.get('name', '').lower() for r in restaurants}

            for org in self.extract_organic_results(results, num_results=num_results * 2):
                if len(restaurants) >= num_results:
                    break
                title = org['title']
                title_lower = title.lower()
                if title_lower in existing_names:
                    continue
                snippet_lower = org['snippet'].lower()
                if any(exclude in title_lower or exclude in snippet_lower for exclude in exclude_keywords):
                    logger.debug(f"Filtered out non-restaurant result: {title}")
                    continue

                restaurants.append({
                    'tenDiaDiem': title,
                    'name': title,
                    'loaiDiaDiem': 'nha_hang',
                    'category': 'nha_hang',
                    'diaChi': location,
                    'address': location,
                    'viDo': None,
                    'kinhDo': None,
                    'latitude': None,
                    'longitude': None,
                    'moTa': org['snippet'],
                    'description': org['snippet'],
                    'danhGiaTrungBinh': None,
                    'rating': None,
                    'soLuotDanhGia': None,
                    'reviews': None,
                    'giaVe': None,
                    'price_status': 'unknown',
                    'price_tier': '',
                    'price_level': '',
                    'gioMoCua': '',
                    'gioDongCua': '',
                    'dienThoai': '',
                    'website': '',
                    'link': org['url'],
                    'source': 'serpapi',
                    'is_grounded_db': False,
                    'place_id': None,
                    'maDiaDiem': None,
                })
                existing_names.add(title_lower)

            result = {
                'status': 'success',
                'restaurants': restaurants[:num_results],
                'location': location,
                'query': search_query,
                'search_source': 'serpapi',
            }
            
            # Cache result for 24 hours
            if CACHE_AVAILABLE and cache_key:
                cache_set(cache_key, result, ttl=SERPAPI_CACHE_TTL_SECONDS)
            
            return result
            
        except concurrent.futures.TimeoutError:
            logger.error("SerpAPI restaurants timeout sau %.1f giây", EXTERNAL_API_TIMEOUT_SECONDS)
            return {
                'status': 'fallback',
                'error': f'SerpAPI timeout sau {EXTERNAL_API_TIMEOUT_SECONDS:.1f} giây',
                'restaurants': [],
                'price_source': 'estimated',
                'search_source': 'internal_fallback',
            }
        except Exception as e:
            logger.error(f"SerpAPI restaurants search error: {e}", exc_info=True)
            return {
                'status': 'fallback',
                'error': str(e),
                'restaurants': [],
                'price_source': 'estimated',
                'search_source': 'internal_fallback',
            }

    def search_web(
        self,
        query: str,
        num_results: int = 4,
        language: str = "vi",
        country: str = "vn",
        location: str = "",
    ) -> Dict[str, Any]:
        """Quota-guarded Google organic web search fallback (24h normalized cache)."""
        clean_query = str(query or '').strip()
        if not clean_query:
            return {
                'status': 'fallback',
                'results': [],
                'local_places': [],
                'search_source': 'internal_fallback',
                'error': 'empty_query',
            }

        bounded_num = max(1, min(4, int(num_results or 4)))
        norm_query = normalize_search_cache_text(clean_query)
        cache_key = None
        if CACHE_AVAILABLE:
            cache_key = generate_cache_key('serpapi_web', norm_query, bounded_num, language, country)
            cached_result = cache_get(cache_key)
            if cached_result:
                logger.debug("Cache hit for SerpAPI web search: %s", norm_query[:50])
                return cached_result

        api_key = self._get_api_key()
        if not api_key or not SERPAPI_AVAILABLE:
            return {
                'status': 'fallback',
                'results': [],
                'local_places': [],
                'search_source': 'internal_fallback',
                'error': 'SerpAPI not configured',
            }

        allowed, quota_reason = get_search_quota_guard().consume(
            'serpapi',
            purpose='general',
            target_callable=self._get_live_target(),
        )
        if not allowed:
            logger.info("SerpAPI web search skipped (%s); using internal fallback.", quota_reason)
            return {
                'status': 'fallback',
                'results': [],
                'local_places': [],
                'search_source': 'internal_fallback',
                'error': quota_reason,
            }

        try:
            params = {
                "engine": "google",
                "q": clean_query,
                "hl": language,
                "gl": country,
                "num": bounded_num,
                "api_key": api_key,
            }
            raw = self._run_search_with_timeout(params)
            items = self.extract_organic_results(raw, num_results=bounded_num)
            local_places = self.extract_local_places(raw, target_location=location)

            result = {
                'status': 'success',
                'results': items,
                'local_places': local_places,
                'query': clean_query,
                'search_source': 'serpapi',
            }
            if CACHE_AVAILABLE and cache_key and (items or local_places):
                cache_set(cache_key, result, ttl=SERPAPI_CACHE_TTL_SECONDS)
            return result
        except concurrent.futures.TimeoutError:
            logger.error("SerpAPI web search timeout sau %.1f giây", EXTERNAL_API_TIMEOUT_SECONDS)
            return {
                'status': 'fallback',
                'results': [],
                'search_source': 'internal_fallback',
                'error': f'SerpAPI timeout sau {EXTERNAL_API_TIMEOUT_SECONDS:.1f} giây',
            }
        except Exception as e:
            logger.error(f"SerpAPI web search error: {e}", exc_info=True)
            return {
                'status': 'fallback',
                'results': [],
                'search_source': 'internal_fallback',
                'error': str(e),
            }


# Singleton instance
_serpapi_tools = None

def get_serpapi_tools() -> SerpAPITools:
    """Get singleton SerpAPITools instance"""
    global _serpapi_tools
    if _serpapi_tools is None:
        _serpapi_tools = SerpAPITools()
    return _serpapi_tools

