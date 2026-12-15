"""
Central Search Quota Guard & Cache Normalization
================================================
Protects monthly free-tier quotas for Tavily (~1,000 credits/month) and
SerpAPI (~250 searches/month) using daily soft caps backed by Django cache,
reserving dedicated SerpAPI capacity for live flight/hotel pricing, and blocking
unmocked external calls during automated test runs.
"""
from __future__ import annotations

import logging
import os
import re
import sys
import threading
import unicodedata
from datetime import datetime
from typing import Any, Dict, Optional, Tuple
from unittest.mock import NonCallableMock

from django.conf import settings
from django.core.cache import cache

logger = logging.getLogger(__name__)

DEFAULT_TAVILY_DAILY_CAP = 25
DEFAULT_SERPAPI_DAILY_CAP = 6
DEFAULT_SERPAPI_RESERVED_PRICING_CALLS = 2
QUOTA_KEY_TTL_SECONDS = 48 * 3600

_ADMIN_PREFIX_RE = re.compile(r"^(?:thanh pho|tp|tinh)\s+", re.IGNORECASE)
_SPACE_RE = re.compile(r"\s+")


def normalize_search_cache_text(text: Any) -> str:
    """Fold Vietnamese accents, lowercase, and collapse whitespace for stable cache keys."""
    raw = str(text or "").strip()
    if not raw:
        return ""
    normalized = unicodedata.normalize("NFKD", raw)
    without_marks = "".join(ch for ch in normalized if not unicodedata.combining(ch))
    folded = without_marks.replace("đ", "d").replace("Đ", "D").lower()
    cleaned = re.sub(r"[^\w\s-]", " ", folded)
    return _SPACE_RE.sub(" ", cleaned).strip()


def normalize_canonical_location(location: Any) -> str:
    """Normalize Vietnamese province/city names so aliases share one cache key."""
    folded = normalize_search_cache_text(location)
    if not folded:
        return ""
    stripped = _ADMIN_PREFIX_RE.sub("", folded).strip()
    return stripped or folded


def _is_test_process() -> bool:
    if "test" in sys.argv:
        return True
    if os.getenv("PYTEST_CURRENT_TEST"):
        return True
    argv0 = sys.argv[0] if sys.argv else ""
    return "pytest" in argv0.lower()


def _read_int_config(env_name: str, setting_name: str, default: int) -> int:
    raw_env = os.getenv(env_name)
    if raw_env is not None and str(raw_env).strip() != "":
        try:
            return max(0, int(str(raw_env).strip()))
        except ValueError:
            return default
    val = getattr(settings, setting_name, default)
    try:
        return max(0, int(val))
    except (TypeError, ValueError):
        return default


