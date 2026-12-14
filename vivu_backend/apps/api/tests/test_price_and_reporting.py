from unittest.mock import patch

from django.test import TestCase
from rest_framework.test import APIRequestFactory

from apps.api.chat_views import ChatView
from apps.itineraries.models import DongGop
from apps.places.models import DiaDiem, TinhThanh
from services.assistant_grounding import hydrate_places_from_sqlite


class PriceSemanticsAndReportingTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.province = TinhThanh.objects.create(tenTinhThanh="Thành phố Đà Nẵng")
        cls.restaurant_unpriced = DiaDiem.objects.create(
            maDiaDiem=920001,
            tenDiaDiem="Bò Né 3 Ngon",
            moTa="Quán bò né bình dân tại Đà Nẵng.",
            diaChi="Bò Né 3 Ngon, 123 Nguyễn Văn Linh, Hải Châu, Đà Nẵng",
            maTinhThanh=cls.province,
            loaiDiaDiem="nha_hang",
            viDo=16.0610,
            kinhDo=108.2275,
            giaVe=0,
            danhGiaTrungBinh=4.5,
            trangThai="active",
        )
        cls.restaurant_priced = DiaDiem.objects.create(
            maDiaDiem=920002,
            tenDiaDiem="Mì Quảng Bà Mua",
            moTa="Mì Quảng đặc sản Đà Nẵng.",
            diaChi="19 Trần Bình Trọng, Hải Châu, Đà Nẵng",
            maTinhThanh=cls.province,
            loaiDiaDiem="nha_hang",
            viDo=16.0650,
            kinhDo=108.2210,
            giaVe=65000,
            danhGiaTrungBinh=4.7,
            trangThai="active",
        )

    def test_unpriced_restaurant_returns_unknown_price_and_strips_duplicate_name_prefix(self):
        cards = hydrate_places_from_sqlite([920001, 920002])
        self.assertEqual(len(cards), 2)

        unpriced = cards[0]
        self.assertIsNone(unpriced["estimated_cost_vnd"])
        self.assertEqual(unpriced["price_display"], "Chưa có thông tin giá")
        self.assertNotIn("0 ₫", unpriced["price_display"])
        self.assertEqual(unpriced["address"], "123 Nguyễn Văn Linh, Hải Châu, Đà Nẵng")

        priced = cards[1]
        self.assertEqual(priced["estimated_cost_vnd"], 65000)
        self.assertEqual(priced["price_display"], "Ước tính 65.000 ₫")

    def test_report_place_issue_creates_pending_donggop_record(self):
        resp = self.client.post(
            f"/places/{self.restaurant_unpriced.maDiaDiem}/report-issue/",
            data='{"issue_type": "closed_or_moved", "note": "Quán đã chuyển đi"}',
            content_type="application/json",
        )
        self.assertEqual(resp.status_code, 201)
        payload = resp.json()
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["trangThai"], "cho_duyet")

        report = DongGop.objects.get(pk=payload["report_id"])
        self.assertEqual(report.maDiaDiem_id, self.restaurant_unpriced.maDiaDiem)
        self.assertEqual(report.loaiDongGop, "BAO_CAO_LOI")
        self.assertEqual(report.trangThai, "cho_duyet")
        self.assertIn("Quán đã chuyển đi", report.noiDung)

    def test_chat_budget_query_returns_clean_price_display_and_concise_summary(self):
        candidates = [
            {
                "place_id": 920002,
                "name": "Mì Quảng Bà Mua",
                "address": "19 Trần Bình Trọng, Hải Châu, Đà Nẵng",
                "city": "Thành phố Đà Nẵng",
                "category": "nha_hang",
                "description": "Mì Quảng đặc sản Đà Nẵng.",
                "rating": 4.7,
                "price": 65000,
                "retrieval_mode": "hybrid_rerank",
                "match_reason": "Khớp ngân sách",
                "sources": ["bm25"],
            },
            {
                "place_id": 920001,
                "name": "Bò Né 3 Ngon",
                "address": "123 Nguyễn Văn Linh, Hải Châu, Đà Nẵng",
                "city": "Thành phố Đà Nẵng",
                "category": "nha_hang",
                "description": "Quán bò né bình dân tại Đà Nẵng.",
                "rating": 4.5,
                "price": None,
                "retrieval_mode": "hybrid_rerank",
                "match_reason": "Khớp từ khóa",
                "sources": ["bm25"],
            },
        ]

        def fake_init(instance):
            instance.rag_agent = None
            instance.travel_chatbot = None

        factory = APIRequestFactory()
        with patch.object(ChatView, "_initialize_agents", fake_init), patch.object(
            ChatView,
            "_search_places_from_db",
            return_value=candidates,
        ):
            req = factory.post(
                "/api/v1/chat/",
                {"message": "Gợi ý quán ăn ở Đà Nẵng dưới 200k", "destination": "Đà Nẵng", "use_chatbot": False},
                format="json",
            )
            res = ChatView.as_view()(req)

        self.assertEqual(res.status_code, 200)
        self.assertNotIn("1. **", res.data["message"])
        self.assertNotIn("📍", res.data["message"])
        by_id = {c["place_id"]: c for c in res.data["sources"]}
        self.assertEqual(by_id[920001]["price_display"], "Chưa có thông tin giá")
        self.assertIsNone(by_id[920001]["estimated_cost_vnd"])
        self.assertEqual(by_id[920002]["price_display"], "Ước tính 65.000 ₫")

    def test_explore_dong_nai_excludes_hcmc_de_nai_and_hides_zero_price(self):
        dn = TinhThanh.objects.create(tenTinhThanh="Tỉnh Đồng Nai")
        hcmc = TinhThanh.objects.create(tenTinhThanh="Thành phố Hồ Chí Minh")

        DiaDiem.objects.create(
            maDiaDiem=920010,
            tenDiaDiem="Khu du lịch Bửu Long",
            moTa="Điểm du lịch nổi tiếng tại Biên Hòa, Đồng Nai.",
            diaChi="Huỳnh Văn Nghệ, Bửu Long, Biên Hòa, Tỉnh Đồng Nai",
            maTinhThanh=dn,
            loaiDiaDiem="dia_diem",
            viDo=10.9585,
            kinhDo=106.8090,
            giaVe=0,
            danhGiaTrungBinh=4.6,
            trangThai="active",
        )
        # Correctly assigned HCMC POI with "Nai" in its name
        DiaDiem.objects.create(
            maDiaDiem=920011,
            tenDiaDiem="Hủ tiếu mì Dê Nai",
            moTa="Quán ăn đêm tại Sài Gòn.",
            diaChi="368 Phan Văn Trị, Phường Chợ Quán, Thành phố Hồ Chí Minh",
            maTinhThanh=hcmc,
            loaiDiaDiem="nha_hang",
            viDo=10.755733,
            kinhDo=106.67741,
            giaVe=0,
            danhGiaTrungBinh=4.4,
            trangThai="active",
        )
        # Misassigned fixture POI (maTinhThanh=Đồng Nai, but HCMC address + coords)
        DiaDiem.objects.create(
            maDiaDiem=920012,
            tenDiaDiem="Quán Dê Nai Giả Định",
            moTa="Quán ăn nằm trong TP.HCM nhưng gán nhầm tỉnh.",
            diaChi="100 Nguyễn Trãi, Quận 5, Thành phố Hồ Chí Minh",
            maTinhThanh=dn,
            loaiDiaDiem="nha_hang",
            viDo=10.7540,
            kinhDo=106.6700,
            giaVe=0,
            danhGiaTrungBinh=4.2,
            trangThai="active",
        )

        from services.hybrid_search import HybridSearchService

        svc = HybridSearchService()
        with patch("services.hybrid_search.get_hybrid_search_service", return_value=svc):
            resp = self.client.get("/places/explore-data/", {"q": "Đồng Nai"})
        self.assertEqual(resp.status_code, 200)
        places = resp.json()["places"]
        names = [p["name"] for p in places]
        self.assertIn("Khu du lịch Bửu Long", names)
        self.assertNotIn("Hủ tiếu mì Dê Nai", names)
        self.assertNotIn("Quán Dê Nai Giả Định", names)
        for p in places:
            if p["price"] is None:
                self.assertEqual(p["price_display"], "Chưa có thông tin giá")
