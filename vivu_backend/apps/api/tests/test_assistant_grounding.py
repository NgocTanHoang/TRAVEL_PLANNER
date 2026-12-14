import json
from unittest.mock import patch

from django.test import TestCase
from rest_framework.test import APIRequestFactory

from apps.analytics.models import AIOperationLog
from apps.api.chat_views import ChatView
from apps.places.models import DiaDiem, HinhAnhDiaDiem, TinhThanh


class AssistantGroundingGuardrailsTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.province = TinhThanh.objects.create(
            tenTinhThanh="Thành phố Đà Nẵng",
        )
        cls.place_a = DiaDiem.objects.create(
            maDiaDiem=910001,
            tenDiaDiem="Cầu Rồng Đà Nẵng",
            moTa="Cây cầu biểu tượng bắc qua sông Hàn.",
            diaChi="Đường Nguyễn Văn Linh, Hải Châu, Đà Nẵng",
            maTinhThanh=cls.province,
            loaiDiaDiem="dia_diem",
            viDo=16.0610,
            kinhDo=108.2275,
            giaVe=0,
            dacDiem={"estimated_cost_vnd": 0},
            danhGiaTrungBinh=4.8,
            trangThai="active",
        )
        HinhAnhDiaDiem.objects.create(
            maDiaDiem=cls.place_a,
            urlHinhAnh="https://cdn.vivu.local/cau-rong.jpg",
            laChinh=True,
        )
        cls.place_b = DiaDiem.objects.create(
            maDiaDiem=910002,
            tenDiaDiem="Bãi biển Mỹ Khê",
            moTa="Bãi biển nổi tiếng tại Đà Nẵng.",
            diaChi="Đường Võ Nguyên Giáp, Sơn Trà, Đà Nẵng",
            maTinhThanh=cls.province,
            loaiDiaDiem="dia_diem",
            viDo=16.0598,
            kinhDo=108.2485,
            giaVe=50000,
            dacDiem={"estimated_cost_vnd": 50000},
            danhGiaTrungBinh=4.7,
            trangThai="active",
        )

    def setUp(self):
        self.factory = APIRequestFactory()

    def _candidate_list(self):
        return [
            {
                "place_id": self.place_a.maDiaDiem,
                "name": self.place_a.tenDiaDiem,
                "address": self.place_a.diaChi,
                "city": self.province.tenTinhThanh,
                "category": "dia_diem",
                "description": self.place_a.moTa,
                "rating": 4.8,
                "price": 0,
                "retrieval_mode": "hybrid_rerank",
                "match_reason": "Khớp từ khóa + vector",
                "rerank_score": 0.95,
                "sources": ["bm25", "vector"],
            },
            {
                "place_id": self.place_b.maDiaDiem,
                "name": self.place_b.tenDiaDiem,
                "address": self.place_b.diaChi,
                "city": self.province.tenTinhThanh,
                "category": "dia_diem",
                "description": self.place_b.moTa,
                "rating": 4.7,
                "price": 50000,
                "retrieval_mode": "hybrid_rerank",
                "match_reason": "Khớp từ khóa",
                "rerank_score": 0.88,
                "sources": ["bm25"],
            },
        ]

    def test_hallucinated_place_id_is_stripped_and_grounding_rate_logged(self):
        class StubChatbotWithHallucinatedId:
            llm = object()

            def __init__(self):
                self.vector_db = None

            def chat(self, user_message, use_rag=False, destination=None):
                payload = {
                    "reply_text": "Bạn có thể ghé Cầu Rồng Đà Nẵng và một điểm bịa đặt.",
                    "selected_place_ids": [910001, 99999999],
                }
                return {"response": json.dumps(payload, ensure_ascii=False)}

        def fake_init(instance):
            instance.rag_agent = None
            instance.travel_chatbot = StubChatbotWithHallucinatedId()

        with patch.object(ChatView, "_initialize_agents", fake_init), patch.object(
            ChatView,
            "_search_places_from_db",
            return_value=self._candidate_list(),
        ):
            req = self.factory.post(
                "/api/v1/chat/",
                {"message": "Điểm tham quan nổi bật ở Đà Nẵng", "destination": "Đà Nẵng", "use_chatbot": True},
                format="json",
            )
            res = ChatView.as_view()(req)

        self.assertEqual(res.status_code, 200)
        returned_ids = [item["place_id"] for item in res.data["sources"]]
        self.assertEqual(returned_ids, [910001])
        self.assertNotIn(99999999, returned_ids)

        log = AIOperationLog.objects.filter(endpoint="/api/v1/chat/").latest("created_at")
        self.assertEqual(log.status, "success")
        self.assertAlmostEqual(log.poi_grounding_rate, 0.5, places=4)

    def test_mismatched_name_and_address_are_overridden_by_sqlite_hydration(self):
        class StubChatbotWithMismatchedFields:
            llm = object()

            def __init__(self):
                self.vector_db = None

            def chat(self, user_message, use_rag=False, destination=None):
                return {
                    "reply_text": "Gợi ý Cầu Rồng Giả (Địa chỉ bịa 999 ABC).",
                    "selected_place_ids": [910001],
                }

        def fake_init(instance):
            instance.rag_agent = None
            instance.travel_chatbot = StubChatbotWithMismatchedFields()

        with patch.object(ChatView, "_initialize_agents", fake_init), patch.object(
            ChatView,
            "_search_places_from_db",
            return_value=self._candidate_list(),
        ):
            req = self.factory.post(
                "/api/v1/chat/",
                {"message": "Gợi ý địa điểm ở Đà Nẵng", "destination": "Đà Nẵng", "use_chatbot": True},
                format="json",
            )
            res = ChatView.as_view()(req)

        self.assertEqual(res.status_code, 200)
        self.assertEqual(len(res.data["sources"]), 1)
        card = res.data["sources"][0]
        self.assertEqual(card["place_id"], 910001)
        self.assertEqual(card["name"], "Cầu Rồng Đà Nẵng")
        self.assertEqual(card["address"], "Đường Nguyễn Văn Linh, Hải Châu, Đà Nẵng")
        self.assertAlmostEqual(card["lat"], 16.0610, places=4)
        self.assertAlmostEqual(card["lng"], 108.2275, places=4)
        self.assertEqual(card["estimated_cost_vnd"], 0)
        self.assertEqual(card["image"], "https://cdn.vivu.local/cau-rong.jpg")
        self.assertNotIn("Cầu Rồng Giả", res.data["message"])
        self.assertNotIn("999 ABC", res.data["message"])

    def test_zero_result_retrieval_short_circuits_without_invoking_llm(self):
        class FailIfCalledChatbot:
            llm = object()

            def __init__(self):
                self.vector_db = None
                self.called = False

            def chat(self, user_message, use_rag=False, destination=None):
                self.called = True
                raise AssertionError("LLM must not be called when retrieval returns 0 active POIs")

        bot = FailIfCalledChatbot()

        def fake_init(instance):
            instance.rag_agent = None
            instance.travel_chatbot = bot

        with patch.object(ChatView, "_initialize_agents", fake_init), patch.object(
            ChatView,
            "_search_places_from_db",
            return_value=[],
        ):
            req = self.factory.post(
                "/api/v1/chat/",
                {"message": "Tìm khách sạn dưới 100k ở Đà Nẵng", "destination": "Đà Nẵng", "use_chatbot": True},
                format="json",
            )
            res = ChatView.as_view()(req)

        self.assertEqual(res.status_code, 200)
        self.assertFalse(bot.called)
        self.assertEqual(res.data["source"], "zero_result_guardrail")
        self.assertEqual(res.data["sources"], [])
        self.assertIn("chưa tìm thấy", res.data["message"].lower())

    def test_llm_timeout_and_invalid_json_trigger_deterministic_db_fallback(self):
        class TimeoutChatbot:
            llm = object()

            def __init__(self):
                self.vector_db = None

            def chat(self, user_message, use_rag=False, destination=None):
                raise TimeoutError("LLM provider timeout")

        class MalformedRagAgent:
            vector_db = None

            def retrieve(self, query, top_k=5, destination=None):
                return []

            def generate(self, query, context_docs, conversation_history=None):
                return '{"reply_text": "broken json", "selected_place_ids": [123'

        def fake_init(instance):
            instance.rag_agent = MalformedRagAgent()
            instance.travel_chatbot = TimeoutChatbot()

        with patch.object(ChatView, "_initialize_agents", fake_init), patch.object(
            ChatView,
            "_search_places_from_db",
            return_value=self._candidate_list(),
        ):
            req = self.factory.post(
                "/api/v1/chat/",
                {"message": "Địa điểm du lịch ở Đà Nẵng", "destination": "Đà Nẵng", "use_chatbot": True},
                format="json",
            )
            res = ChatView.as_view()(req)

        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data["source"], "database_search")
        self.assertEqual([s["place_id"] for s in res.data["sources"]], [910001, 910002])

        log = AIOperationLog.objects.filter(endpoint="/api/v1/chat/").latest("created_at")
        self.assertEqual(log.status, "fallback")

    def test_unstructured_chat_output_uses_database_without_second_retrieval(self):
        from unittest.mock import Mock

        bot = Mock()
        bot.chat.return_value = {"response": "Nhà hàng không có trong dữ liệu"}
        rag = Mock()

        def fake_init(instance):
            instance.travel_chatbot = bot
            instance.rag_agent = rag

        with patch.object(ChatView, "_initialize_agents", fake_init), patch.object(
            ChatView, "_search_places_from_db", return_value=self._candidate_list(),
        ) as search:
            request = self.factory.post("/api/v1/chat/", {"message": "Địa điểm ở Đà Nẵng"}, format="json")
            response = ChatView.as_view()(request)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["source"], "database_search")
        self.assertNotIn("Nhà hàng không có trong dữ liệu", response.data["message"])
        search.assert_called_once()
        rag.retrieve.assert_not_called()
        rag.generate.assert_not_called()
        log = AIOperationLog.objects.filter(endpoint="/api/v1/chat/").latest("created_at")
        self.assertEqual(log.status, "fallback")
        self.assertIsNone(log.poi_grounding_rate)

    def test_candidate_verification_counts_repeated_valid_proposals_and_rejects_coercion(self):
        from services.assistant_grounding import parse_and_verify_llm_output

        result = parse_and_verify_llm_output({"reply_text": "Gợi ý", "selected_place_ids": [12, 12, 99]}, {12})
        self.assertEqual(result["verified_ids"], [12])
        self.assertAlmostEqual(result["grounding_rate"], 2 / 3)
        for ids in (["12"], [True]):
            self.assertFalse(parse_and_verify_llm_output({"reply_text": "Gợi ý", "selected_place_ids": ids}, {12})["ok"])

    def test_invalid_json_and_http_429_each_trigger_ranked_database_fallback(self):
        from unittest.mock import Mock
        from requests import HTTPError, Response as HTTPResponse

        rate_limited = HTTPResponse()
        rate_limited.status_code = 429
        for failure in ('{"reply_text":', HTTPError("Rate limited", response=rate_limited)):
            with self.subTest(failure=failure):
                bot = Mock()
                if isinstance(failure, Exception):
                    bot.chat.side_effect = failure
                else:
                    bot.chat.return_value = {"response": failure}

                def fake_init(instance):
                    instance.travel_chatbot = bot
                    instance.rag_agent = None

                with patch.object(ChatView, "_initialize_agents", fake_init), patch.object(
                    ChatView, "_search_places_from_db", return_value=self._candidate_list(),
                ):
                    request = self.factory.post("/api/v1/chat/", {"message": "Địa điểm ở Đà Nẵng"}, format="json")
                    response = ChatView.as_view()(request)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.data["source"], "database_search")
                self.assertEqual([poi["place_id"] for poi in response.data["sources"]], [910001, 910002])
                self.assertEqual(AIOperationLog.objects.filter(endpoint="/api/v1/chat/").latest("created_at").status, "fallback")

    def test_radius_search_uses_destination_coordinates(self):
        from services.assistant_grounding import AssistantQueryConstraints, retrieve_grounded_candidates

        with patch("services.hybrid_search.get_hybrid_search_service") as get_service:
            search = get_service.return_value.search
            search.return_value = []
            retrieve_grounded_candidates("Nhà hàng", AssistantQueryConstraints(destination="Phú Quốc", radius_km=5))
            self.assertEqual(search.call_args.kwargs["radius_km"], 5)
            self.assertIsInstance(search.call_args.kwargs["lat"], float)
            self.assertIsInstance(search.call_args.kwargs["lng"], float)

    def test_structured_constraint_extraction_from_free_text(self):
        from services.assistant_grounding import extract_query_constraints

        c1 = extract_query_constraints("Tìm khách sạn dưới 500k bán kính 5km ở Đà Nẵng")
        self.assertEqual(c1.province, "Thành phố Đà Nẵng")
        self.assertEqual(c1.category, "khach_san")
        self.assertEqual(c1.max_price_vnd, 500000)
        self.assertEqual(c1.radius_km, 5.0)

        c2 = extract_query_constraints("Quán ăn hải sản ở Phú Quốc")
        self.assertEqual(c2.destination, "Phú Quốc")
        self.assertEqual(c2.province, "Tỉnh An Giang")
        self.assertEqual(c2.category, "nha_hang")
