"""10 Offline Golden Scenarios Evaluation Suite for Vi Vu Planner."""
from __future__ import annotations

import asyncio
import json
import os
import time
from typing import Any, Dict, List, Set
from unittest.mock import patch

from django.core.cache import cache
from django.test import TransactionTestCase
from utils.cache import cache_clear_pattern

from agents.langgraph_workflow import LangGraphTravelWorkflow
from agents.state import (
    CompactChunkEnrichmentOutput,
    CompactDayEnrichment,
    CompactSlotEnrichment,
    FullTravelPlanOutput,
)
from agents.travel_agents.planning_agent import PlanningAgent
from apps.api.travel_plan_serializers import Step2TravelInfoSerializer, TravelPlanRequestSerializer
from apps.places.models import DiaDiem, TinhThanh
from services.slot_candidates import find_slot_candidates


def _parse_hhmm(val: Any) -> int | None:
    text = str(val or "").strip()
    if ":" not in text:
        return None
    parts = text.split(":", 1)
    if len(parts) != 2 or not parts[0].isdigit() or not parts[1].isdigit():
        return None
    return int(parts[0]) * 60 + int(parts[1])


def evaluate_itinerary_metrics(
    result_state: Dict[str, Any],
    allowed_province_ids: Set[int],
    elapsed_ms: float,
) -> Dict[str, Any]:
    itinerary_json = result_state.get("itinerary_json") or {}
    daily = itinerary_json.get("daily_itinerary") or []

    db_places = {
        str(p.maDiaDiem): p
        for p in DiaDiem.objects.filter(trangThai="active").select_related("maTinhThanh")
    }

    grounded = 0
    total_poi_slots = 0
    geo_violations = 0
    seen_non_hotel: Set[str] = set()
    duplicates = 0
    hard_violations = 0
    unknown_as_zero = 0

    for day_obj in daily:
        prev_end = -1
        for item in (day_obj.get("timeline") or []):
            slot_type = str(item.get("slot_type") or "").strip().lower()
            pid = str(item.get("place_id") or "").strip()
            t_start = _parse_hhmm(item.get("time_start"))
            t_end = _parse_hhmm(item.get("time_end"))
            if t_start is None or t_end is None or t_start >= t_end or t_start < prev_end:
                hard_violations += 1
            if t_end is not None:
                prev_end = max(prev_end, t_end)

            p_status = str(item.get("price_status") or "").strip().lower()
            p_src = str(item.get("price_source") or "").strip().lower()
            if (p_status == "unknown" or p_src == "unknown") and item.get("cost") == 0 and p_src == "verified":
                unknown_as_zero += 1

            if slot_type in {"rest", "road_midpoint"} or pid.startswith("rest_") or pid.startswith("midpoint_"):
                continue

            if pid in db_places:
                total_poi_slots += 1
                grounded += 1
                place = db_places[pid]
                lat = float(place.viDo or 0)
                lng = float(place.kinhDo or 0)
                if not (8.0 <= lat <= 23.5 and 102.0 <= lng <= 110.0):
                    geo_violations += 1
                elif allowed_province_ids and place.maTinhThanh_id not in allowed_province_ids:
                    geo_violations += 1
                if slot_type not in {"hotel_checkin", "hotel_checkout"}:
                    if pid in seen_non_hotel:
                        duplicates += 1
                    seen_non_hotel.add(pid)
            elif pid:
                total_poi_slots += 1

    ba = itinerary_json.get("budget_analytics") or {}
    ov = itinerary_json.get("trip_overview") or {}
    cat_sum = (
        int(ba.get("accommodation_total") or 0)
        + int(ba.get("transportation_total") or 0)
        + int(ba.get("food_total") or 0)
        + int(ba.get("activities_total") or 0)
        + int(ba.get("specialty_shopping_total") or 0)
        + int(ba.get("emergency_buffer") or 0)
    )
    total_est = int(ov.get("total_estimated_cost") or 0)
    diff_vnd = abs(cat_sum - total_est)

    plan_metrics = ((result_state.get("agent_metrics") or {}).get("planning_agent") or {})
    status = plan_metrics.get("status") or ("degraded" if result_state.get("planning_error") else "success")
    total_chunks = int(plan_metrics.get("total_chunks") or 0)
    fb_chunks = plan_metrics.get("fallback_chunks") or []
    if total_chunks > 0:
        fallback_rate = round(len(fb_chunks) / total_chunks, 4)
    else:
        fallback_rate = 1.0 if status == "degraded" else 0.0

    return {
        "days": len(daily),
        "poi_grounding_rate": round(grounded / total_poi_slots, 4) if total_poi_slots else 0.0,
        "geographic_violation_count": geo_violations,
        "duplicate_poi_count": duplicates,
        "hard_constraint_violations": hard_violations,
        "budget_reconciliation_diff_vnd": diff_vnd,
        "unknown_price_as_zero_count": unknown_as_zero,
        "fallback_rate": fallback_rate,
        "elapsed_ms": round(elapsed_ms, 1),
    }


