import json
from datetime import date, timedelta
from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from agents.travel_agents.planning_agent import PlanningAgent
from apps.itineraries.models import LichTrinh
from apps.places.models import DiaDiem, HinhAnhDiaDiem, TinhThanh
from services.slot_candidates import find_slot_candidates


class SlotCandidatesAndEnrichmentTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        User = get_user_model()
        cls.owner = User.objects.create_user(username="slot_owner", email="slot_owner@example.com", password="Password123!")
        cls.other_user = User.objects.create_user(username="slot_other", email="slot_other@example.com", password="Password123!")

        cls.lam_dong = TinhThanh.objects.create(
            tenTinhThanh="Tỉnh Lâm Đồng",
            viDo=Decimal("11.9404"),
            kinhDo=Decimal("108.4583"),
        )
        cls.quang_ngai = TinhThanh.objects.create(
            tenTinhThanh="Tỉnh Quảng Ngãi",
            viDo=Decimal("14.5917"),
            kinhDo=Decimal("108.2917"),
        )

        # Anchor: (11.9404, 108.4583) in Đà Lạt
        # 1. Close, budget-fit, family+car friendly (~0.5 km)
        cls.p_close_fit = DiaDiem.objects.create(
            tenDiaDiem="Vườn hoa gia đình Đà Lạt",
            loaiDiaDiem="dia_danh",
            maTinhThanh=cls.lam_dong,
            diaChi="12 Trần Quốc Toản, Đà Lạt",
            viDo=Decimal("11.9440"),
            kinhDo=Decimal("108.4600"),
            giaVe=Decimal("100000"),
            moTa="Điểm tham quan phù hợp gia đình, trẻ em và có bãi đậu ô tô rộng.",
            danhGiaTrungBinh=Decimal("4.7"),
            soLuotDanhGia=120,
            trangThai="active",
        )
        HinhAnhDiaDiem.objects.create(
            maDiaDiem=cls.p_close_fit,
            urlHinhAnh="https://example.com/vuon-hoa.jpg",
            laChinh=True,
        )

        # 2. Close, unknown price (giaVe=None must stay unknown, never 0 ₫)
        cls.p_unknown_price = DiaDiem.objects.create(
            tenDiaDiem="Đồi thông Đà Lạt",
            loaiDiaDiem="dia_danh",
            maTinhThanh=cls.lam_dong,
            diaChi="15 Hồ Tùng Mậu, Đà Lạt",
            viDo=Decimal("11.9460"),
            kinhDo=Decimal("108.4620"),
            giaVe=None,
            moTa="Cảnh quan đồi thông yên tĩnh.",
            danhGiaTrungBinh=Decimal("4.5"),
            soLuotDanhGia=60,
            trangThai="active",
        )

        # 3. Medium distance (~10 km, triggers 15km expansion when needed)
        cls.p_10km = DiaDiem.objects.create(
            tenDiaDiem="Thác Voi ngoại ô",
            loaiDiaDiem="dia_danh",
            maTinhThanh=cls.lam_dong,
            diaChi="Thị trấn Nam Ban, Lâm Đồng",
            viDo=Decimal("11.8250"),
            kinhDo=Decimal("108.3380"),
            giaVe=Decimal("50000"),
            moTa="Thác nước thiên nhiên.",
            danhGiaTrungBinh=Decimal("4.4"),
            soLuotDanhGia=45,
            trangThai="active",
        )

        # 4. Ineligible non-tourist showroom inside 5 km (must be filtered out)
        cls.p_showroom = DiaDiem.objects.create(
            tenDiaDiem="Showroom ô tô Đà Lạt",
            loaiDiaDiem="dia_danh",
            maTinhThanh=cls.lam_dong,
            diaChi="05 Hùng Vương, Đà Lạt",
            viDo=Decimal("11.9410"),
            kinhDo=Decimal("108.4590"),
            giaVe=Decimal("0"),
            moTa="Cửa hàng bán xe ô tô và phụ tùng.",
            trangThai="active",
        )

        # 5. Dine-in restaurant vs takeaway-only spot
        cls.r_dinein = DiaDiem.objects.create(
            tenDiaDiem="Nhà hàng Cơm Niêu Gia Đình",
            loaiDiaDiem="nha_hang",
            maTinhThanh=cls.lam_dong,
            diaChi="20 Phan Đình Phùng, Đà Lạt",
            viDo=Decimal("11.9420"),
            kinhDo=Decimal("108.4570"),
            giaVe=Decimal("180000"),
            moTa="Nhà hàng phục vụ tại chỗ, phù hợp gia đình có trẻ em.",
            danhGiaTrungBinh=Decimal("4.6"),
            soLuotDanhGia=80,
            trangThai="active",
        )
        cls.r_takeaway = DiaDiem.objects.create(
            tenDiaDiem="Quán Cơm Mang Đi Delivery Only",
            loaiDiaDiem="nha_hang",
            maTinhThanh=cls.lam_dong,
            diaChi="22 Phan Đình Phùng, Đà Lạt",
            viDo=Decimal("11.9422"),
            kinhDo=Decimal("108.4572"),
            giaVe=Decimal("50000"),
            moTa="Chỉ bán mang đi, takeaway only.",
            trangThai="active",
        )

        # 6. Remote town Măng Đen (only 1 local attraction)
        cls.mang_den_spot = DiaDiem.objects.create(
            tenDiaDiem="Thác Pa Sỹ Măng Đen",
            loaiDiaDiem="dia_danh",
            maTinhThanh=cls.quang_ngai,
            diaChi="Xã Măng Đen, Kon Plông",
            viDo=Decimal("14.5950"),
            kinhDo=Decimal("108.2950"),
            giaVe=Decimal("20000"),
            moTa="Thác nước giữa rừng thông Măng Đen.",
            trangThai="active",
        )

    def test_planning_agent_enriches_interactive_slots_backward_compatibly(self):
        agent = PlanningAgent()
        sample_json = {
            "trip_overview": {"total_distance_km": 12.0, "total_estimated_cost": 1500000, "fitness_level_required": "Trung bình"},
            "daily_itinerary": [
                {
                    "day": 1,
                    "date": "2026-12-20",
                    "theme": "Khám phá Đà Lạt",
                    "route_flow": [str(self.p_close_fit.pk), str(self.r_dinein.pk)],
                    "timeline": [
                        {
                            "time_start": "08:30",
                            "time_end": "10:30",
                            "place_id": str(self.p_close_fit.pk),
                            "activity_name": self.p_close_fit.tenDiaDiem,
                            "cost": 100000,
                            "transport_to_next": {"mode": "Taxi", "duration_mins": 10, "distance_km": 1.2},
                            "local_hint": "Đi buổi sáng mát mẻ.",
                            "plan_b_fallback": {"place_id": None, "name": "Bảo tàng", "reason": "Tránh mưa"},
                        },
                        {
                            "time_start": "11:30",
                            "time_end": "12:30",
                            "place_id": str(self.r_dinein.pk),
                            "activity_name": "Ăn trưa tại Nhà hàng Cơm Niêu",
                            "cost": 180000,
                            "transport_to_next": {"mode": "Đi bộ", "duration_mins": 0, "distance_km": 0.0},
                            "local_hint": "Đặt bàn trước.",
                            "plan_b_fallback": {"place_id": None, "name": "Quán ăn trung tâm", "reason": "Đông khách"},
                        },
                    ],
                }
            ],
            "budget_analytics": {"accommodation_total": 0, "transportation_total": 200000, "food_total": 180000, "activities_total": 100000, "emergency_buffer": 0},
            "packing_checklist": {"documents": ["CCCD"], "clothing": ["Áo ấm"], "medical": ["Thuốc cảm"]},
        }
        state = {
            "destination": "Đà Lạt",
            "travelers": 2,
            "children": 1,
            "transport_mode": "personal_car",
            "interests": ["gia đình", "nhiếp ảnh"],
            "activities": [{"maDiaDiem": self.p_close_fit.pk, "tenDiaDiem": self.p_close_fit.tenDiaDiem, "viDo": 11.9440, "kinhDo": 108.4600, "loaiDiaDiem": "dia_danh"}],
            "restaurants": [{"maDiaDiem": self.r_dinein.pk, "tenDiaDiem": self.r_dinein.tenDiaDiem, "viDo": 11.9420, "kinhDo": 108.4570, "loaiDiaDiem": "nha_hang"}],
        }

        enriched = agent._enrich_itinerary_slots(sample_json, state)
        day1 = enriched["daily_itinerary"][0]
        s0, s1 = day1["timeline"]

        self.assertEqual(s0["slot_id"], "d1_s1")
        self.assertEqual(s0["slot_type"], "attraction")
        self.assertTrue(s0["editable"])
        self.assertEqual(s0["slot_context"]["area_name"], "Đà Lạt")
        self.assertEqual(s0["slot_context"]["anchor_coords"], [11.944, 108.46])
        self.assertEqual(s0["slot_context"]["next_stop_coords"], [11.942, 108.457])
        self.assertTrue(s0["slot_context"]["party"]["has_car"])
        self.assertEqual(s0["slot_context"]["party"]["children"], 1)

        self.assertEqual(s1["slot_id"], "d1_s2")
        self.assertEqual(s1["slot_type"], "meal")
        self.assertTrue(s1["editable"])
        self.assertEqual(s1["slot_context"]["prev_stop_coords"], [11.944, 108.46])

    def test_adaptive_radius_eligibility_and_honest_pricing(self):
        # 5 km only has p_close_fit & p_unknown_price (p_showroom filtered out); expands to 15 km to find p_10km!
        res = find_slot_candidates({
            "slot_id": "d1_s1",
            "slot_type": "attraction",
            "slot_context": {
                "area_name": "Đà Lạt",
                "anchor_coords": [11.9404, 108.4583],
                "prev_stop_coords": [11.9404, 108.4583],
                "next_stop_coords": [11.9450, 108.4610],
                "allocated_budget_vnd": 100000,
                "party": {"adults": 2, "children": 1, "has_car": True},
                "required_traits": ["gia đình"],
            },
        })
        self.assertEqual(res["status"], "success")
        self.assertGreaterEqual(res["radius_used_km"], 15)
        names = [c["name"] for c in res["candidates"]]
        self.assertIn(self.p_close_fit.tenDiaDiem, names)
        self.assertIn(self.p_unknown_price.tenDiaDiem, names)
        self.assertIn(self.p_10km.tenDiaDiem, names)
        self.assertNotIn(self.p_showroom.tenDiaDiem, names)

        # Best fit should be p_close_fit (detour + budget + family + car + image)
        self.assertEqual(res["candidates"][0]["name"], self.p_close_fit.tenDiaDiem)
        self.assertEqual(res["candidates"][0]["image_url"], "https://example.com/vuon-hoa.jpg")

        # giaVe=None must stay unknown, never 0 ₫
        unknown_cand = next(c for c in res["candidates"] if c["name"] == self.p_unknown_price.tenDiaDiem)
        self.assertEqual(unknown_cand["price_source"], "unknown")
        self.assertEqual(unknown_cand["price_display"], "Chưa rõ giá")

    def test_meal_filters_takeaway_and_skips_external_when_enough_local(self):
        # Create 2 more dine-in restaurants so local >= 3
        for idx in range(2):
            DiaDiem.objects.create(
                tenDiaDiem=f"Quán Ăn Ngon {idx}",
                loaiDiaDiem="nha_hang",
                maTinhThanh=cls_lam_dong if hasattr(self, "cls_lam_dong") else self.lam_dong,
                diaChi="Đà Lạt",
                viDo=Decimal("11.9430"),
                kinhDo=Decimal("108.4590"),
                giaVe=Decimal("160000"),
                trangThai="active",
            )
        with patch("services.tavily_grounding.search_tavily_web") as mock_tavily:
            res = find_slot_candidates({
                "slot_type": "meal",
                "slot_context": {
                    "area_name": "Đà Lạt",
                    "anchor_coords": [11.9404, 108.4583],
                    "allocated_budget_vnd": 180000,
                },
            })
        mock_tavily.assert_not_called()
        self.assertFalse(res["external_used"])
        names = [c["name"] for c in res["candidates"]]
        self.assertIn(self.r_dinein.tenDiaDiem, names)
        self.assertNotIn(self.r_takeaway.tenDiaDiem, names)

    def test_lazy_external_triggers_for_remote_town_and_never_inserts_into_db(self):
        before_count = DiaDiem.objects.count()
        mock_hits = [{"title": "Quán Cà Phê Rừng Thông Măng Đen", "content": "Không gian yên tĩnh.", "url": "https://example.com/cafe"}]
        with patch("services.tavily_grounding.search_tavily_web", return_value=mock_hits) as mock_tav:
            res = find_slot_candidates({
                "slot_type": "cafe",
                "slot_context": {
                    "area_name": "Măng Đen",
                    "anchor_coords": [14.5917, 108.2917],
                    "allocated_budget_vnd": 60000,
                },
            })
        mock_tav.assert_called_once()
        self.assertTrue(res["external_used"])
        self.assertEqual(DiaDiem.objects.count(), before_count)
        ext = next(c for c in res["candidates"] if not c["is_grounded_db"])
        self.assertEqual(ext["source"], "tavily")

    def test_hotel_lazy_external_prefers_serpapi_hotels_and_gracefully_degrades_on_quota(self):
        with patch("tools.serpapi_tools.SerpAPITools.search_hotels", return_value=[]) as mock_hotels, \
             patch("services.tavily_grounding.search_tavily_web", return_value=[]) as mock_tav:
            res = self.client.post(
                reverse("itinerary-slot-candidates"),
                data=json.dumps({
                    "slot_type": "hotel_checkin",
                    "slot_context": {
                        "area_name": "Măng Đen",
                        "anchor_coords": [14.5917, 108.2917],
                    },
                }),
                content_type="application/json",
            )
        self.assertEqual(res.status_code, 200)
        mock_hotels.assert_called_once()
        mock_tav.assert_called_once()
        body = res.json()
        self.assertEqual(body["notice"], "Đang hiển thị dữ liệu nội bộ Vi Vu")

    def test_saved_trip_swap_slot_owner_only_and_recalculates_cost(self):
        trip = LichTrinh.objects.create(
            maNguoiDung=self.owner,
            maTinhThanh=self.lam_dong,
            tieuDe="Đà Lạt 2 ngày",
            ngayBatDau=date.today() + timedelta(days=5),
            ngayKetThuc=date.today() + timedelta(days=6),
            soNgay=2,
            soNguoi=2,
            nganSach=Decimal("3000000"),
            chiPhiUocTinh=Decimal("500000"),
            chiTiet=json.dumps({
                "daily_itinerary": [
                    {
                        "day": 1,
                        "timeline": [
                            {"place_id": str(self.p_close_fit.pk), "activity_name": self.p_close_fit.tenDiaDiem, "cost": 100000}
                        ],
                    }
                ]
            }, ensure_ascii=False),
        )

        # Non-owner is rejected (404)
        self.client.force_login(self.other_user)
        forbidden_resp = self.client.post(
            reverse("trip-action", args=[trip.pk, "swap-slot"]),
            data=json.dumps({"day_index": 0, "stop_index": 0, "candidate": {"name": "Hack", "cost": 1}}),
            content_type="application/json",
        )
        self.assertEqual(forbidden_resp.status_code, 404)

        # Owner succeeds & cost updates from 500,000 - 100,000 + 250,000 = 650,000
        self.client.force_login(self.owner)
        ok_resp = self.client.post(
            reverse("trip-action", args=[trip.pk, "swap-slot"]),
            data=json.dumps({
                "day_index": 0,
                "stop_index": 0,
                "candidate": {
                    "place_id": str(self.p_10km.pk),
                    "name": self.p_10km.tenDiaDiem,
                    "address": self.p_10km.diaChi,
                    "lat": 11.8250,
                    "lng": 108.3380,
                    "cost": 250000,
                    "price_source": "verified",
                    "is_grounded_db": True,
                },
            }),
            content_type="application/json",
        )
        self.assertEqual(ok_resp.status_code, 200)
        payload = ok_resp.json()
        self.assertEqual(payload["estimated_cost"], 650000)

        trip.refresh_from_db()
        self.assertEqual(int(trip.chiPhiUocTinh), 650000)
        saved_stop = json.loads(trip.chiTiet)["daily_itinerary"][0]["timeline"][0]
        self.assertEqual(saved_stop["activity_name"], self.p_10km.tenDiaDiem)
        self.assertEqual(saved_stop["cost"], 250000)
