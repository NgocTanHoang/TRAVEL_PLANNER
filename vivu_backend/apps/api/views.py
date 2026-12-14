"""API Views for Vi Vu."""
from rest_framework import status, generics, filters
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated, AllowAny
from rest_framework.authentication import SessionAuthentication
from rest_framework_simplejwt.authentication import JWTAuthentication
from rest_framework.pagination import LimitOffsetPagination
from rest_framework_simplejwt.views import TokenObtainPairView
from django.db.models import Count, Avg, Q
from django.core.cache import cache
from django.shortcuts import get_object_or_404
import logging

from apps.users.models import NguoiDung, LichSuTimKiem
from apps.places.models import TinhThanh, DiaDiem, DanhGia
from apps.itineraries.models import LichTrinh
from .serializers import (
    RegisterSerializer, NguoiDungSerializer,
    DiaDiemListSerializer, DiaDiemDetailSerializer,
    LichTrinhSerializer, TinhThanhSerializer
)

# Import travel plan views
from .travel_plan_views import (
    TravelPlanPreviewView,
    TravelPlanCreateView,
    SaveTravelPlanView,
    TravelPlanStreamView,
)
# Import 4-step workflow views
from .travel_plan_step_views import (
    Step1LocationSelectionView,
    Step2TravelInfoView,
    Step3BudgetSuggestionView,
    Step4ConfirmAndPlanView,
    Step4SaveItineraryView
)
from .weather_views import WeatherProxyView

logger = logging.getLogger(__name__)


class RegisterView(APIView):
    """User registration."""
    permission_classes = [AllowAny]
    
    def post(self, request):
        serializer = RegisterSerializer(data=request.data)
        if serializer.is_valid():
            user = serializer.save()
            return Response({
                'message': 'Đăng ký thành công',
                'maNguoiDung': user.id,
                'tenDangNhap': user.username
            }, status=status.HTTP_201_CREATED)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


class PlacePagination(LimitOffsetPagination):
    default_limit = 20
    max_limit = 100


class PlaceListView(generics.ListAPIView):
    """List places with search, ordering, and limit."""
    serializer_class = DiaDiemListSerializer
    permission_classes = [AllowAny]
    filter_backends = [filters.SearchFilter, filters.OrderingFilter]
    search_fields = ['tenDiaDiem', 'moTa', 'diaChi']
    ordering_fields = ['danhGiaTrungBinh', 'soLuotDanhGia', 'soLuotXem', 'tenDiaDiem', 'ngayTao']
    ordering = ['-danhGiaTrungBinh', '-soLuotDanhGia', 'pk']
    pagination_class = PlacePagination
    
    def get_queryset(self):
        queryset = DiaDiem.objects.filter(trangThai='active').select_related('maTinhThanh').prefetch_related('hinh_anhs')
        
        # Filter by city
        city = self.request.query_params.get('city')
        if city:
            queryset = queryset.filter(maTinhThanh__tenTinhThanh__icontains=city)
        
        # Filter by category
        category = self.request.query_params.get('category')
        if category:
            queryset = queryset.filter(loaiDiaDiem=category)
        
        return queryset
    
    def list(self, request, *args, **kwargs):
        response = super().list(request, *args, **kwargs)
        query = request.query_params.get('search', '')
        results = response.data['results']
        if request.user.is_authenticated and query and results:
            try:
                LichSuTimKiem.objects.create(
                    maNguoiDung=request.user, tuKhoa=query[:255],
                    soKetQua=response.data['count'], maDiaDiem_id=results[0]['maDiaDiem'],
                )
            except Exception:
                logger.warning("Could not record place search history", exc_info=True)
        return response


class PlaceSearchView(APIView):
    """Search places using HybridSearchService (tiered fast lexical / BM25 + Vector + RRF + Rerank) and save history."""
    permission_classes = [AllowAny]

    def get(self, request):
        query = request.query_params.get('q', '').strip()

        if not query:
            return Response({
                'results': [],
                'count': 0,
                'query': ''
            })

        province = (request.query_params.get('province') or request.query_params.get('city') or '').strip() or None
        category = (request.query_params.get('category') or '').strip() or None

        def _opt_float(key: str):
            raw = request.query_params.get(key)
            if raw in (None, ''):
                return None
            try:
                return float(raw)
            except (TypeError, ValueError):
                return None

        max_price = _opt_float('max_price')
        min_rating = _opt_float('min_rating')
        lat = _opt_float('lat')
        lng = _opt_float('lng')
        radius_km = _opt_float('radius')
        try:
            limit = max(1, min(50, int(request.query_params.get('limit', 50))))
        except (TypeError, ValueError):
            limit = 50

        from services.hybrid_search import get_hybrid_search_service

        hits = get_hybrid_search_service().search(
            query=query,
            province=province,
            category=category,
            max_price_vnd=max_price,
            min_rating=min_rating,
            lat=lat,
            lng=lng,
            radius_km=radius_km,
            top_k=limit,
        )

        ordered_ids = [hit.place_id for hit in hits]
        places_by_id = {
            p.pk: p
            for p in DiaDiem.objects.filter(
                pk__in=ordered_ids,
                trangThai='active',
            ).select_related('maTinhThanh').prefetch_related('hinh_anhs')
        }
        ordered_places = [places_by_id[pid] for pid in ordered_ids if pid in places_by_id]
        hit_by_id = {hit.place_id: hit for hit in hits}

        serializer = DiaDiemListSerializer(ordered_places, many=True)
        results_data = []
        for item in serializer.data:
            pid = item.get('maDiaDiem')
            hit = hit_by_id.get(pid)
            if hit:
                item['retrieval_mode'] = hit.retrieval_mode
                item['match_reason'] = hit.match_reason
                item['rrf_score'] = hit.rrf_score
                item['rerank_score'] = hit.rerank_score
                item['sources'] = hit.sources
            results_data.append(item)

        if request.user.is_authenticated and ordered_places:
            LichSuTimKiem.objects.create(
                maNguoiDung=request.user,
                tuKhoa=query[:255],
                soKetQua=len(results_data),
                maDiaDiem=ordered_places[0]
            )

        return Response({
            'results': results_data,
            'count': len(results_data),
            'query': query,
            'retrieval_mode': hits[0].retrieval_mode if hits else 'fast_lexical',
        })


