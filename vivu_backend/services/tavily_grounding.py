"""
Conditional Tavily Web Grounding Service
=======================================
Provides a tightly bounded (timeout <= 4.0s, search_depth="basic", max_results <= 3,
12-hour cache) web search fallback for volatile or niche travel queries (pet-friendly,
kids facilities, ticket prices, events) or low local POI coverage (< 3 local hits).

Web results are tagged explicitly with ``source="web_search"`` and ``citation_url``
and NEVER fabricate SQLite ``maDiaDiem`` primary keys.
"""
from __future__ import annotations

import logging
import os
import time
import unicodedata
from typing import Any, Dict, List, Optional, Tuple

import requests

from apps.analytics.telemetry import record_ai_operation
from utils.cache import cache_get, cache_set, generate_cache_key

logger = logging.getLogger(__name__)

TAVILY_SEARCH_ENDPOINT = "https://api.tavily.com/search"
TAVILY_CACHE_TTL_SECONDS = 12 * 3600  # 12 hours

_VOLATILE_OR_NICHE_CUES = (
    "thu cung",
    "meo",
    "cho",
    "pet",
    "pet-friendly",
    "tre em",
    "em be",
    "duoi 6 tuoi",
    "kid",
    "gia ve",
    "mo cua",
    "gio mo",
    "le hoi",
    "su kien",
    "moi nhat",
    "2025",
    "2026",
    "hom nay",
)


def _strip_accents_lower(text: str) -> str:
    normalized = unicodedata.normalize("NFKD", str(text or ""))
    without_marks = "".join(ch for ch in normalized if not unicodedata.combining(ch))
    return without_marks.replace("đ", "d").replace("Đ", "D").lower()


def should_trigger_tavily_web_search(
    query: str,
    local_count: int,
    special_notes: str = "",
) -> Tuple[bool, str]:
    """Return (should_trigger, reason) for conditional Tavily web grounding."""
    if int(local_count or 0) < 3:
        return True, "low_local_coverage"

    combined = _strip_accents_lower(f"{query or ''} {special_notes or ''}")
    if any(cue in combined for cue in _VOLATILE_OR_NICHE_CUES):
        return True, "volatile_or_niche_query"

    return False, "local_coverage_sufficient"


def search_tavily_web(
    query: str,
    *,
    destination: str = "",
    module: str = "other",
    endpoint: str = "",
    timeout_seconds: float = 4.0,
    max_results: int = 3,
) -> List[Dict[str, Any]]:
    """Query Tavily Search API with 12h caching and AI_OPERATION_LOG telemetry."""
    if os.getenv("VIVU_OFFLINE_TESTS") == "1":
        return []

    api_key = os.getenv("TAVILY_API_KEY", "").strip()
    clean_query = str(query or "").strip()
    if not api_key or not clean_query:
        return []

    bounded_max_results = max(1, min(3, int(max_results or 3)))
    bounded_timeout = max(0.5, min(4.0, float(timeout_seconds or 4.0)))
    full_query = f"{clean_query} {destination}".strip() if destination and destination.lower() not in clean_query.lower() else clean_query

    cache_key = generate_cache_key("tavily_web_grounding", full_query.lower(), bounded_max_results)
    cached = cache_get(cache_key)
    if isinstance(cached, list):
        return cached

    started = time.perf_counter()
    results: List[Dict[str, Any]] = []
    status = "success"
    err_type = ""
    err_msg = ""

    try:
        resp = requests.post(
            TAVILY_SEARCH_ENDPOINT,
            json={
                "api_key": api_key,
                "query": full_query,
                "search_depth": "basic",
                "max_results": bounded_max_results,
                "include_answer": False,
            },
            timeout=bounded_timeout,
        )
        resp.raise_for_status()
        payload = resp.json() if resp.content else {}
        raw_items = payload.get("results") if isinstance(payload, dict) else []
        for item in (raw_items or [])[:bounded_max_results]:
            if not isinstance(item, dict):
                continue
            url = str(item.get("url") or "").strip()
            title = str(item.get("title") or "").strip()
            snippet = str(item.get("content") or item.get("snippet") or "").strip()
            if not url or not title:
                continue
            results.append(
                {
                    "title": title,
                    "snippet": snippet[:320],
                    "citation_url": url,
                    "source": "web_search",
                    "place_id": None,
                    "maDiaDiem": None,
                }
            )
        if results:
            cache_set(cache_key, results, ttl=TAVILY_CACHE_TTL_SECONDS)
    except Exception as exc:
        status = "error"
        err_type = exc.__class__.__name__
        err_msg = str(exc)[:240]
        logger.warning("Tavily web grounding failed: %s", err_msg)
    finally:
        latency_ms = (time.perf_counter() - started) * 1000.0
        record_ai_operation(
            module=module,
            endpoint=endpoint,
            operation_name="tavily_web_grounding",
            provider="tavily",
            model_name="tavily-basic",
            retrieval_mode="none",
            latency_ms=latency_ms,
            tool_calls_count=1,
            tool_success_count=1 if status == "success" else 0,
            status=status,
            error_type=err_type,
            error_message=err_msg,
            trace_metadata={
                "source": "web_search",
                "query_len": len(full_query),
                "results_count": len(results),
                "destination": destination,
            },
        )

    return results
