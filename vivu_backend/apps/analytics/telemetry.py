"""Non-blocking, fail-open AI telemetry logger & cost estimator for Vi Vu."""
from __future__ import annotations

import logging
import re
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any, Iterator, Optional

from django.db import close_old_connections, connection

logger = logging.getLogger(__name__)

_TELEMETRY_EXECUTOR = ThreadPoolExecutor(max_workers=2, thread_name_prefix="vivu-ai-telemetry")

# USD per 1,000,000 tokens: (input_rate, output_rate)
MODEL_TOKEN_RATES_USD_PER_MTOK: dict[str, tuple[float, float]] = {
    "gemini-2.0-flash": (0.10, 0.40),
    "gemini-1.5-flash": (0.075, 0.30),
    "gemini-1.5-pro": (1.25, 5.00),
    "gpt-4o-mini": (0.15, 0.60),
    "gpt-4o": (2.50, 10.00),
    "gpt-4-turbo": (10.00, 30.00),
    "llama-3.3-70b-versatile": (0.59, 0.79),
    "llama-3.1-8b-instant": (0.05, 0.08),
    "bm25+chromadb-minilm": (0.0, 0.0),
    "local_hybrid": (0.0, 0.0),
}

_SENSITIVE_KEY_MARKERS = (
    "api_key",
    "apikey",
    "secret",
    "password",
    "authorization",
    "access_token",
    "refresh_token",
    "bearer",
    "private_key",
)

_SECRET_VALUE_PATTERNS = (
    re.compile(r"(Bearer\s+)([A-Za-z0-9\-\._~\+/=]+)", re.IGNORECASE),
    re.compile(r"\b(sk-[A-Za-z0-9_-]{10,})\b"),
    re.compile(r"\b(gsk_[A-Za-z0-9_-]{10,})\b"),
    re.compile(r"\b(AIza[A-Za-z0-9_-]{15,})\b"),
    re.compile(r"\b(AQ\.[A-Za-z0-9_-]{15,})\b"),
    re.compile(
        r'("?(?:authorization|api[_-]?key|password|secret|access_token|refresh_token)"?\s*[:=]\s*["\']?)([^,"\'}\s]+)',
        re.IGNORECASE,
    ),
)

REDACTED = "[REDACTED]"
MAX_ERROR_MESSAGE_LEN = 1000


def sanitize_telemetry_text(value: str, *, max_length: Optional[int] = None) -> str:
    """Mask API keys/secrets in log text without touching token counters."""
    if not value:
        return ""
    text = str(value)
    for pattern in _SECRET_VALUE_PATTERNS:
        if pattern.groups == 2:
            text = pattern.sub(lambda m: f"{m.group(1)}{REDACTED}", text)
        else:
            text = pattern.sub(REDACTED, text)
    if max_length is not None and len(text) > max_length:
        return text[: max_length - 3] + "..."
    return text


def sanitize_telemetry_payload(value: Any) -> Any:
    """Recursively sanitize trace metadata while preserving numeric token/timing fields."""
    if isinstance(value, dict):
        cleaned: dict[str, Any] = {}
        for key, item in value.items():
            key_lower = str(key).lower()
            if any(marker in key_lower for marker in _SENSITIVE_KEY_MARKERS):
                cleaned[str(key)] = REDACTED
            else:
                cleaned[str(key)] = sanitize_telemetry_payload(item)
        return cleaned
    if isinstance(value, list):
        return [sanitize_telemetry_payload(item) for item in value]
    if isinstance(value, tuple):
        return [sanitize_telemetry_payload(item) for item in value]
    if isinstance(value, str):
        return sanitize_telemetry_text(value)
    if isinstance(value, (int, float, bool)) or value is None:
        return value
    return sanitize_telemetry_text(str(value))


def estimate_cost_usd(
    model_name: str,
    prompt_tokens: int,
    completion_tokens: int,
) -> float:
    """Estimate USD cost from MODEL_TOKEN_RATES_USD_PER_MTOK using prefix/substring matching."""
    if not model_name or (prompt_tokens <= 0 and completion_tokens <= 0):
        return 0.0
    lowered = model_name.strip().lower()
    rates = MODEL_TOKEN_RATES_USD_PER_MTOK.get(lowered)
    if rates is None:
        for candidate, candidate_rates in MODEL_TOKEN_RATES_USD_PER_MTOK.items():
            if candidate in lowered:
                rates = candidate_rates
                break
    if rates is None:
        return 0.0
    in_rate, out_rate = rates
    cost = (max(0, int(prompt_tokens)) * in_rate + max(0, int(completion_tokens)) * out_rate) / 1_000_000.0
    return round(cost, 8)


def _is_in_memory_db() -> bool:
    try:
        db_name = str(connection.settings_dict.get("NAME") or "")
    except Exception:
        db_name = ""
    return db_name == ":memory:" or db_name.startswith("file:memorydb_")