class PlaceDetailView(generics.RetrieveAPIView):
    """Place detail with images and reviews."""
    serializer_class = DiaDiemDetailSerializer
    authentication_classes = [JWTAuthentication, SessionAuthentication]
    permission_classes = [AllowAny]
    queryset = DiaDiem.objects.all()
    lookup_field = 'maDiaDiem'
    lookup_url_kwarg = 'id'


class PlaceEnrichedDetailView(APIView):
    """Place detail with web search enrichment."""
    authentication_classes = [JWTAuthentication, SessionAuthentication]
    permission_classes = [AllowAny]
    
    def get(self, request, id):
        """Get place detail with enriched information from web."""
        try:
            place = DiaDiem.objects.select_related('maTinhThanh').get(maDiaDiem=id)
        except DiaDiem.DoesNotExist:
            return Response({
                'error': 'Địa điểm không tồn tại'
            }, status=status.HTTP_404_NOT_FOUND)
        
        # Serialize place data
        serializer = DiaDiemDetailSerializer(place, context={'request': request})
        place_data = serializer.data
        
        # Open-source on-demand enrichment (Wikipedia / Wikidata / OSM Overpass)
        enrich_open = request.query_params.get('enrich_open', 'auto').lower()
        if enrich_open != 'false':
            try:
                from services.open_place_enrichment import enrich_place_on_demand
                from services.recommendation_score import assign_data_tier, compute_data_completeness_q, is_rich_description

                tier = assign_data_tier(compute_data_completeness_q(place), place.loaiDiaDiem)
                needs_enrichment = (
                    enrich_open == 'true'
                    or (tier in (1, 2) and (not is_rich_description(place.moTa) or not place.gioMoCua))
                )
                if needs_enrichment:
                    enrich_place_on_demand(place, force=(enrich_open == 'true'))
                    place_data = DiaDiemDetailSerializer(place, context={'request': request}).data
            except Exception as e:
                logger.warning(f"Failed open-source enrichment: {e}")

        # Enrich with web search if requested
        search_web = request.query_params.get('search_web', 'false').lower() == 'true'
        if search_web:
            try:
                from .place_info_searcher import get_place_searcher
                searcher = get_place_searcher()
                place_data = searcher.enrich_place_data(place_data)
            except Exception as e:
                logger.warning(f"Failed to enrich place data: {e}")
                # Continue with original data
        
        return Response(place_data, status=status.HTTP_200_OK)


class PlaceCreateView(generics.CreateAPIView):
    """Create new place (auth required)."""
    serializer_class = DiaDiemDetailSerializer
    permission_classes = [IsAuthenticated]
    
    def perform_create(self, serializer):
        serializer.save(maNguoiTao=self.request.user)


class ItineraryListView(generics.ListCreateAPIView):
    """List and create itineraries."""
    serializer_class = LichTrinhSerializer
    permission_classes = [IsAuthenticated]
    
    def get_queryset(self):
        return LichTrinh.objects.filter(maNguoiDung=self.request.user).order_by('-ngayTao')
    
    def perform_create(self, serializer):
        serializer.save(maNguoiDung=self.request.user)


class RecentItinerariesView(APIView):
    """Get recent itineraries for dropdown (limit 5)"""
    permission_classes = [IsAuthenticated]
    
    def get(self, request):
        limit = int(request.query_params.get('limit', 5))
        itineraries = LichTrinh.objects.filter(
            maNguoiDung=request.user
        ).order_by('-ngayTao')[:limit]
        
        serializer = LichTrinhSerializer(itineraries, many=True)
        return Response({
            'status': 'success',
            'itineraries': serializer.data
        }, status=status.HTTP_200_OK)


class ItineraryDetailView(generics.RetrieveUpdateDestroyAPIView):
    """Itinerary detail."""
    serializer_class = LichTrinhSerializer
    permission_classes = [IsAuthenticated]
    lookup_field = 'maLichTrinh'
    lookup_url_kwarg = 'id'
    
    def get_queryset(self):
        return LichTrinh.objects.filter(maNguoiDung=self.request.user)

    def get_object(self):
        lookup_value = self.kwargs.get(self.lookup_url_kwarg)
        return get_object_or_404(
            LichTrinh.objects.filter(maNguoiDung=self.request.user),
            maLichTrinh=lookup_value,
        )


class AnalyticsView(APIView):
    """Basic analytics."""
    permission_classes = [AllowAny]
    
    def get(self, request):
        # Get statistics
        total_places = DiaDiem.objects.filter(trangThai='active').count()
        total_cities = TinhThanh.objects.count()
        total_reviews = DanhGia.objects.count()
        
        # Top rated places
        top_places = DiaDiem.objects.filter(
            trangThai='active'
        ).order_by('-danhGiaTrungBinh', '-soLuotDanhGia')[:10]
        
        # Places by category
        by_category = DiaDiem.objects.filter(
            trangThai='active'
        ).values('loaiDiaDiem').annotate(count=Count('maDiaDiem'))
        
        # Top cities
        top_cities = TinhThanh.objects.annotate(
            place_count=Count('dia_diems')
        ).order_by('-place_count')[:10]
        
        return Response({
            'statistics': {
                'total_places': total_places,
                'total_cities': total_cities,
                'total_reviews': total_reviews,
            },
            'top_places': DiaDiemListSerializer(top_places, many=True).data,
            'by_category': list(by_category),
            'top_cities': TinhThanhSerializer(top_cities, many=True).data,
        })


# ChatView được import từ chat_views.py để sử dụng RAG với Vector Database
from .chat_views import ChatView, ItineraryChatView
from .ml_recommendation_views import (
    ContentBasedRecommendationView,
    ClusterRecommendationView,
    CostPredictionView,
    HybridRecommendationView
)


