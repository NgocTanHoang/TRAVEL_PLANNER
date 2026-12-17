"""Shared multilingual ChromaDB embedding function and structured POI document builder."""
from __future__ import annotations

import json
import logging
import os
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple, cast

import numpy as np

logger = logging.getLogger(__name__)

DEFAULT_CHROMA_EMBEDDING_MODEL = "intfloat/multilingual-e5-small"
LEGACY_MINILM_MODELS = frozenset({"all-minilm-l6-v2", "default", "onnx_minilm_l6_v2"})

try:
    from chromadb.api.types import Documents, EmbeddingFunction, Embeddings
    from chromadb.utils.embedding_functions import register_embedding_function
    CHROMADB_EF_AVAILABLE = True
except Exception:  # pragma: no cover - fallback when chromadb is absent
    Documents = List[str]  # type: ignore[misc, assignment]
    Embeddings = List[Any]  # type: ignore[misc, assignment]
    EmbeddingFunction = object  # type: ignore[misc, assignment]

    def register_embedding_function(cls):  # type: ignore[no-redef]
        return cls

    CHROMADB_EF_AVAILABLE = False


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def resolve_embedding_cache_dir(cache_dir: Optional[str] = None) -> Path:
    """Resolve HuggingFace / ONNX cache directory safely inside the repo workspace."""
    root = _repo_root()
    raw = (
        cache_dir
        or os.getenv("CHROMADB_DOWNLOAD_CACHE")
        or os.getenv("HF_HOME")
        or str(root / "vivu_backend" / "vector_db_data" / ".cache")
    )
    resolved = Path(raw)
    if not resolved.is_absolute():
        resolved = (root / resolved).resolve()
    resolved.mkdir(parents=True, exist_ok=True)
    return resolved


def get_configured_embedding_model(explicit_model: Optional[str] = None) -> str:
    """Return configured Chroma embedding model so indexing and querying stay synchronized."""
    if explicit_model and str(explicit_model).strip():
        return str(explicit_model).strip()
    try:
        from django.conf import settings

        if getattr(settings, "configured", False):
            val = getattr(settings, "CHROMA_EMBEDDING_MODEL", "")
            if val and str(val).strip():
                return str(val).strip()
    except Exception:
        pass
    env_val = os.getenv("CHROMA_EMBEDDING_MODEL", "").strip()
    return env_val or DEFAULT_CHROMA_EMBEDDING_MODEL


def is_e5_model(model_name: str) -> bool:
    return "e5" in str(model_name or "").lower()


def format_e5_passage(text: str, model_name: str) -> str:
    clean = str(text or "").strip()
    if not is_e5_model(model_name):
        return clean
    lowered = clean.lower()
    if lowered.startswith("passage:") or lowered.startswith("query:"):
        return clean
    return f"passage: {clean}"


def format_e5_query(text: str, model_name: str) -> str:
    clean = str(text or "").strip()
    if not is_e5_model(model_name):
        return clean
    lowered = clean.lower()
    if lowered.startswith("query:") or lowered.startswith("passage:"):
        return clean
    return f"query: {clean}"


