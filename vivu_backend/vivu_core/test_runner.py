"""Offline defaults for Django's test command."""
import os
from contextlib import ExitStack
from unittest.mock import patch

from django.test.runner import DiscoverRunner
from django.test.utils import override_settings


class OfflineDiscoverRunner(DiscoverRunner):
    def run_tests(self, test_labels, **kwargs):
        # Importing test modules can construct agents, so set this up before discovery.
        offline_env = dict.fromkeys((
            "GEMINI_API_KEY", "GOOGLE_API_KEY", "OPENAI_API_KEY", "GROQ_API_KEY",
            "OPENROUTER_API_KEY", "CEREBRAS_API_KEY", "NVIDIA_API_KEY", "LANGCHAIN_API_KEY", "LANGSMITH_API_KEY",
            "CHROMA_HOST", "REDIS_URL",
        ), "")
        offline_env.update(
            PLANNING_USE_LLM="false", LANGCHAIN_TRACING_V2="false",
            LANGSMITH_TRACING="false", ANONYMIZED_TELEMETRY="false",
        )
        with ExitStack() as stack:
            stack.enter_context(override_settings(
                PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"],
            ))
            stack.enter_context(patch.dict(os.environ, offline_env))
            stack.enter_context(patch("utils.cache.get_redis_client", return_value=None))
            try:
                import langsmith.utils  # noqa: F401
                stack.enter_context(patch("langsmith.utils.tracing_is_enabled", return_value=False))
            except Exception:
                pass
            guards = [
                stack.enter_context(patch(send, side_effect=AssertionError(
                    "Network calls are disabled in Django tests. Stub the client for this test."
                )))
                for send in ("requests.Session.send", "httpx.Client.send", "httpx.AsyncClient.send")
            ]
            failures = super().run_tests(test_labels, **kwargs)
            blocked = sum(guard.call_count for guard in guards)
            self.log(f"Unmocked HTTP calls blocked: {blocked}")
            return failures + blocked
