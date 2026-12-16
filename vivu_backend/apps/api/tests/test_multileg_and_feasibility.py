import asyncio
from decimal import Decimal
from unittest.mock import patch

from django.test import TransactionTestCase

from agents.travel_agents.accommodation_agent import AccommodationAgent
from agents.travel_agents.planning_agent import PlanningAgent
from agents.travel_agents.transport_agent import TransportAgent
from apps.places.models import DiaDiem, TinhThanh
from services.feasibility_critic import evaluate_route_feasibility


class MultiLegAndFeasibilityTests(TransactionTestCase):
    def setUp(self):
        self.lam_dong = TinhThanh.objects.create(
            tenTinhThanh="Tỉnh Lâm Đồng",
            viDo=Decimal("11.9404"),
            kinhDo=Decimal("108.4583"),
        )
        self.quang_ngai = TinhThanh.objects.create(
            tenTinhThanh="Tỉnh Quảng Ngãi",
            viDo=Decimal("14.5917"),
            kinhDo=Decimal("108.2889"),
        )
        self.dalat_hotel = DiaDiem.objects.create(
            tenDiaDiem="Khách sạn Đà Lạt Center",
            loaiDiaDiem="khach_san",
            maTinhThanh=self.lam_dong,
            diaChi="Phường 1, Đà Lạt, Tỉnh Lâm Đồng",
            viDo=Decimal("11.9410"),
            kinhDo=Decimal("108.4380"),
            giaVe=Decimal("850000"),
            danhGiaTrungBinh=Decimal("4.6"),
            soLuotDanhGia=120,
            trangThai="active",
        )
        self.mang_den_hotel = DiaDiem.objects.create(
            tenDiaDiem="Măng Đen Pine Resort",
            loaiDiaDiem="khach_san",
            maTinhThanh=self.quang_ngai,
            diaChi="Thị trấn Măng Đen, Kon Plông, Tỉnh Quảng Ngãi",
            viDo=Decimal("14.5917"),
            kinhDo=Decimal("108.2889"),
            giaVe=Decimal("750000"),
            danhGiaTrungBinh=Decimal("4.5"),
            soLuotDanhGia=80,
            trangThai="active",
        )
        self.other_qn_hotel = DiaDiem.objects.create(
            tenDiaDiem="Khách sạn Trung Tâm Quảng Ngãi",
            loaiDiaDiem="khach_san",
            maTinhThanh=self.quang_ngai,
            diaChi="Thành phố Quảng Ngãi, Tỉnh Quảng Ngãi",
            viDo=Decimal("15.1214"),
            kinhDo=Decimal("108.8044"),
            giaVe=Decimal("500000"),
            danhGiaTrungBinh=Decimal("4.2"),
            soLuotDanhGia=40,
            trangThai="active",
        )

    def test_single_destination_backward_compatibility(self):
        agent = TransportAgent()

        def fake_route(origin, destination, **kwargs):
            return {
                "distance_km": 110.0,
                "duration_minutes": 120.0,
                "source": "road_api",
            }

        with patch.object(agent.geo_tools, "calculate_distance_time", side_effect=fake_route):
            res = asyncio.run(
                agent.execute({
                    "origin": "Thành phố Hồ Chí Minh",
                    "destination": "Vũng Tàu",
                    "days": 3,
                    "travelers": 2,
                    "children_count": 0,
                    "preferred_transport": "personal_car",
                })
            )

        self.assertEqual(len(res["legs"]), 1)
        self.assertEqual(res["legs"][0]["from"], "Thành phố Hồ Chí Minh")
        self.assertEqual(res["legs"][0]["to"], "Vũng Tàu")
        self.assertEqual(res["legs"][0]["nights"], 2)
        self.assertEqual(res["transport"]["distance_km"], 110.0)
        self.assertIsNone(res["feasibility_warning"])
        self.assertIsNone(res["comparison_alternative"])

    def test_multileg_bien_hoa_da_lat_mang_den_triggers_feasibility_and_isolates_hotels(self):
        t_agent = TransportAgent()

        def fake_route(a, b, **kwargs):
            pair = (a, b)
            if "Biên Hòa" in a and "Đà Lạt" in b:
                return {"distance_km": 285.0, "duration_minutes": 360.0, "source": "road_api"}
            if "Đà Lạt" in a and "Măng Đen" in b:
                return {"distance_km": 465.0, "duration_minutes": 600.0, "source": "haversine_estimated"}
            return {"distance_km": 100.0, "duration_minutes": 120.0, "source": "road_api"}

        with patch.object(t_agent.geo_tools, "calculate_distance_time", side_effect=fake_route):
            t_state = asyncio.run(
                t_agent.execute({
                    "origin": "Biên Hòa",
                    "waypoints": ["Đà Lạt"],
                    "destination": "Măng Đen",
                    "days": 4,
                    "travelers": 4,
                    "children_count": 2,
                    "travel_style": "family",
                    "preferred_transport": "personal_car",
                })
            )

        self.assertEqual(len(t_state["legs"]), 2)
        self.assertEqual(t_state["legs"][0]["distance_source"], "road_api")
        self.assertEqual(t_state["legs"][1]["distance_source"], "haversine_estimated")
        self.assertEqual(t_state["transport"]["distance_km"], 750.0)

        warn = t_state["feasibility_warning"]
        alt = t_state["comparison_alternative"]
        self.assertIsNotNone(warn)
        self.assertGreater(warn["avg_transit_hours_per_day"], 4.0)
        self.assertIsNotNone(alt)
        self.assertEqual(alt["dropped_stop"], "Măng Đen")
        self.assertEqual(alt["new_destination"], "Đà Lạt")
        self.assertLess(alt["relaxed"]["total_distance_km"], alt["current"]["total_distance_km"])

        # Per-leg SQLite hotel isolation: zero external calls, zero cross-city leakage
        a_agent = AccommodationAgent()
        with patch.object(a_agent.accommodation_tools, "search_hotels", return_value=[]):
            a_state = asyncio.run(
                a_agent.execute({
                    "destination": "Măng Đen",
                    "legs": t_state["legs"],
                    "days": 4,
                    "guests": 4,
                    "rooms": 1,
                })
            )
        leg_hotels = a_state["leg_hotels"]
        dl_names = [h["name"] for h in leg_hotels["Đà Lạt"]]
        md_names = [h["name"] for h in leg_hotels["Măng Đen"]]
        self.assertIn("Khách sạn Đà Lạt Center", dl_names)
        self.assertIn("Măng Đen Pine Resort", md_names)
        self.assertNotIn("Khách sạn Trung Tâm Quảng Ngãi", md_names)

        # PlanningAgent propagates route_legs & feasibility metadata into itinerary_json
        p_agent = PlanningAgent()
        out = p_agent._enrich_itinerary_slots(
            {"daily_itinerary": [{"day": 1, "timeline": []}]},
            {
                "destination": "Măng Đen",
                "days": 4,
                "travelers": 4,
                "children_count": 2,
                "legs": t_state["legs"],
                "feasibility_warning": warn,
                "comparison_alternative": alt,
            },
        )
        self.assertEqual(len(out["route_legs"]), 2)
        self.assertEqual(out["feasibility_warning"]["title"], "Cảnh báo lịch trình di chuyển dày")
        self.assertEqual(out["comparison_alternative"]["dropped_stop"], "Măng Đen")

    def test_feasibility_critic_threshold_difference_for_children_vs_adults(self):
        legs = [{"from": "A", "to": "B", "distance_km": 220.0, "duration_minutes": 240.0, "duration_hours": 4.0}]
        # With rest buffer (+0.5h), total = 4.5h/day for 1 day -> triggers for children (4.0), does not trigger for adults (5.0)
        adult_res = evaluate_route_feasibility(legs, days=1, children_count=0)
        child_res = evaluate_route_feasibility(legs, days=1, children_count=1)
        self.assertFalse(adult_res["triggered"])
        self.assertTrue(child_res["triggered"])