def rate_limit_check(user_id: int, limit: int = 10, window: int = 60) -> bool:
    """Check if user has exceeded rate limit."""
    try:
        cache_key = f"rate_limit:user_{user_id}"
        count = cache.get(cache_key, 0)
        
        if count >= limit:
            return False
        
        cache.set(cache_key, count + 1, window)
        return True
    except Exception:
        # If cache fails, allow the request (fail open)
        logger.warning(f"Cache error in rate_limit_check for user {user_id}, allowing request")
        return True


class QueryView(APIView):
    """Interactive query endpoint with rate limiting."""
    permission_classes = [AllowAny]
    
    def post(self, request):
        """
        POST /api/v1/query/
        
        Payload:
        {
            "type": "query",
            "user_id": 1,
            "query_type": "chat" | "search",
            "query": "Câu hỏi của người dùng",
            "top_k": 6 (optional)
        }
        """
        try:
            # Rate limiting: 10 requests per minute per user
            user_id = request.user.id if request.user.is_authenticated else request.data.get('user_id', 0)
            if not rate_limit_check(user_id, limit=10, window=60):
                return Response({
                    'status': 'error',
                    'error': 'Rate limit exceeded. Maximum 10 requests per minute.',
                    'result': {},
                    'sources': []
                }, status=status.HTTP_429_TOO_MANY_REQUESTS)
            
            import sys
            import os
            sys.path.append(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(__file__)))))
            
            from agents.orchestrator import get_orchestrator
            
            # Prepare payload
            payload = {
                'type': request.data.get('type', 'query'),
                'user_id': user_id,
                'query_type': request.data.get('query_type', 'search'),
                'query': request.data.get('query', ''),
                'top_k': request.data.get('top_k', 6)
            }
            
            # Execute interactive workflow
            orchestrator = get_orchestrator()
            result = orchestrator.execute_interactive(payload)
            
            return Response(result, status=status.HTTP_200_OK)
        
        except Exception as e:
            logger.error(f"Error in QueryView: {e}", exc_info=True)
            return Response({
                'status': 'error',
                'error': str(e),
                'result': {},
                'sources': []
            }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


class GeneratePlanView(APIView):
    """
    Generate trip plan với 7 Agents (Legacy endpoint - backward compatibility)
    
    Sử dụng 7 agents mới:
    - Transport Agent
    - Flight Agent
    - Accommodation Agent
    - Activities Agent
    - Budget Agent
    - Planning Agent
    - Orchestrator Agent
    """
    permission_classes = [AllowAny]
    
    def post(self, request):
        """
        POST /api/v1/plan/ (Legacy - sử dụng 7 agents mới)
        
        Payload:
        {
            "type": "plan",
            "query_type": "plan",
            "departure_location": "Hà Nội",
            "destinationLocations": ["Đà Nẵng"],
            "start_date": "2025-02-01",
            "end_date": "2025-02-05",
            "budget": 5000000,
            "interests": ["văn hóa", "ẩm thực"],
            "adults": 2,
            "duration": 5,
            "travel_style": "standard"
        }
        """
        try:
            # Rate limiting
            user_id = request.user.id if request.user.is_authenticated else request.data.get('user_id', 0)
            if not rate_limit_check(user_id, limit=10, window=60):
                return Response({
                    'status': 'error',
                    'error': 'Rate limit exceeded. Maximum 10 requests per minute.',
                }, status=status.HTTP_429_TOO_MANY_REQUESTS)
            
            # Add backend directory to path for agents, etc.
            import sys
            from pathlib import Path
            BACKEND_DIR = Path(__file__).resolve().parent.parent.parent
            if str(BACKEND_DIR) not in sys.path:
                sys.path.insert(0, str(BACKEND_DIR))
            
            # Import 7 agents orchestrator
            from agents.travel_agents.orchestrator_agent import OrchestratorAgent
            import asyncio
            
            # Extract data (support both old and new format)
            departure = request.data.get('departure_location') or request.data.get('origin')
            destinations = request.data.get('destinationLocations') or request.data.get('cities', [])
            destination = destinations[0] if destinations else request.data.get('destination')
            start_date = request.data.get('start_date')
            end_date = request.data.get('end_date')
            duration = request.data.get('duration') or request.data.get('days')
            adults = request.data.get('adults') or request.data.get('group_size', 2)
            travel_style = request.data.get('travel_style', 'standard')
            
            # Calculate days if not provided
            if not duration and start_date and end_date:
                from datetime import datetime
                start = datetime.strptime(start_date, '%Y-%m-%d')
                end = datetime.strptime(end_date, '%Y-%m-%d')
                duration = (end - start).days
            
            if not all([departure, destination, start_date, duration]):
                return Response({
                    'status': 'error',
                    'error': 'Missing required fields: departure_location, destination, start_date, duration'
                }, status=status.HTTP_400_BAD_REQUEST)
            
            # Prepare state for 7 agents
            state = {
                'origin': departure,
                'destination': destination,
                'start_date': start_date,
                'days': duration,
                'travelers': adults,
                'travel_style': travel_style,
                'interests': request.data.get('interests', []),
                'rooms': request.data.get('rooms', 1),
            }
            
            if request.data.get('budget'):
                state['max_budget'] = request.data['budget']
            
            if request.data.get('selected_hotel'):
                state['selected_hotel'] = request.data['selected_hotel']
            
            # Execute orchestrator agent
            orchestrator = OrchestratorAgent()
            
            # Run async
            async def run_plan():
                return await orchestrator.execute(state)
            
            try:
                loop = asyncio.get_event_loop()
                if loop.is_running():
                    import concurrent.futures
                    with concurrent.futures.ThreadPoolExecutor() as executor:
                        future = executor.submit(asyncio.run, run_plan())
                        result_state = future.result(timeout=120)
                else:
                    result_state = loop.run_until_complete(run_plan())
            except RuntimeError:
                result_state = asyncio.run(run_plan())
            
            # Format response (backward compatible)
            if result_state.get('status') == 'error':
                return Response({
                    'status': 'error',
                    'error': result_state.get('error', 'Unknown error'),
                    'result': {},
                    'sources': []
                }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)
            
            return Response({
                'status': 'ok',
                'result': {
                    'transport': result_state.get('transport', {}),
                    'flight': result_state.get('flight'),
                    'hotels': result_state.get('hotels', []),
                    'selected_hotel': result_state.get('selected_hotel'),
                    'activities': result_state.get('activities', []),
                    'restaurants': result_state.get('restaurants', []),
                    'budget': result_state.get('budget', {}),
                    'itinerary': result_state.get('itinerary', {}),
                    'costs': {
                        'transport': result_state.get('transport_cost', 0),
                        'accommodation': result_state.get('accommodation_cost', 0),
                        'activities': result_state.get('activities_cost', 0),
                        'dining': result_state.get('dining_cost', 0),
                        'total': result_state.get('budget', {}).get('total_vnd', 0),
                    }
                },
                'sources': []
            }, status=status.HTTP_200_OK)
        
        except Exception as e:
            logger.error(f"Error in GeneratePlanView: {e}", exc_info=True)
            return Response({
                'status': 'error',
                'error': str(e),
                'result': {},
                'sources': []
            }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


class LocationSuggestionsView(APIView):
    """Get location suggestions for autocomplete."""
    permission_classes = [AllowAny]
    
    # 34 tỉnh/thành phố Việt Nam sau sáp nhập 2025 (theo Nghị quyết Quốc hội)
    # Bao gồm: 11 tỉnh/thành không sắp xếp + 23 đơn vị mới sau sáp nhập
    
    # 11 tỉnh/thành phố không thực hiện sắp xếp
    NO_REORGANIZATION = [
        'Tỉnh Cao Bằng',
        'Tỉnh Điện Biên',
        'Tỉnh Hà Tĩnh',
        'Tỉnh Lai Châu',
        'Tỉnh Lạng Sơn',
        'Tỉnh Nghệ An',
        'Tỉnh Quảng Ninh',
        'Tỉnh Thanh Hoá',
        'Tỉnh Sơn La',
        'Thành phố Hà Nội',
        'Thành phố Huế'
    ]
    
    # 23 đơn vị hành chính cấp tỉnh mới sau sáp nhập
    REORGANIZED_PROVINCES = [
        'Tỉnh Tuyên Quang',
        'Tỉnh Lào Cai',
        'Tỉnh Thái Nguyên',
        'Tỉnh Phú Thọ',
        'Tỉnh Bắc Ninh',
        'Tỉnh Hưng Yên',
        'Thành phố Hải Phòng',
        'Tỉnh Ninh Bình',
        'Tỉnh Quảng Trị',
        'Thành phố Đà Nẵng',
        'Tỉnh Quảng Ngãi',
        'Tỉnh Gia Lai',
        'Tỉnh Khánh Hòa',
        'Tỉnh Lâm Đồng',
        'Tỉnh Đắk Lắk',
        'Thành phố Hồ Chí Minh',
        'Tỉnh Đồng Nai',
        'Tỉnh Tây Ninh',
        'Thành phố Cần Thơ',
        'Tỉnh Vĩnh Long',
        'Tỉnh Đồng Tháp',
        'Tỉnh Cà Mau',
        'Tỉnh An Giang'
    ]
    
    # Tổng hợp 34 tỉnh/thành phố
    ALL_PROVINCES = NO_REORGANIZATION + REORGANIZED_PROVINCES
    
    # Mapping các tỉnh cũ đã sáp nhập -> hiển thị "Tỉnh cũ (thuộc Tỉnh mới)"
    # Format: 'Tên tỉnh cũ': 'Tên tỉnh cũ (thuộc Tỉnh mới)'
    MERGED_PROVINCES_MAPPING = {
        # Sáp nhập vào Tuyên Quang
        'Tỉnh Hà Giang': 'Hà Giang (thuộc Tỉnh Tuyên Quang)',
        'Hà Giang': 'Hà Giang (thuộc Tỉnh Tuyên Quang)',
        
        # Sáp nhập vào Lào Cai
        'Tỉnh Yên Bái': 'Yên Bái (thuộc Tỉnh Lào Cai)',
        'Yên Bái': 'Yên Bái (thuộc Tỉnh Lào Cai)',
        
        # Sáp nhập vào Thái Nguyên
        'Tỉnh Bắc Kạn': 'Bắc Kạn (thuộc Tỉnh Thái Nguyên)',
        'Bắc Kạn': 'Bắc Kạn (thuộc Tỉnh Thái Nguyên)',
        
        # Sáp nhập vào Phú Thọ
        'Tỉnh Vĩnh Phúc': 'Vĩnh Phúc (thuộc Tỉnh Phú Thọ)',
        'Vĩnh Phúc': 'Vĩnh Phúc (thuộc Tỉnh Phú Thọ)',
        'Tỉnh Hòa Bình': 'Hòa Bình (thuộc Tỉnh Phú Thọ)',
        'Hòa Bình': 'Hòa Bình (thuộc Tỉnh Phú Thọ)',
        
        # Sáp nhập vào Bắc Ninh
        'Tỉnh Bắc Giang': 'Bắc Giang (thuộc Tỉnh Bắc Ninh)',
        'Bắc Giang': 'Bắc Giang (thuộc Tỉnh Bắc Ninh)',
        
        # Sáp nhập vào Hưng Yên
        'Tỉnh Thái Bình': 'Thái Bình (thuộc Tỉnh Hưng Yên)',
        'Thái Bình': 'Thái Bình (thuộc Tỉnh Hưng Yên)',
        
        # Sáp nhập vào Hải Phòng
        'Tỉnh Hải Dương': 'Hải Dương (thuộc Thành phố Hải Phòng)',
        'Hải Dương': 'Hải Dương (thuộc Thành phố Hải Phòng)',
        
        # Sáp nhập vào Ninh Bình
        'Tỉnh Nam Định': 'Nam Định (thuộc Tỉnh Ninh Bình)',
        'Nam Định': 'Nam Định (thuộc Tỉnh Ninh Bình)',
        'Tỉnh Hà Nam': 'Hà Nam (thuộc Tỉnh Ninh Bình)',
        'Hà Nam': 'Hà Nam (thuộc Tỉnh Ninh Bình)',
        
        # Sáp nhập vào Quảng Trị
        'Tỉnh Quảng Bình': 'Quảng Bình (thuộc Tỉnh Quảng Trị)',
        'Quảng Bình': 'Quảng Bình (thuộc Tỉnh Quảng Trị)',
        
        # Sáp nhập vào Đà Nẵng
        'Tỉnh Quảng Nam': 'Quảng Nam (thuộc Thành phố Đà Nẵng)',
        'Quảng Nam': 'Quảng Nam (thuộc Thành phố Đà Nẵng)',
        
        # Sáp nhập vào Quảng Ngãi
        'Tỉnh Kon Tum': 'Kon Tum (thuộc Tỉnh Quảng Ngãi)',
        'Kon Tum': 'Kon Tum (thuộc Tỉnh Quảng Ngãi)',
        
        # Sáp nhập vào Gia Lai
        'Tỉnh Bình Định': 'Bình Định (thuộc Tỉnh Gia Lai)',
        'Bình Định': 'Bình Định (thuộc Tỉnh Gia Lai)',
        
        # Sáp nhập vào Khánh Hòa
        'Tỉnh Ninh Thuận': 'Ninh Thuận (thuộc Tỉnh Khánh Hòa)',
        'Ninh Thuận': 'Ninh Thuận (thuộc Tỉnh Khánh Hòa)',
        
        # Sáp nhập vào Lâm Đồng
        'Tỉnh Bình Thuận': 'Bình Thuận (thuộc Tỉnh Lâm Đồng)',
        'Bình Thuận': 'Bình Thuận (thuộc Tỉnh Lâm Đồng)',
        'Tỉnh Đắk Nông': 'Đắk Nông (thuộc Tỉnh Lâm Đồng)',
        'Đắk Nông': 'Đắk Nông (thuộc Tỉnh Lâm Đồng)',
        
        # Sáp nhập vào Đắk Lắk
        'Tỉnh Phú Yên': 'Phú Yên (thuộc Tỉnh Đắk Lắk)',
        'Phú Yên': 'Phú Yên (thuộc Tỉnh Đắk Lắk)',
        
        # Sáp nhập vào Thành phố Hồ Chí Minh
        'Tỉnh Bà Rịa - Vũng Tàu': 'Bà Rịa - Vũng Tàu (thuộc Thành phố Hồ Chí Minh)',
        'Bà Rịa Vũng Tàu': 'Bà Rịa - Vũng Tàu (thuộc Thành phố Hồ Chí Minh)',
        'Bà Rịa - Vũng Tàu': 'Bà Rịa - Vũng Tàu (thuộc Thành phố Hồ Chí Minh)',
        'Tỉnh Bình Dương': 'Bình Dương (thuộc Thành phố Hồ Chí Minh)',
        'Bình Dương': 'Bình Dương (thuộc Thành phố Hồ Chí Minh)',
        
        # Sáp nhập vào Đồng Nai
        'Tỉnh Bình Phước': 'Bình Phước (thuộc Tỉnh Đồng Nai)',
        'Bình Phước': 'Bình Phước (thuộc Tỉnh Đồng Nai)',
        
        # Sáp nhập vào Tây Ninh
        'Tỉnh Long An': 'Long An (thuộc Tỉnh Tây Ninh)',
        'Long An': 'Long An (thuộc Tỉnh Tây Ninh)',
        
        # Sáp nhập vào Cần Thơ
        'Tỉnh Sóc Trăng': 'Sóc Trăng (thuộc Thành phố Cần Thơ)',
        'Sóc Trăng': 'Sóc Trăng (thuộc Thành phố Cần Thơ)',
        'Tỉnh Hậu Giang': 'Hậu Giang (thuộc Thành phố Cần Thơ)',
        'Hậu Giang': 'Hậu Giang (thuộc Thành phố Cần Thơ)',
        
        # Sáp nhập vào Vĩnh Long
        'Tỉnh Bến Tre': 'Bến Tre (thuộc Tỉnh Vĩnh Long)',
        'Bến Tre': 'Bến Tre (thuộc Tỉnh Vĩnh Long)',
        'Tỉnh Trà Vinh': 'Trà Vinh (thuộc Tỉnh Vĩnh Long)',
        'Trà Vinh': 'Trà Vinh (thuộc Tỉnh Vĩnh Long)',
        
        # Sáp nhập vào Đồng Tháp
        'Tỉnh Tiền Giang': 'Tiền Giang (thuộc Tỉnh Đồng Tháp)',
        'Tiền Giang': 'Tiền Giang (thuộc Tỉnh Đồng Tháp)',
        
        # Sáp nhập vào Cà Mau
        'Tỉnh Bạc Liêu': 'Bạc Liêu (thuộc Tỉnh Cà Mau)',
        'Bạc Liêu': 'Bạc Liêu (thuộc Tỉnh Cà Mau)',
        
        # Sáp nhập vào An Giang
        'Tỉnh Kiên Giang': 'Kiên Giang (thuộc Tỉnh An Giang)',
        'Kiên Giang': 'Kiên Giang (thuộc Tỉnh An Giang)',
    }
    
    def get(self, request):
        query = request.query_params.get('q', '').strip()
        location_type = request.query_params.get('type', 'both')
        limit = int(request.query_params.get('limit', 10))
        
        suggestions = []
        query_lower = query.lower() if query else ''
        
        # For departure: return all 34 cities/provinces or filtered by query
        if location_type in ['departure', 'both']:
            if query:
                # Filter from full list (use original query for filtering, not lowercased)
                filtered_provinces = [
                    p for p in self.ALL_PROVINCES 
                    if query_lower in p.lower() or self._remove_tones(query_lower) in self._remove_tones(p.lower())
                ]
                
                # Check merged provinces mapping (tỉnh cũ đã sáp nhập)
                for old_name, new_name in self.MERGED_PROVINCES_MAPPING.items():
                    if query_lower in old_name.lower() or self._remove_tones(query_lower) in self._remove_tones(old_name.lower()):
                        if new_name not in filtered_provinces:
                            filtered_provinces.append(new_name)
                
                # Also try to match from database
                db_cities = TinhThanh.objects.filter(
                    Q(tenTinhThanh__icontains=query)
                ).values_list('tenTinhThanh', flat=True)
                
                # Normalize all database names
                db_cities_normalized = [self._normalize_province_name(city) for city in db_cities]
                
                # Normalize filtered provinces too
                filtered_provinces_normalized = [self._normalize_province_name(p) for p in filtered_provinces]
                
                # Combine and deduplicate intelligently
                all_matches = filtered_provinces_normalized + db_cities_normalized
                cities_list = self._deduplicate_suggestions(all_matches)
                cities_list = sorted(cities_list)[:limit]
            else:
                # If no query, return all 34 provinces
                cities_list = sorted(self.ALL_PROVINCES)
            
            # Add cities as simple strings (for autocomplete)
            suggestions.extend(cities_list[:limit])
        
        # For destination: return both cities and popular places
        if location_type in ['destination', 'both']:
            if query:
                # Add popular places
                places = DiaDiem.objects.filter(
                    trangThai='active'
                ).filter(
                    Q(tenDiaDiem__icontains=query) |
                    Q(maTinhThanh__tenTinhThanh__icontains=query)
                ).select_related('maTinhThanh').order_by(
                    '-danhGiaTrungBinh', '-soLuotDanhGia'
                )[:limit]
                
                for place in places:
                    city_name = place.maTinhThanh.tenTinhThanh if place.maTinhThanh else ''
                    suggestions.append(f'{place.tenDiaDiem} ({city_name})')
                
                # Also check merged provinces for destination search
                for old_name, new_name in self.MERGED_PROVINCES_MAPPING.items():
                    if query_lower in old_name.lower() or self._remove_tones(query_lower) in self._remove_tones(old_name.lower()):
                        if new_name not in suggestions:
                            suggestions.append(new_name)
        
        # Normalize all suggestions first
        normalized_suggestions = []
        for suggestion in suggestions:
            # If it's a place with city name format "Place (City)", normalize city part
            if ' (' in suggestion and suggestion.endswith(')'):
                # Keep place format, but could normalize city name if needed
                normalized_suggestions.append(suggestion)
            else:
                # It's a province/city name, normalize it
                normalized_suggestions.append(self._normalize_province_name(suggestion))
        
        # Remove duplicates intelligently - return simple array of strings
        unique_suggestions = self._deduplicate_suggestions(normalized_suggestions)[:limit]
        
        return Response({
            'suggestions': unique_suggestions
        })
    
    def _normalize_province_name(self, name: str) -> str:
        """
        Normalize province name to have full Vietnamese diacritics and consistent format.
        Maps common misspellings/no-diacritics to correct format.
        """
        # Mapping các tên không dấu hoặc sai -> tên có dấu đầy đủ
        NORMALIZATION_MAP = {
            # Common misspellings
            'Ninh Thuan': 'Ninh Thuận',
            'Quang Ninh': 'Quảng Ninh',
            'Tay Ninh': 'Tây Ninh',
            'Binh Duong': 'Bình Dương',
            'Dong Nai': 'Đồng Nai',
            'Thanh Hoa': 'Thanh Hóa',
            'Nghe An': 'Nghệ An',
            'Ha Noi': 'Hà Nội',
            'Hai Phong': 'Hải Phòng',
            'Ho Chi Minh': 'Hồ Chí Minh',
            'Da Nang': 'Đà Nẵng',
            'Khanh Hoa': 'Khánh Hòa',
            'Lam Dong': 'Lâm Đồng',
            'Dak Lak': 'Đắk Lắk',
            'Dak Nong': 'Đắk Nông',
            'Bac Ninh': 'Bắc Ninh',
            'Hung Yen': 'Hưng Yên',
            'Hai Duong': 'Hải Dương',
            'Nam Dinh': 'Nam Định',
            'Ha Nam': 'Hà Nam',
            'Quang Binh': 'Quảng Bình',
            'Quang Nam': 'Quảng Nam',
            'Quang Ngai': 'Quảng Ngãi',
            'Binh Dinh': 'Bình Định',
            'Binh Thuan': 'Bình Thuận',
            'Phu Yen': 'Phú Yên',
            'Ba Ria - Vung Tau': 'Bà Rịa - Vũng Tàu',
            'Ba Ria Vung Tau': 'Bà Rịa - Vũng Tàu',
            'Binh Phuoc': 'Bình Phước',
            'Long An': 'Long An',
            'Soc Trang': 'Sóc Trăng',
            'Hau Giang': 'Hậu Giang',
            'Ben Tre': 'Bến Tre',
            'Tra Vinh': 'Trà Vinh',
            'Tien Giang': 'Tiền Giang',
            'Bac Lieu': 'Bạc Liêu',
            'Kien Giang': 'Kiên Giang',
            'Ha Giang': 'Hà Giang',
            'Yen Bai': 'Yên Bái',
            'Bac Kan': 'Bắc Kạn',
            'Vinh Phuc': 'Vĩnh Phúc',
            'Hoa Binh': 'Hòa Bình',
            'Bac Giang': 'Bắc Giang',
            'Thai Binh': 'Thái Bình',
            'Thai Nguyen': 'Thái Nguyên',
            'Tuyen Quang': 'Tuyên Quang',
            'Lao Cai': 'Lào Cai',
            'Phu Tho': 'Phú Thọ',
            'Quang Tri': 'Quảng Trị',
            'Kon Tum': 'Kon Tum',
            'Gia Lai': 'Gia Lai',
            'Vinh Long': 'Vĩnh Long',
            'Dong Thap': 'Đồng Tháp',
            'Ca Mau': 'Cà Mau',
            'An Giang': 'An Giang',
            'Cao Bang': 'Cao Bằng',
            'Dien Bien': 'Điện Biên',
            'Ha Tinh': 'Hà Tĩnh',
            'Lai Chau': 'Lai Châu',
            'Lang Son': 'Lạng Sơn',
            'Son La': 'Sơn La',
        }
        
        # Remove prefix để so sánh
        name_clean = name.replace('Tỉnh ', '').replace('Thành phố ', '').strip()
        
        # Check normalization map
        if name_clean in NORMALIZATION_MAP:
            normalized = NORMALIZATION_MAP[name_clean]
            # Restore prefix if original had it
            if name.startswith('Tỉnh '):
                return f'Tỉnh {normalized}'
            elif name.startswith('Thành phố '):
                return f'Thành phố {normalized}'
            return normalized
        
        return name
    
    def _deduplicate_suggestions(self, suggestions: list) -> list:
        """
        Remove duplicates intelligently:
        - If both "Quang Ninh" and "Tỉnh Quảng Ninh" exist, keep only "Tỉnh Quảng Ninh"
        - If both "Ninh Thuan" and "Tỉnh Ninh Thuận" exist, keep only "Tỉnh Ninh Thuận"
        - Prefer format with "Tỉnh"/"Thành phố" prefix
        """
        seen_names = {}
        result = []
        
        for suggestion in suggestions:
            # Normalize first
            normalized = self._normalize_province_name(suggestion)
            
            # Extract base name (without prefix)
            base_name = normalized.replace('Tỉnh ', '').replace('Thành phố ', '').strip()
            
            # Remove any "(thuộc...)" for deduplication check
            base_name_clean = base_name.split(' (thuộc')[0].strip()
            
            # Check if we already have this province
            if base_name_clean in seen_names:
                # Prefer format with prefix "Tỉnh"/"Thành phố"
                existing = seen_names[base_name_clean]
                existing_has_prefix = existing.startswith('Tỉnh ') or existing.startswith('Thành phố ')
                current_has_prefix = normalized.startswith('Tỉnh ') or normalized.startswith('Thành phố ')
                
                # If current has prefix and existing doesn't, replace
                if current_has_prefix and not existing_has_prefix:
                    # Find and replace existing
                    idx = result.index(existing)
                    result[idx] = normalized
                    seen_names[base_name_clean] = normalized
                # If both have prefix or both don't, prefer the one with "(thuộc...)" if exists
                elif normalized != existing:
                    # Keep both if formats are different (one might have "thuộc")
                    if '(thuộc' in normalized and '(thuộc' not in existing:
                        idx = result.index(existing)
                        result[idx] = normalized
                        seen_names[base_name_clean] = normalized
                    elif '(thuộc' not in normalized and '(thuộc' in existing:
                        # Keep existing one with "thuộc"
                        pass
                    else:
                        # Same format, skip duplicate
                        continue
                else:
                    # Exact duplicate, skip
                    continue
            else:
                # New province, add it
                result.append(normalized)
                seen_names[base_name_clean] = normalized
        
        return result
    
    def _get_type_label(self, loai_dia_diem):
        """Convert loaiDiaDiem to readable label."""
        labels = {
            'dia_danh': 'Địa danh',
            'nha_hang': 'Nhà hàng',
            'khach_san': 'Khách sạn',
            'giai_tri': 'Giải trí',
            'mua_sam': 'Mua sắm',
            'khac': 'Khác'
        }
        return labels.get(loai_dia_diem, 'Địa điểm')
    
    def _remove_tones(self, text):
        """Remove Vietnamese tones for better matching."""
        import unicodedata
        return ''.join(c for c in unicodedata.normalize('NFD', text) if unicodedata.category(c) != 'Mn').lower().replace('đ', 'd').replace('Đ', 'D')


class ReverseGeocodeView(APIView):
    """
    Reverse geocode coordinates to location name.
    Uses OpenStreetMap Nominatim API (free, no API key required).
    """
    permission_classes = [AllowAny]
    
    def get(self, request):
        lat = request.query_params.get('lat')
        lon = request.query_params.get('lon')
        
        if not lat or not lon:
            return Response({
                'error': 'Missing lat or lon parameters'
            }, status=status.HTTP_400_BAD_REQUEST)
        
        try:
            lat = float(lat)
            lon = float(lon)
        except ValueError:
            return Response({
                'error': 'Invalid lat or lon format'
            }, status=status.HTTP_400_BAD_REQUEST)
        
        # Try to reverse geocode
        try:
            import requests
            from django.conf import settings
            
            location = None
            
            # Try OpenRouteService
            if hasattr(settings, 'OPENROUTE_API_KEY') and settings.OPENROUTE_API_KEY:
                try:
                    url = "https://api.openrouteservice.org/geocode/reverse"
                    params = {
                        'api_key': settings.OPENROUTE_API_KEY,
                        'point.lon': lon,
                        'point.lat': lat,
                        'size': 1
                    }
                    response = requests.get(url, params=params, timeout=5)
                    if response.status_code == 200:
                        data = response.json()
                        if data.get('features') and len(data['features']) > 0:
                            location = data['features'][0].get('properties', {}).get('label', '')
                except Exception as e:
                    logger.debug(f"OpenRouteService reverse geocode failed: {e}")
            
            if location:
                # Try to match with our database
                for province in TinhThanh.objects.all():
                    if province.tenTinhThanh in location:
                        location = province.tenTinhThanh
                        break
                
                return Response({
                    'location': location,
                    'lat': lat,
                    'lon': lon
                })
            else:
                return Response({
                    'location': 'Vị trí không xác định',
                    'lat': lat,
                    'lon': lon
                })
                
        except Exception as e:
            logger.error(f"Reverse geocode error: {e}")
            return Response({
                'error': str(e),
                'location': 'Vị trí không xác định'
            }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)




class OptimizeTripRouteView(APIView):
    """Fast deterministic 2-opt TSP route re-optimization for a saved trip (<50ms, no LLM calls)."""

    authentication_classes = [SessionAuthentication, JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def post(self, request, trip_id: int):
        import json
        import time
        from django.db import transaction
        from rest_framework.authentication import SessionAuthentication
        from rest_framework_simplejwt.authentication import JWTAuthentication
        from agents.utils.spatial_routing import (
            estimate_transport_profile,
            extract_coordinates,
            haversine_km,
        )
        from apps.analytics.telemetry import record_ai_operation
        from apps.users.workspaces import details, sync_trip_places, trip_days
        from services.route_optimizer import get_route_optimization_service

        started = time.perf_counter()
        trip = LichTrinh.objects.filter(pk=trip_id).first()
        if trip is None:
            return Response({"error": "Không tìm thấy chuyến đi."}, status=status.HTTP_404_NOT_FOUND)
        if trip.maNguoiDung_id != request.user.pk:
            return Response({"error": "Bạn không có quyền chỉnh sửa chuyến đi này."}, status=status.HTTP_403_FORBIDDEN)

        data = details(trip)
        days = trip_days(trip, data)
        if not days:
            return Response({
                "trip_id": trip.pk,
                "optimized_days": [],
                "daily_itinerary": [],
                "distance_before_km": 0.0,
                "distance_after_km": 0.0,
                "distance_saved_km": 0.0,
                "distance_saved_pct": 0.0,
                "optimization_ms": 0.0,
            })

        day_param = request.data.get("day") if isinstance(request.data, dict) else None
        if day_param is None:
            day_param = request.query_params.get("day")

        if day_param not in (None, ""):
            try:
                target_day = int(day_param)
                if not 1 <= target_day <= len(days):
                    raise ValueError()
            except (TypeError, ValueError):
                return Response({"error": "Tham số ngày không hợp lệ."}, status=status.HTTP_400_BAD_REQUEST)
            target_indices = [target_day - 1]
        else:
            target_indices = list(range(len(days)))

        # Hydrate missing coordinates from DiaDiem by place_id
        candidate_ids = {
            int(stop["place_id"])
            for day_obj in days
            for stop in (day_obj.get("timeline") or [])
            if isinstance(stop, dict) and str(stop.get("place_id", "")).isdigit()
        }
        coords_by_id = {}
        if candidate_ids:
            for pid, vlat, vlng in DiaDiem.objects.filter(
                pk__in=candidate_ids, trangThai="active"
            ).values_list("pk", "viDo", "kinhDo"):
                if vlat is not None and vlng is not None:
                    coords_by_id[int(pid)] = (float(vlat), float(vlng))

        optimizer = get_route_optimization_service()
        total_before = 0.0
        total_after = 0.0

        def _stop_coord(stop):
            c = extract_coordinates(stop)
            if c is not None:
                return c
            if isinstance(stop, dict) and str(stop.get("place_id", "")).isdigit():
                return coords_by_id.get(int(stop["place_id"]))
            return None

        for idx in target_indices:
            day_obj = dict(days[idx])
            timeline = list(day_obj.get("timeline") or [])
            opt = optimizer.optimize_day_route_2opt(timeline, coord_getter=_stop_coord)
            total_before += opt.distance_before_km
            total_after += opt.distance_after_km

            ordered = []
            for pos, stop in enumerate(opt.ordered_pois):
                stop_copy = dict(stop) if isinstance(stop, dict) else {"name": str(stop)}
                c_cur = _stop_coord(stop_copy)
                if c_cur is not None and stop_copy.get("lat") is None:
                    stop_copy["lat"], stop_copy["lng"] = c_cur
                if pos + 1 < len(opt.ordered_pois):
                    c_next = _stop_coord(opt.ordered_pois[pos + 1])
                    if c_cur is not None and c_next is not None:
                        stop_copy["transport_to_next"] = estimate_transport_profile(haversine_km(c_cur, c_next))
                else:
                    stop_copy["transport_to_next"] = estimate_transport_profile(0.0)
                ordered.append(stop_copy)

            day_obj["timeline"] = ordered
            day_obj["route_flow"] = [
                str(s.get("place_id"))
                for s in ordered
                if isinstance(s, dict) and s.get("place_id") not in (None, "")
            ]
            days[idx] = day_obj

        with transaction.atomic():
            data["daily_itinerary"] = days
            trip.chiTiet = json.dumps(data, ensure_ascii=False)
            trip.save(update_fields=["chiTiet"])
            sync_trip_places(trip, [d.get("timeline", []) for d in days])

        saved_km = max(0.0, total_before - total_after)
        saved_pct = (100.0 * saved_km / total_before) if total_before > 0 else 0.0
        elapsed_ms = (time.perf_counter() - started) * 1000.0

        record_ai_operation(
            module="planner",
            endpoint=f"/api/trips/{trip_id}/optimize-route/",
            operation_name="optimize_route_2opt",
            provider="local_optimizer",
            model_name="knn+2opt-tsp",
            retrieval_mode="none",
            latency_ms=elapsed_ms,
            tool_calls_count=len(target_indices),
            tool_success_count=len(target_indices),
            status="success",
            trace_metadata={
                "trip_id": trip.pk,
                "optimized_days": [i + 1 for i in target_indices],
                "distance_before_km": round(total_before, 3),
                "distance_after_km": round(total_after, 3),
                "distance_saved_km": round(saved_km, 3),
                "distance_saved_pct": round(saved_pct, 2),
            },
        )

        return Response({
            "trip_id": trip.pk,
            "optimized_days": [i + 1 for i in target_indices],
            "daily_itinerary": days,
            "distance_before_km": round(total_before, 3),
            "distance_after_km": round(total_after, 3),
            "distance_saved_km": round(saved_km, 3),
            "distance_saved_pct": round(saved_pct, 2),
            "optimization_ms": round(elapsed_ms, 3),
        })