@register_embedding_function
class MultilingualOnnxEmbeddingFunction(EmbeddingFunction[Documents]):  # type: ignore[misc]
    """Thread-safe ONNXRuntime embedding wrapper with automatic E5 passage/query prefixes."""

    def __init__(
        self,
        model_name: Optional[str] = None,
        cache_dir: Optional[str] = None,
        max_length: int = 256,
        prefer_quantized: bool = True,
    ) -> None:
        self.model_name = get_configured_embedding_model(model_name)
        self.cache_dir = str(resolve_embedding_cache_dir(cache_dir))
        self.max_length = max(32, int(max_length))
        self.prefer_quantized = bool(prefer_quantized)
        self._load_lock = threading.Lock()
        self._tokenizer: Any = None
        self._session: Any = None
        self._input_names: Tuple[str, ...] = ()

    @staticmethod
    def name() -> str:
        return "vivu_multilingual_onnx"

    def default_space(self) -> str:
        return "cosine"

    def get_config(self) -> Dict[str, Any]:
        return {
            "model_name": self.model_name,
            "cache_dir": self.cache_dir,
            "max_length": self.max_length,
            "prefer_quantized": self.prefer_quantized,
        }

    @staticmethod
    def build_from_config(config: Dict[str, Any]) -> "MultilingualOnnxEmbeddingFunction":
        return MultilingualOnnxEmbeddingFunction(
            model_name=config.get("model_name"),
            cache_dir=config.get("cache_dir"),
            max_length=int(config.get("max_length", 256)),
            prefer_quantized=bool(config.get("prefer_quantized", True)),
        )

    def _ensure_loaded(self) -> None:
        if self._session is not None and self._tokenizer is not None:
            return
        with self._load_lock:
            if self._session is not None and self._tokenizer is not None:
                return

            import onnxruntime as ort
            from huggingface_hub import hf_hub_download
            from tokenizers import Tokenizer

            offline_only = os.getenv("HF_HUB_OFFLINE", "").strip() == "1"
            os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")

            tok_path = hf_hub_download(
                repo_id=self.model_name,
                filename="onnx/tokenizer.json",
                cache_dir=self.cache_dir,
                local_files_only=offline_only,
            )

            onnx_candidates = (
                ["onnx/model_qint8_avx512_vnni.onnx", "onnx/model.onnx"]
                if self.prefer_quantized
                else ["onnx/model.onnx"]
            )
            onnx_path: Optional[str] = None
            last_exc: Optional[Exception] = None
            for candidate_file in onnx_candidates:
                try:
                    onnx_path = hf_hub_download(
                        repo_id=self.model_name,
                        filename=candidate_file,
                        cache_dir=self.cache_dir,
                        local_files_only=offline_only,
                    )
                    break
                except Exception as exc:
                    last_exc = exc
            if not onnx_path:
                raise RuntimeError(f"Unable to load ONNX weights for {self.model_name}: {last_exc}")

            tokenizer = Tokenizer.from_file(tok_path)
            tokenizer.enable_truncation(max_length=self.max_length)
            tokenizer.enable_padding(pad_id=1, pad_token="<pad>")

            opts = ort.SessionOptions()
            opts.intra_op_num_threads = min(8, os.cpu_count() or 4)
            opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
            session = ort.InferenceSession(
                onnx_path,
                sess_options=opts,
                providers=["CPUExecutionProvider"],
            )

            self._tokenizer = tokenizer
            self._session = session
            self._input_names = tuple(inp.name for inp in session.get_inputs())
            logger.info(
                "Loaded ONNX embedding model '%s' (%s)",
                self.model_name,
                Path(onnx_path).name,
            )

    def _encode_batch(self, texts: Sequence[str], *, sub_batch_size: int = 64) -> Embeddings:
        if not texts:
            return cast(Embeddings, [])
        self._ensure_loaded()

        all_vectors: List[np.ndarray] = []
        for start in range(0, len(texts), sub_batch_size):
            chunk = list(texts[start : start + sub_batch_size])
            encoded = self._tokenizer.encode_batch(chunk)
            input_ids = np.array([item.ids for item in encoded], dtype=np.int64)
            attention_mask = np.array([item.attention_mask for item in encoded], dtype=np.int64)

            feed: Dict[str, np.ndarray] = {
                "input_ids": input_ids,
                "attention_mask": attention_mask,
            }
            if "token_type_ids" in self._input_names:
                feed["token_type_ids"] = np.zeros_like(input_ids, dtype=np.int64)

            token_embeddings = self._session.run(None, feed)[0]
            mask_expanded = attention_mask[:, :, None].astype(np.float32)
            summed = (token_embeddings * mask_expanded).sum(axis=1)
            counts = np.clip(mask_expanded.sum(axis=1), 1e-9, None)
            pooled = summed / counts
            norms = np.linalg.norm(pooled, axis=1, keepdims=True)
            normalized = pooled / np.clip(norms, 1e-9, None)
            for row in normalized:
                all_vectors.append(row.astype(np.float32))

        return cast(Embeddings, all_vectors)

    def __call__(self, input: Documents) -> Embeddings:
        prefixed = [format_e5_passage(doc, self.model_name) for doc in input]
        return self._encode_batch(prefixed)

    def embed_query(self, input: Documents) -> Embeddings:
        prefixed = [format_e5_query(q, self.model_name) for q in input]
        return self._encode_batch(prefixed, sub_batch_size=32)


_EF_CACHE_LOCK = threading.Lock()
_EF_CACHE: Dict[Tuple[str, str], Any] = {}


def get_chroma_embedding_function(model_name: Optional[str] = None) -> Any:
    """Return a shared embedding function instance matching CHROMA_EMBEDDING_MODEL."""
    target = get_configured_embedding_model(model_name)
    if target.lower() in LEGACY_MINILM_MODELS:
        return None
    cache_dir = str(resolve_embedding_cache_dir())
    cache_key = (target, cache_dir)
    with _EF_CACHE_LOCK:
        cached = _EF_CACHE.get(cache_key)
        if cached is None:
            cached = MultilingualOnnxEmbeddingFunction(model_name=target, cache_dir=cache_dir)
            _EF_CACHE[cache_key] = cached
        return cached


