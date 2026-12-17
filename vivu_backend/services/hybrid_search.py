"""Hybrid Search Engine (BM25 + Dense Vector + RRF) and Reranking Layer for Vi Vu."""
from __future__ import annotations

import concurrent.futures
import json
import logging
import math
import os
import re
import threading
import time
import unicodedata
from abc import ABC, abstractmethod
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Iterable, Optional

from django.conf import settings
from django.db import connection
from django.db.models import Max

logger = logging.getLogger(__name__)

EARTH_RADIUS_KM = 6371.0088
DEFAULT_RRF_K = 60
DEFAULT_BM25_RRF_WEIGHT = float(os.getenv("HYBRID_BM25_WEIGHT", "0.65"))
DEFAULT_DENSE_RRF_WEIGHT = float(os.getenv("HYBRID_DENSE_WEIGHT", "0.35"))
DEFAULT_CROSS_ENCODER_TOP_K = max(1, int(os.getenv("HYBRID_TOP_K_RERANK", "36")))

_PUNCT_RE = re.compile(r"[^\w\s]", re.UNICODE)
_MULTI_SPACE_RE = re.compile(r"\s+")

_VI_STOPWORDS = frozenset({
    "va", "la", "cua", "o", "tai", "trong", "cho", "voi", "den", "tu",
    "nhung", "cac", "mot", "nhieu", "rat", "khong", "co", "duoc", "nhu",
    "nao", "dau", "gi", "hay", "hoac", "theo", "ve", "tren", "duoi", "khi",
    "de", "ma", "thi", "roi", "nhe", "a", "nha", "minh", "ban", "toi",
    "muon", "tim", "goi", "y", "len", "lich", "trinh", "di", "du",
})

_INTENT_DESCRIPTORS = frozenset({
    "yen tinh", "lang man", "dep", "ngon", "gia re", "ngan sach", "thap",
    "cao cap", "gia dinh", "tre em", "cap doi", "checkin", "check in",
    "view", "hoang hon", "binh minh", "gan", "quanh", "dac san", "co kinh",
    "song ao", "chill", "trai nghiem", "thich hop", "nen di", "goi y",
    "tot nhat", "noi tieng", "khong gian", "am thuc", "phong canh",
    "tam bien", "leo nui", "nghi duong", "thoang mat", "sang trong",
    "binh dan", "phai chang", "yen binh", "dong duc", "mua sam",
    "kham pha", "tham quan", "truyen thong", "dac trung",
})

_QUESTION_MARKERS = frozenset({"o dau", "nao", "gi", "cho", "sao", "nhu the nao", "bao nhieu"})

_CATEGORY_SYNONYMS: dict[str, tuple[str, ...]] = {
    "nha_hang": ("nha hang", "quan an", "am thuc", "ca phe", "cafe", "coffee", "an uong", "dac san", "pho", "bun", "hai san", "tra sua", "bar", "bia"),
    "khach_san": ("khach san", "hotel", "resort", "homestay", "luu tru", "nghi duong", "villa", "hostel", "nha nghi"),
    "dia_danh": ("dia danh", "danh lam thang canh", "tham quan", "di tich", "chua", "den", "bao tang", "cong vien", "bai bien", "vinh", "nui", "thac", "hang dong", "ho", "pho co"),
    "giai_tri": ("giai tri", "khu vui choi", "cong vien giai tri", "rap chieu phim", "karaoke", "spa", "vui choi"),
    "mua_sam": ("mua sam", "cho", "trung tam thuong mai", "cua hang", "dac san lam qua", "shopping", "sieu thi"),
    "khac": ("khac", "dich vu", "tien ich"),
}

_CATEGORY_ALIASES: dict[str, str] = {
    "dia_danh": "dia_danh",
    "attraction": "dia_danh",
    "landmark": "dia_danh",
    "nha_hang": "nha_hang",
    "restaurant": "nha_hang",
    "food": "nha_hang",
    "cafe": "nha_hang",
    "khach_san": "khach_san",
    "hotel": "khach_san",
    "accommodation": "khach_san",
    "giai_tri": "giai_tri",
    "entertainment": "giai_tri",
    "mua_sam": "mua_sam",
    "shopping": "mua_sam",
    "khac": "khac",
    "other": "khac",
}

_PROVINCE_ALIASES: dict[str, tuple[str, ...]] = {
    "sai gon": ("ho chi minh", "thanh pho ho chi minh"),
    "tphcm": ("ho chi minh", "thanh pho ho chi minh"),
    "tp hcm": ("ho chi minh", "thanh pho ho chi minh"),
    "ha noi": ("ha noi", "thanh pho ha noi"),
    "da nang": ("da nang", "thanh pho da nang"),
    "hai phong": ("hai phong", "thanh pho hai phong"),
    "can tho": ("can tho", "thanh pho can tho"),
    "da lat": ("lam dong", "da lat"),
    "hoi an": ("quang nam", "da nang", "hoi an"),
    "hue": ("thua thien hue", "hue"),
    "ha long": ("quang ninh", "ha long", "hai phong"),
    "nha trang": ("khanh hoa", "nha trang"),
    "phan thiet": ("binh thuan", "phan thiet", "mui ne"),
    "mui ne": ("binh thuan", "mui ne"),
    "phu quoc": ("kien giang", "phu quoc"),
    "vung tau": ("ba ria vung tau", "vung tau"),
    "sa pa": ("lao cai", "sa pa", "sapa"),
    "sapa": ("lao cai", "sa pa", "sapa"),
    "cat ba": ("hai phong", "cat ba"),
    "bien hoa": ("dong nai", "bien hoa"),
}


def normalize_vi_accented(text: str) -> str:
    """Lowercase and normalize Vietnamese text while preserving diacritics."""
    if not text:
        return ""
    cleaned = unicodedata.normalize("NFKC", str(text)).lower()
    cleaned = _PUNCT_RE.sub(" ", cleaned)
    return _MULTI_SPACE_RE.sub(" ", cleaned).strip()


def fold_vi_accents(text: str) -> str:
    """Fold Vietnamese diacritics (including đ -> d) to ASCII-safe lowercase."""
    if not text:
        return ""
    text = unicodedata.normalize("NFKC", str(text)).replace("đ", "d").replace("Đ", "D")
    decomposed = unicodedata.normalize("NFKD", text)
    stripped = "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")
    stripped = stripped.lower()
    stripped = _PUNCT_RE.sub(" ", stripped)
    return _MULTI_SPACE_RE.sub(" ", stripped).strip()


def normalize_province_key(name: str) -> str:
    """Normalize province/city names for reliable matching across formats."""
    folded = fold_vi_accents(name)
    for prefix in ("thanh pho ", "thu do ", "tinh ", "tp "):
        if folded.startswith(prefix):
            folded = folded[len(prefix):]
    if folded.endswith(" city"):
        folded = folded[:-5]
    return folded.strip()


def tokenize_dual(text: str, *, drop_stopwords: bool = False) -> tuple[list[str], list[str]]:
    """Return (accented_tokens, folded_tokens) for dual Vietnamese matching."""
    acc = normalize_vi_accented(text)
    fld = fold_vi_accents(text)
    acc_tokens = [tok for tok in acc.split() if len(tok) >= 1]
    fld_tokens = [tok for tok in fld.split() if len(tok) >= 1]
    if drop_stopwords and len(fld_tokens) > 3:
        kept_pairs = [
            (a, f)
            for a, f in zip(acc_tokens, fld_tokens)
            if f not in _VI_STOPWORDS
        ]
        if kept_pairs:
            acc_tokens = [p[0] for p in kept_pairs]
            fld_tokens = [p[1] for p in kept_pairs]
    return acc_tokens, fld_tokens


