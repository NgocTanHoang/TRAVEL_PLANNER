"""
Centralized LangSmith Configuration & Tracing Helpers
=====================================================
Quản lý tập trung cấu hình LangSmith theo chuẩn `langchain-agent-tracing`:
- Hỗ trợ biến `LANGSMITH_*` (`LANGSMITH_TRACING`, `LANGSMITH_API_KEY`,
  `LANGSMITH_ENDPOINT`, `LANGSMITH_AGENT_ID`, `LANGSMITH_AGENT_ENVIRONMENT`)
  cùng khả năng tương thích ngược `LANGCHAIN_*`.
- Tự động tắt gửi trace ra ngoài trong lúc chạy unit test trừ khi bật tường minh.
"""
from __future__ import annotations

import logging
import os
import sys
from contextlib import nullcontext
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from dotenv import load_dotenv

logger = logging.getLogger(__name__)

# Load .env file từ project root (không ghi đè env đã set sẵn trên shell)
_project_root = Path(__file__).resolve().parent.parent.parent
_env_path = _project_root / ".env"
if _env_path.exists():
    load_dotenv(_env_path, encoding="utf-8", override=False)
else:
    _backend_env = Path(__file__).resolve().parent.parent / ".env"
    if _backend_env.exists():
        load_dotenv(_backend_env, encoding="utf-8", override=False)


def _is_test_process() -> bool:
    if "test" in sys.argv:
        return True
    if os.getenv("PYTEST_CURRENT_TEST"):
        return True
    argv0 = sys.argv[0] if sys.argv else ""
    return "pytest" in argv0.lower()