def _persist_ai_operation(payload: dict[str, Any]) -> None:
    close_old_connections()
    try:
        from apps.analytics.models import AIOperationLog

        AIOperationLog.objects.create(**payload)
    except Exception as exc:
        logger.warning("Failed to record AIOperationLog (fail-open): %s", exc)
    finally:
        close_old_connections()


def record_ai_operation(
    *,
    module: str = "other",
    endpoint: str = "",
    operation_name: str = "",
    provider: str = "local_hybrid",
    model_name: str = "",
    retrieval_mode: str = "none",
    latency_ms: float = 0.0,
    prompt_tokens: int = 0,
    completion_tokens: int = 0,
    total_tokens: Optional[int] = None,
    estimated_cost_usd: Optional[float] = None,
    tool_calls_count: int = 0,
    tool_success_count: int = 0,
    poi_grounding_rate: Optional[float] = None,
    status: str = "success",
    error_type: str = "",
    error_message: str = "",
    trace_metadata: Optional[dict[str, Any]] = None,
    async_write: bool = True,
) -> None:
    """Persist an AI telemetry record safely without ever crashing the caller."""
    try:
        p_tok = max(0, int(prompt_tokens or 0))
        c_tok = max(0, int(completion_tokens or 0))
        t_tok = max(0, int(total_tokens)) if total_tokens is not None else (p_tok + c_tok)
        cost = (
            float(estimated_cost_usd)
            if estimated_cost_usd is not None
            else estimate_cost_usd(model_name, p_tok, c_tok)
        )
        grounding = None
        if poi_grounding_rate is not None:
            grounding = max(0.0, min(1.0, float(poi_grounding_rate)))

        payload = {
            "module": module if module in {"planner", "explore_rag", "assistant", "other"} else "other",
            "endpoint": str(endpoint or "")[:120],
            "operation_name": str(operation_name or "")[:120],
            "provider": str(provider or "")[:64],
            "model_name": str(model_name or "")[:120],
            "retrieval_mode": (
                retrieval_mode
                if retrieval_mode in {"fast_lexical", "hybrid_rrf", "hybrid_rerank", "none"}
                else "none"
            ),
            "latency_ms": round(max(0.0, float(latency_ms or 0.0)), 2),
            "prompt_tokens": p_tok,
            "completion_tokens": c_tok,
            "total_tokens": t_tok,
            "estimated_cost_usd": round(max(0.0, cost), 8),
            "tool_calls_count": max(0, int(tool_calls_count or 0)),
            "tool_success_count": max(0, int(tool_success_count or 0)),
            "poi_grounding_rate": grounding,
            "status": status if status in {"success", "fallback", "error"} else "success",
            "error_type": str(error_type or "")[:120],
            "error_message": sanitize_telemetry_text(error_message, max_length=MAX_ERROR_MESSAGE_LEN),
            "trace_metadata": sanitize_telemetry_payload(trace_metadata or {}),
        }

        if async_write and not _is_in_memory_db():
            _TELEMETRY_EXECUTOR.submit(_persist_ai_operation, payload)
        else:
            _persist_ai_operation(payload)
    except Exception as exc:
        logger.warning("Telemetry preparation failed (fail-open): %s", exc)


@dataclass
class TelemetrySpan:
    """Mutable telemetry context populated inside track_ai_operation."""

    module: str = "other"
    endpoint: str = ""
    operation_name: str = ""
    provider: str = "local_hybrid"
    model_name: str = ""
    retrieval_mode: str = "none"
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: Optional[int] = None
    estimated_cost_usd: Optional[float] = None
    tool_calls_count: int = 0
    tool_success_count: int = 0
    poi_grounding_rate: Optional[float] = None
    status: str = "success"
    error_type: str = ""
    error_message: str = ""
    trace_metadata: dict[str, Any] = field(default_factory=dict)
    async_write: bool = True


@contextmanager
def track_ai_operation(**kwargs: Any) -> Iterator[TelemetrySpan]:
    """Context manager that times an AI operation and persists telemetry fail-open."""
    span = TelemetrySpan(**kwargs)
    started = time.perf_counter()
    try:
        yield span
    except Exception as exc:
        span.status = "error"
        span.error_type = type(exc).__name__
        span.error_message = str(exc)
        raise
    finally:
        elapsed_ms = (time.perf_counter() - started) * 1000.0
        record_ai_operation(
            module=span.module,
            endpoint=span.endpoint,
            operation_name=span.operation_name,
            provider=span.provider,
            model_name=span.model_name,
            retrieval_mode=span.retrieval_mode,
            latency_ms=elapsed_ms,
            prompt_tokens=span.prompt_tokens,
            completion_tokens=span.completion_tokens,
            total_tokens=span.total_tokens,
            estimated_cost_usd=span.estimated_cost_usd,
            tool_calls_count=span.tool_calls_count,
            tool_success_count=span.tool_success_count,
            poi_grounding_rate=span.poi_grounding_rate,
            status=span.status,
            error_type=span.error_type,
            error_message=span.error_message,
            trace_metadata=span.trace_metadata,
            async_write=span.async_write,
        )
