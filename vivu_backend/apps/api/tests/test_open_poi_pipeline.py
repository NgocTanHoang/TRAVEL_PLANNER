"""Unit tests for Stage 1/2 Open POI Acquisition, Recommendation Score, Open Enrichment & JSON-LD Crawler."""
from __future__ import annotations

import json
import sys
from pathlib import Path
from unittest.mock import patch

from django.core.cache import cache
from django.test import TestCase, override_settings

from apps.places.models import DiaDiem, TinhThanh
from scripts import acquire_open_pois, crawl_poi_jsonld
from services.open_place_enrichment import collect_provenance_sources, enrich_place_on_demand
from services.recommendation_score import (
    RECOMMENDATION_LABEL,
    assign_data_tier,
    compute_data_completeness_q,
    compute_recommendation_score,
)


@override_settings(
    STORAGES={
        "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
        "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
    }
)
class OpenPOIPipelineTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.dn = TinhThanh.objects.create(tenTinhThanh="Thành phố Đà Nẵng", viDo=16.0544, kinhDo=108.2022)
        cls.poi = DiaDiem.objects.create(
            tenDiaDiem="Bảo tàng Điêu khắc Chăm",
            moTa="Bảo tàng Điêu khắc Chăm là địa danh nổi tiếng tại Đà Nẵng.",
            diaChi="02 Đường 2 Tháng 9, Hải Châu, Đà Nẵng",
            maTinhThanh=cls.dn,
            loaiDiaDiem="dia_danh",
            viDo=16.0606,
            kinhDo=108.2235,
            danhGiaTrungBinh=0.0,
            trangThai="active",
        )

    def test_acquire_quality_score_tiering_and_2way_dedup(self):
        tier1_item = {
            "name": "Cầu Rồng Đà Nẵng",
            "lat": 16.061,
            "lon": 108.227,
            "address": "Đà Nẵng",
            "raw_category": "landmark",
            "category": "dia_danh",
            "website": "https://example.com",
            "phone": "0236123456",
            "description": "",
        }
        q1 = acquire_open_pois.compute_quality_score(tier1_item)
        self.assertEqual(q1, 90)
        self.assertEqual(acquire_open_pois.assign_tier(q1, "dia_danh"), 1)

        tier2_item = {"name": "Quán Phở A", "address": "12 Lê Lợi", "category": "nha_hang"}
        q2 = acquire_open_pois.compute_quality_score(tier2_item)
        self.assertEqual(q2, 55)
        self.assertEqual(acquire_open_pois.assign_tier(q2, "nha_hang"), 2)

        tier3_item = {"name": "Điểm B", "category": "khac"}
        q3 = acquire_open_pois.compute_quality_score(tier3_item)
        self.assertEqual(q3, 20)
        self.assertEqual(acquire_open_pois.assign_tier(q3, "khac"), 3)

        idx = acquire_open_pois.SpatialEntityIndex([
            {"id": 1, "name": "Cà phê Cộng Đà Nẵng", "lat": 16.0670, "lon": 108.2240, "source_id": "overture:1"}
        ])
        matched, kind = idx.match({"name": "Ca Phe Cong Da Nang", "lat": 16.0671, "lon": 108.2241, "source_id": "fsq:99"})
        self.assertIsNotNone(matched)
        self.assertIn(kind, ("exact_name_geo", "probable_geo_fuzzy"))

        unmatched, _ = idx.match({"name": "Khách sạn Hoàn Hảo", "lat": 16.0900, "lon": 108.2500, "source_id": "fsq:100"})
        self.assertIsNone(unmatched)

    def test_recommendation_score_formula_bounds_and_api_exposure(self):
        res = compute_recommendation_score(
            relevance_r=80.0,
            completeness_q=60.0,
            preference_p=90.0,
            accessibility_a=70.0,
            freshness_f=100.0,
            category="dia_danh",
        )
        # 0.30*80 + 0.25*60 + 0.20*90 + 0.15*70 + 0.10*100 = 24 + 15 + 18 + 10.5 + 10 = 77.5
        self.assertEqual(res["score"], 77.5)
        self.assertEqual(res["label"], RECOMMENDATION_LABEL)
        self.assertEqual(res["tier"], 2)

        clamped = compute_recommendation_score(
            relevance_r=150.0, completeness_q=150.0, preference_p=150.0, accessibility_a=150.0, freshness_f=150.0
        )
        self.assertEqual(clamped["score"], 100.0)

        api_res = self.client.get(f"/api/v1/places/{self.poi.pk}/")
        self.assertEqual(api_res.status_code, 200)
        payload = api_res.json()
        self.assertEqual(payload["rating_display"], "Chưa có đánh giá")
        self.assertEqual(payload["recommendation_label"], RECOMMENDATION_LABEL)
        self.assertGreater(payload["recommendation_score"], 0)
        self.assertIn("data_quality_score", payload)
        self.assertIn("data_tier", payload)

    def test_open_place_enrichment_provenance_and_30_day_ttl(self):
        cache.clear()
        calls = {"wiki": 0, "wd": 0, "overpass": 0}

        def fake_wiki(title: str):
            calls["wiki"] += 1
            return {
                "title": "Bảo tàng Điêu khắc Chăm",
                "extract": "Bảo tàng Điêu khắc Chăm lưu giữ bộ sưu tập hiện vật Chăm Pa lớn nhất Việt Nam.",
                "url": "https://vi.wikipedia.org/wiki/B%E1%BA%A3o_t%C3%A0ng_%C4%90i%C3%AAu_kh%E1%BA%AFc_Ch%C4%83m",
                "wikibase_item": "Q10742856",
                "image_url": None,
            }

        def fake_wd(qid: str):
            calls["wd"] += 1
            return {
                "qid": qid,
                "website": "https://chammuseum.vn",
                "wikimedia_image": "https://commons.wikimedia.org/wiki/Special:FilePath/ChamMuseum.jpg",
                "description": "Bảo tàng tại Đà Nẵng",
            }

        def fake_overpass(lat: float, lng: float, name: str):
            calls["overpass"] += 1
            return {"opening_hours": "Mo-Su 07:00-17:00", "wheelchair": "yes", "fee": "yes"}

        enr1 = enrich_place_on_demand(
            self.poi,
            allow_network=True,
            wiki_fetcher=fake_wiki,
            wikidata_fetcher=fake_wd,
            overpass_fetcher=fake_overpass,
        )
        self.assertEqual(calls, {"wiki": 1, "wd": 1, "overpass": 1})
        self.assertEqual(enr1["opening_hours"], "Mo-Su 07:00-17:00")
        self.assertEqual(self.poi.website, "https://chammuseum.vn")
        self.assertIn("hiện vật Chăm Pa", self.poi.moTa)

        sources = collect_provenance_sources(self.poi.dacDiem, self.poi.osm_source_id)
        self.assertIn("Wikipedia", sources)
        self.assertIn("Wikidata", sources)
        self.assertIn("OpenStreetMap", sources)

        # Second call within 30-day TTL must NOT hit external fetchers again
        enr2 = enrich_place_on_demand(
            self.poi,
            allow_network=True,
            wiki_fetcher=fake_wiki,
            wikidata_fetcher=fake_wd,
            overpass_fetcher=fake_overpass,
        )
        self.assertEqual(calls, {"wiki": 1, "wd": 1, "overpass": 1})
        self.assertEqual(enr2["wikidata_id"], "Q10742856")

    def test_jsonld_crawler_extraction_and_captcha_guard(self):
        html = """
        <!doctype html><html><head>
        <script type="application/ld+json">
        {
          "@context": "https://schema.org",
          "@type": "Restaurant",
          "name": "Bếp Quê Đà Nẵng",
          "description": "Nhà hàng ẩm thực miền Trung truyền thống phục vụ cả ngày.",
          "priceRange": "$$",
          "telephone": "+84-236-3888999",
          "openingHoursSpecification": [{
            "@type": "OpeningHoursSpecification",
            "dayOfWeek": ["Monday", "Tuesday"],
            "opens": "08:00:00",
            "closes": "22:00:00"
          }]
        }
        </script>
        </head><body><h1>Bếp Quê</h1></body></html>
        """
        parsed = crawl_poi_jsonld.extract_schema_org_from_html(html, "https://bepque.example.vn")
        self.assertEqual(parsed["schema_type"], "Restaurant")
        self.assertEqual(parsed["price_range"], "$$")
        self.assertEqual(parsed["opens"], "08:00")
        self.assertEqual(parsed["closes"], "22:00")
        self.assertIn("ẩm thực miền Trung", parsed["description"])

        self.assertTrue(crawl_poi_jsonld.is_captcha_or_blocked(403, "Forbidden"))
        self.assertTrue(crawl_poi_jsonld.is_captcha_or_blocked(200, '<div class="cf-turnstile">Verify you are human</div>'))
        self.assertFalse(crawl_poi_jsonld.is_captcha_or_blocked(200, html))

    def test_geoapify_feature_parsing_mapping_hours_and_noise_filter(self):
        from scripts import acquire_geoapify_pois

        sample_feature = {
            "type": "Feature",
            "properties": {
                "name": "Bảo tàng Chứng tích Chiến tranh",
                "categories": ["tourism.sights", "entertainment.museum"],
                "formatted": "28 Võ Văn Tần, Quận 3, TP.HCM",
                "city": "Thành phố Hồ Chí Minh",
                "lat": 10.7795,
                "lon": 106.6921,
                "opening_hours": "Mo-Su 07:30-17:30",
                "website": "https://baotangchungtichchientranh.vn",
                "contact": {"phone": "+84-28-39305587"},
                "wiki_and_media": {"wikipedia": "vi:Bảo tàng Chứng tích Chiến tranh", "wikidata": "Q10742800"},
                "facilities": {"wheelchair": True},
                "datasource": {"raw": {"osm_id": 123456, "osm_type": "way"}},
                "place_id": "geo123",
            },
        }
        parsed = acquire_geoapify_pois.parse_geoapify_feature(sample_feature, province_id_hint=1)
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed["category"], "dia_danh")
        self.assertEqual(parsed["opens"], "07:30")
        self.assertEqual(parsed["closes"], "17:30")
        self.assertEqual(parsed["source_id"], "osm:way:123456")
        self.assertEqual(parsed["website"], "https://baotangchungtichchientranh.vn")

        noise_artwork = {
            "type": "Feature",
            "properties": {
                "name": "Bia đá",
                "categories": ["tourism.attraction.artwork"],
                "lat": 21.0285,
                "lon": 105.8542,
            },
        }
        self.assertIsNone(acquire_geoapify_pois.parse_geoapify_feature(noise_artwork))

        out_of_vn = {
            "type": "Feature",
            "properties": {
                "name": "Eiffel Tower",
                "categories": ["tourism.sights"],
                "lat": 48.8584,
                "lon": 2.2945,
            },
        }
        self.assertIsNone(acquire_geoapify_pois.parse_geoapify_feature(out_of_vn))