class LangSmithConfig:
    """Centralized LangSmith configuration."""

    DEFAULT_TRACING_ENABLED = False
    DEFAULT_AGENT_ID = "vi-vu-travel-planner"
    DEFAULT_AGENT_ENVIRONMENT = "production"
    DEFAULT_ENDPOINT = "https://api.smith.langchain.com"

    def __init__(self) -> None:
        self._setup_environment()

    def _setup_environment(self) -> None:
        """Synchronize LANGSMITH_* and LANGCHAIN_* environment variables cleanly."""
        api_key = (
            os.getenv("LANGSMITH_API_KEY")
            or os.getenv("LANGCHAIN_API_KEY")
            or ""
        ).strip()
        if api_key:
            os.environ["LANGSMITH_API_KEY"] = api_key
            os.environ["LANGCHAIN_API_KEY"] = api_key

        endpoint = (
            os.getenv("LANGSMITH_ENDPOINT")
            or os.getenv("LANGCHAIN_ENDPOINT")
            or self.DEFAULT_ENDPOINT
        ).strip()
        if endpoint:
            os.environ["LANGSMITH_ENDPOINT"] = endpoint
            os.environ["LANGCHAIN_ENDPOINT"] = endpoint

        agent_id = (os.getenv("LANGSMITH_AGENT_ID") or "").strip()
        agent_env = (os.getenv("LANGSMITH_AGENT_ENVIRONMENT") or "").strip()
        if agent_id and agent_env:
            # Avoid EnvAddressError in LangSmith SDK v0.8+: do not mix agent address and project name
            os.environ.pop("LANGSMITH_PROJECT", None)
            os.environ.pop("LANGCHAIN_PROJECT", None)
        else:
            project = (
                os.getenv("LANGSMITH_PROJECT")
                or os.getenv("LANGCHAIN_PROJECT")
                or self.DEFAULT_AGENT_ID
                or ""
            ).strip()
            if project:
                os.environ["LANGSMITH_PROJECT"] = project
                os.environ["LANGCHAIN_PROJECT"] = project

        raw_tracing = os.getenv("LANGSMITH_TRACING")
        if raw_tracing is None or raw_tracing.strip() == "":
            raw_tracing = os.getenv("LANGCHAIN_TRACING_V2", "")
        enabled = str(raw_tracing).strip().lower() == "true" and bool(api_key)

        # Never leak unit-test runs into production LangSmith unless explicitly opted in
        if _is_test_process() and os.getenv("LANGSMITH_TRACING_IN_TESTS", "").strip() != "1":
            enabled = False
        if os.getenv("VIVU_OFFLINE_TESTS", "").strip() == "1" and os.getenv("LANGSMITH_TRACING_IN_TESTS", "").strip() != "1":
            enabled = False

        flag = "true" if enabled else "false"
        os.environ["LANGSMITH_TRACING"] = flag
        os.environ["LANGCHAIN_TRACING_V2"] = flag

    @property
    def tracing_enabled(self) -> bool:
        """Check if LangSmith tracing is enabled in the current runtime."""
        if _is_test_process() and os.getenv("LANGSMITH_TRACING_IN_TESTS", "").strip() != "1":
            return False
        raw = os.getenv("LANGSMITH_TRACING") or os.getenv("LANGCHAIN_TRACING_V2") or "false"
        return raw.strip().lower() == "true" and bool(self.api_key)

    @property
    def api_key(self) -> str:
        return (os.getenv("LANGSMITH_API_KEY") or os.getenv("LANGCHAIN_API_KEY") or "").strip()

    @property
    def agent_id(self) -> str:
        return (os.getenv("LANGSMITH_AGENT_ID") or self.DEFAULT_AGENT_ID).strip()

    @property
    def agent_environment(self) -> str:
        return (os.getenv("LANGSMITH_AGENT_ENVIRONMENT") or self.DEFAULT_AGENT_ENVIRONMENT).strip()

    @property
    def project_name(self) -> Optional[str]:
        project = (
            os.getenv("LANGSMITH_PROJECT")
            or os.getenv("LANGCHAIN_PROJECT")
            or self.agent_id
            or ""
        ).strip()
        return project or None

    @property
    def endpoint(self) -> str:
        return (
            os.getenv("LANGSMITH_ENDPOINT")
            or os.getenv("LANGCHAIN_ENDPOINT")
            or self.DEFAULT_ENDPOINT
        ).strip()

    def build_trace_metadata(
        self,
        metadata: Optional[Dict[str, Any]] = None,
        *,
        thread_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Build consistent non-PII metadata including agent_id, environment, and thread_id."""
        merged: Dict[str, Any] = {
            "agent_id": self.agent_id,
            "agent_environment": self.agent_environment,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
        if self.project_name:
            merged["project"] = self.project_name
        if thread_id:
            merged["thread_id"] = str(thread_id)
        if metadata:
            for k, v in metadata.items():
                if v is not None:
                    merged[k] = v
        return merged

    def build_trace_tags(self, tags: Optional[List[str]] = None) -> List[str]:
        base = ["travel-planner", f"env:{self.agent_environment}"]
        if self.agent_id:
            base.append(self.agent_id)
        for t in (tags or []):
            if t and t not in base:
                base.append(t)
        return base

    def get_runnable_config(
        self,
        tags: Optional[List[str]] = None,
        metadata: Optional[Dict[str, Any]] = None,
        *,
        thread_id: Optional[str] = None,
        run_name: Optional[str] = None,
    ):
        """Get LangChain RunnableConfig for LangGraph/LangChain tracing."""
        from langchain_core.runnables import RunnableConfig

        kwargs: Dict[str, Any] = {
            "tags": self.build_trace_tags(tags),
            "metadata": self.build_trace_metadata(metadata, thread_id=thread_id),
        }
        if run_name:
            kwargs["run_name"] = run_name
        if thread_id:
            kwargs["configurable"] = {"thread_id": str(thread_id)}
        return RunnableConfig(**kwargs)

    def tracing_scope(
        self,
        *,
        tags: Optional[List[str]] = None,
        metadata: Optional[Dict[str, Any]] = None,
        thread_id: Optional[str] = None,
        enabled: Optional[bool] = None,
    ):
        """Return a LangSmith tracing_context scope (safe no-op if unavailable)."""
        is_on = self.tracing_enabled if enabled is None else bool(enabled)
        if not is_on:
            return nullcontext()
        try:
            from langsmith import tracing_context

            ctx_kwargs: Dict[str, Any] = {
                "tags": self.build_trace_tags(tags),
                "metadata": self.build_trace_metadata(metadata, thread_id=thread_id),
                "enabled": True,
            }
            if not (os.getenv("LANGSMITH_AGENT_ID") and os.getenv("LANGSMITH_AGENT_ENVIRONMENT")) and self.project_name:
                ctx_kwargs["project_name"] = self.project_name
            return tracing_context(**ctx_kwargs)
        except Exception:
            return nullcontext()

    def flush(self) -> None:
        """Flush buffered LangSmith runs before process exit."""
        if not self.tracing_enabled:
            return
        try:
            from langsmith import run_helpers

            cached = getattr(run_helpers, "_CLIENT", None)
            if cached is not None:
                cached.flush()
            else:
                from langsmith import Client

                Client().flush()
        except Exception as exc:
            logger.debug("LangSmith flush skipped: %s", exc)

    def is_configured(self) -> bool:
        """Check if LangSmith is properly configured."""
        return bool(self.api_key) and self.tracing_enabled


# Singleton instance
_config_instance: Optional[LangSmithConfig] = None


def get_langsmith_config() -> LangSmithConfig:
    """Get or create LangSmith config singleton."""
    global _config_instance
    if _config_instance is None:
        _config_instance = LangSmithConfig()
    return _config_instance


# Initialize on import
_langsmith_config = get_langsmith_config()
