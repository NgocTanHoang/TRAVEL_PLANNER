"""Unit & integration tests for Vietnamese administrative normalization, selective classification & idempotency."""
from __future__ import annotations

import json
import tempfile
from io import StringIO
from pathlib import Path

from django.core.management import call_command
from django.test import TestCase, override_settings

from apps.places.models import DiaDiem, TinhThanh
from services.admin_normalization import (
    CANONICAL_ADMIN_UNITS,
    UNITS_BY_CODE,
    evaluate_poi_for_normalization,
    get_official_baseline_metadata,
    resolve_province_name,
    resolve_tourism_destination,
)


@override_settings(
    STORAGES={
        "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
        "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
    }
)
class AdminNormalizationTests(TestCase):
    def test_baseline_34_units_9_municipalities_63_historical_and_unique_codes(self):
        meta = get_official_baseline_metadata()
        self.assertEqual(meta["total_units"], 34)
        self.assertEqual(meta["municipality_count"], 9)
        self.assertEqual(meta["province_count"], 25)
        self.assertEqual(meta["historical_units_mapped"], 63)

        codes = [u.code for u in CANONICAL_ADMIN_UNITS]
        self.assertEqual(len(set(codes)), 34)
        self.assertIn("01", codes)  # Leading zero preserved
        self.assertIn("04", codes)
        self.assertEqual(UNITS_BY_CODE["46"].official_name, "Thành phố Huế")
        self.assertEqual(UNITS_BY_CODE["75"].official_name, "Thành phố Đồng Nai")
        self.assertEqual(UNITS_BY_CODE["22"].official_name, "Thành phố Quảng Ninh")
        self.assertEqual(UNITS_BY_CODE["24"].official_name, "Thành phố Bắc Ninh")
        for code in ("46", "75", "22", "24", "01", "79", "31", "48", "92"):
            self.assertEqual(UNITS_BY_CODE[code].administrative_type, "thanh_pho_trung_uong")

    def test_historical_and_accent_insensitive_resolution_and_tourism_isolation(self):
        u_bp, leg_bp = resolve_province_name("Tỉnh Bình Phước")
        self.assertEqual(u_bp.code, "75")
        self.assertEqual(u_bp.official_name, "Thành phố Đồng Nai")
        self.assertEqual(leg_bp, "Bình Phước")

        u_hcm, leg_vt = resolve_province_name("ba ria - vung tau")
        self.assertEqual(u_hcm.code, "79")
        self.assertEqual(leg_vt, "Bà Rịa - Vũng Tàu")

        u_dn, leg_dn = resolve_province_name("Tỉnh Đồng Nai")
        self.assertEqual(u_dn.code, "75")
        self.assertIsNone(leg_dn)

        d_dalat = resolve_tourism_destination("khách sạn ở đà lạt")
        self.assertIsNotNone(d_dalat)
        self.assertEqual(d_dalat.historical_province, "Lâm Đồng")
        self.assertEqual(d_dalat.current_province_code, "68")

        d_vt = resolve_tourism_destination("biển Vũng Tàu cuối tuần")
        self.assertIsNotNone(d_vt)
        self.assertEqual(d_vt.historical_province, "Bà Rịa - Vũng Tàu")
        self.assertEqual(d_vt.current_province_code, "79")
        self.assertLess(d_vt.radius_km, 30.0)

    def test_selective_classifications_preserve_valid_and_detect_conflicts(self):
        valid = evaluate_poi_for_normalization(
            {
                "maDiaDiem": 1,
                "tenDiaDiem": "Hồ Hoàn Kiếm",
                "diaChi": "Phường Hàng Trống, Thành phố Hà Nội",
                "tenTinhThanh": "Thành phố Hà Nội",
                "viDo": 21.0288,
                "kinhDo": 105.8525,
            },
            vector_meta={"province": "Thành phố Hà Nội", "official_province_code": "01"},
        )
        self.assertEqual(valid["classification"], "VALID_UNCHANGED")
        self.assertEqual(valid["changes"], [])

        merged = evaluate_poi_for_normalization(
            {
                "maDiaDiem": 2,
                "tenDiaDiem": "Vườn quốc gia Bù Gia Mập",
                "diaChi": "Huyện Bù Gia Mập, Bình Phước",
                "tenTinhThanh": "Tỉnh Bình Phước",
                "viDo": 12.1944,
                "kinhDo": 107.1292,
            }
        )
        self.assertEqual(merged["classification"], "PROVINCE_MAPPING_REQUIRED")
        self.assertEqual(merged["target_code"], "75")
        self.assertEqual(merged["legacy_province"], "Bình Phước")
        self.assertIn("Thành phố Đồng Nai", merged["address_current"])
        self.assertIn("Bù Gia Mập", merged["address_current"])  # Never deletes district/commune blindly

        admin_up = evaluate_poi_for_normalization(
            {
                "maDiaDiem": 3,
                "tenDiaDiem": "Văn Miếu Trấn Biên",
                "diaChi": "Biên Hòa, Thành phố Đồng Nai",
                "tenTinhThanh": "Tỉnh Đồng Nai",
                "viDo": 10.9579,
                "kinhDo": 106.8384,
            }
        )
        self.assertEqual(admin_up["classification"], "ADMIN_TYPE_UPDATE_REQUIRED")
        self.assertEqual(admin_up["target_official_name"], "Thành phố Đồng Nai")

        addr_only = evaluate_poi_for_normalization(
            {
                "maDiaDiem": 4,
                "tenDiaDiem": "Đồi Cát Bay Mũi Né",
                "diaChi": "Mũi Né, Phan Thiết, Bình Thuận",
                "tenTinhThanh": "Tỉnh Lâm Đồng",
                "viDo": 10.9480,
                "kinhDo": 108.2880,
            }
        )
        self.assertEqual(addr_only["classification"], "ADDRESS_UPDATE_REQUIRED")
        self.assertEqual(addr_only["legacy_province"], "Bình Thuận")
        self.assertEqual(addr_only["address_raw"], "Mũi Né, Phan Thiết, Bình Thuận")
        self.assertEqual(addr_only["address_current"], "Mũi Né, Phan Thiết, Tỉnh Lâm Đồng")

        conflict = evaluate_poi_for_normalization(
            {
                "maDiaDiem": 5,
                "tenDiaDiem": "Điểm Xung Đột Tọa Độ",
                "diaChi": "Quận 1, Thành phố Hồ Chí Minh",
                "tenTinhThanh": "Thành phố Hồ Chí Minh",
                "viDo": 21.0285,
                "kinhDo": 105.8542,
            }
        )
        self.assertEqual(conflict["classification"], "COORDINATE_CONFLICT")

        invalid = evaluate_poi_for_normalization(
            {
                "maDiaDiem": 6,
                "tenDiaDiem": "Tọa độ 0",
                "diaChi": "Hà Nội",
                "tenTinhThanh": "Thành phố Hà Nội",
                "viDo": 0.0,
                "kinhDo": 0.0,
            }
        )
        self.assertEqual(invalid["classification"], "INVALID_SOURCE_DATA")

    def test_management_command_audit_dry_run_apply_and_idempotency_in_test_db(self):
        tt_hn = TinhThanh.objects.create(tenTinhThanh="Thành phố Hà Nội", viDo=21.0285, kinhDo=105.8542)
        tt_bp = TinhThanh.objects.create(tenTinhThanh="Tỉnh Bình Phước", viDo=11.5364, kinhDo=106.9864)

        p_valid = DiaDiem.objects.create(
            tenDiaDiem="Lăng Bác",
            diaChi="Ba Đình, Thành phố Hà Nội",
            maTinhThanh=tt_hn,
            loaiDiaDiem="dia_danh",
            viDo=21.0368,
            kinhDo=105.8347,
            moTa="Di tích lịch sử",
            trangThai="active",
        )
        p_bp = DiaDiem.objects.create(
            tenDiaDiem="Sóc Bom Bo",
            diaChi="Bù Đăng, Bình Phước",
            maTinhThanh=tt_bp,
            loaiDiaDiem="dia_danh",
            viDo=11.8300,
            kinhDo=107.1800,
            trangThai="active",
        )

        with tempfile.TemporaryDirectory() as tmpdir:
            out = StringIO()
            call_command("normalize_administrative_data", "--dry-run", "--skip-chroma", "--output-dir", tmpdir, stdout=out)
            dry = json.loads(Path(tmpdir, "dry_run_report.json").read_text(encoding="utf-8"))
            self.assertEqual(dry["diadiem_classification_counts"]["VALID_UNCHANGED"], 1)
            self.assertEqual(dry["diadiem_classification_counts"]["PROVINCE_MAPPING_REQUIRED"], 1)

            # Apply on isolated in-memory test DB
            call_command("normalize_administrative_data", "--apply", "--skip-chroma", "--output-dir", tmpdir, stdout=StringIO())
            p_valid.refresh_from_db()
            p_bp.refresh_from_db()

            # Valid record untouched
            self.assertEqual(p_valid.diaChi, "Ba Đình, Thành phố Hà Nội")
            self.assertEqual(p_valid.moTa, "Di tích lịch sử")
            self.assertEqual(p_valid.maTinhThanh_id, tt_hn.pk)

            # Merged record updated selectively
            self.assertEqual(p_bp.maTinhThanh.tenTinhThanh, "Thành phố Đồng Nai")
            self.assertEqual(p_bp.diaChi, "Bù Đăng, Thành phố Đồng Nai")
            meta_bp = json.loads(p_bp.dacDiem)
            self.assertEqual(meta_bp["admin_normalization"]["legacy_province"], "Bình Phước")
            self.assertEqual(meta_bp["admin_normalization"]["address_raw"], "Bù Đăng, Bình Phước")

            # Verify idempotency: 0 pending deterministic corrections
            verify_out = StringIO()
            call_command("normalize_administrative_data", "--verify", "--skip-chroma", "--output-dir", tmpdir, stdout=verify_out)
            self.assertIn("VERIFY pending_deterministic_corrections=0", verify_out.getvalue())

    def test_hybrid_search_tourism_destination_isolation(self):
        from services.hybrid_search import get_hybrid_search_service

        tt_hcm = TinhThanh.objects.create(tenTinhThanh="Thành phố Hồ Chí Minh", viDo=10.7769, kinhDo=106.7009)
        tt_ld = TinhThanh.objects.create(tenTinhThanh="Tỉnh Lâm Đồng", viDo=11.6500, kinhDo=108.0500)

        p_sg = DiaDiem.objects.create(
            tenDiaDiem="Khách sạn Trung tâm Sài Gòn",
            diaChi="Quận 1, Thành phố Hồ Chí Minh",
            maTinhThanh=tt_hcm,
            loaiDiaDiem="khach_san",
            viDo=10.7757,
            kinhDo=106.7004,
            trangThai="active",
        )
        p_vt = DiaDiem.objects.create(
            tenDiaDiem="Khách sạn Bãi Sau Vũng Tàu",
            diaChi="Thùy Vân, Vũng Tàu, Thành phố Hồ Chí Minh",
            maTinhThanh=tt_hcm,
            loaiDiaDiem="khach_san",
            viDo=10.3350,
            kinhDo=107.0900,
            trangThai="active",
        )
        p_dl = DiaDiem.objects.create(
            tenDiaDiem="Cà phê Đồi Thông Đà Lạt",
            diaChi="Phường 3, Đà Lạt, Tỉnh Lâm Đồng",
            maTinhThanh=tt_ld,
            loaiDiaDiem="nha_hang",
            viDo=11.9404,
            kinhDo=108.4583,
            trangThai="active",
        )
        p_mn = DiaDiem.objects.create(
            tenDiaDiem="Cà phê Biển Mũi Né",
            diaChi="Mũi Né, Phan Thiết, Tỉnh Lâm Đồng",
            maTinhThanh=tt_ld,
            loaiDiaDiem="nha_hang",
            viDo=10.9332,
            kinhDo=108.2872,
            trangThai="active",
        )

        hs = get_hybrid_search_service()
        vt_hits = hs.search(query="khách sạn", province="Vũng Tàu", top_k=10, force_mode="fast_lexical")
        vt_ids = {h.place_id for h in vt_hits}
        self.assertIn(p_vt.pk, vt_ids)
        self.assertNotIn(p_sg.pk, vt_ids)

        dl_hits = hs.search(query="cà phê", province="Đà Lạt", top_k=10, force_mode="fast_lexical")
        dl_ids = {h.place_id for h in dl_hits}
        self.assertIn(p_dl.pk, dl_ids)
        self.assertNotIn(p_mn.pk, dl_ids)
