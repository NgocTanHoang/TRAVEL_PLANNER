from unittest.mock import MagicMock, patch

from django.test import TestCase

from apps.analytics.models import AIOperationLog
from services.tavily_grounding import search_tavily_web, should_trigger_tavily_web_search
from utils import cache as cache_utils


class RedisBypassAndTavilyTests(TestCase):
    def test_empty_redis_url_bypasses_socket_calls_completely(self):
        cache_utils._redis_client = None
        cache_utils._redis_last_failure_at = None
        with patch.dict("os.environ", {"REDIS_URL": ""}, clear=False):
            with patch("utils.cache.redis.from_url") as mock_from_url:
                client = cache_utils.get_redis_client()
                self.assertIsNone(client)
                mock_from_url.assert_not_called()

    def test_should_trigger_tavily_web_search_rules(self):
        trig_low, reason_low = should_trigger_tavily_web_search("Vũng Tàu", local_count=2)
        self.assertTrue(trig_low)
        self.assertEqual(reason_low, "low_local_coverage")

        trig_pet, reason_pet = should_trigger_tavily_web_search(
            "Khách sạn Vũng Tàu",
            local_count=8,
            special_notes="có thú cưng là mèo, 1 trẻ em dưới 6 tuổi",
        )
        self.assertTrue(trig_pet)
        self.assertEqual(reason_pet, "volatile_or_niche_query")

        trig_ticket, _ = should_trigger_tavily_web_search("giá vé cáp treo Hồ Mây", local_count=5)
        self.assertTrue(trig_ticket)

        trig_generic, reason_generic = should_trigger_tavily_web_search(
            "Cà phê đẹp ở Đà Lạt",
            local_count=6,
        )
        self.assertFalse(trig_generic)
        self.assertEqual(reason_generic, "local_coverage_sufficient")

    def test_search_tavily_web_tags_source_caches_12h_and_logs_telemetry(self):
        fake_response = MagicMock()
        fake_response.raise_for_status.return_value = None
        fake_response.content = b"{}"
        fake_response.json.return_value = {
            "results": [
                {
                    "title": "Top khách sạn pet-friendly Vũng Tàu",
                    "url": "https://example.com/pet-vung-tau",
                    "content": "Danh sách nơi lưu trú cho phép mang theo thú cưng.",
                }
            ]
        }

        with patch.dict(
            "os.environ",
            {"TAVILY_API_KEY": "tvly-test-key", "VIVU_OFFLINE_TESTS": "0"},
            clear=False,
        ):
            with patch("services.tavily_grounding.requests.post", return_value=fake_response) as mock_post:
                first = search_tavily_web(
                    "pet friendly Vũng Tàu",
                    destination="Vũng Tàu",
                    module="assistant",
                    endpoint="/api/v1/chat/",
                )
                self.assertEqual(len(first), 1)
                self.assertEqual(first[0]["source"], "web_search")
                self.assertEqual(first[0]["citation_url"], "https://example.com/pet-vung-tau")
                self.assertIsNone(first[0]["place_id"])
                self.assertIsNone(first[0]["maDiaDiem"])
                self.assertEqual(mock_post.call_count, 1)

                # Second identical call hits 12h cache without calling requests.post again
                second = search_tavily_web(
                    "pet friendly Vũng Tàu",
                    destination="Vũng Tàu",
                    module="assistant",
                    endpoint="/api/v1/chat/",
                )
                self.assertEqual(second, first)
                self.assertEqual(mock_post.call_count, 1)

        log_row = AIOperationLog.objects.filter(operation_name="tavily_web_grounding").first()
        self.assertIsNotNone(log_row)
        self.assertEqual(log_row.provider, "tavily")
        self.assertEqual(log_row.trace_metadata.get("source"), "web_search")
        self.assertEqual(log_row.status, "success")
