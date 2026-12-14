import os
from types import SimpleNamespace
from unittest.mock import patch

import requests
from django.core.cache import cache
from django.test import override_settings

from apps.places.models import DiaDiem, TinhThanh
from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIClient

from services.address_geocoder import reset_provider_cooldown_for_tests
from utils.cache import _in_memory_cache

User = get_user_model()


class LocationAutocompleteAndStep1Tests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user(
            username="autocomp_tester",
            email="autocomp@example.com",
            password="Password123",
        )
        cls.tinh_hcm = TinhThanh.objects.create(maTinhThanh=79, tenTinhThanh="Thành phố Hồ Chí Minh")
        cls.tinh_hn = TinhThanh.objects.create(maTinhThanh=1, tenTinhThanh="Thành phố Hà Nội")
        cls.tinh_dn = TinhThanh.objects.create(maTinhThanh=75, tenTinhThanh="Thành phố Đồng Nai")
        cls.tinh_ld = TinhThanh.objects.create(maTinhThanh=68, tenTinhThanh="Tỉnh Lâm Đồng")

        # Noisy POIs that previously polluted "TP" and "Đồng"
        DiaDiem.objects.create(
            tenDiaDiem="Vạn Phúc HotPot",
            loaiDiaDiem="nha_hang",
            maTinhThanh=cls.tinh_hcm,
            viDo=10.7769,
            kinhDo=106.7009,
            trangThai="active",
            danhGiaTrungBinh=4.9,
            soLuotDanhGia=200,
        )
        DiaDiem.objects.create(
            tenDiaDiem="Phụ Kiện Điện Thoại TPH - Đà Nẵng",
            loaiDiaDiem="mua_sam",
            maTinhThanh=cls.tinh_hcm,
            viDo=10.78,
            kinhDo=106.70,
            trangThai="active",
            danhGiaTrungBinh=5.0,
            soLuotDanhGia=500,
        )
        DiaDiem.objects.create(
            tenDiaDiem="Tiệm cà phê Vùng Ngoại Ô",
            loaiDiaDiem="nha_hang",
            maTinhThanh=cls.tinh_ld,
            viDo=11.94,
            kinhDo=108.45,
            trangThai="active",
            danhGiaTrungBinh=4.8,
            soLuotDanhGia=300,
        )
        DiaDiem.objects.create(
            tenDiaDiem="Bãi Sau Vũng Tàu",
            loaiDiaDiem="dia_danh",
            maTinhThanh=cls.tinh_hcm,
            viDo=10.336,
            kinhDo=107.092,
            trangThai="active",
            danhGiaTrungBinh=4.7,
            soLuotDanhGia=420,
        )
        DiaDiem.objects.create(
            tenDiaDiem="Hồ Mây Park",
            loaiDiaDiem="giai_tri",
            maTinhThanh=cls.tinh_hcm,
            diaChi="1A Trần Phú, Phường 1, Vũng Tàu, Thành phố Hồ Chí Minh",
            viDo=10.3547,
            kinhDo=107.0685,
            trangThai="active",
            danhGiaTrungBinh=4.6,
            soLuotDanhGia=950,
        )

    def setUp(self):
        self.client = APIClient()
        cache.clear()
        _in_memory_cache.clear()
        reset_provider_cooldown_for_tests()

    def _get_suggestions(self, q, ctx="departure", limit=10):
        resp = self.client.get(
            "/api/v1/locations/suggestions/",
            {"q": q, "type": ctx, "limit": limit},
        )
        self.assertEqual(resp.status_code, 200)
        return resp.json()

    def test_tp_prefix_prioritizes_municipalities_without_unrelated_pois(self):
        for ctx in ("departure", "destination"):
            data = self._get_suggestions("TP", ctx=ctx, limit=10)
            items = data["items"]
            self.assertGreaterEqual(len(items), 6)
            self.assertTrue(all(it["location_type"] == "municipality" for it in items))
            names = [it["display_name"] for it in items]
            for expected in (
                "Thành phố Hồ Chí Minh",
                "Thành phố Hà Nội",
                "Thành phố Đà Nẵng",
                "Thành phố Hải Phòng",
                "Thành phố Cần Thơ",
                "Thành phố Huế",
            ):
                self.assertIn(expected, names)
            self.assertNotIn("Vạn Phúc HotPot", " ".join(names))
            # Must not exclusively resolve to HCM
            self.assertGreater(len(set(names)), 1)
            # Backward-compatible suggestions list matches items
            self.assertEqual(data["suggestions"], names)

    def test_hcm_aliases_rank_ho_chi_minh_first(self):
        for q in ("TPHCM", "TP.HCM", "HCM", "Sài Gòn", "Ho Chi Minh"):
            for ctx in ("departure", "destination"):
                data = self._get_suggestions(q, ctx=ctx, limit=10)
                self.assertTrue(data["items"], f"No items for {q!r} ({ctx})")
                first = data["items"][0]
                self.assertEqual(first["display_name"], "Thành phố Hồ Chí Minh")
                self.assertEqual(first["admin_code"], "79")
                self.assertEqual(first["location_type"], "municipality")
                self.assertIsNotNone(first["lat"])
                self.assertIsNotNone(first["lng"])

    def test_dong_prioritizes_dong_nai_and_dong_thap_before_lam_dong(self):
        for ctx in ("departure", "destination"):
            data = self._get_suggestions("Đồng", ctx=ctx, limit=10)
            names = [it["display_name"] for it in data["items"]]
            idx_dn = names.index("Thành phố Đồng Nai")
            idx_dt = names.index("Tỉnh Đồng Tháp")
            idx_ld = names.index("Tỉnh Lâm Đồng")
            self.assertLess(idx_dn, idx_ld)
            self.assertLess(idx_dt, idx_ld)
            self.assertIn("Đồng Xoài", names)
            self.assertNotIn("Tiệm cà phê Vùng Ngoại Ô (Tỉnh Lâm Đồng)", names)

    def test_dong_nai_and_ha_noi_unaccented_and_accented(self):
        for ctx in ("departure", "destination"):
            dn = self._get_suggestions("Dong Nai", ctx=ctx)
            self.assertEqual(dn["items"][0]["display_name"], "Thành phố Đồng Nai")
            self.assertEqual(dn["items"][0]["admin_code"], "75")

            hn = self._get_suggestions("Hà Nội", ctx=ctx)
            self.assertEqual(hn["items"][0]["display_name"], "Thành phố Hà Nội")
            self.assertEqual(hn["items"][0]["admin_code"], "01")

    def test_historical_binh_duong_resolves_to_hcm(self):
        for ctx in ("departure", "destination"):
            bd = self._get_suggestions("Bình Dương", ctx=ctx)
            first = bd["items"][0]
            self.assertTrue(first["is_historical_alias"])
            self.assertEqual(first["admin_code"], "79")
            self.assertEqual(first["canonical_name"], "Thành phố Hồ Chí Minh")
            self.assertIn("Bình Dương", first["display_name"])

    def test_tourism_destinations_vung_tau_and_da_lat(self):
        for q, expected_code in (("Vũng Tàu", "79"), ("Đà Lạt", "68")):
            for ctx in ("departure", "destination"):
                data = self._get_suggestions(q, ctx=ctx)
                first = data["items"][0]
                self.assertEqual(first["display_name"], q)
                self.assertEqual(first["location_type"], "tourism_destination")
                self.assertEqual(first["admin_code"], expected_code)
                self.assertIsNotNone(first["lat"])
                self.assertIsNotNone(first["lng"])

    def test_structured_schema_and_deduplication(self):
        required_keys = {
            "id",
            "name",
            "display_name",
            "subtitle",
            "location_type",
            "group_key",
            "group_label",
            "admin_code",
            "province_name",
            "canonical_name",
            "is_historical_alias",
            "lat",
            "lng",
            "match_tier",
        }
        data = self._get_suggestions("Vũng Tàu", ctx="destination", limit=10)
        ids = [it["id"] for it in data["items"]]
        self.assertEqual(len(ids), len(set(ids)))
        for item in data["items"]:
            self.assertTrue(required_keys.issubset(item.keys()))

    def test_step1_route_validation_with_hydrated_and_historical_locations(self):
        self.client.force_authenticate(user=self.user)
        with patch("tools.geo_tools.GeoTools.calculate_distance_time") as mock_route:
            mock_route.return_value = {"distance_km": 96.4, "duration_minutes": 115.0}
            resp = self.client.post(
                "/api/v1/travel-plans/step1/",
                {
                    "origin": "Thành phố Đồng Nai",
                    "destination": "Bình Dương (thuộc Thành phố Hồ Chí Minh)",
                    "origin_coords": {"lat": 11.25, "lng": 107.05},
                    "destination_coords": {"lat": 10.9804, "lng": 106.6519},
                },
                format="json",
            )
        self.assertEqual(resp.status_code, 200)
        payload = resp.json()
        self.assertEqual(payload["status"], "success")
        self.assertIsNotNone(payload["origin"]["latitude"])
        self.assertIsNotNone(payload["destination"]["latitude"])
        self.assertEqual(payload["distance_km"], 96.4)

    def test_internal_poi_ho_may_park_prioritized_without_external_calls(self):
        for ctx in ("departure", "destination"):
            with patch("services.address_geocoder.requests.get") as mock_get:
                data = self._get_suggestions("Hồ Mây Park", ctx=ctx)
                mock_get.assert_not_called()
            first = data["items"][0]
            self.assertEqual(first["source"], "internal_poi")
            self.assertEqual(first["name"], "Hồ Mây Park")
            self.assertTrue(first["is_exact"])

    @override_settings(GEOAPIFY_API_KEY="test-geo-key")
    def test_geoapify_exact_and_unaccented_house_number_and_caching(self):
        fake_resp = SimpleNamespace(
            status_code=200,
            raise_for_status=lambda: None,
            json=lambda: {
                "results": [
                    {
                        "place_id": "geo-135-nh",
                        "formatted": "Công viên Thương xá Tax, 135, Nguyễn Huệ, Phường Sài Gòn, Thành phố Hồ Chí Minh, Việt Nam",
                        "result_type": "amenity",
                        "housenumber": "135",
                        "street": "Nguyễn Huệ",
                        "suburb": "Phường Sài Gòn",
                        "city": "Thành phố Hồ Chí Minh",
                        "state": "Thành phố Hồ Chí Minh",
                        "lat": 10.774686,
                        "lon": 106.702111,
                        "rank": {"confidence": 1.0, "confidence_building_level": 1.0, "confidence_street_level": 1.0},
                    }
                ]
            },
        )
        with patch("services.address_geocoder.requests.get", return_value=fake_resp) as mock_get:
            for ctx in ("departure", "destination"):
                data = self._get_suggestions("135 Nguyễn Huệ, TPHCM", ctx=ctx)
                first = data["items"][0]
                self.assertEqual(first["source"], "geoapify")
                self.assertEqual(first["precision"], "exact_address")
                self.assertTrue(first["is_exact"])
                self.assertEqual(first["admin_code"], "79")
                self.assertIn("Powered by Geoapify", data["attribution"])

            # Repeated query hits 6-hour cache (only 1 external call was made)
            self.assertEqual(mock_get.call_count, 1)

            # Unaccented query normalizes TPHCM -> Thành phố Hồ Chí Minh
            unaccented = self._get_suggestions("135 Nguyen Hue, Quan 1, TPHCM", ctx="destination")
            self.assertTrue(unaccented["items"][0]["is_exact"])
            sent_params = mock_get.call_args.kwargs["params"]
            self.assertEqual(sent_params["filter"], "countrycode:vn")
            self.assertIn("Thành phố Hồ Chí Minh", sent_params["text"])

    @override_settings(GEOAPIFY_API_KEY="test-geo-key")
    def test_unknown_house_number_is_marked_approximate_not_exact(self):
        fake_resp = SimpleNamespace(
            status_code=200,
            raise_for_status=lambda: None,
            json=lambda: {
                "results": [
                    {
                        "place_id": "geo-street-nh",
                        "formatted": "Đường Nguyễn Huệ, Phường Sài Gòn, Thành phố Hồ Chí Minh, Việt Nam",
                        "result_type": "street",
                        "housenumber": None,
                        "street": "Đường Nguyễn Huệ",
                        "suburb": "Phường Sài Gòn",
                        "city": "Thành phố Hồ Chí Minh",
                        "lat": 10.773461,
                        "lon": 106.704078,
                        "rank": {"confidence": 1.0, "confidence_street_level": 1.0},
                    }
                ]
            },
        )
        with patch("services.address_geocoder.requests.get", return_value=fake_resp):
            data = self._get_suggestions("999999 Nguyễn Huệ, TPHCM", ctx="destination")
        first = data["items"][0]
        self.assertEqual(first["precision"], "street")
        self.assertFalse(first["is_exact"])
        self.assertIn("Gần đúng", first["precision_label"])

    @override_settings(GEOAPIFY_API_KEY="test-geo-key")
    def test_alley_address_rejects_low_confidence_hallucination_and_uses_street_fallback(self):
        low_conf_alley = SimpleNamespace(
            status_code=200,
            raise_for_status=lambda: None,
            json=lambda: {
                "results": [
                    {
                        "place_id": "bad-q12",
                        "formatted": "Thái An 4, Số 1/45, Hẻm 17 Đông Hưng Thuận 10B, Thành phố Hồ Chí Minh",
                        "result_type": "amenity",
                        "housenumber": "Số 1/45",
                        "street": "Hẻm 17 Đông Hưng Thuận 10B",
                        "suburb": "Phường Đông Hưng Thuận",
                        "city": "Thành phố Hồ Chí Minh",
                        "lat": 10.8287,
                        "lon": 106.6298,
                        "rank": {"confidence": 0.19, "confidence_street_level": 0.23},
                    }
                ]
            },
        )
        good_street_fb = SimpleNamespace(
            status_code=200,
            raise_for_status=lambda: None,
            json=lambda: {
                "results": [
                    {
                        "place_id": "good-q1-nh",
                        "formatted": "Đường Nguyễn Huệ, Phường Sài Gòn, Thành phố Hồ Chí Minh, Việt Nam",
                        "result_type": "street",
                        "housenumber": None,
                        "street": "Đường Nguyễn Huệ",
                        "suburb": "Phường Sài Gòn",
                        "city": "Thành phố Hồ Chí Minh",
                        "lat": 10.773461,
                        "lon": 106.704078,
                        "rank": {"confidence": 1.0, "confidence_street_level": 1.0},
                    }
                ]
            },
        )
        with patch("services.address_geocoder.requests.get", side_effect=[low_conf_alley, good_street_fb]):
            data = self._get_suggestions("135/12/4 Nguyễn Huệ, Quận 1, TPHCM", ctx="destination")
        first = data["items"][0]
        self.assertEqual(first["precision"], "alley_approximate")
        self.assertFalse(first["is_exact"])
        self.assertIn("Nguyễn Huệ", first["name"])
        self.assertNotIn("Đông Hưng Thuận", first["display_name"])

    @override_settings(GEOAPIFY_API_KEY="test-geo-key")
    def test_ambiguous_street_names_preserve_distinct_locations(self):
        fake_resp = SimpleNamespace(
            status_code=200,
            raise_for_status=lambda: None,
            json=lambda: {
                "results": [
                    {
                        "place_id": "nh-q1",
                        "formatted": "Đường Nguyễn Huệ, Đường Nguyễn Huệ, Phường Bến Nghé, Thành phố Hồ Chí Minh, Việt Nam",
                        "result_type": "street",
                        "name": "Đường Nguyễn Huệ",
                        "street": "Đường Nguyễn Huệ",
                        "suburb": "Phường Bến Nghé",
                        "city": "Thành phố Hồ Chí Minh",
                        "lat": 10.774,
                        "lon": 106.703,
                        "rank": {"confidence": 0.95, "confidence_street_level": 1.0},
                    },
                    {
                        "place_id": "nh-hue",
                        "formatted": "Đường Nguyễn Huệ, Thành phố Huế, Việt Nam",
                        "result_type": "street",
                        "street": "Đường Nguyễn Huệ",
                        "suburb": "Phường Vĩnh Ninh",
                        "city": "Thành phố Huế",
                        "lat": 16.458,
                        "lon": 107.590,
                        "rank": {"confidence": 0.90, "confidence_street_level": 1.0},
                    },
                ]
            },
        )
        with patch("services.address_geocoder.requests.get", return_value=fake_resp):
            data = self._get_suggestions("Đường Nguyễn Huệ", ctx="destination")
        displays = [it["display_name"] for it in data["items"]]
        self.assertEqual(len(displays), 2)
        self.assertTrue(any("Hồ Chí Minh" in d for d in displays))
        self.assertTrue(any("Huế" in d for d in displays))
        for item in data["items"]:
            for field in (item["display_name"], item["address"]):
                segs = [s.strip().lower() for s in field.split(",") if s.strip()]
                for i in range(len(segs) - 1):
                    self.assertNotEqual(segs[i], segs[i + 1], f"Consecutive duplicate segment in {field!r}")

    @override_settings(GEOAPIFY_API_KEY="test-geo-key")
    def test_provider_timeout_and_quota_exhaustion_failover_to_photon_and_degrade_cleanly(self):
        photon_ok = SimpleNamespace(
            status_code=200,
            raise_for_status=lambda: None,
            json=lambda: {
                "features": [
                    {
                        "type": "Feature",
                        "properties": {
                            "osm_type": "W",
                            "osm_id": 12345,
                            "type": "house",
                            "housenumber": "135",
                            "street": "Nguyễn Huệ",
                            "district": "Phường Sài Gòn",
                            "city": "Thành phố Hồ Chí Minh",
                            "countrycode": "VN",
                        },
                        "geometry": {"type": "Point", "coordinates": [106.7021, 10.7747]},
                    }
                ]
            },
        )
        # 1) Geoapify HTTP 429 quota exhaustion (single key) -> Photon succeeds
        quota_resp = SimpleNamespace(status_code=429, raise_for_status=lambda: None, json=lambda: {})
        with patch.dict(os.environ, {"GEOAPIFY_API_KEY_2": ""}):
            with patch("services.address_geocoder.requests.get", side_effect=[quota_resp, photon_ok]) as mock_get:
                data = self._get_suggestions("135 Nguyễn Huệ, Quận 1", ctx="destination")
            self.assertEqual(data["items"][0]["source"], "photon")
            self.assertEqual(data["attribution"], "© OpenStreetMap contributors")
            self.assertIn("fallback_photon", data["provider_status"])
            # Photon query must NOT pass unsupported lang=vi
            photon_params = mock_get.call_args_list[-1].kwargs["params"]
            self.assertNotIn("lang", photon_params)

            # 2) Both Geoapify timeout and Photon timeout -> graceful degradation without 500
            cache.clear()
            _in_memory_cache.clear()
            reset_provider_cooldown_for_tests()
            with patch("services.address_geocoder.requests.get", side_effect=[requests.Timeout("geo timeout"), requests.Timeout("ph timeout")]):
                degraded = self._get_suggestions("Số 88 Đường Lê Lợi, Huế", ctx="destination")
            self.assertIn("degraded_internal_only", degraded["provider_status"])

    @override_settings(GEOAPIFY_API_KEY="test-geo-key")
    def test_manual_map_pin_and_reverse_geocode(self):
        fake_rev = SimpleNamespace(
            status_code=200,
            raise_for_status=lambda: None,
            json=lambda: {
                "results": [
                    {
                        "formatted": "135 Nguyễn Huệ, Phường Sài Gòn, Thành phố Hồ Chí Minh, Việt Nam",
                        "housenumber": "135",
                        "street": "Nguyễn Huệ",
                        "city": "Thành phố Hồ Chí Minh",
                        "state": "Thành phố Hồ Chí Minh",
                    }
                ]
            },
        )
        with patch("services.address_geocoder.requests.get", return_value=fake_rev):
            rev = self.client.get("/api/v1/locations/reverse-geocode/", {"lat": "10.7747", "lon": "106.7021"})
        self.assertEqual(rev.status_code, 200)
        rev_data = rev.json()
        self.assertEqual(rev_data["source"], "geoapify")
        self.assertEqual(rev_data["precision"], "exact_address")

        self.client.force_authenticate(user=self.user)
        with patch("tools.geo_tools.GeoTools.calculate_distance_time") as mock_route:
            mock_route.return_value = {"distance_km": 112.0, "duration_minutes": 130.0}
            resp = self.client.post(
                "/api/v1/travel-plans/step1/",
                {
                    "origin": "135 Nguyễn Huệ, Thành phố Hồ Chí Minh",
                    "destination": "Hồ Mây Park, Vũng Tàu",
                    "origin_coords": {"lat": 10.7747, "lng": 106.7021},
                    "origin_meta": {"source": "manual_pin", "precision": "manual_pin", "is_exact": True, "confidence": 1.0},
                    "destination_coords": {"lat": 10.3547, "lng": 107.0685},
                    "destination_meta": {"source": "internal_poi", "precision": "poi", "is_exact": True, "confidence": 0.9},
                },
                format="json",
            )
        self.assertEqual(resp.status_code, 200)
        payload = resp.json()
        self.assertEqual(payload["origin"]["source"], "manual_pin")
        self.assertTrue(payload["origin"]["is_exact"])
        self.assertEqual(payload["origin"]["latitude"], 10.7747)
        self.assertEqual(payload["destination"]["source"], "internal_poi")
