"""Unit and integration tests for HybridSearchService, Reranking, Explore/Chat wiring, and Evaluation Metrics."""
from __future__ import annotations

import math
from unittest.mock import patch

from django.test import TestCase, override_settings
from django.urls import reverse

from apps.places.models import DiaDiem, TinhThanh
from evaluation.metrics import (
    aggregate_metrics,
    id_validity_rate,
    ndcg_at_k,
    percentile_ms,
    precision_at_k,
    recall_at_k,
    reciprocal_rank,
)
from services.hybrid_search import (
    CrossEncoderReranker,
    DenseChromaRetriever,
    FeatureLexicalReranker,
    HybridSearchService,
    classify_query_route,
    fold_vi_accents,
    get_hybrid_search_service,
    haversine_km,
    normalize_vi_accented,
    rrf_fuse,
)


class _FakeChromaCollection:
    def __init__(self, rows):
        self._rows = rows

    def count(self):
        return len(self._rows)

    def query(self, query_texts, n_results=10):
        subset = self._rows[:n_results]
        return {
            "ids": [[r["id"] for r in subset]],
            "metadatas": [[r["meta"] for r in subset]],
            "distances": [[r["dist"] for r in subset]],
        }


@override_settings(
    STORAGES={
        "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
        "staticfiles": {"BACKEND": "django.core.files.storage.StaticFilesStorage"},
    }
)
class HybridSearchAndEvalTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.dn = TinhThanh.objects.create(tenTinhThanh="Thành phố Đà Nẵng", viDo=16.0544, kinhDo=108.2022)
        cls.hn = TinhThanh.objects.create(tenTinhThanh="Thành phố Hà Nội", viDo=21.0285, kinhDo=105.8542)

        cls.cafe_dn = DiaDiem.objects.create(
            tenDiaDiem="Cà phê Sân Vườn Yên Tĩnh",
            moTa="Quán cà phê không gian yên tĩnh nhiều cây xanh tại Đà Nẵng, giá hợp lý.",
            diaChi="12 Nguyễn Du, Hải Châu, Đà Nẵng",
            maTinhThanh=cls.dn,
            loaiDiaDiem="nha_hang",
            viDo=16.0700,
            kinhDo=108.2200,
            giaVe=45000,
            danhGiaTrungBinh=4.8,
            soLuotDanhGia=120,
            trangThai="active",
        )
        cls.hotel_dn = DiaDiem.objects.create(
            tenDiaDiem="Khách sạn Biển Mỹ Khê",
            moTa="Khách sạn cao cấp sát biển Mỹ Khê Đà Nẵng.",
            diaChi="200 Võ Nguyên Giáp, Sơn Trà, Đà Nẵng",
            maTinhThanh=cls.dn,
            loaiDiaDiem="khach_san",
            viDo=16.0580,
            kinhDo=108.2460,
            giaVe=1200000,
            danhGiaTrungBinh=4.6,
            soLuotDanhGia=85,
            trangThai="active",
        )
        cls.pho_hn = DiaDiem.objects.create(
            tenDiaDiem="Phở Gia Truyền Bát Đàn",
            moTa="Quán phở bò truyền thống nổi tiếng ở trung tâm Hà Nội.",
            diaChi="49 Bát Đàn, Hoàn Kiếm, Hà Nội",
            maTinhThanh=cls.hn,
            loaiDiaDiem="nha_hang",
            viDo=21.0338,
            kinhDo=105.8473,
            giaVe=65000,
            danhGiaTrungBinh=4.7,
            soLuotDanhGia=310,
            trangThai="active",
        )
        cls.museum_hn = DiaDiem.objects.create(
            tenDiaDiem="Bảo tàng Lịch sử Quốc gia",
            moTa="Bảo tàng trưng bày hiện vật lịch sử văn hóa Việt Nam.",
            diaChi="1 Tràng Tiền, Hoàn Kiếm, Hà Nội",
            maTinhThanh=cls.hn,
            loaiDiaDiem="dia_danh",
            viDo=21.0245,
            kinhDo=105.8594,
            giaVe=40000,
            danhGiaTrungBinh=4.5,
            soLuotDanhGia=200,
            trangThai="active",
        )

    def setUp(self):
        get_hybrid_search_service().invalidate_cache()

    def test_vietnamese_normalization_and_tiered_routing(self):
        self.assertEqual(normalize_vi_accented("Phở Bát Đàn!"), "pho bat dan".replace("pho", "phở").replace("bat", "bát").replace("dan", "đàn"))
        self.assertEqual(fold_vi_accents("Đà Nẵng — Phở Bò"), "da nang pho bo")

        # Short exact lookup -> fast_lexical
        self.assertEqual(classify_query_route("Bát Đàn"), "fast_lexical")
        self.assertEqual(classify_query_route("Bảo tàng"), "fast_lexical")
        # Natural language / descriptive constraint -> hybrid_rerank
        self.assertEqual(
            classify_query_route("quán cà phê yên tĩnh ở Đà Nẵng"),
            "hybrid_rerank",
        )

    def test_rrf_fusion_math_and_deterministic_ordering(self):
        fused = rrf_fuse([[10, 20, 30], [20, 40, 10]], k=60)
        scores = dict(fused)
        # 10 is rank 1 in list1, rank 3 in list2; 20 is rank 2 in list1, rank 1 in list2
        self.assertAlmostEqual(scores[10], 1 / 61 + 1 / 63, places=8)
        self.assertAlmostEqual(scores[20], 1 / 62 + 1 / 61, places=8)
        self.assertGreater(scores[20], scores[10])
        self.assertEqual([pid for pid, _ in fused[:2]], [20, 10])

    def test_bm25_unaccented_and_typo_tolerance(self):
        svc = HybridSearchService()
        hits = svc.search("pho bat dan", top_k=5)
        self.assertTrue(hits)
        self.assertEqual(hits[0].place_id, self.pho_hn.pk)
        self.assertEqual(hits[0].retrieval_mode, "fast_lexical")

        # Typo variant on name
        typo_hits = svc.search("bao tang lich su quoc gai", top_k=5, force_mode="bm25_only")
        self.assertTrue(any(h.place_id == self.museum_hn.pk for h in typo_hits))

    def test_grounded_id_verification_drops_unverified_chroma_hits_and_reranks(self):
        fake_col = _FakeChromaCollection([
            {"id": "place_9999999", "meta": {"place_id": 9999999, "name": "Hallucinated"}, "dist": 0.05},
            {"id": f"place_{self.cafe_dn.pk}", "meta": {"place_id": self.cafe_dn.pk, "name": self.cafe_dn.tenDiaDiem}, "dist": 0.12},
            {"id": f"place_{self.hotel_dn.pk}", "meta": {"place_id": self.hotel_dn.pk, "name": self.hotel_dn.tenDiaDiem}, "dist": 0.35},
        ])
        dense = DenseChromaRetriever(chroma_collection=fake_col)
        svc = HybridSearchService(dense_retriever=dense, reranker=FeatureLexicalReranker())

        hits = svc.search(
            "quán cà phê yên tĩnh ở Đà Nẵng giá hợp lý",
            province="Đà Nẵng",
            category="nha_hang",
            max_price_vnd=100000,
            min_rating=4.5,
            lat=16.068,
            lng=108.218,
            radius_km=5.0,
            top_k=5,
        )
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0].place_id, self.cafe_dn.pk)
        self.assertEqual(hits[0].retrieval_mode, "hybrid_rerank")
        self.assertNotIn(9999999, [h.place_id for h in hits])
        self.assertGreater(hits[0].rerank_score, 0.0)
        self.assertTrue(hits[0].match_reason)

    def test_cross_encoder_graceful_fallback_and_haversine(self):
        dist = haversine_km(21.0285, 105.8542, 21.0338, 105.8473)
        self.assertLess(dist, 2.0)

        with patch.dict("sys.modules", {"sentence_transformers": None}):
            CrossEncoderReranker._model_load_failed = False
            CrossEncoderReranker._model_instance = None
            ce = CrossEncoderReranker()
            svc = HybridSearchService(reranker=ce)
            hits = svc.search("quán phở bò ngon ở Hà Nội", top_k=3)
            self.assertTrue(any(h.place_id == self.pho_hn.pk for h in hits))

    def test_out_of_scope_query_returns_empty(self):
        svc = HybridSearchService()
        hits = svc.search("Lâu đài băng tuyết ở Nam Cực", top_k=5)
        self.assertEqual(hits, [])

    def test_explore_search_and_chat_endpoints_return_grounded_metadata(self):
        explore_resp = self.client.get(reverse("explore-data"), {"q": "quán cà phê yên tĩnh Đà Nẵng"})
        self.assertEqual(explore_resp.status_code, 200)
        payload = explore_resp.json()
        self.assertEqual(payload["retrieval_mode"], "hybrid_rerank")
        self.assertTrue(payload["places"])
        self.assertEqual(payload["places"][0]["id"], self.cafe_dn.pk)
        self.assertIn("match_reason", payload["places"][0])

        api_resp = self.client.get(reverse("place-search"), {"q": "Phở Gia Truyền Bát Đàn"})
        self.assertEqual(api_resp.status_code, 200)
        api_data = api_resp.json()
        self.assertGreaterEqual(api_data["count"], 1)
        self.assertEqual(api_data["results"][0]["maDiaDiem"], self.pho_hn.pk)

        chat_resp = self.client.post(
            reverse("chat"),
            data={"message": "Tìm quán cà phê yên tĩnh ở Đà Nẵng", "destination": "Đà Nẵng", "use_chatbot": False},
            content_type="application/json",
        )
        self.assertEqual(chat_resp.status_code, 200)
        chat_data = chat_resp.json()
        self.assertTrue(chat_data["sources"])
        self.assertEqual(chat_data["sources"][0]["place_id"], self.cafe_dn.pk)

    def test_evaluation_metrics_exact_values(self):
        retrieved = [101, 202, 303, 404, 505]
        relevant = {202, 404}
        self.assertAlmostEqual(recall_at_k(retrieved, relevant, 5), 1.0)
        self.assertAlmostEqual(recall_at_k(retrieved, relevant, 2), 0.5)
        self.assertAlmostEqual(precision_at_k(retrieved, relevant, 5), 0.4)
        self.assertAlmostEqual(reciprocal_rank(retrieved, relevant), 0.5)

        expected_dcg = 1.0 / math.log2(3) + 1.0 / math.log2(5)
        expected_idcg = 1.0 / math.log2(2) + 1.0 / math.log2(3)
        self.assertAlmostEqual(ndcg_at_k(retrieved, relevant, 10), expected_dcg / expected_idcg, places=6)

        self.assertAlmostEqual(id_validity_rate([101, 202, 999], {101, 202}), 66.67, places=2)
        self.assertAlmostEqual(percentile_ms([10.0, 20.0, 30.0, 40.0], 50.0), 25.0)
        agg = aggregate_metrics(
            [
                {"retrieved_ids": [101, 202], "relevant_ids": [202], "latency_ms": 12.0},
                {"retrieved_ids": [], "relevant_ids": [], "latency_ms": 8.0},
            ],
            {101, 202},
        )
        self.assertEqual(agg["in_scope_queries"], 1)
        self.assertEqual(agg["edge_queries"], 1)
        self.assertEqual(agg["edge_rejection_rate_pct"], 100.0)
        self.assertEqual(agg["id_validity_rate_pct"], 100.0)

    def test_reranker_uses_neutral_prior_for_unrated_poi_and_explore_display(self):
        from services.hybrid_search import FeatureLexicalReranker, POIRecord

        def _rec(pid: int, rating: float) -> POIRecord:
            return POIRecord(
                place_id=pid,
                name="Điểm tham quan Mẫu",
                province_id=self.dn.pk,
                province_name="Thành phố Đà Nẵng",
                province_key="da nang",
                category_code="dia_danh",
                category_display="Địa danh",
                address="Đà Nẵng",
                description="Điểm tham quan",
                dac_diem="",
                rating=rating,
                review_count=0,
                price=0.0,
                lat=16.0544,
                lng=108.2022,
                osm_source_id=None,
                name_acc="điểm tham quan mẫu",
                name_fld="diem tham quan mau",
                addr_fld="da nang",
                prov_fld="da nang",
            )

        reranker = FeatureLexicalReranker()
        cands = [
            {"record": _rec(1, 0.0), "rrf_score": 0.5, "bm25_score": 1.0, "vector_score": 0.5, "distance_km": None},
            {"record": _rec(2, 4.0), "rrf_score": 0.5, "bm25_score": 1.0, "vector_score": 0.5, "distance_km": None},
            {"record": _rec(3, 2.5), "rrf_score": 0.5, "bm25_score": 1.0, "vector_score": 0.5, "distance_km": None},
        ]
        ranked = reranker.rerank("điểm tham quan mẫu", cands)
        by_id = {c["record"].place_id: c["rerank_score"] for c in ranked}
        self.assertAlmostEqual(by_id[1], by_id[2], places=6)
        self.assertGreater(by_id[1], by_id[3])

        DiaDiem.objects.create(
            maTinhThanh=self.dn,
            tenDiaDiem="Quán Mới Chưa Đánh Giá",
            loaiDiaDiem="nha_hang",
            diaChi="Đà Nẵng",
            moTa="Quán mới",
            viDo=16.06,
            kinhDo=108.21,
            danhGiaTrungBinh=0.0,
            trangThai="active",
        )
        res = self.client.get("/places/explore-data/", {"q": "Quán Mới Chưa Đánh Giá"})
        self.assertEqual(res.status_code, 200)
        places = res.json()["places"]
        self.assertTrue(places)
        self.assertEqual(places[0]["rating_display"], "Chưa có đánh giá")

    def test_e5_embedding_prefix_and_structured_document_formatting(self):
        from services.chroma_embeddings import (
            MultilingualOnnxEmbeddingFunction,
            build_place_document_text,
            build_place_metadata,
            format_e5_passage,
            format_e5_query,
        )

        self.assertEqual(
            format_e5_passage("Hồ Xuân Hương", "intfloat/multilingual-e5-small"),
            "passage: Hồ Xuân Hương",
        )
        self.assertEqual(
            format_e5_query("cà phê yên tĩnh", "intfloat/multilingual-e5-small"),
            "query: cà phê yên tĩnh",
        )
        self.assertEqual(format_e5_passage("Hồ Xuân Hương", "BAAI/bge-m3"), "Hồ Xuân Hương")
        self.assertEqual(format_e5_query("cà phê yên tĩnh", "BAAI/bge-m3"), "cà phê yên tĩnh")

        captured = []

        def fake_encode(texts, *, sub_batch_size=64):
            captured.append(list(texts))
            return [[0.1, 0.2] for _ in texts]

        ef = MultilingualOnnxEmbeddingFunction(model_name="intfloat/multilingual-e5-small")
        with patch.object(ef, "_encode_batch", side_effect=fake_encode):
            doc_vecs = ef(["Chùa Linh Ứng"])
            qry_vecs = ef.embed_query(["chùa đẹp ở Đà Nẵng"])

        self.assertEqual(len(doc_vecs), 1)
        self.assertEqual(len(qry_vecs), 1)
        self.assertEqual(captured[0], ["passage: Chùa Linh Ứng"])
        self.assertEqual(captured[1], ["query: chùa đẹp ở Đà Nẵng"])

        doc_text = build_place_document_text(self.cafe_dn)
        self.assertIn("Cà phê Sân Vườn Yên Tĩnh", doc_text)
        self.assertIn("Loại:", doc_text)
        self.assertIn("Địa chỉ:", doc_text)
        self.assertIn("Mô tả:", doc_text)

        meta = build_place_metadata(self.cafe_dn)
        for key in ("maDiaDiem", "maTinhThanh", "loaiDiaDiem", "trangThai", "viDo", "kinhDo"):
            self.assertIn(key, meta)
        self.assertEqual(meta["maDiaDiem"], self.cafe_dn.pk)
        self.assertEqual(meta["loaiDiaDiem"], "nha_hang")
        self.assertEqual(meta["trangThai"], "active")

    def test_cross_encoder_clamps_top_k_rerank_and_timeout_fallback(self):
        import time

        ce = CrossEncoderReranker(top_k_rerank=99, timeout_seconds=0.2)
        self.assertEqual(ce.top_k_rerank, 36)

        class _SlowModel:
            def predict(self, pairs):
                time.sleep(0.35)
                return [0.9 for _ in pairs]

        svc = HybridSearchService(reranker=ce)
        self.assertAlmostEqual(svc.bm25_weight, 0.65, places=6)
        self.assertAlmostEqual(svc.dense_weight, 0.35, places=6)
        with patch.object(ce, "_get_model", return_value=_SlowModel()):
            hits = svc.search("quán cà phê yên tĩnh ở Đà Nẵng", top_k=3)

        self.assertTrue(hits)
        self.assertEqual(hits[0].place_id, self.cafe_dn.pk)

    def test_weighted_rrf_favors_bm25_default_weights(self):
        from services.hybrid_search import rrf_fuse

        fused = rrf_fuse([[101, 202], [202, 101]], weights=[0.65, 0.35])
        self.assertEqual(fused[0][0], 101)
        self.assertGreater(fused[0][1], fused[1][1])