def char_trigrams(text: str) -> set[str]:
    """Build character 3-grams from folded text for lightweight typo tolerance."""
    folded = f" {fold_vi_accents(text)} "
    if len(folded) < 3:
        return {folded.strip()} if folded.strip() else set()
    return {folded[i : i + 3] for i in range(len(folded) - 2)}


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Compute great-circle distance in kilometers using Haversine formula."""
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lam = math.radians(lon2 - lon1)
    a = (
        math.sin(d_phi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(d_lam / 2.0) ** 2
    )
    return 2.0 * EARTH_RADIUS_KM * math.asin(min(1.0, math.sqrt(max(0.0, a))))


def classify_query_route(
    query: str,
    *,
    force_mode: Optional[str] = None,
) -> str:
    """Tiered query router: short exact lookups take fast_lexical; NL/constraints take hybrid_rerank."""
    if force_mode in {"fast_lexical", "hybrid_rrf", "hybrid_rerank", "bm25_only", "vector_only"}:
        return force_mode

    folded = fold_vi_accents(query)
    if not folded:
        return "fast_lexical"

    tokens = folded.split()
    has_question = "?" in query or any(
        f" {marker} " in f" {folded} " for marker in _QUESTION_MARKERS
    )
    has_descriptor = any(
        f" {desc} " in f" {folded} " for desc in _INTENT_DESCRIPTORS
    )

    if 1 <= len(tokens) <= 3 and not has_question and not has_descriptor:
        return "fast_lexical"
    return "hybrid_rerank"


def rrf_fuse(
    ranked_lists: list[list[int]],
    *,
    k: int = DEFAULT_RRF_K,
    weights: Optional[list[float]] = None,
) -> list[tuple[int, float]]:
    """Reciprocal Rank Fusion over one or more ranked ID lists."""
    if not ranked_lists:
        return []
    if weights is None:
        weights = [1.0] * len(ranked_lists)
    scores: dict[int, float] = defaultdict(float)
    for weight, doc_list in zip(weights, ranked_lists):
        if weight <= 0:
            continue
        for rank_idx, doc_id in enumerate(doc_list, start=1):
            scores[int(doc_id)] += float(weight) / (k + rank_idx)
    return sorted(scores.items(), key=lambda item: (-item[1], item[0]))


def _parse_sources(osm_source_id: Optional[str], dac_diem: str) -> list[str]:
    from services.open_place_enrichment import collect_provenance_sources

    return collect_provenance_sources(dac_diem, osm_source_id)


@dataclass(slots=True)
class POIRecord:
    place_id: int
    name: str
    province_id: int
    province_name: str
    province_key: str
    category_code: str
    category_display: str
    address: str
    description: str
    dac_diem: str
    rating: float
    review_count: int
    price: Optional[float]
    lat: Optional[float]
    lng: Optional[float]
    osm_source_id: Optional[str]
    website: str = ""
    phone: str = ""
    sources: list[str] = field(default_factory=list)
    name_acc: str = ""
    name_fld: str = ""
    addr_fld: str = ""
    prov_fld: str = ""
    trigrams: set[str] = field(default_factory=set)


@dataclass(slots=True)
class HybridSearchResult:
    place_id: int
    name: str
    province: str
    province_id: int
    category_code: str
    category: str
    address: str
    description: str
    rating: float
    price: Optional[float]
    lat: Optional[float]
    lng: Optional[float]
    distance_km: Optional[float]
    bm25_score: float
    vector_score: float
    rrf_score: float
    rerank_score: float
    retrieval_mode: str
    match_reason: str
    sources: list[str]
    recommendation_score: float = 0.0
    recommendation_label: str = "Độ phù hợp đề xuất"
    data_tier: int = 2

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class VietnameseBM25Index:
    """Fast in-memory inverted-index BM25Okapi over dual accented + accent-folded Vietnamese tokens."""

    def __init__(self, k1: float = 1.5, b: float = 0.75):
        self.k1 = k1
        self.b = b
        self.records: list[POIRecord] = []
        self.id_to_idx: dict[int, int] = {}
        self.record_by_id: dict[int, POIRecord] = {}
        self._acc_postings: dict[str, list[tuple[int, int]]] = defaultdict(list)
        self._fld_postings: dict[str, list[tuple[int, int]]] = defaultdict(list)
        self._acc_idf: dict[str, float] = {}
        self._fld_idf: dict[str, float] = {}
        self._acc_doc_lens: list[int] = []
        self._fld_doc_lens: list[int] = []
        self._acc_avgdl: float = 1.0
        self._fld_avgdl: float = 1.0
        self.num_docs: int = 0

    def build(self, records: Iterable[POIRecord]) -> None:
        self.records = list(records)
        self.num_docs = len(self.records)
        self.id_to_idx.clear()
        self.record_by_id.clear()
        self._acc_postings.clear()
        self._fld_postings.clear()
        self._acc_idf.clear()
        self._fld_idf.clear()
        self._acc_doc_lens = [0] * self.num_docs
        self._fld_doc_lens = [0] * self.num_docs

        if self.num_docs == 0:
            self._acc_avgdl = 1.0
            self._fld_avgdl = 1.0
            return

        total_acc_len = 0
        total_fld_len = 0

        for idx, rec in enumerate(self.records):
            self.id_to_idx[rec.place_id] = idx
            self.record_by_id[rec.place_id] = rec

            cat_syns = " ".join(_CATEGORY_SYNONYMS.get(rec.category_code, ()))
            # Field-weighted token counts without repeating huge strings
            acc_counts: Counter[str] = Counter()
            fld_counts: Counter[str] = Counter()

            fields_with_weights = (
                (rec.name, 3),
                (rec.province_name, 2),
                (rec.address, 2),
                (f"{rec.category_display} {cat_syns}", 2),
                (rec.description[:600], 1),
                (rec.dac_diem[:300], 1),
            )
            for text_val, weight in fields_with_weights:
                if not text_val:
                    continue
                a_toks, f_toks = tokenize_dual(text_val, drop_stopwords=False)
                for tok in a_toks:
                    acc_counts[tok] += weight
                for tok in f_toks:
                    fld_counts[tok] += weight

            acc_len = sum(acc_counts.values())
            fld_len = sum(fld_counts.values())
            self._acc_doc_lens[idx] = acc_len
            self._fld_doc_lens[idx] = fld_len
            total_acc_len += acc_len
            total_fld_len += fld_len

            for term, tf in acc_counts.items():
                self._acc_postings[term].append((idx, tf))
            for term, tf in fld_counts.items():
                self._fld_postings[term].append((idx, tf))

        self._acc_avgdl = max(1.0, total_acc_len / self.num_docs)
        self._fld_avgdl = max(1.0, total_fld_len / self.num_docs)

        for term, plist in self._acc_postings.items():
            df = len(plist)
            self._acc_idf[term] = math.log(1.0 + (self.num_docs - df + 0.5) / (df + 0.5))

        for term, plist in self._fld_postings.items():
            df = len(plist)
            self._fld_idf[term] = math.log(1.0 + (self.num_docs - df + 0.5) / (df + 0.5))

    def _score_postings(
        self,
        tokens: list[str],
        postings: dict[str, list[tuple[int, int]]],
        idf_map: dict[str, float],
        doc_lens: list[int],
        avgdl: float,
        weight: float,
        scores: dict[int, float],
        candidate_indices: Optional[set[int]],
    ) -> None:
        k1 = self.k1
        b = self.b
        for term in dict.fromkeys(tokens):
            plist = postings.get(term)
            if not plist:
                continue
            idf = idf_map[term] * weight
            for idx, tf in plist:
                if candidate_indices is not None and idx not in candidate_indices:
                    continue
                dl = doc_lens[idx]
                denom = tf + k1 * (1.0 - b + b * (dl / avgdl))
                scores[idx] += idf * ((tf * (k1 + 1.0)) / denom)

    def search(
        self,
        query: str,
        *,
        top_k: int = 50,
        allowed_ids: Optional[set[int]] = None,
        allow_trigram_fallback: bool = True,
    ) -> list[tuple[int, float]]:
        """Score POIs with dual accented + folded BM25 and optional trigram typo fallback."""
        if self.num_docs == 0 or not query or not query.strip():
            return []

        acc_tokens, fld_tokens = tokenize_dual(query, drop_stopwords=True)
        if not fld_tokens:
            return []

        candidate_indices: Optional[set[int]] = None
        if allowed_ids is not None:
            candidate_indices = {
                self.id_to_idx[pid] for pid in allowed_ids if pid in self.id_to_idx
            }
            if not candidate_indices:
                return []

        scores: dict[int, float] = defaultdict(float)
        self._score_postings(
            acc_tokens,
            self._acc_postings,
            self._acc_idf,
            self._acc_doc_lens,
            self._acc_avgdl,
            1.15,
            scores,
            candidate_indices,
        )
        self._score_postings(
            fld_tokens,
            self._fld_postings,
            self._fld_idf,
            self._fld_doc_lens,
            self._fld_avgdl,
            1.0,
            scores,
            candidate_indices,
        )

        # Phrase match boost on POI name for multi-word queries
        q_acc = normalize_vi_accented(query)
        q_fld = fold_vi_accents(query)
        if len(fld_tokens) >= 2:
            for idx in list(scores.keys()):
                rec = self.records[idx]
                if q_acc and q_acc in rec.name_acc:
                    scores[idx] += 8.0
                elif q_fld and q_fld in rec.name_fld:
                    scores[idx] += 6.0

        # Typo-tolerant trigram fallback when exact token matches are scarce
        if allow_trigram_fallback and len(scores) < min(5, top_k) and len(q_fld) >= 4:
            q_tri = char_trigrams(q_fld)
            if q_tri:
                iter_indices = (
                    candidate_indices
                    if candidate_indices is not None
                    else range(self.num_docs)
                )
                for idx in iter_indices:
                    if idx in scores:
                        continue
                    rec = self.records[idx]
                    if not rec.trigrams:
                        continue
                    inter = len(q_tri & rec.trigrams)
                    if inter == 0:
                        continue
                    jaccard = inter / len(q_tri | rec.trigrams)
                    if jaccard >= 0.28:
                        scores[idx] += jaccard * 4.5

        ranked = sorted(
            ((self.records[idx].place_id, float(sc)) for idx, sc in scores.items()),
            key=lambda item: (-item[1], item[0]),
        )
        return ranked[:top_k]


class DenseChromaRetriever:
    """Lazy, thread-safe ChromaDB dense retriever with timeout and graceful fallback."""

    def __init__(
        self,
        persist_directory: Optional[str] = None,
        collection_name: str = "vietnam_places",
        timeout_seconds: Optional[float] = None,
        chroma_collection: Any = None,
    ):
        self.collection_name = collection_name
        self.persist_directory = persist_directory
        self.timeout_seconds = float(
            timeout_seconds
            if timeout_seconds is not None
            else os.getenv("CHROMA_QUERY_TIMEOUT_SECONDS", "3.0")
        )
        self._injected_collection = chroma_collection
        self._collection = chroma_collection
        self._init_attempted = chroma_collection is not None
        self._qdrant_client = None
        self._qdrant_init_attempted = chroma_collection is not None
        self._lock = threading.Lock()
        self._executor = concurrent.futures.ThreadPoolExecutor(
            max_workers=1, thread_name_prefix="vivu-chroma"
        )

    @staticmethod
    def _is_in_memory_test_db() -> bool:
        try:
            db_name = str(connection.settings_dict.get("NAME") or "")
        except Exception:
            db_name = ""
        return db_name == ":memory:" or db_name.startswith("file:memorydb_")

    @staticmethod
    def _resolve_persist_dir(explicit: Optional[str]) -> Path:
        repo_root = Path(__file__).resolve().parents[2]
        cache_dir = Path(
            os.getenv("CHROMADB_DOWNLOAD_CACHE")
            or os.getenv("HF_HOME")
            or (repo_root / "vivu_backend" / "vector_db_data" / ".cache")
        )
        if not cache_dir.is_absolute():
            cache_dir = (repo_root / cache_dir).resolve()
        cache_dir.mkdir(parents=True, exist_ok=True)
        os.environ.setdefault("HF_HOME", str(cache_dir))
        os.environ.setdefault("CHROMADB_DOWNLOAD_CACHE", str(cache_dir))

        configured = (
            explicit
            or os.getenv("CHROMA_PERSIST_DIRECTORY")
            or os.getenv("VECTOR_DB_PATH")
            or "vivu_backend/vector_db"
        )
        path = Path(configured)
        if not path.is_absolute():
            path = (repo_root / path).resolve()
        return path

    def _get_collection(self) -> Any:
        if self._injected_collection is not None:
            return self._injected_collection
        if self._is_in_memory_test_db():
            return None
        if self._init_attempted:
            return self._collection

        with self._lock:
            if self._init_attempted:
                return self._collection
            self._init_attempted = True
            try:
                import chromadb
                from chromadb.config import Settings as ChromaSettings

                chroma_host = os.getenv("CHROMA_HOST")
                if chroma_host:
                    chroma_port = int(os.getenv("CHROMA_PORT", "8000"))
                    client = chromadb.HttpClient(host=chroma_host, port=chroma_port)
                else:
                    persist_dir = self._resolve_persist_dir(self.persist_directory)
                    if not persist_dir.exists():
                        logger.warning("Chroma persist directory not found: %s", persist_dir)
                        return None
                    client = chromadb.PersistentClient(
                        path=str(persist_dir),
                        settings=ChromaSettings(anonymized_telemetry=False),
                    )
                from services.chroma_embeddings import get_chroma_embedding_function
                ef = get_chroma_embedding_function()
                self._collection = client.get_collection(
                    name=self.collection_name,
                    embedding_function=ef,
                )
                logger.info(
                    "HybridSearch loaded Chroma collection '%s' (%s embeddings)",
                    self.collection_name,
                    self._collection.count(),
                )
            except Exception as exc:
                logger.warning("ChromaDB unavailable for dense retrieval: %s", exc)
                self._collection = None
            return self._collection

    @staticmethod
    def _extract_place_id(metadata: Optional[dict[str, Any]], raw_id: Any) -> Optional[int]:
        if isinstance(metadata, dict):
            for key in ("place_id", "maDiaDiem", "source_id"):
                val = metadata.get(key)
                if val is not None and str(val).strip().isdigit():
                    return int(str(val).strip())
        if raw_id is not None:
            raw_str = str(raw_id).strip()
            if raw_str.isdigit():
                return int(raw_str)
            if raw_str.startswith("place_") and raw_str[6:].isdigit():
                return int(raw_str[6:])
        return None

    def _get_qdrant_client(self) -> Any:
        if self._injected_collection is not None or self._is_in_memory_test_db():
            return None
        qdrant_url = os.getenv("QDRANT_URL", "").strip()
        if not qdrant_url:
            return None
        if self._qdrant_init_attempted:
            return self._qdrant_client
        with self._lock:
            if self._qdrant_init_attempted:
                return self._qdrant_client
            self._qdrant_init_attempted = True
            try:
                from qdrant_client import QdrantClient
                from services.chroma_embeddings import get_chroma_embedding_function

                api_key = os.getenv("QDRANT_API_KEY", "").strip() or None
                self._qdrant_client = QdrantClient(
                    url=qdrant_url,
                    api_key=api_key,
                    timeout=max(2.0, self.timeout_seconds),
                )
                # Pre-warm ONNX tokenizer/session during client init so cold-start
                # model loading does not consume the per-query timeout budget.
                try:
                    get_chroma_embedding_function()._ensure_loaded()
                except Exception:
                    pass
            except Exception as exc:
                logger.warning("Qdrant client unavailable, falling back to ChromaDB: %s", exc)
                self._qdrant_client = None
            return self._qdrant_client

    def _query_qdrant_sync(
        self,
        client: Any,
        collection_name: str,
        query: str,
        n_results: int,
        valid_ids: Optional[set[int]] = None,
    ) -> list[Any]:
        from qdrant_client.models import Filter, HasIdCondition
        from services.chroma_embeddings import get_chroma_embedding_function

        ef = get_chroma_embedding_function()
        qvec = ef.embed_query([query])[0]
        if hasattr(qvec, "tolist"):
            qvec = qvec.tolist()
        else:
            qvec = [float(x) for x in qvec]
        query_filter = None
        if valid_ids and len(valid_ids) <= 15000:
            query_filter = Filter(must=[HasIdCondition(has_id=[int(pid) for pid in valid_ids])])
        resp = client.query_points(
            collection_name=collection_name,
            query=qvec,
            query_filter=query_filter,
            limit=n_results,
            with_payload=True,
        )
        return list(getattr(resp, "points", []) or [])

    def _query_sync(self, collection: Any, query: str, n_results: int) -> dict[str, Any]:
        with self._lock:
            return collection.query(query_texts=[query], n_results=n_results)

    def search(
        self,
        query: str,
        *,
        n_results: int = 80,
        valid_ids: Optional[set[int]] = None,
    ) -> list[tuple[int, float]]:
        if not query or not query.strip():
            return []

        qdrant_client = self._get_qdrant_client()
        if qdrant_client is not None:
            qdrant_collection = (
                os.getenv("QDRANT_COLLECTION", "vietnam_places_e5_small").strip()
                or "vietnam_places_e5_small"
            )
            try:
                future = self._executor.submit(
                    self._query_qdrant_sync,
                    qdrant_client,
                    qdrant_collection,
                    query,
                    n_results,
                    valid_ids,
                )
                points = future.result(timeout=self.timeout_seconds)
                qdrant_best: dict[int, float] = {}
                for hit in points:
                    payload = getattr(hit, "payload", None) or {}
                    pid = self._extract_place_id(payload, getattr(hit, "id", None))
                    if pid is None:
                        continue
                    if valid_ids is not None and pid not in valid_ids:
                        continue
                    score = max(0.0, min(1.0, float(getattr(hit, "score", 0.0))))
                    if pid not in qdrant_best or score > qdrant_best[pid]:
                        qdrant_best[pid] = score
                if qdrant_best:
                    return sorted(qdrant_best.items(), key=lambda item: (-item[1], item[0]))
            except concurrent.futures.TimeoutError:
                logger.warning("Qdrant query timed out after %.2fs; falling back to ChromaDB", self.timeout_seconds)
            except Exception as exc:
                logger.warning("Qdrant query failed, falling back to ChromaDB: %s", exc)

        collection = self._get_collection()
        if collection is None:
            return []

        try:
            future = self._executor.submit(self._query_sync, collection, query, n_results)
            raw = future.result(timeout=self.timeout_seconds)
        except concurrent.futures.TimeoutError:
            logger.warning("ChromaDB query timed out after %.2fs", self.timeout_seconds)
            return []
        except Exception as exc:
            logger.warning("ChromaDB query failed, falling back gracefully: %s", exc)
            return []

        metadatas = (raw.get("metadatas") or [[]])[0]
        ids = (raw.get("ids") or [[]])[0]
        distances = (raw.get("distances") or [[]])[0]

        best_by_id: dict[int, float] = {}
        for idx, meta in enumerate(metadatas):
            raw_id = ids[idx] if idx < len(ids) else None
            pid = self._extract_place_id(meta, raw_id)
            if pid is None:
                continue
            if valid_ids is not None and pid not in valid_ids:
                continue
            dist = float(distances[idx]) if idx < len(distances) else 1.0
            sim = max(0.0, 1.0 - dist)
            if pid not in best_by_id or sim > best_by_id[pid]:
                best_by_id[pid] = sim

        return sorted(best_by_id.items(), key=lambda item: (-item[1], item[0]))


class BaseReranker(ABC):
    """Pluggable reranker interface."""

    @abstractmethod
    def rerank(
        self,
        query: str,
        candidates: list[dict[str, Any]],
        context: Optional[dict[str, Any]] = None,
    ) -> list[dict[str, Any]]:
        """Return candidates sorted by descending rerank_score."""


class FeatureLexicalReranker(BaseReranker):
    """Fast, deterministic feature + lexical-semantic reranker for CPU/CI environments."""

    def rerank(
        self,
        query: str,
        candidates: list[dict[str, Any]],
        context: Optional[dict[str, Any]] = None,
    ) -> list[dict[str, Any]]:
        if not candidates:
            return []
        ctx = context or {}
        q_acc = normalize_vi_accented(query)
        q_fld = fold_vi_accents(query)
        _, q_tokens = tokenize_dual(query, drop_stopwords=True)
        q_token_set = set(q_tokens)

        max_rrf = max((float(c.get("rrf_score", 0.0)) for c in candidates), default=0.0) or 1.0
        radius_km = ctx.get("radius_km")

        # Detect lightweight category intent from query text
        inferred_cats = set()
        for cat_code, syns in _CATEGORY_SYNONYMS.items():
            if any(f" {syn} " in f" {q_fld} " for syn in syns):
                inferred_cats.add(cat_code)

        for cand in candidates:
            rec: POIRecord = cand["record"]
            rrf_norm = float(cand.get("rrf_score", 0.0)) / max_rrf

            # Lexical phrase & token overlap on POI name
            lexical_score = 0.0
            if q_acc and q_acc == rec.name_acc:
                lexical_score = 1.0
            elif q_fld and q_fld == rec.name_fld:
                lexical_score = 0.95
            elif q_acc and q_acc in rec.name_acc:
                lexical_score = 0.85
            elif q_fld and q_fld in rec.name_fld:
                lexical_score = 0.78
            elif q_token_set:
                name_toks = set(rec.name_fld.split())
                overlap = len(q_token_set & name_toks)
                if overlap:
                    lexical_score = min(0.72, 0.25 + 0.47 * (overlap / len(q_token_set)))

            # Province / address alignment
            geo_text_score = 0.0
            if q_token_set:
                prov_toks = set(rec.prov_fld.split()) | set(rec.addr_fld.split())
                geo_overlap = len(q_token_set & prov_toks)
                if geo_overlap:
                    geo_text_score = min(1.0, geo_overlap / max(1, min(3, len(q_token_set))))

            # Category alignment
            cat_score = 1.0 if (inferred_cats and rec.category_code in inferred_cats) else 0.0

            # Rating prior (smoothed with review count; neutral 4.0 prior when unrated)
            effective_rating = rec.rating if rec.rating > 0 else 4.0
            rating_norm = max(0.0, min(1.0, effective_rating / 5.0))
            pop_boost = min(1.0, math.log1p(max(0, rec.review_count)) / 6.0)
            prior_score = 0.7 * rating_norm + 0.3 * pop_boost

            # Distance proximity when coordinates provided
            dist_km = cand.get("distance_km")
            if dist_km is not None:
                denom = float(radius_km) if radius_km else 25.0
                prox_score = max(0.0, 1.0 - min(1.0, float(dist_km) / max(1.0, denom)))
            else:
                prox_score = 0.5

            rerank_score = (
                0.42 * rrf_norm
                + 0.26 * lexical_score
                + 0.12 * geo_text_score
                + 0.08 * cat_score
                + 0.07 * prior_score
                + 0.05 * prox_score
            )
            cand["rerank_score"] = round(rerank_score, 6)

        return sorted(
            candidates,
            key=lambda c: (-float(c["rerank_score"]), -float(c.get("rrf_score", 0.0)), c["record"].place_id),
        )


class CrossEncoderReranker(BaseReranker):
    """Optional Cross-Encoder reranker (enabled via ENABLE_CROSS_ENCODER=True), with safe fallback."""

    _model_lock = threading.Lock()
    _model_instance: Any = None
    _model_load_failed: bool = False

    def __init__(
        self,
        model_name: Optional[str] = None,
        fallback: Optional[BaseReranker] = None,
        top_k_rerank: int = DEFAULT_CROSS_ENCODER_TOP_K,
        timeout_seconds: float = 1.5,
    ):
        self.model_name = model_name or os.getenv(
            "CROSS_ENCODER_MODEL", "cross-encoder/ms-marco-MiniLM-L-6-v2"
        )
        self.fallback = fallback or FeatureLexicalReranker()
        self.top_k_rerank = max(1, min(DEFAULT_CROSS_ENCODER_TOP_K, int(top_k_rerank)))
        self.timeout_seconds = max(0.2, float(timeout_seconds))

    def _get_model(self) -> Any:
        if CrossEncoderReranker._model_load_failed:
            return None
        if CrossEncoderReranker._model_instance is not None:
            return CrossEncoderReranker._model_instance
        with CrossEncoderReranker._model_lock:
            if CrossEncoderReranker._model_instance is not None:
                return CrossEncoderReranker._model_instance
            try:
                from sentence_transformers import CrossEncoder

                future = self._executor.submit(CrossEncoder, self.model_name)
                CrossEncoderReranker._model_instance = future.result(timeout=self.timeout_seconds)
                return CrossEncoderReranker._model_instance
            except Exception as exc:
                logger.warning("CrossEncoder unavailable (%s); using FeatureLexicalReranker fallback", exc)
                CrossEncoderReranker._model_load_failed = True
                return None

    _executor = concurrent.futures.ThreadPoolExecutor(max_workers=1, thread_name_prefix="vivu-ce")

    def rerank(
        self,
        query: str,
        candidates: list[dict[str, Any]],
        context: Optional[dict[str, Any]] = None,
    ) -> list[dict[str, Any]]:
        if not candidates:
            return []
        model = self._get_model()
        if model is None:
            return self.fallback.rerank(query, candidates, context)

        try:
            top_slice = candidates[:self.top_k_rerank]
            pairs = [
                (
                    query,
                    f"{c['record'].name} - {c['record'].province_name} ({c['record'].category_display}). {c['record'].description[:250]}",
                )
                for c in top_slice
            ]
            future = self._executor.submit(model.predict, pairs)
            ce_scores = future.result(timeout=self.timeout_seconds)
            lexical_ranked = self.fallback.rerank(query, candidates, context)
            ce_map = {
                top_slice[i]["record"].place_id: 1.0 / (1.0 + math.exp(-float(ce_scores[i])))
                for i in range(len(top_slice))
            }
            for cand in lexical_ranked:
                pid = cand["record"].place_id
                if pid in ce_map:
                    cand["rerank_score"] = round(0.65 * ce_map[pid] + 0.35 * float(cand["rerank_score"]), 6)
            return sorted(
                lexical_ranked,
                key=lambda c: (-float(c["rerank_score"]), c["record"].place_id),
            )
        except Exception as exc:
            logger.warning("CrossEncoder inference skipped/timed out (%s); falling back", exc)
            return self.fallback.rerank(query, candidates, context)


class HybridSearchService:
    """Singleton-backed Hybrid Search service (BM25 + Chroma Vector + RRF + Reranker)."""

    def __init__(
        self,
        *,
        dense_retriever: Optional[DenseChromaRetriever] = None,
        reranker: Optional[BaseReranker] = None,
        bm25_weight: Optional[float] = None,
        dense_weight: Optional[float] = None,
    ):
        self._index_lock = threading.Lock()
        self._bm25 = VietnameseBM25Index()
        self._db_fingerprint: Optional[tuple[str, int, int]] = None
        self._dense = dense_retriever or DenseChromaRetriever()
        self.bm25_weight = float(DEFAULT_BM25_RRF_WEIGHT if bm25_weight is None else bm25_weight)
        self.dense_weight = float(DEFAULT_DENSE_RRF_WEIGHT if dense_weight is None else dense_weight)
        if reranker is not None:
            self._reranker = reranker
        elif os.getenv("ENABLE_CROSS_ENCODER", "").lower() in {"1", "true", "yes"}:
            self._reranker = CrossEncoderReranker()
        else:
            self._reranker = FeatureLexicalReranker()

    def invalidate_cache(self) -> None:
        with self._index_lock:
            self._db_fingerprint = None
            self._bm25 = VietnameseBM25Index()

    @staticmethod
    def _current_fingerprint() -> tuple[str, int, int]:
        from apps.places.models import DiaDiem

        db_name = str(connection.settings_dict.get("NAME") or "")
        agg = DiaDiem.objects.filter(trangThai="active").aggregate(max_pk=Max("pk"))
        count = DiaDiem.objects.filter(trangThai="active").count()
        return (db_name, int(count), int(agg.get("max_pk") or 0))

    def _ensure_index(self) -> None:
        fp = self._current_fingerprint()
        if self._db_fingerprint == fp and self._bm25.num_docs == fp[1]:
            return

        with self._index_lock:
            fp = self._current_fingerprint()
            if self._db_fingerprint == fp and self._bm25.num_docs == fp[1]:
                return

            from apps.places.models import DiaDiem

            qs = (
                DiaDiem.objects.filter(trangThai="active")
                .select_related("maTinhThanh")
                .order_by("pk")
            )
            records: list[POIRecord] = []
            for poi in qs.iterator(chunk_size=1000):
                prov_name = poi.maTinhThanh.tenTinhThanh if poi.maTinhThanh else ""
                dac_diem_str = poi.dacDiem or ""
                name_acc = normalize_vi_accented(poi.tenDiaDiem)
                name_fld = fold_vi_accents(poi.tenDiaDiem)
                addr_fld = fold_vi_accents(poi.diaChi or "")
                prov_fld = fold_vi_accents(prov_name)
                records.append(
                    POIRecord(
                        place_id=int(poi.pk),
                        name=poi.tenDiaDiem,
                        province_id=int(poi.maTinhThanh_id) if poi.maTinhThanh_id else 0,
                        province_name=prov_name,
                        province_key=normalize_province_key(prov_name),
                        category_code=poi.loaiDiaDiem or "khac",
                        category_display=poi.get_loaiDiaDiem_display(),
                        address=poi.diaChi or "",
                        description=poi.moTa or "",
                        dac_diem=dac_diem_str,
                        rating=float(poi.danhGiaTrungBinh or 0.0),
                        review_count=int(poi.soLuotDanhGia or 0),
                        price=float(poi.giaVe) if poi.giaVe is not None else None,
                        lat=float(poi.viDo) if poi.viDo is not None else None,
                        lng=float(poi.kinhDo) if poi.kinhDo is not None else None,
                        osm_source_id=poi.osm_source_id,
                        website=poi.website or "",
                        phone=poi.dienThoai or "",
                        sources=_parse_sources(poi.osm_source_id, dac_diem_str),
                        name_acc=name_acc,
                        name_fld=name_fld,
                        addr_fld=addr_fld,
                        prov_fld=prov_fld,
                        trigrams=char_trigrams(name_fld),
                    )
                )

            bm25 = VietnameseBM25Index()
            bm25.build(records)
            self._bm25 = bm25
            self._db_fingerprint = fp
            logger.info("HybridSearch built BM25 index for %d active POIs", len(records))

    @staticmethod
    def _matches_province(rec: POIRecord, province: Any) -> bool:
        if province is None or province == "":
            return True
        prov_str = str(province).strip()
        if prov_str.isdigit():
            return rec.province_id == int(prov_str)

        from services.admin_normalization import (
            HISTORICAL_TO_CANONICAL,
            UNITS_BY_CODE,
            coord_in_unit_bbox,
            extract_provinces_from_address,
            fold_vi,
            resolve_province_name,
            resolve_tourism_destination,
        )

        # 1. Isolate independent tourism destinations (e.g. Đà Lạt, Vũng Tàu, Phú Quốc, Hà Giang, Hội An, Bình Dương)
        dest = resolve_tourism_destination(prov_str)
        if dest is not None:
            if any(fold_vi(al) in rec.name_fld or fold_vi(al) in rec.addr_fld for al in dest.aliases):
                return True
            if rec.lat is not None and rec.lng is not None:
                return haversine_km(dest.center[0], dest.center[1], rec.lat, rec.lng) <= dest.radius_km
            return False

        # 2. Canonical & historical 63-to-34 province resolution
        res = resolve_province_name(prov_str)
        if res is not None:
            unit, legacy = res
            if rec.address and rec.lat is not None and rec.lng is not None:
                addr_hits = extract_provinces_from_address(rec.address)
                if addr_hits:
                    addr_codes = {code for _, code, _ in addr_hits}
                    if unit.code not in addr_codes:
                        for _, addr_code, _ in addr_hits:
                            addr_unit = UNITS_BY_CODE.get(addr_code)
                            if addr_unit and coord_in_unit_bbox(rec.lat, rec.lng, addr_unit, tolerance=0.05):
                                return False
            unit_key = normalize_province_key(unit.short_name)
            if legacy is not None:
                leg_fld = fold_vi(legacy)
                if leg_fld in rec.addr_fld or leg_fld in fold_vi_accents(rec.dac_diem):
                    return True
            if unit_key == rec.province_key or unit_key in rec.province_key or unit_key in rec.addr_fld:
                return True

        target_key = normalize_province_key(prov_str)
        target_fld = fold_vi_accents(prov_str)
        if not target_key:
            return True
        if target_key == rec.province_key or target_key in rec.province_key or target_key in rec.addr_fld:
            return True
        for alias, targets in _PROVINCE_ALIASES.items():
            if alias in target_fld:
                if any(t in rec.prov_fld or t in rec.addr_fld for t in targets):
                    return True
        return False

    @staticmethod
    def _matches_category(rec: POIRecord, category: Optional[str]) -> bool:
        if not category:
            return True
        norm = _CATEGORY_ALIASES.get(fold_vi_accents(category).replace(" ", "_"), category)
        return rec.category_code == norm

    def _sql_prefilter_ids(
        self,
        *,
        province: Any = None,
        category: Optional[str] = None,
        min_rating: Optional[float] = None,
    ) -> Optional[set[int]]:
        """Push province/category/rating filters into SQLite WHERE before Python scoring."""
        from django.db.models import Q
        from apps.places.models import DiaDiem, TinhThanh
        from services.admin_normalization import (
            UNITS_BY_CODE,
            resolve_province_name,
            resolve_tourism_destination,
        )

        qs = DiaDiem.objects.filter(trangThai="active")
        applied = False

        if province is not None and str(province).strip() != "":
            prov_str = str(province).strip()
            if prov_str.isdigit():
                qs = qs.filter(maTinhThanh_id=int(prov_str))
                applied = True
            else:
                unit_candidates: list[str] = []
                dest = resolve_tourism_destination(prov_str)
                if dest is not None:
                    unit = UNITS_BY_CODE.get(dest.current_province_code)
                    if unit is not None:
                        unit_candidates.extend([unit.official_name, unit.short_name])
                else:
                    res = resolve_province_name(prov_str)
                    if res is not None:
                        unit, _ = res
                        unit_candidates.extend([unit.official_name, unit.short_name])
                    else:
                        unit_candidates.append(prov_str)

                if unit_candidates:
                    q_prov = Q()
                    for name in dict.fromkeys(unit_candidates):
                        q_prov |= Q(tenTinhThanh__iexact=name)
                    prov_ids = list(TinhThanh.objects.filter(q_prov).values_list("pk", flat=True))
                    if prov_ids:
                        qs = qs.filter(maTinhThanh_id__in=prov_ids)
                        applied = True

        if category:
            norm_cat = _CATEGORY_ALIASES.get(fold_vi_accents(category).replace(" ", "_"), category)
            qs = qs.filter(loaiDiaDiem=norm_cat)
            applied = True

        if min_rating is not None and float(min_rating) > 0:
            qs = qs.filter(danhGiaTrungBinh__gte=float(min_rating))
            applied = True

        if not applied:
            return None
        return set(qs.values_list("pk", flat=True))

    def _filter_records(
        self,
        *,
        province: Any = None,
        category: Optional[str] = None,
        max_price_vnd: Optional[float] = None,
        strict_price: bool = False,
        min_rating: Optional[float] = None,
        lat: Optional[float] = None,
        lng: Optional[float] = None,
        radius_km: Optional[float] = None,
    ) -> tuple[set[int], dict[int, float]]:
        allowed: set[int] = set()
        distances: dict[int, float] = {}
        has_geo = lat is not None and lng is not None and radius_km is not None and radius_km > 0

        sql_ids = self._sql_prefilter_ids(
            province=province,
            category=category,
            min_rating=min_rating,
        )
        candidate_records = (
            [self._bm25.record_by_id[pid] for pid in sql_ids if pid in self._bm25.record_by_id]
            if sql_ids is not None
            else self._bm25.records
        )

        for rec in candidate_records:
            if province and not self._matches_province(rec, province):
                continue
            if category and not self._matches_category(rec, category):
                continue
            if min_rating is not None and rec.rating < float(min_rating):
                continue
            if max_price_vnd is not None:
                if rec.price is None or rec.price <= 0:
                    if strict_price:
                        continue
                elif rec.price > float(max_price_vnd):
                    continue
            if has_geo:
                if rec.lat is None or rec.lng is None:
                    continue
                dist = haversine_km(float(lat), float(lng), rec.lat, rec.lng)
                if dist > float(radius_km):
                    continue
                distances[rec.place_id] = dist
            elif lat is not None and lng is not None and rec.lat is not None and rec.lng is not None:
                distances[rec.place_id] = haversine_km(float(lat), float(lng), rec.lat, rec.lng)
            allowed.add(rec.place_id)
        return allowed, distances

    @staticmethod
    def _build_match_reason(
        query: str,
        rec: POIRecord,
        *,
        mode: str,
        bm25_score: float,
        vector_score: float,
        distance_km: Optional[float],
    ) -> str:
        parts: list[str] = []
        q_fld = fold_vi_accents(query)
        if q_fld and (q_fld in rec.name_fld or any(t in rec.name_fld for t in q_fld.split() if len(t) >= 3)):
            parts.append("Khớp tên địa điểm")
        elif bm25_score > 0 and vector_score > 0:
            parts.append("Phù hợp ngữ nghĩa & từ khóa (Hybrid)")
        elif vector_score > 0:
            parts.append("Tương đồng ngữ nghĩa (AI Vector)")
        elif bm25_score > 0:
            parts.append("Khớp mô tả / khu vực")

        if rec.province_name:
            parts.append(rec.province_name)
        if rec.rating >= 4.0:
            parts.append(f"★ {rec.rating:.1f}")
        if distance_km is not None:
            parts.append(f"Cách {distance_km:.1f} km")
        if mode == "fast_lexical" and not parts:
            parts.append("Tra cứu nhanh")
        return " · ".join(parts[:3])

    @staticmethod
    def _extract_location_intent_from_query(query_str: str) -> tuple[Optional[str], str]:
        """Extract canonical province/tourism destination from free text and strip it from lexical query."""
        from services.admin_normalization import (
            HISTORICAL_TO_CANONICAL,
            UNITS_BY_CODE,
            fold_vi,
            resolve_tourism_destination,
        )

        folded = fold_vi(query_str)
        if not folded:
            return None, query_str

        def _strip_phrase(src_folded: str, phrase_folded: str) -> str:
            cleaned = re.sub(
                rf"(?:^|\s)(?:o|tai|khu vuc|tinh|thanh pho|tp\.?)?\s*(?<!\w){re.escape(phrase_folded)}(?!\w)",
                " ",
                src_folded,
            )
            return " ".join(cleaned.split()).strip()

        dest = resolve_tourism_destination(query_str)
        if dest is not None:
            for al in sorted(dest.aliases, key=lambda a: len(fold_vi(a)), reverse=True):
                al_fld = fold_vi(al)
                if al_fld and re.search(rf"(?<!\w){re.escape(al_fld)}(?!\w)", folded):
                    return dest.display_name, _strip_phrase(folded, al_fld)

        sorted_keys = sorted((k for k in HISTORICAL_TO_CANONICAL.keys() if len(k) >= 3), key=len, reverse=True)
        for key in sorted_keys:
            if re.search(rf"(?<!\w){re.escape(key)}(?!\w)", folded):
                code = HISTORICAL_TO_CANONICAL[key][0]
                return UNITS_BY_CODE[code].official_name, _strip_phrase(folded, key)

        return None, query_str

    def search(
        self,
        query: str,
        *,
        province: Any = None,
        category: Optional[str] = None,
        max_price_vnd: Optional[float] = None,
        strict_price: bool = False,
        min_rating: Optional[float] = None,
        lat: Optional[float] = None,
        lng: Optional[float] = None,
        radius_km: Optional[float] = None,
        top_k: int = 20,
        force_mode: Optional[str] = None,
        apply_filters: bool = True,
        record_telemetry: bool = True,
        skip_rerank: bool = False,
    ) -> list[HybridSearchResult]:
        """Run tiered/hybrid retrieval and return grounded, reranked POIs."""
        t_start = time.perf_counter()
        self._ensure_index()
        query_str = (query or "").strip()
        if not query_str:
            return []

        search_query = query_str
        if apply_filters and not province:
            detected_loc, stripped_query = self._extract_location_intent_from_query(query_str)
            if detected_loc:
                province = detected_loc
                search_query = stripped_query

        route = classify_query_route(query_str, force_mode=force_mode)
        if apply_filters and any(
            v is not None and v != ""
            for v in (province, category, max_price_vnd, min_rating, radius_km)
        ):
            allowed_ids, distances = self._filter_records(
                province=province,
                category=category,
                max_price_vnd=max_price_vnd,
                strict_price=strict_price,
                min_rating=min_rating,
                lat=lat,
                lng=lng,
                radius_km=radius_km,
            )
            if not allowed_ids:
                return []
        else:
            allowed_ids = set(self._bm25.record_by_id.keys())
            distances = {}
            if lat is not None and lng is not None:
                for pid in allowed_ids:
                    rec = self._bm25.record_by_id[pid]
                    if rec.lat is not None and rec.lng is not None:
                        distances[pid] = haversine_km(float(lat), float(lng), rec.lat, rec.lng)

        if province and not search_query.strip():
            from services.recommendation_score import (
                compute_data_completeness_q,
                compute_freshness_f,
                compute_recommendation_score,
            )
            matched_recs = [self._bm25.record_by_id[pid] for pid in allowed_ids if pid in self._bm25.record_by_id]
            matched_recs.sort(key=lambda r: (-r.rating, r.place_id))
            if max_price_vnd is not None and float(max_price_vnd) > 0:
                matched_recs.sort(key=lambda r: 0 if (r.price is not None and 0 < r.price <= float(max_price_vnd)) else 1)
            results: list[HybridSearchResult] = []
            for rec in matched_recs[:top_k]:
                dist_km = distances.get(rec.place_id)
                q_score = compute_data_completeness_q(rec)
                f_score = compute_freshness_f(rec.dac_diem)
                acc_a = (
                    max(10.0, 100.0 * (1.0 - min(1.0, float(dist_km) / float(radius_km or 25.0))))
                    if dist_km is not None
                    else (75.0 if (rec.lat is not None and rec.lng is not None) else 40.0)
                )
                rec_meta = compute_recommendation_score(
                    relevance_r=80.0,
                    completeness_q=q_score,
                    preference_p=80.0,
                    accessibility_a=acc_a,
                    freshness_f=f_score,
                    category=rec.category_code,
                )
                results.append(
                    HybridSearchResult(
                        place_id=rec.place_id,
                        name=rec.name,
                        province=rec.province_name,
                        province_id=rec.province_id,
                        category_code=rec.category_code,
                        category=rec.category_display,
                        address=rec.address,
                        description=rec.description,
                        rating=rec.rating,
                        price=rec.price,
                        lat=rec.lat,
                        lng=rec.lng,
                        distance_km=round(dist_km, 2) if dist_km is not None else None,
                        bm25_score=0.0,
                        vector_score=0.0,
                        rrf_score=0.0,
                        rerank_score=0.0,
                        retrieval_mode="filter_browse",
                        match_reason=f"{rec.province_name} · ★ {rec.rating:.1f}" if rec.rating > 0 else rec.province_name,
                        sources=list(rec.sources),
                        recommendation_score=rec_meta["score"],
                        recommendation_label=rec_meta["label"],
                        data_tier=rec_meta["tier"],
                    )
                )
            return results

        effective_query = search_query if len(search_query.strip()) >= 2 else query_str
        fetch_k = max(top_k * 5, 60)

        # 1. Sparse BM25 retrieval
        bm25_hits: list[tuple[int, float]] = []
        if route != "vector_only":
            bm25_hits = self._bm25.search(
                effective_query,
                top_k=fetch_k,
                allowed_ids=allowed_ids,
                allow_trigram_fallback=True,
            )

        # 2. Dense Vector retrieval (skipped on fast_lexical and bm25_only)
        dense_hits: list[tuple[int, float]] = []
        if route in {"hybrid_rrf", "hybrid_rerank", "vector_only"}:
            dense_hits = self._dense.search(
                effective_query,
                n_results=max(top_k * 8, 80),
                valid_ids=allowed_ids,
            )

        # Out-of-scope / low-confidence guardrail
        top_dense_sim = dense_hits[0][1] if dense_hits else 0.0
        _, q_fld_tokens = tokenize_dual(query_str, drop_stopwords=True)
        if not bm25_hits and top_dense_sim < 0.48:
            return []
        if bm25_hits and len(q_fld_tokens) >= 4 and top_dense_sim < 0.48:
            top_rec = self._bm25.record_by_id.get(bm25_hits[0][0])
            if top_rec is not None:
                doc_fld = f"{top_rec.name_fld} {top_rec.prov_fld} {top_rec.addr_fld} {fold_vi_accents(top_rec.description[:400])}"
                doc_toks = set(doc_fld.split())
                overlap_count = sum(1 for t in set(q_fld_tokens) if t in doc_toks)
                if overlap_count <= 1:
                    return []

        bm25_map = dict(bm25_hits)
        dense_map = dict(dense_hits)

        # 3. Fusion (RRF)
        if route in {"fast_lexical", "bm25_only"}:
            fused = [(pid, sc) for pid, sc in bm25_hits[:fetch_k]]
        elif route == "vector_only":
            fused = [(pid, sc) for pid, sc in dense_hits[:fetch_k]]
        else:
            ranked_lists: list[list[int]] = []
            weights: list[float] = []
            if bm25_hits:
                ranked_lists.append([pid for pid, _ in bm25_hits])
                weights.append(self.bm25_weight)
            if dense_hits:
                ranked_lists.append([pid for pid, _ in dense_hits])
                weights.append(self.dense_weight)
            fused = rrf_fuse(ranked_lists, k=DEFAULT_RRF_K, weights=weights)[:fetch_k]

        if not fused:
            return []

        # 4. Build candidate dicts & Rerank
        candidates: list[dict[str, Any]] = []
        for pid, rrf_score in fused:
            rec = self._bm25.record_by_id.get(pid)
            if rec is None:
                continue
            candidates.append({
                "record": rec,
                "bm25_score": float(bm25_map.get(pid, 0.0)),
                "vector_score": float(dense_map.get(pid, 0.0)),
                "rrf_score": float(rrf_score),
                "rerank_score": float(rrf_score),
                "distance_km": distances.get(pid),
            })

        if route == "hybrid_rerank":
            if skip_rerank:
                candidates = FeatureLexicalReranker().rerank(
                    query_str,
                    candidates,
                    context={"radius_km": radius_km},
                )
            else:
                candidates = self._reranker.rerank(
                    query_str,
                    candidates,
                    context={"radius_km": radius_km},
                )
        elif route == "fast_lexical":
            # Light deterministic tie-break with rating & proximity for fast_lexical
            max_bm = max((c["bm25_score"] for c in candidates), default=1.0) or 1.0
            for c in candidates:
                rec = c["record"]
                c["rerank_score"] = round(
                    0.85 * (c["bm25_score"] / max_bm) + 0.15 * (rec.rating / 5.0),
                    6,
                )
            candidates.sort(key=lambda c: (-c["rerank_score"], c["record"].place_id))

        from services.recommendation_score import (
            compute_data_completeness_q,
            compute_freshness_f,
            compute_recommendation_score,
        )

        max_rrf_score = max((float(c["rrf_score"]) for c in candidates[:top_k]), default=1.0) or 1.0
        results: list[HybridSearchResult] = []
        for cand in candidates[:top_k]:
            rec = cand["record"]
            dist_km = cand["distance_km"]
            rel_r = (
                100.0 * max(0.0, min(1.0, float(cand["rerank_score"])))
                if route == "hybrid_rerank"
                else 100.0 * max(0.0, min(1.0, float(cand["rrf_score"]) / max_rrf_score))
            )
            q_score = compute_data_completeness_q(rec)
            f_score = compute_freshness_f(rec.dac_diem)
            pref_p = 75.0 if (category and rec.category_code == category) or (province and self._matches_province(rec, province)) else 55.0
            acc_a = (
                max(10.0, 100.0 * (1.0 - min(1.0, float(dist_km) / float(radius_km or 25.0))))
                if dist_km is not None
                else (75.0 if (rec.lat is not None and rec.lng is not None) else 40.0)
            )
            rec_meta = compute_recommendation_score(
                relevance_r=rel_r,
                completeness_q=q_score,
                preference_p=pref_p,
                accessibility_a=acc_a,
                freshness_f=f_score,
                category=rec.category_code,
            )
            results.append(
                HybridSearchResult(
                    place_id=rec.place_id,
                    name=rec.name,
                    province=rec.province_name,
                    province_id=rec.province_id,
                    category_code=rec.category_code,
                    category=rec.category_display,
                    address=rec.address,
                    description=rec.description,
                    rating=rec.rating,
                    price=rec.price,
                    lat=rec.lat,
                    lng=rec.lng,
                    distance_km=round(dist_km, 2) if dist_km is not None else None,
                    bm25_score=round(cand["bm25_score"], 6),
                    vector_score=round(cand["vector_score"], 6),
                    rrf_score=round(cand["rrf_score"], 6),
                    rerank_score=round(cand["rerank_score"], 6),
                    retrieval_mode=route,
                    match_reason=self._build_match_reason(
                        query_str,
                        rec,
                        mode=route,
                        bm25_score=cand["bm25_score"],
                        vector_score=cand["vector_score"],
                        distance_km=dist_km,
                    ),
                    sources=list(rec.sources),
                    recommendation_score=rec_meta["score"],
                    recommendation_label=rec_meta["label"],
                    data_tier=rec_meta["tier"],
                )
            )

        if max_price_vnd is not None and float(max_price_vnd) > 0:
            results.sort(
                key=lambda r: 0 if (r.price is not None and 0 < r.price <= float(max_price_vnd)) else 1
            )

        if record_telemetry and route in {"hybrid_rrf", "hybrid_rerank"}:
            try:
                from apps.analytics.telemetry import record_ai_operation

                record_ai_operation(
                    module="explore_rag",
                    endpoint="/places/explore-data/",
                    operation_name="hybrid_search",
                    provider="local_hybrid",
                    model_name="bm25+chromadb-minilm",
                    retrieval_mode=route,
                    latency_ms=(time.perf_counter() - t_start) * 1000.0,
                    tool_calls_count=2 if route in {"hybrid_rrf", "hybrid_rerank"} else 1,
                    tool_success_count=(1 if bm25_hits else 0) + (1 if dense_hits else 0),
                    status="success",
                    trace_metadata={
                        "query_len": len(query_str),
                        "hits": len(results),
                        "bm25_hits": len(bm25_hits),
                        "dense_hits": len(dense_hits),
                        "has_filters": bool(province or category or max_price_vnd or min_rating or radius_km),
                    },
                )
            except Exception:
                pass

        return results


_singleton_lock = threading.Lock()
_hybrid_service_singleton: Optional[HybridSearchService] = None


def get_hybrid_search_service() -> HybridSearchService:
    """Return the process-wide Singleton HybridSearchService."""
    global _hybrid_service_singleton
    if _hybrid_service_singleton is None:
        with _singleton_lock:
            if _hybrid_service_singleton is None:
                _hybrid_service_singleton = HybridSearchService()
    return _hybrid_service_singleton


_warmup_lock = threading.Lock()
_warmup_started = False


def schedule_hybrid_search_warmup() -> bool:
    """Warm up the BM25 index once in a daemon thread on server boot."""
    global _warmup_started
    with _warmup_lock:
        if _warmup_started:
            return False
        _warmup_started = True

    def _run() -> None:
        try:
            svc = get_hybrid_search_service()
            svc._ensure_index()
            svc._dense._get_collection()
        except Exception as exc:
            logger.debug("Background HybridSearch warmup skipped: %s", exc)
        finally:
            try:
                from django.db import close_old_connections

                close_old_connections()
            except Exception:
                pass

    threading.Thread(target=_run, name="vivu-bm25-warmup", daemon=True).start()
    return True
