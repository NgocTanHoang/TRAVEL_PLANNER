"""Tests for AI Observability Telemetry, Staff-Only /admin/ai-ops/ Dashboard & APIs."""
from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.analytics.models import AIOperationLog
from apps.analytics.telemetry import record_ai_operation


@override_settings(
    STORAGES={
        "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
        "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
    }
)
class AIOpsTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        user_model = get_user_model()
        cls.regular_user = user_model.objects.create_user(
            username="aiops_regular",
            email="regular@example.test",
            password="Password123!",
            is_staff=False,
        )
        cls.staff_user = user_model.objects.create_user(
            username="aiops_staff",
            email="staff@example.test",
            password="Password123!",
            is_staff=True,
        )

    def test_access_control_and_navbar_visibility(self):
        # Anonymous -> redirect on HTML dashboard, 401/403 on API
        self.assertEqual(self.client.get(reverse("admin-ai-ops")).status_code, 302)
        for api_name in ("api-admin-ai-ops-summary", "api-admin-ai-ops-logs", "api-admin-ai-ops-benchmark"):
            self.assertIn(self.client.get(reverse(api_name)).status_code, (401, 403))

        # Regular non-staff user -> 403 on dashboard & APIs, no 'Quản trị AI' in navbar
        self.client.force_login(self.regular_user)
        home_regular = self.client.get(reverse("home"))
        self.assertNotContains(home_regular, "Quản trị AI")
        self.assertEqual(self.client.get(reverse("admin-ai-ops")).status_code, 403)
        for api_name in ("api-admin-ai-ops-summary", "api-admin-ai-ops-logs", "api-admin-ai-ops-benchmark"):
            self.assertEqual(self.client.get(reverse(api_name)).status_code, 403)

        # Staff user -> 200 on dashboard & APIs, 'Quản trị AI' visible in avatar dropdown, 4 public tabs intact
        self.client.force_login(self.staff_user)
        home_staff = self.client.get(reverse("home"))
        self.assertContains(home_staff, "Quản trị AI")
        for tab_label in ("Tạo lịch trình", "Khám phá", "Chuyến đi", "Vivu AI"):
            self.assertContains(home_staff, tab_label)

        dash_resp = self.client.get(reverse("admin-ai-ops"))
        self.assertEqual(dash_resp.status_code, 200)
        self.assertContains(dash_resp, "Vi Vu — AI Operations")
        for api_name in ("api-admin-ai-ops-summary", "api-admin-ai-ops-logs", "api-admin-ai-ops-benchmark"):
            self.assertEqual(self.client.get(reverse(api_name)).status_code, 200)

    def test_telemetry_secret_masking_cost_and_fail_open(self):
        record_ai_operation(
            module="assistant",
            endpoint="/api/v1/chat/",
            operation_name="test_chat",
            provider="openai",
            model_name="gpt-4o-mini",
            retrieval_mode="hybrid_rerank",
            latency_ms=145.6,
            prompt_tokens=1000,
            completion_tokens=500,
            tool_calls_count=2,
            tool_success_count=2,
            poi_grounding_rate=0.9,
            status="error",
            error_type="RuntimeError",
            error_message="Auth failed with Bearer secret_abc_123456 and key sk-proj1234567890",
            trace_metadata={"api_key": "AQ.SecretKeyValue123456", "prompt_tokens": 1000, "step": "rag"},
            async_write=False,
        )
        log = AIOperationLog.objects.get(operation_name="test_chat")
        self.assertEqual(log.total_tokens, 1500)
        # gpt-4o-mini: (1000*0.15 + 500*0.60) / 1e6 = 0.00045
        self.assertAlmostEqual(log.estimated_cost_usd, 0.00045, places=7)
        self.assertNotIn("secret_abc_123456", log.error_message)
        self.assertNotIn("sk-proj1234567890", log.error_message)
        self.assertIn("[REDACTED]", log.error_message)
        self.assertEqual(log.trace_metadata["api_key"], "[REDACTED]")
        self.assertEqual(log.trace_metadata["prompt_tokens"], 1000)

        # Fail-open when DB write raises
        with patch.object(AIOperationLog.objects, "create", side_effect=RuntimeError("DB down")):
            record_ai_operation(module="planner", operation_name="fail_open_test", async_write=False)

    def test_summary_aggregation_and_logs_filtering(self):
        AIOperationLog.objects.create(
            module="planner",
            model_name="gemini-2.0-flash",
            provider="gemini",
            latency_ms=100.0,
            prompt_tokens=500,
            completion_tokens=500,
            total_tokens=1000,
            estimated_cost_usd=0.001,
            tool_calls_count=4,
            tool_success_count=4,
            poi_grounding_rate=1.0,
            status="success",
        )
        AIOperationLog.objects.create(
            module="explore_rag",
            model_name="bm25+chromadb-minilm",
            provider="local_hybrid",
            retrieval_mode="hybrid_rerank",
            latency_ms=200.0,
            total_tokens=0,
            estimated_cost_usd=0.0,
            tool_calls_count=2,
            tool_success_count=2,
            poi_grounding_rate=0.8,
            status="success",
        )
        AIOperationLog.objects.create(
            module="assistant",
            model_name="gpt-4o-mini",
            provider="openai",
            latency_ms=300.0,
            total_tokens=600,
            estimated_cost_usd=0.002,
            tool_calls_count=2,
            tool_success_count=1,
            poi_grounding_rate=0.5,
            status="error",
            error_type="TimeoutError",
            error_message="Provider timed out",
        )

        self.client.force_login(self.staff_user)
        summary = self.client.get(reverse("api-admin-ai-ops-summary"), {"days": "7"}).json()
        self.assertEqual(summary["total_requests"], 3)
        self.assertAlmostEqual(summary["task_success_rate"], 66.67, places=2)
        self.assertAlmostEqual(summary["error_rate"], 33.33, places=2)
        self.assertAlmostEqual(summary["p50_latency_ms"], 200.0, places=2)
        self.assertAlmostEqual(summary["p95_latency_ms"], 290.0, places=2)
        self.assertAlmostEqual(summary["total_estimated_cost_usd"], 0.003, places=6)
        self.assertEqual(summary["total_tokens"], 1600)
        # 7 / 8 tool calls succeeded -> 87.5%
        self.assertAlmostEqual(summary["tool_success_rate"], 87.5, places=2)
        self.assertEqual(len(summary["daily_volume"]), 7)
        self.assertEqual(summary["error_distribution"]["by_error_type"][0]["error_type"], "TimeoutError")
        self.assertEqual(len(summary["model_breakdown"]), 3)

        logs = self.client.get(reverse("api-admin-ai-ops-logs"), {"module": "assistant", "status": "error"}).json()
        self.assertEqual(logs["count"], 1)
        self.assertEqual(logs["results"][0]["error_type"], "TimeoutError")

    def test_benchmark_reader_real_and_missing(self):
        self.client.force_login(self.staff_user)

        # Real latest_benchmark.json
        resp = self.client.get(reverse("api-admin-ai-ops-benchmark"))
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertTrue(data["available"])
        self.assertEqual(len(data["experiments"]), 4)
        self.assertEqual(data["best_experiment_key"], "exp2_hybrid_rerank")

        # Missing file handled gracefully
        with override_settings(AI_EVAL_BENCHMARK_PATH=Path("nonexistent_benchmark_file.json")):
            missing_resp = self.client.get(reverse("api-admin-ai-ops-benchmark"))
            self.assertEqual(missing_resp.status_code, 200)
            self.assertFalse(missing_resp.json()["available"])
