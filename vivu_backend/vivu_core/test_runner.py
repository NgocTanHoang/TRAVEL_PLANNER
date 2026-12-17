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
            "CHROMA_HOST", "REDIS_URL", "QDRANT_URL", "QDRANT_API_KEY",
        ), "")
        offline_env.update(
            PLANNING_USE_LLM="false", LANGCHAIN_TRACING_V2="false",
            LANGSMITH_TRACING="false", ANONYMIZED_TELEMETRY="false",
            HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1",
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
            try:
                from chromadb.utils.embedding_functions.onnx_mini_lm_l6_v2 import ONNXMiniLM_L6_V2  # noqa: F401
                stack.enter_context(patch.object(
                    ONNXMiniLM_L6_V2,
                    "_download",
                    side_effect=RuntimeError("ChromaDB ONNX model download disabled in offline Django tests."),
                ))
            except Exception:
                pass
            try:
                from services.chroma_embeddings import MultilingualOnnxEmbeddingFunction  # noqa: F401
                stack.enter_context(patch.object(
                    MultilingualOnnxEmbeddingFunction,
                    "_ensure_loaded",
                    side_effect=RuntimeError("HuggingFace ONNX model download disabled in offline Django tests."),
                ))
            except Exception:
                pass

            def _block_http(*args, **kwargs):
                req = args[1] if len(args) > 1 else (args[0] if args else kwargs.get("request"))
                method = getattr(req, "method", "?")
                url = getattr(req, "url", req)
                self.log(f"BLOCKED HTTP CALL: {method} {url}")
                raise AssertionError(
                    "Network calls are disabled in Django tests. Stub the client for this test."
                )

            guards = [
                stack.enter_context(patch(send, side_effect=_block_http))
                for send in ("requests.Session.send", "httpx.Client.send", "httpx.AsyncClient.send")
            ]
            failures = super().run_tests(test_labels, **kwargs)
            blocked = sum(guard.call_count for guard in guards)
            self.log(f"Unmocked HTTP calls blocked: {blocked}")
            return failures + blocked