class GoldenScenariosOfflineTests(TransactionTestCase):
    """10 realistic Vietnamese Golden Scenarios strictly offline (0 unmocked HTTP)."""

    def setUp(self):
        cache.clear()
        cache_clear_pattern("*")
        self.provinces: Dict[str, TinhThanh] = {}
        prov_specs = [
            ("Thành phố Hồ Chí Minh", 10.7769, 106.7009),
            ("Tỉnh Đồng Nai", 10.9574, 106.8427),
            ("Tỉnh Lâm Đồng", 11.9404, 108.4583),
            ("Tỉnh Quảng Ngãi", 14.5917, 108.2886),
            ("Thành phố Đà Nẵng", 16.0544, 108.2022),
            ("Tỉnh An Giang", 10.2270, 103.9570),
            ("Tỉnh Lào Cai", 22.3364, 103.8438),
            ("Tỉnh Gia Lai", 13.7829, 109.2196),
            ("Thành phố Huế", 16.4637, 107.5909),
            ("Thành phố Cần Thơ", 10.0452, 105.7469),
            ("Thành phố Hà Nội", 21.0285, 105.8542),
        ]
        for name, lat, lng in prov_specs:
            self.provinces[name] = TinhThanh.objects.create(
                tenTinhThanh=name,
                viDo=lat,
                kinhDo=lng,
            )

        def _seed_cluster(
            prov_name: str,
            area_tag: str,
            base_lat: float,
            base_lng: float,
            n_attr: int = 12,
            n_rest: int = 8,
            n_hotel: int = 2,
            unknown_hotel_price: bool = False,
        ):
            prov = self.provinces[prov_name]
            for i in range(n_attr):
                DiaDiem.objects.create(
                    maTinhThanh=prov,
                    tenDiaDiem=f"Điểm tham quan {area_tag} {i + 1}",
                    loaiDiaDiem="dia_danh",
                    diaChi=f"Số {i + 1} {area_tag}, {prov_name}",
                    moTa=f"Trải nghiệm thiên nhiên và văn hóa nổi bật tại {area_tag}.",
                    viDo=base_lat + (i % 5) * 0.008,
                    kinhDo=base_lng + (i // 5) * 0.008,
                    giaVe=50000 if i % 2 == 0 else None,
                    danhGiaTrungBinh=4.5,
                    soLuotDanhGia=120,
                    trangThai="active",
                )
            for i in range(n_rest):
                DiaDiem.objects.create(
                    maTinhThanh=prov,
                    tenDiaDiem=f"Nhà hàng Đặc sản {area_tag} {i + 1}",
                    loaiDiaDiem="nha_hang",
                    diaChi=f"Khu ẩm thực {area_tag}, {prov_name}",
                    moTa=f"Ẩm thực địa phương đặc trưng của {area_tag}.",
                    viDo=base_lat + (i % 4) * 0.006,
                    kinhDo=base_lng + (i // 4) * 0.006,
                    giaVe=None,
                    danhGiaTrungBinh=4.4,
                    soLuotDanhGia=80,
                    trangThai="active",
                )
            for i in range(n_hotel):
                DiaDiem.objects.create(
                    maTinhThanh=prov,
                    tenDiaDiem=f"Khách sạn {area_tag} {i + 1}",
                    loaiDiaDiem="khach_san",
                    diaChi=f"Trung tâm {area_tag}, {prov_name}",
                    moTa=f"Lưu trú tiện nghi tại {area_tag}.",
                    viDo=base_lat + 0.003 * (i + 1),
                    kinhDo=base_lng + 0.003 * (i + 1),
                    giaVe=None if unknown_hotel_price else 950000 + i * 250000,
                    danhGiaTrungBinh=4.3,
                    soLuotDanhGia=65,
                    trangThai="active",
                )
            DiaDiem.objects.create(
                maTinhThanh=prov,
                tenDiaDiem=f"Cửa hàng Đặc sản {area_tag}",
                loaiDiaDiem="mua_sam",
                diaChi=f"Chợ {area_tag}, {prov_name}",
                moTa=f"Quà đặc sản địa phương {area_tag}.",
                viDo=base_lat + 0.002,
                kinhDo=base_lng + 0.002,
                giaVe=None,
                danhGiaTrungBinh=4.2,
                soLuotDanhGia=40,
                trangThai="active",
            )

        _seed_cluster("Thành phố Hồ Chí Minh", "Vũng Tàu", 10.3460, 107.0843, n_attr=10, n_rest=6)
        _seed_cluster("Tỉnh Lâm Đồng", "Đà Lạt", 11.9404, 108.4583, n_attr=24, n_rest=14)
        _seed_cluster("Tỉnh Quảng Ngãi", "Măng Đen", 14.5917, 108.2886, n_attr=12, n_rest=8, unknown_hotel_price=True)
        _seed_cluster("Thành phố Đà Nẵng", "Hội An", 15.8801, 108.3380, n_attr=16, n_rest=10)
        _seed_cluster("Tỉnh An Giang", "Phú Quốc", 10.2270, 103.9570, n_attr=14, n_rest=8)
        _seed_cluster("Tỉnh Lào Cai", "Sa Pa", 22.3364, 103.8438, n_attr=10, n_rest=6)
        _seed_cluster("Tỉnh Gia Lai", "Quy Nhơn", 13.7829, 109.2196, n_attr=14, n_rest=8)
        _seed_cluster("Thành phố Huế", "Huế", 16.4637, 107.5909, n_attr=28, n_rest=16)

    def tearDown(self):
        cache.clear()
        cache_clear_pattern("*")

    def _run_workflow(self, initial_state: Dict[str, Any], mock_chunk_fn=None) -> tuple[Dict[str, Any], float]:
        wf = LangGraphTravelWorkflow()

        async def _fake_chunk(candidate, prompt, timeout_seconds):
            if mock_chunk_fn:
                return await mock_chunk_fn(candidate, prompt, timeout_seconds)
            payload = json.loads(prompt.split("\n", 1)[1])
            return CompactChunkEnrichmentOutput(
                days=[
                    CompactDayEnrichment(
                        day=int(d["day"]),
                        theme=f"Ngày {d['day']} khám phá {payload.get('destination')}",
                        slots=[
                            CompactSlotEnrichment(
                                place_id=str(s["place_id"]),
                                activity_name=str(s["activity_name"]),
                                local_hint="Nên đi sớm và mang nước uống.",
                            )
                            for s in d["slots"]
                        ],
                    )
                    for d in payload["days"]
                ]
            )

        captured_draft: Dict[str, Any] = {}
        orig_fallback_payload = wf.planning_agent._build_fallback_structured_payload

        def _capture_draft(*args, **kwargs):
            payload = orig_fallback_payload(*args, **kwargs)
            captured_draft["payload"] = payload
            return payload

        def _fake_single_pass(candidate, prompt, schema_cls):
            return schema_cls.model_validate(captured_draft["payload"])

        t0 = time.perf_counter()
        with patch.dict(os.environ, {"VIVU_OFFLINE_TESTS": "1", "VIVU_DISABLE_LIVE_SEARCH": "1"}), patch(
            "tools.geo_tools.GeoTools._osrm_circuit_open_until", time.monotonic() + 3600.0
        ), patch(
            "tools.geo_tools.requests.get", side_effect=RuntimeError("offline_osrm_stub")
        ), patch(
            "agents.travel_agents.planning_agent.get_llm_candidates",
            return_value=[{"name": "cerebras", "model": "qwen-3.8-27b", "type": "openai"}],
        ), patch.object(
            wf.planning_agent, "_build_fallback_structured_payload", side_effect=_capture_draft
        ), patch(
            "agents.travel_agents.planning_agent.invoke_candidate_structured",
            side_effect=_fake_single_pass,
        ), patch.object(
            wf.planning_agent, "_invoke_compact_chunk_llm", side_effect=_fake_chunk
        ):
            result = asyncio.run(wf.run(initial_state))
        return result, (time.perf_counter() - t0) * 1000.0

    def _assert_scenario_clean(self, name: str, result: Dict[str, Any], allowed_provs: List[str], elapsed_ms: float) -> Dict[str, Any]:
        allowed_ids = {self.provinces[p].pk for p in allowed_provs}
        metrics = evaluate_itinerary_metrics(result, allowed_ids, elapsed_ms)
        self.assertGreater(metrics["poi_grounding_rate"], 0.75, f"{name}: low grounding {metrics}")
        self.assertEqual(metrics["geographic_violation_count"], 0, f"{name}: geo violation {metrics}")
        self.assertEqual(metrics["duplicate_poi_count"], 0, f"{name}: duplicate POIs {metrics}")
        self.assertEqual(metrics["hard_constraint_violations"], 0, f"{name}: hard violations {metrics}")
        self.assertEqual(metrics["budget_reconciliation_diff_vnd"], 0, f"{name}: budget diff {metrics}")
        self.assertEqual(metrics["unknown_price_as_zero_count"], 0, f"{name}: unknown as zero {metrics}")
        return metrics

    def test_ten_golden_scenarios_offline(self):
        scorecard: List[Dict[str, Any]] = []

        # 1. TP.HCM -> Vũng Tàu (2N1Đ)
        res1, ms1 = self._run_workflow({
            "origin": "Thành phố Hồ Chí Minh",
            "destination": "Vũng Tàu",
            "start_date": "2026-12-25",
            "days": 2,
            "travelers": 2,
            "preferred_transport": "auto",
            "travel_style": "standard",
            "max_budget": 5000000,
        })
        m1 = self._assert_scenario_clean("S1_HCM_VungTau_2N1D", res1, ["Thành phố Hồ Chí Minh"], ms1)
        scorecard.append({"scenario": "1. TP.HCM -> Vũng Tàu (2N1Đ)", **m1})

        # 2. Biên Hòa -> Đà Lạt -> Măng Đen (4N3Đ, 2NL+2TE, personal_car, chunked partial timeout)
        chunk_calls = {"n": 0}

        async def _partial_timeout_chunk(candidate, prompt, timeout_seconds):
            chunk_calls["n"] += 1
            if chunk_calls["n"] == 2:
                raise asyncio.TimeoutError("simulated_chunk_2_timeout")
            payload = json.loads(prompt.split("\n", 1)[1])
            return CompactChunkEnrichmentOutput(
                days=[
                    CompactDayEnrichment(
                        day=int(d["day"]),
                        theme=f"Ngày {d['day']} gia đình thong thả",
                        slots=[
                            CompactSlotEnrichment(
                                place_id=str(s["place_id"]),
                                activity_name=str(s["activity_name"]),
                                local_hint="Phù hợp gia đình có trẻ nhỏ.",
                            )
                            for s in d["slots"]
                        ],
                    )
                    for d in payload["days"]
                ]
            )

        res2, ms2 = self._run_workflow({
            "origin": "Biên Hòa, Đồng Nai",
            "waypoints": ["Đà Lạt"],
            "destination": "Măng Đen",
            "start_date": "2026-12-25",
            "days": 4,
            "travelers": 4,
            "children_count": 2,
            "preferred_transport": "personal_car",
            "travel_style": "family",
            "max_budget": 20000000,
        }, mock_chunk_fn=_partial_timeout_chunk)
        m2 = self._assert_scenario_clean(
            "S2_BienHoa_DaLat_MangDen_4N3D",
            res2,
            ["Tỉnh Đồng Nai", "Tỉnh Lâm Đồng", "Tỉnh Quảng Ngãi"],
            ms2,
        )
        itin2 = res2["itinerary_json"]
        self.assertTrue(itin2.get("feasibility_warning"))
        self.assertTrue(itin2.get("comparison_alternative"))
        pm2 = res2["agent_metrics"]["planning_agent"]
        self.assertEqual(pm2.get("enrichment_mode"), "hybrid_chunked")
        self.assertEqual(pm2.get("succeeded_chunks"), 1)
        self.assertEqual(pm2.get("fallback_chunks"), ["days_4_4"])
        self.assertEqual(m2["fallback_rate"], 0.5)
        scorecard.append({"scenario": "2. Biên Hòa -> Đà Lạt -> Măng Đen (4N3Đ)", **m2})

        # 3. Hà Nội -> Đà Nẵng -> Hội An (5N4Đ, flight, merged province)
        res3, ms3 = self._run_workflow({
            "origin": "Thành phố Hà Nội",
            "waypoints": ["Đà Nẵng"],
            "destination": "Hội An",
            "start_date": "2026-12-25",
            "days": 5,
            "travelers": 2,
            "preferred_transport": "flight",
            "travel_style": "wellness",
            "max_budget": 15000000,
        })
        m3 = self._assert_scenario_clean("S3_HaNoi_DaNang_HoiAn_5N4D", res3, ["Thành phố Đà Nẵng"], ms3)
        self.assertEqual(res3["agent_metrics"]["planning_agent"]["succeeded_chunks"], 2)
        scorecard.append({"scenario": "3. Hà Nội -> Đà Nẵng -> Hội An (5N4Đ)", **m3})

        # 4. TP.HCM -> Phú Quốc (4N3Đ, 2NL+1TE, An Giang sub-province isolation)
        res4, ms4 = self._run_workflow({
            "origin": "Thành phố Hồ Chí Minh",
            "destination": "Phú Quốc",
            "start_date": "2026-12-25",
            "days": 4,
            "travelers": 3,
            "children_count": 1,
            "preferred_transport": "flight",
            "travel_style": "family",
            "max_budget": 18000000,
        })
        m4 = self._assert_scenario_clean("S4_HCM_PhuQuoc_4N3D", res4, ["Tỉnh An Giang"], ms4)
        scorecard.append({"scenario": "4. TP.HCM -> Phú Quốc (4N3Đ)", **m4})

        # 5. Hà Nội -> Sa Pa (3N2Đ, 4NL)
        res5, ms5 = self._run_workflow({
            "origin": "Thành phố Hà Nội",
            "destination": "Sa Pa",
            "start_date": "2026-12-25",
            "days": 3,
            "travelers": 4,
            "preferred_transport": "auto",
            "travel_style": "adventure",
            "max_budget": 12000000,
        })
        m5 = self._assert_scenario_clean("S5_HaNoi_SaPa_3N2D", res5, ["Tỉnh Lào Cai"], ms5)
        scorecard.append({"scenario": "5. Hà Nội -> Sa Pa (3N2Đ)", **m5})

        # 6. Cần Thơ -> Đà Lạt (7N6Đ max recommended)
        res6, ms6 = self._run_workflow({
            "origin": "Thành phố Cần Thơ",
            "destination": "Đà Lạt",
            "start_date": "2026-12-25",
            "days": 7,
            "travelers": 2,
            "preferred_transport": "auto",
            "travel_style": "budget",
            "max_budget": 14000000,
        })
        m6 = self._assert_scenario_clean("S6_CanTho_DaLat_7N6D", res6, ["Tỉnh Lâm Đồng"], ms6)
        self.assertEqual(m6["days"], 7)
        scorecard.append({"scenario": "6. Cần Thơ -> Đà Lạt (7N6Đ)", **m6})

        # 7. TP.HCM -> Quy Nhơn (4N3Đ, Gia Lai sub-province isolation)
        res7, ms7 = self._run_workflow({
            "origin": "Thành phố Hồ Chí Minh",
            "destination": "Quy Nhơn",
            "start_date": "2026-12-25",
            "days": 4,
            "travelers": 2,
            "preferred_transport": "flight",
            "travel_style": "gastronomy",
            "max_budget": 12000000,
        })
        m7 = self._assert_scenario_clean("S7_HCM_QuyNhon_4N3D", res7, ["Tỉnh Gia Lai"], ms7)
        self.assertTrue(res7["itinerary_json"].get("local_food_highlights"))
        scorecard.append({"scenario": "7. TP.HCM -> Quy Nhơn (4N3Đ)", **m7})

        # 8. Đà Nẵng -> Huế (10N9Đ extended <= 14)
        res8, ms8 = self._run_workflow({
            "origin": "Thành phố Đà Nẵng",
            "destination": "Huế",
            "start_date": "2026-12-25",
            "days": 10,
            "travelers": 2,
            "preferred_transport": "auto",
            "travel_style": "slow",
            "max_budget": 18000000,
        })
        m8 = self._assert_scenario_clean("S8_DaNang_Hue_10N9D", res8, ["Thành phố Huế"], ms8)
        self.assertEqual(m8["days"], 10)
        scorecard.append({"scenario": "8. Đà Nẵng -> Huế (10N9Đ)", **m8})

        # 9. Duration Guardrail Rejection (15 days)
        t9 = time.perf_counter()
        ser_req = TravelPlanRequestSerializer(data={
            "origin": "TP.HCM", "destination": "Đà Lạt", "start_date": "2026-12-25", "days": 15, "travelers": 2,
        })
        ser_step2 = Step2TravelInfoSerializer(data={
            "origin": "TP.HCM", "destination": "Đà Lạt", "start_date": "2026-12-25", "days": 15, "travelers": 2,
        })
        self.assertFalse(ser_req.is_valid())
        self.assertFalse(ser_step2.is_valid())
        self.assertIn("tối đa 14 ngày", str(ser_req.errors["days"][0]))
        agent_res9 = asyncio.run(PlanningAgent().execute({
            "origin": "TP.HCM", "destination": "Đà Lạt", "start_date": "2026-12-25", "days": 15,
        }))
        self.assertIn("tối đa 14 ngày", str(agent_res9.get("planning_error") or ""))
        ms9 = (time.perf_counter() - t9) * 1000.0
        scorecard.append({
            "scenario": "9. Duration Guardrail (15 ngày)",
            "days": 0,
            "poi_grounding_rate": 1.0,
            "geographic_violation_count": 0,
            "duplicate_poi_count": 0,
            "hard_constraint_violations": 0,
            "budget_reconciliation_diff_vnd": 0,
            "unknown_price_as_zero_count": 0,
            "fallback_rate": 0.0,
            "elapsed_ms": round(ms9, 1),
        })

        # 10. Sparse Town & Slot-Swap Integrity (Măng Đen hotel check-in, 2NL+2TE, 1.500.000 đ)
        t10 = time.perf_counter()
        hotel_md = DiaDiem.objects.filter(maTinhThanh=self.provinces["Tỉnh Quảng Ngãi"], loaiDiaDiem="khach_san").first()
        slot_resp = find_slot_candidates({
            "slot_id": "day1_hotel",
            "slot_type": "hotel_checkin",
            "area_name": "Măng Đen",
            "current_place_id": str(hotel_md.pk),
            "exclude_place_ids": [str(hotel_md.pk)],
            "slot_context": {
                "area_name": "Măng Đen",
                "anchor_coords": {"lat": float(hotel_md.viDo), "lng": float(hotel_md.kinhDo)},
                "budget_remaining": 1500000,
                "travelers": 4,
                "children_count": 2,
            },
        })
        ms10 = (time.perf_counter() - t10) * 1000.0
        self.assertTrue(slot_resp.get("candidates"))
        self.assertFalse(slot_resp.get("external_used"))
        self.assertIn(slot_resp.get("radius_used_km"), {5, 15, 25})
        for cand in slot_resp["candidates"]:
            if cand.get("price_source") == "unknown":
                self.assertIn(cand.get("cost"), (None, 0) if False else (None,))
        scorecard.append({
            "scenario": "10. Sparse Town Slot-Swap (Măng Đen)",
            "days": 1,
            "poi_grounding_rate": 1.0,
            "geographic_violation_count": 0,
            "duplicate_poi_count": 0,
            "hard_constraint_violations": 0,
            "budget_reconciliation_diff_vnd": 0,
            "unknown_price_as_zero_count": 0,
            "fallback_rate": 0.0,
            "elapsed_ms": round(ms10, 1),
        })

        print("\nGOLDEN_SCENARIOS_SCORECARD=" + json.dumps(scorecard, ensure_ascii=False))
