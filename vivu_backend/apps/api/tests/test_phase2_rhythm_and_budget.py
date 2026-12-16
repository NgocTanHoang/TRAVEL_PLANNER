import asyncio
from decimal import Decimal
from unittest.mock import patch

from django.test import TestCase

from agents.travel_agents.budget_agent import BudgetAgent
from agents.travel_agents.planning_agent import PlanningAgent
from apps.api.travel_plan_serializers import Step2TravelInfoSerializer, Step4ConfirmPlanSerializer
from apps.places.models import DiaDiem, TinhThanh
from services.pricing_config import estimate_personal_car_roundtrip_vnd


class Phase2RhythmAndBudgetTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.hcm = TinhThanh.objects.create(
            tenTinhThanh="Thành phố Hồ Chí Minh",
            viDo=Decimal("10.7769"),
            kinhDo=Decimal("106.7009"),
        )
        cls.lam_dong = TinhThanh.objects.create(
            tenTinhThanh="Tỉnh Lâm Đồng",
            viDo=Decimal("11.9404"),
            kinhDo=Decimal("108.4583"),
        )
        cls.quang_ngai = TinhThanh.objects.create(
            tenTinhThanh="Tỉnh Quảng Ngãi",
            viDo=Decimal("14.5917"),
            kinhDo=Decimal("108.8000"),
        )
        # Midpoint between HCM (10.7769, 106.7009) and Da Lat (11.9404, 108.4583) is ~(11.3586, 107.5796)
        cls.bao_loc_rest = DiaDiem.objects.create(
            tenDiaDiem="Đồi chè Bảo Lộc",
            loaiDiaDiem="dia_danh",
            maTinhThanh=cls.lam_dong,
            diaChi="Bảo Lộc, Tỉnh Lâm Đồng",
            viDo=Decimal("11.5400"),
            kinhDo=Decimal("107.8000"),
            giaVe=Decimal("30000"),
            danhGiaTrungBinh=Decimal("4.6"),
            soLuotDanhGia=120,
            trangThai="active",
        )
        cls.bao_loc_meal = DiaDiem.objects.create(
            tenDiaDiem="Cơm Niêu Bảo Lộc",
            loaiDiaDiem="nha_hang",
            maTinhThanh=cls.lam_dong,
            diaChi="Bảo Lộc, Tỉnh Lâm Đồng",
            viDo=Decimal("11.5500"),
            kinhDo=Decimal("107.8100"),
            giaVe=Decimal("120000"),
            danhGiaTrungBinh=Decimal("4.5"),
            soLuotDanhGia=90,
            trangThai="active",
        )
        for i in range(3):
            DiaDiem.objects.create(
                tenDiaDiem=f"Quán Ngon Đà Lạt {i + 1}",
                loaiDiaDiem="nha_hang",
                maTinhThanh=cls.lam_dong,
                diaChi="Đà Lạt, Tỉnh Lâm Đồng",
                viDo=Decimal("11.9400") + Decimal(str(i * 0.002)),
                kinhDo=Decimal("108.4500") + Decimal(str(i * 0.002)),
                giaVe=Decimal("150000"),
                danhGiaTrungBinh=Decimal("4.6"),
                soLuotDanhGia=50 + i,
                trangThai="active",
            )
        DiaDiem.objects.create(
            tenDiaDiem="Chợ đêm Đà Lạt",
            loaiDiaDiem="mua_sam",
            maTinhThanh=cls.lam_dong,
            diaChi="Đà Lạt, Tỉnh Lâm Đồng",
            viDo=Decimal("11.9420"),
            kinhDo=Decimal("108.4370"),
            danhGiaTrungBinh=Decimal("4.4"),
            soLuotDanhGia=200,
            trangThai="active",
        )
        DiaDiem.objects.create(
            tenDiaDiem="Quán Cơm Quảng Ngãi",
            loaiDiaDiem="nha_hang",
            maTinhThanh=cls.quang_ngai,
            diaChi="Mộ Đức, Tỉnh Quảng Ngãi",
            viDo=Decimal("14.9500"),
            kinhDo=Decimal("108.8800"),
            giaVe=Decimal("80000"),
            danhGiaTrungBinh=Decimal("4.3"),
            soLuotDanhGia=20,
            trangThai="active",
        )

    def test_child_ratios_and_personal_car_roundtrip_math(self):
        car_est = estimate_personal_car_roundtrip_vnd(200.0)
        # 200km * 2 * (2500 fuel + 1500 toll) = 1,600,000 VND
        self.assertEqual(car_est["fuel_vnd"], 1000000)
        self.assertEqual(car_est["toll_vnd"], 600000)
        self.assertEqual(car_est["total_vnd"], 1600000)

        agent = BudgetAgent()
        # 2 travelers: 1 adult + 1 child (0.6 dining, 0.5 entrance), standard dining = 400k/day, 1 day
        res = asyncio.run(
            agent.execute({
                "days": 1,
                "travelers": 2,
                "children_count": 1,
                "travel_style": "standard",
                "preferred_transport": "personal_car",
                "transport": {"distance_km": 200.0},
                "transport_cost": 0,
                "accommodation_cost": 1000000,
            })
        )
        budget = res["budget"]
        self.assertEqual(budget["breakdown"]["transport"], 1600000)
        # 1 adult + 0.6 child = 1.6 * 400,000 = 640,000
        self.assertEqual(budget["breakdown"]["food"], 640000)
        # 1 adult + 0.5 child = 1.5 * 50,000 = 75,000
        self.assertEqual(budget["breakdown"]["entrance_fees"], 75000)
        self.assertEqual(budget["children_count"], 1)
        self.assertEqual(budget["preferred_transport"], "personal_car")

    def test_road_trip_midpoint_and_family_pacing(self):
        agent = PlanningAgent()
        sample_json = {
            "trip_overview": {"title": "HCM - Đà Lạt", "total_estimated_cost": 4000000, "recommended_transport": "Ô tô cá nhân"},
            "daily_itinerary": [
                {
                    "day": 1,
                    "theme": "Khởi hành & khám phá",
                    "timeline": [
                        {
                            "time_start": "09:00",
                            "time_end": "11:00",
                            "place_id": "trek_1",
                            "activity_name": "Trekking Langbiang mạo hiểm",
                            "cost": 100000,
                            "transport_to_next": {"mode": "Ô tô", "duration_mins": 20, "distance_km": 10.0},
                            "local_hint": "Mang giày thể thao.",
                            "plan_b_fallback": {"place_id": None, "name": "Vườn hoa", "reason": "Nhẹ nhàng"},
                        },
                        {
                            "time_start": "15:00",
                            "time_end": "17:00",
                            "place_id": "p2",
                            "activity_name": "Hồ Xuân Hương",
                            "cost": 0,
                            "transport_to_next": {"mode": "Đi bộ", "duration_mins": 10, "distance_km": 1.0},
                            "local_hint": "Dạo mát.",
                            "plan_b_fallback": {"place_id": None, "name": "Quán cà phê", "reason": "Tránh mưa"},
                        },
                        {
                            "time_start": "20:00",
                            "time_end": "22:30",
                            "place_id": "p3",
                            "activity_name": "Chợ đêm Đà Lạt",
                            "cost": 50000,
                            "transport_to_next": {"mode": "Đi bộ", "duration_mins": 0, "distance_km": 0.0},
                            "local_hint": "Giữ ấm.",
                            "plan_b_fallback": {"place_id": None, "name": "Về khách sạn", "reason": "Nghỉ sớm"},
                        },
                        {
                            "time_start": "22:00",
                            "time_end": "23:00",
                            "place_id": "p4",
                            "activity_name": "Bar đêm khuya",
                            "cost": 200000,
                            "transport_to_next": {"mode": "Đi bộ", "duration_mins": 0, "distance_km": 0.0},
                            "local_hint": "Khuya.",
                            "plan_b_fallback": {"place_id": None, "name": "Nghỉ ngơi", "reason": "Gia đình"},
                        },
                    ],
                }
            ],
        }
        state = {
            "origin": "Thành phố Hồ Chí Minh",
            "destination": "Đà Lạt",
            "travelers": 3,
            "children_count": 1,
            "preferred_transport": "personal_car",
            "transport": {"distance_km": 300.0, "method": "personal_car"},
            "activities": [
                {"maDiaDiem": self.bao_loc_rest.pk, "tenDiaDiem": "Vườn hoa Thành phố Đà Lạt", "loaiDiaDiem": "dia_danh"}
            ],
        }
        enriched = agent._enrich_itinerary_slots(sample_json, state)
        tl = enriched["daily_itinerary"][0]["timeline"]
        names = [it["activity_name"] for it in tl]

        # Midpoint transit stops inserted (> 180 km)
        self.assertTrue(any("giữa chặng" in n.lower() for n in names))
        # Midday rest inserted for family (children_count > 0)
        self.assertTrue(any(it.get("slot_type") == "rest" and it.get("time_start") == "12:45" for it in tl))
        # Trekking replaced by gentler alternative
        self.assertFalse(any("trekking" in n.lower() for n in names))
        # Late-night bar (>= 21:30) dropped and 22:30 clamped to 21:30
        self.assertFalse(any("bar đêm khuya" in n.lower() for n in names))
        self.assertTrue(all(str(it.get("time_end") or "") <= "21:30" for it in tl))

    def test_local_food_highlights_sqlite_first_and_tavily_only_below_3(self):
        agent = PlanningAgent()
        # Case A: Da Lat has >= 3 local restaurants -> Tavily must NOT be called
        with patch("services.tavily_grounding.search_tavily_web") as mock_tav:
            out_dl = agent._enrich_itinerary_slots(
                {"daily_itinerary": [{"day": 1, "timeline": []}]},
                {"destination": "Đà Lạt", "travelers": 2},
            )
            mock_tav.assert_not_called()
            self.assertGreaterEqual(len(out_dl["local_food_highlights"]), 3)
            self.assertEqual(out_dl["specialty_shopping_budget"]["suggested_vnd"], 600000)

        # Case B: Quang Ngai has only 1 local restaurant -> Tavily basic called once
        with patch(
            "services.tavily_grounding.search_tavily_web",
            return_value=[{"title": "Don Quảng Ngãi đặc sản", "url": "https://example.com/don"}],
        ) as mock_tav:
            out_qn = agent._enrich_itinerary_slots(
                {"daily_itinerary": [{"day": 1, "timeline": []}]},
                {"destination": "Quảng Ngãi", "travelers": 2},
            )
            mock_tav.assert_called_once()
            self.assertEqual(len(out_qn["local_food_highlights"]), 2)
            self.assertEqual(out_qn["local_food_highlights"][1]["source"], "tavily")

    def test_serializers_accept_children_count_and_preferred_transport(self):
        s2 = Step2TravelInfoSerializer(data={
            "origin": "Thành phố Hồ Chí Minh",
            "destination": "Vũng Tàu",
            "start_date": "2026-12-20",
            "days": 3,
            "travelers": 4,
            "children_count": 2,
            "preferred_transport": "personal_car",
        })
        self.assertTrue(s2.is_valid(), s2.errors)
        self.assertEqual(s2.validated_data["children_count"], 2)
        self.assertEqual(s2.validated_data["preferred_transport"], "personal_car")

        s4 = Step4ConfirmPlanSerializer(data={
            "origin": "Thành phố Hồ Chí Minh",
            "destination": "Vũng Tàu",
            "start_date": "2026-12-20",
            "days": 3,
            "travelers": 2,
        })
        self.assertTrue(s4.is_valid(), s4.errors)
        self.assertEqual(s4.validated_data["children_count"], 0)
        self.assertEqual(s4.validated_data["preferred_transport"], "auto")
