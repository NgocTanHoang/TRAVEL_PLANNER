from unittest.mock import MagicMock, patch

import requests
from django.core.cache import cache
from django.test import TestCase

from agents.travel_agents.activities_agent import ActivitiesAgent
from services.search_quota_guard import (
    get_search_quota_guard,
    normalize_canonical_location,
    normalize_search_cache_text,
)
from services.tavily_grounding import search_tavily_web, should_trigger_tavily_web_search
from tools.accommodation_tools import AccommodationTools
from tools.flight_tools import FlightTools
from tools.serpapi_tools import SerpAPITools
from utils import cache as cache_utils


class SearchQuotaGuardAndRoutingTests(TestCase):
    def setUp(self):
        super().setUp()
        cache.clear()
        if hasattr(cache_utils, "_in_memory_cache"):
            cache_utils._in_memory_cache.clear()
        get_search_quota_guard().reset()

    def tearDown(self):
        get_search_quota_guard().reset()
        cache.clear()
        if hasattr(cache_utils, "_in_memory_cache"):
            cache_utils._in_memory_cache.clear()
        super().tearDown()

    def test_normalization_helpers(self):
        self.assertEqual(
            normalize_search_cache_text("  Giá   vé  Đà Nẵng 2026! "),
            "gia ve da nang 2026",
        )
        self.assertEqual(normalize_canonical_location("Thành phố Đà Nẵng"), "da nang")
        self.assertEqual(normalize_canonical_location("TP. Hồ Chí Minh"), "ho chi minh")
        self.assertEqual(normalize_canonical_location("Da Nang"), "da nang")

    def test_unmocked_live_search_blocked_in_tests_and_env_kill_switch(self):
        guard = get_search_quota_guard()
        # During `manage.py test`, an unmocked function must be blocked automatically
        allowed, reason = guard.can_consume("tavily", purpose="general", target_callable=lambda: None)
        self.assertFalse(allowed)
        self.assertEqual(reason, "blocked_in_tests")

        # Even when explicitly enabled for a test, VIVU_DISABLE_LIVE_SEARCH=1 overrides
        with patch.dict("os.environ", {"VIVU_DISABLE_LIVE_SEARCH": "1"}, clear=False):
            allowed_env, reason_env = guard.can_consume(
                "tavily",
                purpose="general",
                target_callable=MagicMock(),
            )
            self.assertFalse(allowed_env)
            self.assertEqual(reason_env, "disabled_by_env")

    def test_serpapi_daily_cap_reserves_pricing_calls(self):
        guard = get_search_quota_guard()
        with patch.dict(
            "os.environ",
            {
                "VIVU_DISABLE_LIVE_SEARCH": "0",
                "SERPAPI_DAILY_CAP": "6",
                "SERPAPI_RESERVED_PRICING_CALLS": "2",
                "SERPAPI_API_KEY": "serp-test-key",
            },
            clear=False,
        ):
            # General searches allowed up to 6 - 2 = 4 calls
            for _ in range(4):
                ok, reason = guard.consume("serpapi", purpose="general")
                self.assertTrue(ok, reason)

            # 5th general search blocked because 2 calls are reserved for flights/hotels
            ok_gen_5, reason_gen_5 = guard.consume("serpapi", purpose="general")
            self.assertFalse(ok_gen_5)
            self.assertEqual(reason_gen_5, "pricing_reserve_reached")

            # Reserved 2 pricing calls still succeed
            for _ in range(2):
                ok_price, reason_price = guard.consume("serpapi", purpose="pricing")
                self.assertTrue(ok_price, reason_price)

            # 7th call (pricing) hits total daily cap
            ok_price_3, reason_price_3 = guard.consume("serpapi", purpose="pricing")
            self.assertFalse(ok_price_3)
            self.assertEqual(reason_price_3, "quota_exceeded")

            status = guard.get_quota_status()
            self.assertEqual(status["serpapi"]["daily_cap"], 6)
            self.assertEqual(status["serpapi"]["used"], 6)
            self.assertEqual(status["serpapi"]["remaining"], 0)
            self.assertEqual(status["serpapi"]["general_used"], 4)
            self.assertEqual(status["serpapi"]["general_remaining"], 0)
            self.assertFalse(status["serpapi"]["active"])

    def test_tavily_enforces_basic_depth_max_4_and_12h_normalized_cache(self):
        fake_response = MagicMock()
        fake_response.raise_for_status.return_value = None
        fake_response.content = b"{}"
        fake_response.json.return_value = {
            "results": [
                {"title": f"Result {i}", "url": f"https://example.com/{i}", "content": f"Info {i}"}
                for i in range(6)
            ]
        }

        with patch.dict(
            "os.environ",
            {
                "TAVILY_API_KEY": "tvly-test-key",
                "TAVILY_DAILY_CAP": "2",
                "VIVU_OFFLINE_TESTS": "0",
                "VIVU_DISABLE_LIVE_SEARCH": "0",
            },
            clear=False,
        ):
            with patch("services.tavily_grounding.requests.post", return_value=fake_response) as mock_post:
                # Even if caller passes search_depth="advanced" and max_results=10,
                # Tavily payload must enforce "basic" and cap results at 4.
                res1 = search_tavily_web(
                    "  Giá vé   Bà Nà Hills 2026 ",
                    destination="Đà Nẵng",
                    max_results=10,
                    search_depth="advanced",
                )
                self.assertEqual(len(res1), 4)
                self.assertEqual(res1[0]["search_source"], "tavily")
                sent_json = mock_post.call_args.kwargs["json"]
                self.assertEqual(sent_json["search_depth"], "basic")
                self.assertEqual(sent_json["max_results"], 4)
                self.assertEqual(mock_post.call_count, 1)

                # Accent-stripped / differently spaced query hits the 12h cache (0 extra HTTP calls / quota)
                res2 = search_tavily_web(
                    "gia ve ba na hills 2026",
                    destination="Da Nang",
                    max_results=4,
                )
                self.assertEqual(res2, res1)
                self.assertEqual(mock_post.call_count, 1)
                self.assertEqual(get_search_quota_guard().get_quota_status()["tavily"]["used"], 1)

        trig_new, reason_new = should_trigger_tavily_web_search("Quán cà phê mới mở Đà Lạt", local_count=8)
        self.assertTrue(trig_new)
        self.assertEqual(reason_new, "volatile_or_niche_query")

    def test_tavily_cap_or_timeout_falls_back_to_serpapi_then_internal(self):
        serp_tools = SerpAPITools()
        serp_payload = {
            "organic_results": [
                {
                    "title": "Lễ hội pháo hoa Đà Nẵng 2026",
                    "link": "https://example.com/diff-2026",
                    "snippet": "Lịch trình lễ hội pháo hoa quốc tế Đà Nẵng 2026.",
                }
            ]
        }

        with patch.dict(
            "os.environ",
            {
                "TAVILY_API_KEY": "tvly-test-key",
                "SERPAPI_API_KEY": "serp-test-key",
                "TAVILY_DAILY_CAP": "1",
                "SERPAPI_DAILY_CAP": "3",  # general_cap = 3 - 2 = 1
                "SERPAPI_RESERVED_PRICING_CALLS": "2",
                "VIVU_OFFLINE_TESTS": "0",
                "VIVU_DISABLE_LIVE_SEARCH": "0",
            },
            clear=False,
        ):
            with patch("tools.serpapi_tools.get_serpapi_tools", return_value=serp_tools):
                with patch.object(serp_tools, "_run_search_with_timeout", return_value=serp_payload) as mock_serp:
                    # 1) Tavily times out -> falls back to SerpAPI search_web (consumes 1 general SerpAPI call)
                    with patch(
                        "services.tavily_grounding.requests.post",
                        side_effect=requests.exceptions.Timeout("read timed out"),
                    ):
                        hits = search_tavily_web("Lễ hội pháo hoa Đà Nẵng 2026")
                    self.assertEqual(len(hits), 1)
                    self.assertEqual(hits[0]["search_source"], "serpapi")
                    self.assertEqual(hits[0]["source"], "web_search")
                    self.assertEqual(mock_serp.call_count, 1)

                    # 2) New uncached query: Tavily cap (1) is exhausted AND SerpAPI general cap (1) is exhausted
                    # -> cleanly returns [] (internal fallback) without calling SerpAPI again
                    hits_exhausted = search_tavily_web("Sự kiện âm nhạc Vũng Tàu 2026")
                    self.assertEqual(hits_exhausted, [])
                    self.assertEqual(mock_serp.call_count, 1)

    def test_serpapi_hotels_and_flights_canonical_24h_cache_and_fallback_tags(self):
        serp_tools = SerpAPITools()
        hotel_payload = {
            "properties": [
                {
                    "title": "Khách sạn Biển Xanh",
                    "rate_per_night": {"extracted_lowest": 1200000},
                    "overall_rating": 4.6,
                    "address": "Đà Nẵng",
                }
            ]
        }
        flight_payload = {
            "best_flights": [
                {
                    "price": 1500000,
                    "airline": "Vietnam Airlines",
                    "total_duration": 80,
                    "flights": [{"flight_number": "VN123"}],
                }
            ]
        }

        with patch.dict(
            "os.environ",
            {
                "SERPAPI_API_KEY": "serp-test-key",
                "SERPAPI_DAILY_CAP": "2",
                "SERPAPI_RESERVED_PRICING_CALLS": "2",
                "VIVU_DISABLE_LIVE_SEARCH": "0",
            },
            clear=False,
        ):
            with patch.object(
                serp_tools,
                "_run_search_with_timeout",
                side_effect=[hotel_payload, flight_payload],
            ) as mock_serp:
                h1 = serp_tools.search_hotels("Thành phố Đà Nẵng", "2026-12-20", "2026-12-22", adults=2)
                self.assertEqual(h1["status"], "success")
                self.assertEqual(h1["price_source"], "live")
                self.assertEqual(h1["search_source"], "serpapi")

                # Equivalent canonical location "Da Nang" hits 24h cache (0 extra SerpAPI calls)
                h2 = serp_tools.search_hotels("Da Nang", "2026-12-20", "2026-12-22", adults=2)
                self.assertEqual(h2, h1)
                self.assertEqual(mock_serp.call_count, 1)

                f1 = serp_tools.search_flights("sgn", "dad", "2026-12-20", "2026-12-22")
                self.assertEqual(f1["status"], "success")
                self.assertEqual(f1["price_source"], "live")
                f2 = serp_tools.search_flights("SGN", "DAD", "2026-12-20", "2026-12-22")
                self.assertEqual(f2, f1)
                self.assertEqual(mock_serp.call_count, 2)

                # Daily cap (2) now exhausted -> uncached hotel/flight calls fall back cleanly
                h_cap = serp_tools.search_hotels("Phú Quốc", "2026-12-25", "2026-12-27", adults=2)
                self.assertEqual(h_cap["status"], "fallback")
                self.assertEqual(h_cap["price_source"], "estimated")
                self.assertEqual(h_cap["search_source"], "internal_fallback")

                flight_tools = FlightTools()
                flight_tools.amadeus = None
                flight_tools.flightapi_key = ""
                flight_tools.travelpayouts_token = ""
                flight_tools.serpapi = serp_tools
                est_flight = flight_tools.search_flight_prices("Hà Nội", "Phú Quốc", "2026-12-25", passengers=2)
                self.assertEqual(est_flight["price_source"], "estimated")
                self.assertEqual(est_flight["search_source"], "internal_fallback")

                acc_tools = AccommodationTools()
                acc_tools.travelpayouts_token = ""
                acc_tools.serpapi = serp_tools
                acc_tools.fallback_data = {
                    "phú quốc": [{"name": "Phú Quốc Fallback Resort", "price": 900000, "stars": 3, "rating": 4.2}]
                }
                est_hotels = acc_tools.search_hotels("Phú Quốc", "2026-12-25", "2026-12-27")
                self.assertTrue(est_hotels)
                self.assertEqual(est_hotels[0]["price_source"], "estimated")
                self.assertEqual(est_hotels[0]["search_source"], "internal_fallback")

    def test_activities_agent_skips_serpapi_restaurants_when_sqlite_has_at_least_3(self):
        agent = ActivitiesAgent()
        mock_restaurants = [
            {"name": f"Quán Ngon {i}", "category": "nha_hang", "province": "Thành phố Đà Nẵng", "latitude": 16.05, "longitude": 108.2}
            for i in range(3)
        ]
        with patch.object(agent, "_resolve_destination_province", return_value={"maTinhThanh": 1, "tenTinhThanh": "Thành phố Đà Nẵng"}):
            with patch.object(agent, "_query_fallback_activities_from_db", return_value=[{"name": "Cầu Rồng", "category": "dia_danh", "price_per_person": 0}] * 10):
                with patch.object(agent, "_query_restaurants_from_db", return_value=mock_restaurants):
                    with patch.object(agent.activities_tools, "search_restaurants") as mock_rest_search:
                        import asyncio
                        result = asyncio.run(
                            agent.execute(
                                {
                                    "destination": "Đà Nẵng",
                                    "days": 2,
                                    "travelers": 2,
                                    "travel_style": "standard",
                                }
                            )
                        )
                        mock_rest_search.assert_not_called()
                        self.assertEqual(len(result.get("restaurants", [])), 3)

    def test_serpapi_payload_extractor_maps_local_places_and_ignores_noise_without_crawling(self):
        from apps.places.models import DiaDiem

        fixture_payload = {
            "local_results": {
                "places": [
                    {
                        "title": "Bánh Khọt Gốc Vú Sữa",
                        "type": "Vietnamese restaurant",
                        "address": "14 Nguyễn Trường Tộ, Phường 2",
                        "gps_coordinates": {"latitude": 10.3401, "longitude": 107.0789},
                        "description": "Quán bánh khọt truyền thống nổi tiếng.",
                        "rating": 4.4,
                        "reviews": 3210,
                        "price": "$1–10",
                    },
                    {
                        "title": "Tượng Chúa Kitô Vua",
                        "type": "Tourist attraction",
                        "address": "Thùy Vân, Vũng Tàu",
                        "gps_coordinates": {"latitude": 10.3263, "longitude": 107.0846},
                        "rating": 4.7,
                        "reviews": 8400,
                    },
                    {
                        "title": "Pullman Vũng Tàu",
                        "type": "Hotel",
                        "address": "15 Thi Sách",
                        "gps_coordinates": {"latitude": 10.3432, "longitude": 107.0901},
                    },
                    {
                        "title": "Hồ Mây Park",
                        "type": "Amusement park",
                        "address": "1A Trần Phú",
                        "gps_coordinates": {"latitude": 10.3541, "longitude": 107.0715},
                    },
                    {
                        "title": "Chợ Xóm Lưới",
                        "type": "Seafood market",
                        "address": "Nguyễn Công Trứ",
                        "gps_coordinates": {"latitude": 48.8566, "longitude": 2.3522},  # Out of Vietnam bounds
                    },
                ]
            },
            "organic_results": [
                {
                    "title": "Top quán ăn ngon Vũng Tàu 2026",
                    "link": "https://example.com/vung-tau-food",
                    "snippet": "Tổng hợp các quán hải sản và bánh khọt nổi tiếng tại Vũng Tàu.",
                },
                {
                    "title": "Kinh nghiệm du lịch Vũng Tàu tự túc",
                    "link": "https://example.com/vung-tau-guide",
                    "snippet": "Lịch trình tham quan Bãi Sau, Núi Nhỏ và thưởng thức ẩm thực.",
                },
            ],
            "immersive_products": [{"title": "Noisy Shopping Ad", "price": "500.000 ₫"}],
            "related_questions": [{"question": "Noisy PAA question?"}],
            "refine_search_filters": [{"name": "Noisy Filter"}],
            "pagination": {"current": 1, "next": "https://serpapi.com/next"},
            "perspectives": [{"title": "Noisy Perspective"}],
        }

        initial_poi_count = DiaDiem.objects.count()
        extracted = SerpAPITools.extract_local_places(fixture_payload, target_location="Vũng Tàu")
        self.assertEqual(len(extracted), 5)

        # Verify all 5 canonical categories
        self.assertEqual([p["loaiDiaDiem"] for p in extracted], ["nha_hang", "dia_danh", "khach_san", "giai_tri", "mua_sam"])

        # Verify honest missing fields & address enrichment on first item
        first = extracted[0]
        self.assertEqual(first["tenDiaDiem"], "Bánh Khọt Gốc Vú Sữa")
        self.assertEqual(first["diaChi"], "14 Nguyễn Trường Tộ, Phường 2, Vũng Tàu")
        self.assertEqual(first["viDo"], 10.3401)
        self.assertEqual(first["kinhDo"], 107.0789)
        self.assertEqual(first["danhGiaTrungBinh"], 4.4)
        self.assertEqual(first["soLuotDanhGia"], 3210)
        self.assertIsNone(first["giaVe"])
        self.assertEqual(first["price_status"], "unknown")
        self.assertEqual(first["price_tier"], "$1–10")
        self.assertEqual(first["gioMoCua"], "")
        self.assertEqual(first["gioDongCua"], "")
        self.assertEqual(first["dienThoai"], "")
        self.assertEqual(first["website"], "")
        self.assertEqual(first["source"], "serpapi_local")
        self.assertFalse(first["is_grounded_db"])

        # Target city not duplicated when already present; out-of-bounds coords rejected to None
        self.assertEqual(extracted[1]["diaChi"], "Thùy Vân, Vũng Tàu")
        self.assertIsNone(extracted[4]["viDo"])
        self.assertIsNone(extracted[4]["kinhDo"])

        # Verify search_web & search_restaurants with 0 external HTML crawling and 24h cache
        serp_tools = SerpAPITools()
        with patch.dict(
            "os.environ",
            {
                "SERPAPI_API_KEY": "serp-test-key",
                "SERPAPI_DAILY_CAP": "6",
                "SERPAPI_RESERVED_PRICING_CALLS": "2",
                "VIVU_DISABLE_LIVE_SEARCH": "0",
            },
            clear=False,
        ):
            with patch("requests.get") as mock_http_get, patch("requests.post") as mock_http_post:
                with patch.object(serp_tools, "_run_search_with_timeout", return_value=fixture_payload) as mock_serp:
                    web_res = serp_tools.search_web("ẩm thực Vũng Tàu", num_results=4, location="Vũng Tàu")
                    self.assertEqual(web_res["status"], "success")
                    self.assertEqual(len(web_res["results"]), 2)
                    self.assertEqual(web_res["results"][0]["source"], "serpapi_web")
                    self.assertEqual(web_res["results"][0]["url"], "https://example.com/vung-tau-food")
                    self.assertNotIn("Noisy", str(web_res))
                    self.assertEqual(mock_serp.call_count, 1)

                    # Repeat search_web hits 24h cache (0 extra SerpAPI calls)
                    web_res_cached = serp_tools.search_web("  Ẩm   thực Vũng Tàu ", num_results=4, location="Vũng Tàu")
                    self.assertEqual(web_res_cached, web_res)
                    self.assertEqual(mock_serp.call_count, 1)

                    # search_restaurants handles local_results.places dict cleanly
                    rest_res = serp_tools.search_restaurants("Vũng Tàu", query="bánh khọt", num_results=5)
                    self.assertEqual(rest_res["status"], "success")
                    self.assertGreaterEqual(len(rest_res["restaurants"]), 1)
                    self.assertEqual(rest_res["restaurants"][0]["source"], "serpapi_local")
                    self.assertIsNone(rest_res["restaurants"][0]["giaVe"])
                    self.assertEqual(mock_serp.call_count, 2)

                    # Repeat search_restaurants hits 24h cache
                    rest_res_cached = serp_tools.search_restaurants("Thành phố Vũng Tàu", query="bánh khọt", num_results=5)
                    self.assertEqual(rest_res_cached, rest_res)
                    self.assertEqual(mock_serp.call_count, 2)

                mock_http_get.assert_not_called()
                mock_http_post.assert_not_called()

        self.assertEqual(DiaDiem.objects.count(), initial_poi_count)