def _format_dac_diem_text(raw_dac_diem: Any) -> str:
    """Convert raw DiaDiem.dacDiem (JSON or plain string) into concise Vietnamese descriptor text."""
    text = str(raw_dac_diem or "").strip()
    if not text:
        return ""
    if text.startswith("{") or text.startswith("["):
        try:
            parsed = json.loads(text)
            if isinstance(parsed, dict):
                ignored_keys = {"source", "is_fallback", "osm_id", "wikidata", "wikipedia"}
                parts: List[str] = []
                for k, v in parsed.items():
                    if k in ignored_keys or v in (None, "", [], {}, False):
                        continue
                    if v is True:
                        parts.append(str(k))
                    elif isinstance(v, list):
                        joined = ", ".join(str(x).strip() for x in v if str(x).strip())
                        if joined:
                            parts.append(f"{k}: {joined}")
                    else:
                        parts.append(f"{k}: {v}")
                return "; ".join(parts)[:240]
            if isinstance(parsed, list):
                return ", ".join(str(x).strip() for x in parsed if str(x).strip())[:240]
        except Exception:
            pass
    return text[:240]


def build_place_document_text(place: Any) -> str:
    """Build structured Vietnamese passage text for active DiaDiem indexing."""
    name = str(getattr(place, "tenDiaDiem", "") or "").strip()
    loai_display = (
        place.get_loaiDiaDiem_display()
        if hasattr(place, "get_loaiDiaDiem_display")
        else str(getattr(place, "loaiDiaDiem", "") or "")
    )
    loai_code = str(getattr(place, "loaiDiaDiem", "") or "").strip()
    category_label = str(loai_display or loai_code).strip()

    prov_obj = getattr(place, "maTinhThanh", None)
    province_name = str(getattr(prov_obj, "tenTinhThanh", "") or "").strip()
    dia_chi = str(getattr(place, "diaChi", "") or "").strip()
    if dia_chi and province_name and province_name.lower() not in dia_chi.lower():
        addr_full = f"{dia_chi}, {province_name}"
    else:
        addr_full = dia_chi or province_name

    mo_ta = str(getattr(place, "moTa", "") or "").strip()[:800]
    tien_nghi = _format_dac_diem_text(getattr(place, "dacDiem", ""))

    segments: List[str] = []
    if name:
        segments.append(name)
    if category_label:
        segments.append(f"Loại: {category_label}")
    if addr_full:
        segments.append(f"Địa chỉ: {addr_full}")
    if mo_ta:
        segments.append(f"Mô tả: {mo_ta}")
    if tien_nghi:
        segments.append(f"Tiện nghi: {tien_nghi}")
    return " | ".join(segments)


def build_place_metadata(place: Any, province_key_fn: Any = None) -> Dict[str, Any]:
    """Build grounded Chroma metadata preserving both legacy and DiaDiem schema keys."""
    prov_obj = getattr(place, "maTinhThanh", None)
    province_name = str(getattr(prov_obj, "tenTinhThanh", "") or "").strip()
    city_key = province_key_fn(province_name) if (province_key_fn and province_name) else ""
    loai_display = (
        place.get_loaiDiaDiem_display()
        if hasattr(place, "get_loaiDiaDiem_display")
        else str(getattr(place, "loaiDiaDiem", "") or "")
    )
    lat = getattr(place, "viDo", None)
    lon = getattr(place, "kinhDo", None)
    lat_f = float(lat) if lat is not None else None
    lon_f = float(lon) if lon is not None else None
    rating = getattr(place, "danhGiaTrungBinh", None)
    price = getattr(place, "giaVe", None)
    mo_ta = str(getattr(place, "moTa", "") or "")[:500]
    dia_chi = str(getattr(place, "diaChi", "") or "")

    metadata: Dict[str, Any] = {
        "maDiaDiem": int(place.pk),
        "place_id": int(place.pk),
        "name": str(getattr(place, "tenDiaDiem", "") or ""),
        "maTinhThanh": int(place.maTinhThanh_id) if getattr(place, "maTinhThanh_id", None) is not None else None,
        "province_id": int(place.maTinhThanh_id) if getattr(place, "maTinhThanh_id", None) is not None else None,
        "city": province_name,
        "city_key": city_key,
        "loaiDiaDiem": str(getattr(place, "loaiDiaDiem", "") or ""),
        "category_code": str(getattr(place, "loaiDiaDiem", "") or ""),
        "category": str(loai_display or ""),
        "trangThai": str(getattr(place, "trangThai", "") or "active"),
        "viDo": lat_f,
        "kinhDo": lon_f,
        "latitude": lat_f,
        "longitude": lon_f,
        "address": dia_chi,
        "description": mo_ta,
        "rating": float(rating) if rating is not None else None,
        "price": float(price) if price is not None else 0.0,
        "price_level": 0,
    }
    return {k: v for k, v in metadata.items() if v is not None}
