"""
Conditional Tavily Web Grounding Service
=======================================
Provides a tightly bounded (timeout <= 4.0s, search_depth="basic", max_results <= 4,
12-hour normalized cache, daily quota guard) web search fallback for volatile or
niche travel queries (pet-friendly, kids facilities, ticket prices, events, new
openings) or low local POI coverage (< 3 local hits), with quota-aware fallback
to SerpAPI Google Search when Tavily is unavailable or capped.

Web results are tagged explicitly with ``source="web_search"`` and ``citation_url``
and NEVER fabricate SQLite ``maDiaDiem`` primary keys.
"""
from __future__ import annotations

import logging
import os
import time
from typing import Any, Dict, List, Tuple

import requests

from apps.analytics.telemetry import record_ai_operation
from services.search_quota_guard import (
    get_search_quota_guard,
    normalize_search_cache_text,
)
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
    "moi mo",
    "moi nhat",
    "2025",
    "2026",
    "hom nay",
)


def should_trigger_tavily_web_search(
    query: str,
    local_count: int,
    special_notes: str = "",
) -> Tuple[bool, str]:
    """Return (should_trigger, reason) for conditional Tavily web grounding."""
    if int(local_count or 0) < 3:
        return True, "low_local_coverage"

    combined = normalize_search_cache_text(f"{query or ''} {special_notes or ''}")
    if any(cue in combined for cue in _VOLATILE_OR_NICHE_CUES):
        return True, "volatile_or_niche_query"

    return False, "local_coverage_sufficient"


def _fallback_to_serpapi_web(
    full_query: str,
    *,
    max_results: int,
    destination: str,
    module: str,
    endpoint: str,
    cache_key: str,
) -> List[Dict[str, Any]]:
    """Fallback to SerpAPI general web search when Tavily is missing, capped, or fails."""
    serpapi_key = os.getenv("SERPAPI_API_KEY", "").strip()
    if not serpapi_key:
        return []

    try:
        from tools.serpapi_tools import get_serpapi_tools

        started = time.perf_counter()
        serp_resp = get_serpapi_tools().search_web(full_query, num_results=max_results)
        raw_items = serp_resp.get("results") if isinstance(serp_resp, dict) else []
        results: List[Dict[str, Any]] = []
        for item in (raw_items or [])[:max_results]:
            if not isinstance(item, dict):
                continue
            url = str(item.get("url") or item.get("link") or item.get("citation_url") or "").strip()
            title = str(item.get("title") or "").strip()
            snippet = str(item.get("snippet") or "").strip()
            if not url or not title:
                continue
            results.append(
                {
                    "title": title,
                    "snippet": snippet[:320],
                    "citation_url": url,
                    "source": "web_search",
                    "provider": "serpapi",
                    "search_source": "serpapi",
                    "place_id": None,
                    "maDiaDiem": None,
                }
            )
        if results:
            cache_set(cache_key, results, ttl=TAVILY_CACHE_TTL_SECONDS)
            record_ai_operation(
                module=module,
                endpoint=endpoint,
                operation_name="serpapi_web_grounding",
                provider="serpapi",
                model_name="google-search",
                retrieval_mode="none",
                latency_ms=(time.perf_counter() - started) * 1000.0,
                tool_calls_count=1,
                tool_success_count=1,
                status="success",
                trace_metadata={
                    "source": "web_search",
                    "search_source": "serpapi",
                    "query_len": len(full_query),
                    "results_count": len(results),
                    "destination": destination,
                },
            )
        return results
    except Exception as exc:
        logger.debug("SerpAPI web fallback skipped: %s", exc)
        return []


def search_tavily_web(
    query: str,
    *,
    destination: str = "",
    module: str = "other",
    endpoint: str = "",
    timeout_seconds: float = 4.0,
    max_results: int = 4,
    search_depth: str = "basic",  # noqa: ARG001 - enforced to "basic" (1 credit/query)
) -> List[Dict[str, Any]]:
    """Query Tavily Search API with 12h normalized caching, quota guard, and SerpAPI fallback."""
    clean_query = str(query or "").strip()
    if not clean_query:
        return []

    bounded_max_results = max(1, min(4, int(max_results or 4)))
    bounded_timeout = max(0.5, min(4.0, float(timeout_seconds or 4.0)))
    full_query = (
        f"{clean_query} {destination}".strip()
        if destination and normalize_search_cache_text(destination) not in normalize_search_cache_text(clean_query)
        else clean_query
    )
    normalized_query = normalize_search_cache_text(full_query)
    if not normalized_query:
        return []

    cache_key = generate_cache_key("tavily_web_grounding", normalized_query, bounded_max_results)
    cached = cache_get(cache_key)
    if isinstance(cached, list):
        return cached

    guard = get_search_quota_guard()
    disabled_by_env, disable_reason = guard.is_live_search_disabled(target_callable=requests.post)
    if disabled_by_env and disable_reason == "disabled_by_env":
        return []

    api_key = os.getenv("TAVILY_API_KEY", "").strip()
    if not api_key:
        return _fallback_to_serpapi_web(
            full_query,
            max_results=bounded_max_results,
            destination=destination,
            module=module,
            endpoint=endpoint,
            cache_key=cache_key,
        )

    allowed, quota_reason = guard.consume(
        "tavily",
        purpose="general",
        target_callable=requests.post,
    )
    if not allowed:
        logger.info("Tavily skipped (%s); checking SerpAPI fallback.", quota_reason)
        return _fallback_to_serpapi_web(
            full_query,
            max_results=bounded_max_results,
            destination=destination,
            module=module,
            endpoint=endpoint,
            cache_key=cache_key,
        )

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
                    "provider": "tavily",
                    "search_source": "tavily",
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
                "search_source": "tavily" if status == "success" else "internal_fallback",
                "query_len": len(full_query),
                "results_count": len(results),
                "destination": destination,
            },
        )

    if not results and status == "error":
        return _fallback_to_serpapi_web(
            full_query,
            max_results=bounded_max_results,
            destination=destination,
            module=module,
            endpoint=endpoint,
            cache_key=cache_key,
        )

    return results
