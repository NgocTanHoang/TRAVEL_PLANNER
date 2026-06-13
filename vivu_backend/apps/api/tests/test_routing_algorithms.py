from __future__ import annotations

from django.db import connection
from django.test import SimpleTestCase

from agents.travel_agents.planning_agent import PlanningAgent
from agents.utils.spatial_routing import (
    cluster_items_by_coordinates,
    open_route_distance_km,
    two_opt_route,
)


def _poi_payload(place_id: str, name: str, latitude: float, longitude: float, *, category: str) -> dict:
    return {
        "maDiaDiem": place_id,
        "name": name,
        "tenDiaDiem": name,
        "description": f"Fixture for {name}",
        "moTa": f"Fixture for {name}",
        "type": category,
        "category": category,
        "viDo": latitude,
        "kinhDo": longitude,
        "rating": 4.7,
        "price": 120000,
    }


class SpatialRoutingAlgorithmTests(SimpleTestCase):
    @classmethod
    def tearDownClass(cls):
        connection.close()
        super().tearDownClass()

    def test_kmeans_clusters_nearby_coordinates_into_logical_groups(self):
        hanoi_points = [
            {"name": "hn-1", "coords": (21.0285, 105.8542)},
            {"name": "hn-2", "coords": (21.0312, 105.8488)},
            {"name": "hn-3", "coords": (21.0351, 105.8450)},
            {"name": "hn-4", "coords": (21.0410, 105.8416)},
            {"name": "hn-5", "coords": (21.0462, 105.8389)},
        ]
        can_tho_points = [
            {"name": "ct-1", "coords": (10.0340, 105.7831)},
            {"name": "ct-2", "coords": (10.0304, 105.7764)},
            {"name": "ct-3", "coords": (10.0282, 105.7703)},
            {"name": "ct-4", "coords": (10.0248, 105.7652)},
            {"name": "ct-5", "coords": (10.0211, 105.7595)},
        ]
        items = hanoi_points + can_tho_points

        clusters = cluster_items_by_coordinates(items, k=2, coord_getter=lambda item: item["coords"])
        actual_groups = {frozenset(item["name"] for item in cluster) for cluster in clusters if cluster}
        expected_groups = {
            frozenset(item["name"] for item in hanoi_points),
            frozenset(item["name"] for item in can_tho_points),
        }

        self.assertSetEqual(actual_groups, expected_groups)

    def test_two_opt_route_shortens_a_naive_zigzag_path(self):
        naive_route = [
            {"name": "a", "coords": (10.7758, 106.7001)},
            {"name": "d", "coords": (10.7905, 106.7263)},
            {"name": "b", "coords": (10.7775, 106.7044)},
            {"name": "e", "coords": (10.7923, 106.7306)},
            {"name": "c", "coords": (10.7790, 106.7086)},
            {"name": "f", "coords": (10.7941, 106.7349)},
        ]

        optimized_route = two_opt_route(naive_route, coord_getter=lambda item: item["coords"])
        naive_distance = open_route_distance_km(naive_route, coord_getter=lambda item: item["coords"])
        optimized_distance = open_route_distance_km(
            optimized_route,
            coord_getter=lambda item: item["coords"],
        )

        self.assertLess(optimized_distance, naive_distance)
        self.assertCountEqual(
            [item["name"] for item in optimized_route],
            [item["name"] for item in naive_route],
        )

    def test_planning_agent_reclusters_route_flow_across_days(self):
        agent = PlanningAgent()
        state = {
            "destination": "Viet Nam",
            "start_date": "2026-06-20",
            "days": 2,
        }
        hanoi_ids = {"hn-1", "hn-2", "hn-3"}
        can_tho_ids = {"ct-1", "ct-2", "ct-3"}
        itinerary = {
            "itinerary": [
                {
                    "day": 1,
                    "date": "2026-06-20",
                    "theme": "Mixed day 1",
                    "timeline": [
                        {
                            "type": "activity",
                            "time": "09:00",
                            "activity_details": _poi_payload("hn-1", "Hoan Kiem", 21.0285, 105.8542, category="activity"),
                        },
                        {
                            "type": "activity",
                            "time": "12:00",
                            "activity_details": _poi_payload("ct-1", "Ben Ninh Kieu", 10.0340, 105.7831, category="activity"),
                        },
                        {
                            "type": "meal",
                            "time": "18:00",
                            "restaurant": _poi_payload("hn-2", "Pho Gia Truyen", 21.0312, 105.8488, category="meal"),
                        },
                    ],
                },
                {
                    "day": 2,
                    "date": "2026-06-21",
                    "theme": "Mixed day 2",
                    "timeline": [
                        {
                            "type": "activity",
                            "time": "09:00",
                            "activity_details": _poi_payload("ct-2", "Cho Noi Cai Rang", 10.0304, 105.7764, category="activity"),
                        },
                        {
                            "type": "meal",
                            "time": "12:00",
                            "restaurant": _poi_payload("ct-3", "Banh Cong Co Ut", 10.0248, 105.7652, category="meal"),
                        },
                        {
                            "type": "activity",
                            "time": "16:00",
                            "activity_details": _poi_payload("hn-3", "Van Mieu", 21.0351, 105.8450, category="activity"),
                        },
                    ],
                },
            ]
        }

        daily_itinerary = agent._build_daily_itinerary(itinerary, state)
        route_groups = {frozenset(day["route_flow"]) for day in daily_itinerary if day["route_flow"]}

        self.assertSetEqual(route_groups, {frozenset(hanoi_ids), frozenset(can_tho_ids)})

        for day in daily_itinerary:
            timeline = day["timeline"]
            if len(timeline) < 2:
                continue
            first_leg = timeline[0]["transport_to_next"]
            self.assertGreaterEqual(first_leg["distance_km"], 0.0)
            self.assertIn(first_leg["mode"], {"Di bo", "Taxi/Grab", "Taxi"})