class SearchQuotaGuard:
    """Thread-safe daily soft-cap guard backed by Django cache."""

    def __init__(self) -> None:
        self._lock = threading.Lock()

    @staticmethod
    def _today_str(date_str: Optional[str] = None) -> str:
        return date_str or datetime.now().strftime("%Y-%m-%d")

    @staticmethod
    def _quota_key(provider: str, date_str: str) -> str:
        return f"vivu:quota:{provider}:{date_str}"

    @staticmethod
    def _get_count(key: str) -> int:
        try:
            val = cache.get(key, 0)
            return max(0, int(val or 0))
        except Exception as exc:
            logger.debug("Quota cache read failed for %s: %s", key, exc)
            return 0

    @staticmethod
    def _increment_count(key: str, amount: int = 1) -> int:
        current = SearchQuotaGuard._get_count(key)
        updated = current + max(1, int(amount))
        try:
            cache.set(key, updated, timeout=QUOTA_KEY_TTL_SECONDS)
        except Exception as exc:
            logger.debug("Quota cache write failed for %s: %s", key, exc)
        return updated

    def _get_caps(self) -> Tuple[int, int, int]:
        tavily_cap = _read_int_config("TAVILY_DAILY_CAP", "TAVILY_DAILY_CAP", DEFAULT_TAVILY_DAILY_CAP)
        serpapi_cap = _read_int_config("SERPAPI_DAILY_CAP", "SERPAPI_DAILY_CAP", DEFAULT_SERPAPI_DAILY_CAP)
        reserved_pricing = _read_int_config(
            "SERPAPI_RESERVED_PRICING_CALLS",
            "SERPAPI_RESERVED_PRICING_CALLS",
            DEFAULT_SERPAPI_RESERVED_PRICING_CALLS,
        )
        return tavily_cap, serpapi_cap, reserved_pricing

    def is_live_search_disabled(self, target_callable: Any = None) -> Tuple[bool, str]:
        """Return (disabled, reason) checking env kill-switches and test-runner guards."""
        env_disable = os.getenv("VIVU_DISABLE_LIVE_SEARCH")
        if env_disable is not None and env_disable.strip() == "1":
            return True, "disabled_by_env"
        if env_disable is not None and env_disable.strip() == "0":
            return False, "explicitly_enabled"
        if (env_disable is None or env_disable.strip() == "") and bool(
            getattr(settings, "VIVU_DISABLE_LIVE_SEARCH", False)
        ):
            return True, "disabled_by_env"

        if _is_test_process():
            if target_callable is not None and isinstance(target_callable, NonCallableMock):
                return False, "mocked_in_tests"
            return True, "blocked_in_tests"

        if os.getenv("VIVU_OFFLINE_TESTS", "").strip() == "1":
            return True, "disabled_by_env"

        return False, "ok"

    def _check_provider_budget(self, provider: str, purpose: str, date_str: str) -> Tuple[bool, str]:
        tavily_cap, serpapi_cap, reserved_pricing = self._get_caps()
        norm_provider = str(provider or "").strip().lower()
        norm_purpose = str(purpose or "general").strip().lower()

        if norm_provider == "tavily":
            used = self._get_count(self._quota_key("tavily", date_str))
            if used >= tavily_cap:
                return False, "quota_exceeded"
            return True, "ok"

        if norm_provider == "serpapi":
            total_used = self._get_count(self._quota_key("serpapi", date_str))
            if total_used >= serpapi_cap:
                return False, "quota_exceeded"
            if norm_purpose == "general":
                general_cap = max(0, serpapi_cap - min(serpapi_cap, reserved_pricing))
                general_used = self._get_count(self._quota_key("serpapi_general", date_str))
                if general_used >= general_cap:
                    return False, "pricing_reserve_reached"
            return True, "ok"

        return True, "ok"

    def can_consume(
        self,
        provider: str,
        *,
        purpose: str = "general",
        target_callable: Any = None,
        date_str: Optional[str] = None,
    ) -> Tuple[bool, str]:
        """Check whether an external call is permitted without incrementing usage."""
        disabled, reason = self.is_live_search_disabled(target_callable=target_callable)
        if disabled:
            return False, reason
        today = self._today_str(date_str)
        with self._lock:
            return self._check_provider_budget(provider, purpose, today)

    def consume(
        self,
        provider: str,
        *,
        purpose: str = "general",
        target_callable: Any = None,
        date_str: Optional[str] = None,
    ) -> Tuple[bool, str]:
        """Atomically check and consume 1 daily quota unit if permitted."""
        disabled, reason = self.is_live_search_disabled(target_callable=target_callable)
        if disabled:
            return False, reason

        today = self._today_str(date_str)
        norm_provider = str(provider or "").strip().lower()
        norm_purpose = str(purpose or "general").strip().lower()

        with self._lock:
            allowed, budget_reason = self._check_provider_budget(norm_provider, norm_purpose, today)
            if not allowed:
                return False, budget_reason

            if norm_provider == "tavily":
                self._increment_count(self._quota_key("tavily", today))
            elif norm_provider == "serpapi":
                self._increment_count(self._quota_key("serpapi", today))
                if norm_purpose == "general":
                    self._increment_count(self._quota_key("serpapi_general", today))

            return True, "ok"

    def get_quota_status(self, date_str: Optional[str] = None) -> Dict[str, Any]:
        """Return today's usage, remaining daily budget, and active status for AI Ops."""
        today = self._today_str(date_str)
        tavily_cap, serpapi_cap, reserved_pricing = self._get_caps()
        disabled, disable_reason = self.is_live_search_disabled()

        tavily_used = self._get_count(self._quota_key("tavily", today))
        serpapi_used = self._get_count(self._quota_key("serpapi", today))
        serpapi_general_used = self._get_count(self._quota_key("serpapi_general", today))
        serpapi_general_cap = max(0, serpapi_cap - min(serpapi_cap, reserved_pricing))

        tavily_configured = bool(
            (os.getenv("TAVILY_API_KEY") or getattr(settings, "TAVILY_API_KEY", "") or "").strip()
        )
        serpapi_configured = bool(
            (os.getenv("SERPAPI_API_KEY") or getattr(settings, "SERPAPI_API_KEY", "") or "").strip()
        )

        return {
            "date": today,
            "live_search_disabled": disabled,
            "disable_reason": disable_reason,
            "tavily": {
                "daily_cap": tavily_cap,
                "used": tavily_used,
                "remaining": max(0, tavily_cap - tavily_used),
                "configured": tavily_configured,
                "active": bool(tavily_configured and not disabled and tavily_used < tavily_cap),
            },
            "serpapi": {
                "daily_cap": serpapi_cap,
                "used": serpapi_used,
                "remaining": max(0, serpapi_cap - serpapi_used),
                "reserved_pricing_calls": min(serpapi_cap, reserved_pricing),
                "general_cap": serpapi_general_cap,
                "general_used": serpapi_general_used,
                "general_remaining": max(0, serpapi_general_cap - serpapi_general_used),
                "configured": serpapi_configured,
                "active": bool(serpapi_configured and not disabled and serpapi_used < serpapi_cap),
            },
        }

    def reset(self, date_str: Optional[str] = None) -> None:
        """Clear today's quota counters (primarily for deterministic tests)."""
        today = self._today_str(date_str)
        with self._lock:
            for provider in ("tavily", "serpapi", "serpapi_general"):
                try:
                    cache.delete(self._quota_key(provider, today))
                except Exception:
                    pass


_search_quota_guard: Optional[SearchQuotaGuard] = None


def get_search_quota_guard() -> SearchQuotaGuard:
    """Return singleton SearchQuotaGuard instance."""
    global _search_quota_guard
    if _search_quota_guard is None:
        _search_quota_guard = SearchQuotaGuard()
    return _search_quota_guard
