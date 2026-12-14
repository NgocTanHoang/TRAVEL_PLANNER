from __future__ import annotations

from unittest.mock import MagicMock, patch

from django.test import SimpleTestCase

from tools.amadeus_tools import AmadeusTools
from tools.budget_tools import BudgetTools
from tools.geo_tools import GeoTools
from tools.transport_tools import TransportTools
from tools.weather_tools import WeatherTools, build_day_weather_entry


class FreeTierAndParityTests(SimpleTestCase):
    def test_weather_tools_parses_open_meteo_and_flags_rain_advice(self):
        entry_rain = build_day_weather_entry(
            date_str="2026-12-20",
            temp_min_c=24.2,
            temp_max_c=29.8,
            humidity_pct=84,
            rain_probability_pct=70,
            wind_speed_kmh=18.5,
            weather_code=63,
        )
        self.assertFalse(entry_rain["is_ideal"])
        self.assertEqual(entry_rain["status"], "Thời tiết không lý tưởng")
        self.assertIn("trong nhà", entry_rain["advice"])

        sample_payload = {
            "current": {
                "temperature_2m": 28.4,
                "relative_humidity_2m": 76,
                "wind_speed_10m": 12.6,
                "weather_code": 1,
            },
            "daily": {
                "time": ["2026-12-20", "2026-12-21"],
                "weather_code": [1, 61],
                "temperature_2m_max": [30.0, 27.5],
                "temperature_2m_min": [24.0, 23.0],
                "precipitation_probability_max": [15, 65],
                "wind_speed_10m_max": [14.0, 20.0],
                "relative_humidity_2m_mean": [72, 85],
            },
        }
        mock_resp = MagicMock()
        mock_resp.raise_for_status.return_value = None
        mock_resp.json.return_value = sample_payload

        wt = WeatherTools()
        with patch("tools.weather_tools.requests.get", return_value=mock_resp) as mock_get:
            snap1 = wt.get_current_weather_snapshot(10.346, 107.084, start_date="2026-12-20", days=2)
            snap2 = wt.get_current_weather_snapshot(10.346, 107.084, start_date="2026-12-20", days=2)
            self.assertEqual(mock_get.call_count, 1)

        self.assertEqual(snap1["provider"], "open-meteo")
        self.assertEqual(len(snap1["daily_forecast"]), 2)
        self.assertTrue(snap1["daily_forecast"][0]["is_ideal"])
        self.assertFalse(snap2["daily_forecast"][1]["is_ideal"])

    def test_amadeus_disabled_by_default_even_with_keys(self):
        with patch.dict("os.environ", {"AMADEUS_API_KEY": "dummy", "AMADEUS_API_SECRET": "dummy"}, clear=False):
            amadeus = AmadeusTools()
            self.assertFalse(amadeus.is_available())

    def test_geo_distance_matrix_fallback_and_cache(self):
        geo = GeoTools()
        coords = [(10.346, 107.084), (10.335, 107.091)]
        with patch("tools.geo_tools.requests.get", side_effect=OSError("offline")):
            m1 = geo.calculate_distance_matrix(coords)
            m2 = geo.calculate_distance_matrix(coords)
        self.assertEqual(m1["source"], "haversine_estimate")
        self.assertEqual(len(m1["distances_km"]), 2)
        self.assertGreater(m1["distances_km"][0][1], 0)
        self.assertEqual(m1, m2)

    def test_transport_tools_vietnam_local_and_personal_car_fares(self):
        tt = TransportTools()
        self.assertEqual(tt.estimate_local_transport_cost(10, travelers=2)["cost_vnd"], 50_000)
        self.assertEqual(tt.estimate_local_transport_cost(10, travelers=3)["cost_vnd"], 150_000)
        self.assertEqual(tt.estimate_local_transport_cost(10, travelers=6)["cost_vnd"], 120_000)
        self.assertEqual(
            tt.estimate_local_transport_cost(10, travelers=3, transport_mode="car")["cost_vnd"],
            25_000,
        )

        intercity = tt.estimate_intercity_personal_car_cost(100.0, round_trip=True)
        self.assertEqual(intercity["fuel_cost_vnd"], 500_000)
        self.assertEqual(intercity["toll_cost_vnd"], 300_000)
        self.assertEqual(intercity["cost_vnd"], 800_000)

    def test_budget_tools_strict_4_category_and_over_budget_suggestions(self):
        bt = BudgetTools()
        res = bt.calculate_total_budget(
            transport_cost=1_500_000,
            accommodation_cost=2_000_000,
            dining_cost=900_000,
            activities_cost=300_000,
            days=3,
            travelers=2,
            travel_style="budget",
            is_actual_accommodation_price=True,
            budget_limit=4_000_000,
        )
        self.assertEqual(res["total_cost"], 4_700_000)
        self.assertEqual(res["cost_per_person"], 2_350_000)
        self.assertFalse(res["is_within_budget"])
        self.assertEqual(res["over_budget_vnd"], 700_000)
        self.assertTrue(len(res["budget_suggestions"]) >= 1)
        self.assertNotIn("misc", res["breakdown"])
        self.assertEqual(res["breakdown"]["food"], 900_000)
        self.assertEqual(res["breakdown"]["entrance_fees"], 300_000)
