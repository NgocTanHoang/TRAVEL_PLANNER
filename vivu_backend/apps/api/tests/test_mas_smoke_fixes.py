import asyncio
from decimal import Decimal
from unittest.mock import patch

from django.test import TransactionTestCase

from agents.state import FullTravelPlanOutput, TimelineItem, TravelPlanningState
from agents.travel_agents.accommodation_agent import AccommodationAgent
from agents.travel_agents.activities_agent import ActivitiesAgent
from agents.travel_agents.planning_agent import PlanningAgent
from apps.places.models import DiaDiem, TinhThanh
from services.feasibility_critic import evaluate_route_feasibility


class MasSmokeFixesTests(TransactionTestCase):
    def setUp(self):
        self.hcm = TinhThanh.objects.create(
            tenTinhThanh="Thành phố Hồ Chí Minh",
            viDo=Decimal("10.7769"),
            kinhDo=Decimal("106.7009"),
        )
        self.quang_ngai = TinhThanh.objects.create(
            tenTinhThanh="Tỉnh Quảng Ngãi",
            viDo=Decimal("15.1214"),
            kinhDo=Decimal("108.8044"),
        )
        self.hcm_center_hotel = DiaDiem.objects.create(
            tenDiaDiem="Khách sạn Quận 1 Center",
            loaiDiaDiem="khach_san",
            maTinhThanh=self.hcm,
            diaChi="Quận 1, Thành phố Hồ Chí Minh",
            viDo=Decimal("10.7750"),
            kinhDo=Decimal("106.7020"),
            giaVe=Decimal("1800000"),
            danhGiaTrungBinh=Decimal("4.9"),
            soLuotDanhGia=500,
            trangThai="active",
        )
        self.vung_tau_hotel = DiaDiem.objects.create(
            tenDiaDiem="Khách sạn Bãi Sau Vũng Tàu",
            loaiDiaDiem="khach_san",
            maTinhThanh=self.hcm,
            diaChi="Thùy Vân, Vũng Tàu, Thành phố Hồ Chí Minh",
            viDo=Decimal("10.3350"),
            kinhDo=Decimal("107.0900"),
            giaVe=Decimal("900000"),
            danhGiaTrungBinh=Decimal("4.5"),
            soLuotDanhGia=120,
            trangThai="active",
        )
        self.vung_tau_spot = DiaDiem.objects.create(
            tenDiaDiem="Tượng Chúa Kitô Vua Vũng Tàu",
            loaiDiaDiem="dia_danh",
            maTinhThanh=self.hcm,
            diaChi="Vũng Tàu, Thành phố Hồ Chí Minh",
            viDo=Decimal("10.3260"),
            kinhDo=Decimal("107.0840"),
            giaVe=Decimal("0"),
            danhGiaTrungBinh=Decimal("4.7"),
            soLuotDanhGia=300,
            trangThai="active",
        )
        self.mang_den_hotel = DiaDiem.objects.create(
            tenDiaDiem="Hoa Sim Măng Đen",
            loaiDiaDiem="khach_san",
            maTinhThanh=self.quang_ngai,
            diaChi="Xã Măng Đen, Tỉnh Quảng Ngãi",
            viDo=Decimal("14.5920"),
            kinhDo=Decimal("108.2890"),
            giaVe=Decimal("750000"),
            danhGiaTrungBinh=Decimal("4.6"),
            soLuotDanhGia=90,
            trangThai="active",
        )

    def test_timeline_item_schema_has_no_untyped_object_for_cerebras(self):
        schema = TimelineItem.model_json_schema()
        props = schema.get("properties", {})
        self.assertNotIn("slot_context", props)

    def test_subprovince_resolution_and_geographic_isolation(self):
        acc = AccommodationAgent()
        act = ActivitiesAgent()

        with patch.object(acc.accommodation_tools, "search_hotels", return_value=[]):
            res_vt = asyncio.run(acc.execute({"destination": "Vũng Tàu", "days": 2, "guests": 2, "rooms": 1}))
            res_md = asyncio.run(acc.execute({"destination": "Măng Đen", "days": 3, "guests": 4, "rooms": 1}))

        self.assertEqual(res_vt["resolved_destination_province"]["tenTinhThanh"], "Thành phố Hồ Chí Minh")
        vt_names = [h["name"] for h in res_vt["hotels"]]
        self.assertIn("Khách sạn Bãi Sau Vũng Tàu", vt_names)
        self.assertNotIn("Khách sạn Quận 1 Center", vt_names)

        self.assertEqual(res_md["resolved_destination_province"]["tenTinhThanh"], "Tỉnh Quảng Ngãi")
        md_names = [h["name"] for h in res_md["hotels"]]
        self.assertIn("Hoa Sim Măng Đen", md_names)

        resolved_act_vt = asyncio.run(act._resolve_destination_province("Vũng Tàu"))
        self.assertIsNotNone(resolved_act_vt)
        self.assertEqual(resolved_act_vt["tenTinhThanh"], "Thành phố Hồ Chí Minh")
        vt_spots = asyncio.run(act._query_fallback_activities_from_db("Vũng Tàu", resolved_act_vt))
        self.assertTrue(any("Vũng Tàu" in s["name"] for s in vt_spots))

    def test_planning_agent_execute_async_no_synchronous_only_operation(self):
        agent = PlanningAgent()
        with patch.object(agent, "_build_structured_output", side_effect=RuntimeError("mocked_llm_down")):
            res = asyncio.run(
                agent.execute({
                    "origin": "Thành phố Hồ Chí Minh",
                    "destination": "Vũng Tàu",
                    "start_date": "2026-12-25",
                    "days": 2,
                    "travelers": 2,
                    "travel_style": "standard",
                    "activities": [
                        {
                            "maDiaDiem": self.vung_tau_spot.pk,
                            "tenDiaDiem": self.vung_tau_spot.tenDiaDiem,
                            "loaiDiaDiem": "dia_danh",
                            "viDo": 10.3260,
                            "kinhDo": 107.0840,
                        }
                    ],
                    "restaurants": [],
                    "hotels": [],
                })
            )
        itin_json = res.get("itinerary_json") or {}
        self.assertTrue(itin_json.get("daily_itinerary"))
        self.assertNotIn("SynchronousOnlyOperation", str(res.get("planning_error") or ""))

    def test_feasibility_critic_triggers_on_4day_highland_multileg_roundtrip(self):
        legs = [
            {"from": "Biên Hòa, Đồng Nai", "to": "Đà Lạt", "distance_km": 265.07, "duration_hours": 3.39},
            {"from": "Đà Lạt", "to": "Măng Đen", "distance_km": 448.76, "duration_hours": 6.81},
        ]
        res = evaluate_route_feasibility(
            legs,
            days=4,
            children_count=2,
            travel_style="family",
            preferred_transport="personal_car",
        )
        self.assertTrue(res["triggered"])
        self.assertIsNotNone(res["feasibility_warning"])
        self.assertGreater(res["feasibility_warning"]["avg_transit_hours_per_day"], 4.0)
        self.assertEqual(res["comparison_alternative"]["dropped_stop"], "Măng Đen")

    def test_full_travel_plan_output_schema_has_zero_bare_objects(self):
        schema = FullTravelPlanOutput.model_json_schema()
        bare_nodes = []

        def _walk(node, path="$"):
            if isinstance(node, dict):
                if node.get("type") == "object" and not node.get("properties") and not node.get("anyOf"):
                    bare_nodes.append(path)
                for k, v in node.items():
                    _walk(v, f"{path}.{k}")
            elif isinstance(node, list):
                for i, v in enumerate(node):
                    _walk(v, f"{path}[{i}]")

        _walk(schema)
        self.assertEqual(bare_nodes, [])

    def test_travel_planning_state_preserves_leg_hotels(self):
        self.assertIn("leg_hotels", TravelPlanningState.__annotations__)
        lam_dong = TinhThanh.objects.create(
            tenTinhThanh="Tỉnh Lâm Đồng",
            viDo=Decimal("11.9404"),
            kinhDo=Decimal("108.4583"),
        )
        DiaDiem.objects.create(
            tenDiaDiem="Khách sạn Đà Lạt Center",
            loaiDiaDiem="khach_san",
            maTinhThanh=lam_dong,
            diaChi="Phường 1, Đà Lạt, Tỉnh Lâm Đồng",
            viDo=Decimal("11.9404"),
            kinhDo=Decimal("108.4583"),
            trangThai="active",
        )
        acc = AccommodationAgent()
        state = {
            "legs": [
                {"from": "Biên Hòa, Đồng Nai", "to": "Đà Lạt"},
                {"from": "Đà Lạt", "to": "Măng Đen"},
            ]
        }
        asyncio.run(acc._populate_leg_hotels(state))
        leg_hotels = state.get("leg_hotels") or {}
        self.assertIn("Đà Lạt", leg_hotels)
        self.assertIn("Măng Đen", leg_hotels)
        self.assertTrue(any("Đà Lạt" in h["name"] for h in leg_hotels["Đà Lạt"]))
        self.assertTrue(any("Măng Đen" in h["name"] for h in leg_hotels["Măng Đen"]))

    def test_activities_filters_nfd_hotel_and_planning_deduplicates_pois(self):
        DiaDiem.objects.create(
            tenDiaDiem="Kha\u0301ch sa\u0323n Hoàn Vũ Vũng Tàu",  # NFD decomposed "Khách sạn"
            loaiDiaDiem="dia_danh",
            maTinhThanh=self.hcm,
            diaChi="Vũng Tàu, Thành phố Hồ Chí Minh",
            viDo=Decimal("10.3300"),
            kinhDo=Decimal("107.0850"),
            trangThai="active",
        )
        act = ActivitiesAgent()
        resolved = asyncio.run(act._resolve_destination_province("Vũng Tàu"))
        vt_spots = asyncio.run(act._query_fallback_activities_from_db("Vũng Tàu", resolved))
        names = [s["name"] for s in vt_spots]
        self.assertFalse(any("Hoàn Vũ" in n for n in names))

        agent = PlanningAgent()
        dup_item = {
            "time_start": "09:30",
            "time_end": "11:00",
            "place_id": "26886",
            "activity_name": "Nhà thờ Đức Mẹ Măng Đen",
            "cost": 0,
            "transport_to_next": {"mode": "Xe máy", "duration_mins": 10, "distance_km": 2.0},
            "local_hint": "Tham quan Nhà thờ Đức Mẹ Măng Đen",
            "plan_b_fallback": {"place_id": None, "name": "Quán cà phê", "reason": "Trời mưa"},
            "_coordinates": [14.59, 108.28],
        }
        days = [
            {"day": 1, "date": "2026-12-24", "theme": "N1", "timeline": [dict(dup_item)]},
            {"day": 2, "date": "2026-12-25", "theme": "N2", "timeline": [dict(dup_item), dict(dup_item)]},
        ]
        out_days = agent._optimize_spatial_daily_itinerary(days, {"days": 2})
        all_ids = [it["place_id"] for d in out_days for it in d["timeline"]]
        self.assertEqual(all_ids.count("26886"), 1)
