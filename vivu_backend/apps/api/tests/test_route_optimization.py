"""Tests for RouteOptimizationService (KNN + 2-opt TSP) and POST /api/trips/<id>/optimize-route/."""
from __future__ import annotations

import json
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.analytics.models import AIOperationLog
from apps.itineraries.models import LichTrinh
from apps.places.models import DiaDiem, TinhThanh
from services.route_optimizer import get_route_optimization_service


@override_settings(
    STORAGES={
        "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
        "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
    }
)
class RouteOptimizationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        user_model = get_user_model()
        cls.owner = user_model.objects.create_user(username="opt_owner", email="opt_owner@example.test", password="Password123!")
        cls.other = user_model.objects.create_user(username="opt_other", email="opt_other@example.test", password="Password123!")
        cls.staff = user_model.objects.create_user(username="opt_staff", email="opt_staff@example.test", password="Password123!", is_staff=True)

        cls.province = TinhThanh.objects.create(tenTinhThanh="Thành phố Đà Nẵng", viDo=16.0544, kinhDo=108.2022)
        cls.p1 = DiaDiem.objects.create(tenDiaDiem="Point A", maTinhThanh=cls.province, loaiDiaDiem="dia_danh", viDo=16.040, kinhDo=108.190, trangThai="active")
        cls.p2 = DiaDiem.objects.create(tenDiaDiem="Point B", maTinhThanh=cls.province, loaiDiaDiem="dia_danh", viDo=16.045, kinhDo=108.195, trangThai="active")
        cls.p3 = DiaDiem.objects.create(tenDiaDiem="Point C", maTinhThanh=cls.province, loaiDiaDiem="dia_danh", viDo=16.090, kinhDo=108.240, trangThai="active")
        cls.p4 = DiaDiem.objects.create(tenDiaDiem="Point D", maTinhThanh=cls.province, loaiDiaDiem="dia_danh", viDo=16.095, kinhDo=108.245, trangThai="active")

        today = timezone.localdate()
        # Zigzag order A -> C -> B -> D
        zigzag_timeline = [
            {"place_id": cls.p1.pk, "name": "Point A", "lat": cls.p1.viDo, "lng": cls.p1.kinhDo, "cost": 0},
            {"place_id": cls.p3.pk, "name": "Point C", "lat": cls.p3.viDo, "lng": cls.p3.kinhDo, "cost": 0},
            {"place_id": cls.p2.pk, "name": "Point B", "lat": cls.p2.viDo, "lng": cls.p2.kinhDo, "cost": 0},
            {"place_id": cls.p4.pk, "name": "Point D", "lat": cls.p4.viDo, "lng": cls.p4.kinhDo, "cost": 0},
        ]
        cls.trip = LichTrinh.objects.create(
            maNguoiDung=cls.owner,
            tieuDe="Zigzag Trip",
            ngayBatDau=today,
            ngayKetThuc=today + timedelta(days=1),
            soNgay=2,
            trangThai="draft",
            chiTiet=json.dumps({
                "daily_itinerary": [
                    {"day": 1, "theme": "Ngày 1", "timeline": zigzag_timeline},
                    {"day": 2, "theme": "Ngày 2", "timeline": zigzag_timeline[:2]},
                ]
            }),
        )

    def test_2opt_strictly_reduces_zigzag_and_handles_edge_cases(self):
        opt = get_route_optimization_service()
        zigzag = [
            {"name": "A", "lat": 10.7758, "lng": 106.7001},
            {"name": "D", "lat": 10.7905, "lng": 106.7263},
            {"name": "B", "lat": 10.7775, "lng": 106.7044},
            {"name": "E", "lat": 10.7923, "lng": 106.7306},
            {"name": "C", "lat": 10.7790, "lng": 106.7086},
            {"name": "Unlocated"},
        ]
        res = opt.optimize_day_route_2opt(zigzag)
        self.assertLess(res.distance_after_km, res.distance_before_km)
        self.assertGreater(res.distance_saved_km, 0.0)
        self.assertGreater(res.distance_saved_pct, 0.0)
        self.assertEqual(res.ordered_pois[-1]["name"], "Unlocated")

        # < 3 located POIs -> 0% change, no crash
        small = opt.optimize_day_route_2opt(zigzag[:2])
        self.assertEqual(small.distance_saved_km, 0.0)
        self.assertEqual(small.distance_saved_pct, 0.0)
        self.assertEqual(len(small.ordered_pois), 2)

    def test_cluster_pois_by_days_balances_without_dropping(self):
        opt = get_route_optimization_service()
        pois = [
            {"name": f"N{i}", "lat": 16.04 + i * 0.002, "lng": 108.19 + i * 0.002}
            for i in range(6)
        ] + [{"name": "NoCoord"}]
        days = opt.cluster_pois_by_days(pois, num_days=2)
        self.assertEqual(len(days), 2)
        all_names = [p["name"] for d in days for p in d]
        self.assertEqual(len(all_names), 7)
        self.assertIn("NoCoord", all_names)
        self.assertTrue(all(len(d) >= 2 for d in days))

    def test_optimize_route_endpoint_ownership_and_persistence(self):
        url = reverse("api-trip-optimize-route", args=[self.trip.pk])

        # Anonymous -> 401/403
        self.assertIn(self.client.post(url, {}, content_type="application/json").status_code, (401, 403))

        # Non-owner -> 403
        self.client.force_login(self.other)
        self.assertEqual(self.client.post(url, {}, content_type="application/json").status_code, 403)

        # Nonexistent -> 404
        self.client.force_login(self.owner)
        self.assertEqual(
            self.client.post(reverse("api-trip-optimize-route", args=[999999]), {}, content_type="application/json").status_code,
            404,
        )

        # Owner optimizes day 1
        resp = self.client.post(url, {"day": 1}, content_type="application/json")
        self.assertEqual(resp.status_code, 200)
        payload = resp.json()
        self.assertEqual(payload["optimized_days"], [1])
        self.assertLess(payload["distance_after_km"], payload["distance_before_km"])
        self.assertGreater(payload["distance_saved_km"], 0.0)
        self.assertLess(payload["optimization_ms"], 500.0)

        self.trip.refresh_from_db()
        saved = json.loads(self.trip.chiTiet)
        day1_ids = [s["place_id"] for s in saved["daily_itinerary"][0]["timeline"]]
        self.assertCountEqual(day1_ids, [self.p1.pk, self.p2.pk, self.p3.pk, self.p4.pk])

        # Telemetry recorded
        self.assertTrue(AIOperationLog.objects.filter(operation_name="optimize_route_2opt").exists())

    def test_benchmark_endpoint_includes_route_optimization(self):
        self.client.force_login(self.staff)
        resp = self.client.get(reverse("api-admin-ai-ops-benchmark"))
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertTrue(data["available"])
        self.assertIn("route_optimization", data)
        self.assertGreater(data["route_optimization"]["sample_itineraries"], 0)
