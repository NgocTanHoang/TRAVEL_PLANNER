from __future__ import annotations

import asyncio

from django.test import TestCase

from agents.travel_agents.budget_agent import BudgetAgent
from agents.travel_agents.planning_agent import PlanningAgent
from services.itinerary_validator import (
    STATUS_ERROR,
    STATUS_UNKNOWN,
    STATUS_WARNING,
    ItineraryValidator,
)
from services.poi_eligibility import (
    assess_poi_eligibility,
    filter_eligible_activities,
    filter_eligible_restaurants,
    score_candidate_for_weather,
)
from services.pricing_config import (
    format_vnd,
    normalize_distance_source,
    normalize_price_source,
    to_vnd_int,
    to_vnd_int_or_none,
)
from tools.budget_tools import BudgetTools
from tools.weather_tools import build_day_weather_entry


class ThesisUpgradesTests(TestCase):
    def test_time_overlap_datanla_vs_dinner_is_detected_and_repaired_respecting_locks(self):
        validator = ItineraryValidator()
        days = [
            {
                "day": 1,
                "date": "2026-12-20",
                "theme": "Đà Lạt",
                "timeline": [
                    {
                        "time_start": "16:30",
                        "time_end": "18:30",
                        "place_id": "101",
                        "activity_name": "Thác Datanla",
                        "transport_to_next": {"mode": "Taxi", "duration_mins": 15, "distance_km": 5.0},
                    },
                    {
                        "time_start": "18:00",
                        "time_end": "19:30",
                        "place_id": "102",
                        "activity_name": "Nhà hàng Cơm Niêu",
                        "slot_type": "meal",
                    },
                ],
            }
        ]
        report = validator.validate_and_repair(days, auto_repair=True)
        codes = [f["code"] for f in report["findings"]]
        self.assertIn("TIME_OVERLAP", codes)
        repaired_tl = report["repaired_itinerary"][0]["timeline"]
        self.assertEqual(repaired_tl[1]["time_start"], "18:45")

        # Locked item must NOT be shifted or dropped
        days_locked = [
            {
                "day": 1,
                "date": "2026-12-20",
                "timeline": [
                    {"time_start": "16:30", "time_end": "18:30", "place_id": "101", "activity_name": "Thác Datanla"},
                    {"time_start": "18:00", "time_end": "19:30", "place_id": "102", "activity_name": "Bữa tối đã đặt", "user_locked": True},
                ],
            }
        ]
        locked_report = validator.validate_and_repair(days_locked, auto_repair=True)
        self.assertEqual(locked_report["status"], STATUS_ERROR)
        self.assertEqual(locked_report["repaired_itinerary"][0]["timeline"][1]["time_start"], "18:00")

    def test_short_15_min_museum_visit_is_flagged_and_extended(self):
        validator = ItineraryValidator()
        days = [
            {
                "day": 1,
                "date": "2026-12-20",
                "timeline": [
                    {
                        "time_start": "09:00",
                        "time_end": "09:15",
                        "place_id": "201",
                        "activity_name": "Bảo tàng Chứng tích Chiến tranh",
                    }
                ],
            }
        ]
        report = validator.validate_and_repair(days, auto_repair=True)
        short_findings = [f for f in report["findings"] if f["code"] == "VISIT_DURATION_TOO_SHORT"]
        self.assertEqual(len(short_findings), 1)
        self.assertTrue(short_findings[0]["auto_repaired"])
        self.assertEqual(report["repaired_itinerary"][0]["timeline"][0]["time_end"], "10:00")

    def test_showroom_and_delivery_only_excluded_and_bakery_avoided_for_main_meal(self):
        activities = [
            {"name": "Showroom Ô tô Toyota Đà Nẵng", "category": "dia_danh"},
            {"name": "Bảo tàng Điêu khắc Chăm", "category": "dia_danh"},
        ]
        filtered_acts = filter_eligible_activities(activities)
        self.assertEqual(len(filtered_acts), 1)
        self.assertEqual(filtered_acts[0]["name"], "Bảo tàng Điêu khắc Chăm")

        restaurants = [
            {"name": "Bếp Cloud Kitchen - Delivery Only", "description": "Chỉ giao hàng online", "category": "nha_hang"},
            {"name": "Tiệm Bánh Kem Hưng Phát", "description": "Bánh kem sinh nhật", "category": "nha_hang"},
            {"name": "Nhà hàng Hải Sản Bé Mặn", "description": "Hải sản tươi sống dùng tại chỗ", "category": "nha_hang"},
        ]
        filtered_lunch = filter_eligible_restaurants(restaurants, meal_slot="lunch")
        self.assertEqual([r["name"] for r in filtered_lunch], ["Nhà hàng Hải Sản Bé Mặn"])

    def test_parent_child_complex_split_ba_na_hills_golden_bridge_is_consolidated(self):
        validator = ItineraryValidator()
        days = [
            {
                "day": 1,
                "date": "2026-12-20",
                "timeline": [
                    {"time_start": "08:30", "time_end": "13:30", "place_id": "301", "activity_name": "Sun World Bà Nà Hills"}
                ],
            },
            {
                "day": 2,
                "date": "2026-12-21",
                "timeline": [
                    {"time_start": "09:00", "time_end": "10:30", "place_id": "302", "activity_name": "Cầu Vàng (Golden Bridge)"},
                    {"time_start": "11:00", "time_end": "12:30", "place_id": "303", "activity_name": "Biển Mỹ Khê"},
                ],
            },
        ]
        report = validator.validate_and_repair(days, auto_repair=True)
        split_findings = [f for f in report["findings"] if f["code"] == "COMPLEX_SPLIT_ACROSS_DAYS"]
        self.assertEqual(len(split_findings), 1)
        self.assertTrue(split_findings[0]["auto_repaired"])
        day1_names = [it["activity_name"] for it in report["repaired_itinerary"][0]["timeline"]]
        day2_names = [it["activity_name"] for it in report["repaired_itinerary"][1]["timeline"]]
        self.assertIn("Cầu Vàng (Golden Bridge)", day1_names)
        self.assertNotIn("Cầu Vàng (Golden Bridge)", day2_names)

    def test_unknown_metadata_and_unknown_price_never_fabricated_as_verified_free(self):
        elig = assess_poi_eligibility({"name": "Hồ Xuân Hương", "category": "dia_danh"})
        self.assertEqual(elig["child_friendly"], "unknown")
        self.assertEqual(elig["pet_friendly"], "unknown")
        self.assertEqual(elig["opening_hours_status"], "unknown")

        agent = BudgetAgent()
        state = {
            "days": 2,
            "travelers": 2,
            "travel_style": "standard",
            "transport_cost": 400_000,
            "accommodation_cost": 1_200_000,
            "budget_limit": 4_000_000,
            "activities": [
                {"name": "Công viên Bãi Trước", "price_per_person": 0, "price_status": "verified_free", "price_source": "verified"},
                {"name": "Hồ Mây Park", "price_per_person": None, "price_status": "unknown", "price_source": "unknown", "source": "database"},
            ],
        }
        out = asyncio.run(agent.execute(state))
        budget = out["budget"]
        self.assertEqual(budget["unknown_cost_items"], ["Hồ Mây Park"])
        self.assertEqual(budget["remaining_budget"], 4_000_000 - budget["total_cost"])
        self.assertIn("verified_cost", budget)
        self.assertIn("estimated_cost", budget)
        self.assertIn(budget["budget_confidence"], {"low", "medium", "high"})

        bt = BudgetTools().calculate_total_budget(
            transport_cost=500_000,
            accommodation_cost=1_000_000,
            dining_cost=800_000,
            activities_cost=200_000,
            days=2,
            travelers=2,
            is_actual_accommodation_price=True,
            budget_limit=3_000_000,
            verified_cost=1_200_000,
            unknown_cost_items=["Điểm X"],
        )
        self.assertEqual(bt["remaining_budget"], 500_000)
        self.assertEqual(bt["verified_cost"], 1_200_000)
        self.assertEqual(bt["estimated_cost"], 1_300_000)
        self.assertEqual(bt["unknown_cost_items"], ["Điểm X"])

    def test_rainy_day_ranking_prefers_indoor_and_light_rain_does_not_ban_outdoor(self):
        heavy_rain = build_day_weather_entry(
            date_str="2026-12-20",
            temp_min_c=23.0,
            temp_max_c=27.0,
            humidity_pct=92,
            rain_probability_pct=85,
            precipitation_mm=18.0,
            wind_speed_kmh=25.0,
            weather_code=65,
        )
        light_rain = build_day_weather_entry(
            date_str="2026-12-21",
            temp_min_c=24.0,
            temp_max_c=29.0,
            humidity_pct=78,
            rain_probability_pct=40,
            precipitation_mm=1.2,
            wind_speed_kmh=10.0,
            weather_code=51,
        )
        self.assertEqual(heavy_rain["rain_severity"], "heavy")
        self.assertEqual(light_rain["rain_severity"], "light")
        self.assertTrue(light_rain["is_ideal"])

        beach = {"name": "Bãi biển Mỹ Khê", "category": "dia_danh", "rating": 4.5}
        museum = {"name": "Bảo tàng Đà Nẵng", "category": "dia_danh", "rating": 4.2}

        ranked = PlanningAgent().rank_candidates_for_day_weather([beach, museum], heavy_rain)
        self.assertEqual(ranked[0]["name"], "Bảo tàng Đà Nẵng")

        light_adj = score_candidate_for_weather(beach, light_rain)
        self.assertGreater(light_adj["adjustment"], -0.15)

    def test_integer_vnd_formatting_and_canonical_provenance_and_buffers(self):
        self.assertEqual(to_vnd_int("16490080.495996389"), 16_490_080)
        self.assertIsNone(to_vnd_int_or_none(None))
        self.assertEqual(format_vnd(16490080.495996389), "16.490.080 ₫")
        self.assertEqual(format_vnd(None), "Chưa rõ giá")

        self.assertEqual(normalize_price_source("database"), "verified")
        self.assertEqual(normalize_price_source("serpapi"), "live")
        self.assertEqual(normalize_price_source("fallback"), "estimated")
        self.assertEqual(normalize_price_source(None), "unknown")

        self.assertEqual(normalize_distance_source("osrm"), "road_api")
        self.assertEqual(normalize_distance_source("haversine_estimate"), "haversine_estimated")

        validator = ItineraryValidator()
        days = [
            {
                "day": 1,
                "date": "2026-12-20",
                "timeline": [
                    {"time_start": "15:00", "time_end": "17:00", "place_id": "401", "activity_name": "Bảo tàng Mỹ thuật"}
                ],
            }
        ]
        report = validator.validate_and_repair(
            days,
            trip_context={
                "hotel_check_in_time": "11:00",
                "departure_time": "17:30",
                "departure_mode": "flight",
            },
        )
        codes = {f["code"]: f["severity"] for f in report["findings"]}
        self.assertEqual(codes.get("UNREALISTIC_HOTEL_TIME"), STATUS_WARNING)
        self.assertEqual(codes.get("INSUFFICIENT_DEPARTURE_BUFFER"), STATUS_ERROR)
        self.assertEqual(codes.get("OPENING_HOURS_UNKNOWN"), STATUS_UNKNOWN)

    def test_duration_caps_time_of_day_copy_and_generic_restaurant_replacement(self):
        validator = ItineraryValidator()
        days = [
            {
                "day": 1,
                "date": "2026-12-20",
                "timeline": [
                    {
                        "time_start": "08:30",
                        "time_end": "14:28",
                        "place_id": "501",
                        "activity_name": "Nhà hàng Hải Sản Bé Mặn",
                        "slot_type": "meal",
                    },
                    {
                        "time_start": "14:30",
                        "time_end": "18:35",
                        "place_id": "502",
                        "activity_name": "An Nhàn - Exquisite Cultural Gallery & Coffee",
                    },
                ],
            }
        ]
        report = validator.validate_and_repair(days, auto_repair=True)
        too_long = [f for f in report["findings"] if f["code"] == "VISIT_DURATION_TOO_LONG"]
        self.assertEqual(len(too_long), 2)
        tl = report["repaired_itinerary"][0]["timeline"]
        self.assertEqual(tl[0]["time_end"], "09:30")
        self.assertEqual(tl[1]["time_end"], "15:30")

        pa = PlanningAgent()
        sanitized = pa._sanitize_time_of_day_hint(
            "Bắt đầu ngày mới với hành trình khám phá Gallery",
            "14:30",
            "Gallery",
        )
        self.assertNotIn("Bắt đầu ngày mới", sanitized)
        self.assertIn("buổi chiều", sanitized)

        from agents.state import FullTravelPlanOutput
        plan = FullTravelPlanOutput.model_validate({
            "trip_overview": {"total_distance_km": 10.0, "total_estimated_cost": 1000000, "fitness_level_required": "Moderate"},
            "daily_itinerary": [{
                "day": 1,
                "date": "2026-12-20",
                "theme": "Đà Nẵng",
                "route_flow": [],
                "timeline": [{
                    "time_start": "12:00",
                    "time_end": "13:00",
                    "place_id": "fallback_rest",
                    "activity_name": "Nhà hàng địa phương Thành phố Đà Nẵng, Việt Nam",
                    "cost": 150000,
                    "transport_to_next": {"mode": "Taxi", "duration_mins": 10, "distance_km": 2.0},
                    "local_hint": "Bắt đầu ngày mới với bữa sáng",
                    "plan_b_fallback": {"place_id": None, "name": "Quán ăn gần đó", "reason": "Dự phòng"},
                }],
            }],
            "budget_analytics": {
                "accommodation_total": 0,
                "transportation_total": 0,
                "food_total": 500000,
                "activities_total": 0,
                "emergency_buffer": 50000,
            },
            "packing_checklist": {"documents": ["CCCD"], "clothing": ["Áo nhẹ"], "medical": ["Thuốc"]},
        })
        processed = pa._post_process_structured_output(
            plan,
            {
                "destination": "Đà Nẵng",
                "restaurants": [
                    {"maDiaDiem": 888, "name": "Quán Bà Mua", "address": "19 Trần Bình Trọng, Đà Nẵng", "category": "nha_hang"}
                ],
                "activities": [],
            },
        )
        self.assertEqual(processed.daily_itinerary[0].timeline[0].activity_name, "Quán Bà Mua")
        self.assertEqual(processed.daily_itinerary[0].timeline[0].place_id, "888")
        self.assertNotIn("Bắt đầu ngày mới", processed.daily_itinerary[0].timeline[0].local_hint)
