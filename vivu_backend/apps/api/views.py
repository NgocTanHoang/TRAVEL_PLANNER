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


def _check_location_rate_limit(request, bucket: str, limit: int = 90, window: int = 60) -> bool:
    """Lightweight per-client sliding counter for location autocomplete & reverse-geocode endpoints."""
    from django.core.cache import cache

    if request.user and getattr(request.user, "is_authenticated", False):
        ident = f"u:{request.user.pk}"
    else:
        xff = request.META.get("HTTP_X_FORWARDED_FOR", "")
        ident = f"ip:{xff.split(',')[0].strip() or request.META.get('REMOTE_ADDR', 'anon')}"
    cache_key = f"loc_rl:{bucket}:{ident}"
    count = cache.get(cache_key, 0)
    if count >= limit:
        return False
    cache.set(cache_key, int(count) + 1, window)
    return True


class LocationSuggestionsView(APIView):
    """Get deterministic, ranked location & address suggestions for autocomplete."""
    permission_classes = [AllowAny]

    def get(self, request):
        from services.location_search import search_locations

        query = request.query_params.get('q', '').strip()
        location_type = request.query_params.get('type') or request.query_params.get('context') or 'both'
        raw_limit = request.query_params.get('limit', 10)
        try:
            limit = int(raw_limit)
        except (TypeError, ValueError):
            limit = 10

        if not _check_location_rate_limit(request, 'suggest', limit=90, window=60):
            return Response(
                {'error': 'Bạn thao tác quá nhanh. Vui lòng thử lại sau giây lát.', 'suggestions': [], 'items': []},
                status=status.HTTP_429_TOO_MANY_REQUESTS,
            )

        payload = search_locations(query, context=location_type, limit=limit)
        return Response(payload)


class ReverseGeocodeView(APIView):
    """
    Reverse geocode coordinates to a normalized Vietnamese address using Geoapify (primary)
    and Photon / local canonical unit fallback (no public Nominatim autocomplete).
    """
    permission_classes = [AllowAny]

    def get(self, request):
        from services.address_geocoder import reverse_geocode

        lat_raw = request.query_params.get('lat')
        lon_raw = request.query_params.get('lon') or request.query_params.get('lng')

        if not lat_raw or not lon_raw:
            return Response({'error': 'Missing lat or lon parameters'}, status=status.HTTP_400_BAD_REQUEST)

        try:
            lat = float(lat_raw)
            lon = float(lon_raw)
        except ValueError:
            return Response({'error': 'Invalid lat or lon format'}, status=status.HTTP_400_BAD_REQUEST)

        if not _check_location_rate_limit(request, 'reverse', limit=60, window=60):
            return Response(
                {'error': 'Quá nhiều yêu cầu tra cứu vị trí. Vui lòng chờ giây lát.'},
                status=status.HTTP_429_TOO_MANY_REQUESTS,
            )

        try:
            payload = reverse_geocode(lat, lon)
            status_code = status.HTTP_400_BAD_REQUEST if payload.get('source') == 'invalid_bounds' else status.HTTP_200_OK
            return Response(payload, status=status_code)
        except Exception as exc:
            logger.error("Reverse geocode error: %s", exc)
            return Response(
                {'error': str(exc), 'location': 'Vị trí không xác định'},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )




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


class SlotCandidatesView(APIView):
    """Nationwide 3-tier context-aware replacement candidates for an itinerary slot."""
    permission_classes = [AllowAny]

    def post(self, request):
        from services.slot_candidates import find_slot_candidates

        payload = request.data if isinstance(request.data, dict) else {}
        result = find_slot_candidates(payload)
        return Response(result, status=status.HTTP_200_OK)
