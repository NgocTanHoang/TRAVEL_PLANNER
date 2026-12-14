from io import StringIO
from unittest.mock import patch

import httpx
from django.core.management import call_command
from django.test import SimpleTestCase, override_settings

from services.assistant_grounding import run_llm_with_timeout, run_with_timeout


class LLMProviderCheckTests(SimpleTestCase):
    def test_prints_safe_status_for_gemini_auth_openai_success_and_unconfigured_groq(self):
        def reply(request, **_kwargs):
            if request.url.host == "generativelanguage.googleapis.com":
                self.assertEqual(request.headers["x-goog-api-key"], "fixture-gemini")
                return httpx.Response(400, json={"error": {"details": [{"reason": "API_KEY_INVALID"}]}})
            self.assertEqual(request.url.host, "api.openai.com")
            self.assertEqual(request.headers["Authorization"], "Bearer fixture-openai")
            return httpx.Response(200, json={"choices": [{"message": {"content": "OK."}}]})

        output = StringIO()
        with httpx.Client() as client, patch.dict(
            "os.environ", GEMINI_API_KEY="fixture-gemini", OPENAI_API_KEY="fixture-openai", GROQ_API_KEY=""
        ), patch.object(client, "send", side_effect=reply), patch(
            "apps.places.management.commands.check_llm_providers.httpx.Client"
        ) as factory:
            factory.return_value.__enter__.return_value = client
            call_command("check_llm_providers", stdout=output)
        result = output.getvalue()
        self.assertIn("Gemini: AUTH_ERROR (HTTP 400)", result)
        self.assertIn("OpenAI: OK", result)
        self.assertIn("Groq: NOT_CONFIGURED", result)
        self.assertNotIn("fixture-", result)

    @override_settings(TOOL_TIMEOUT_SECONDS=5)
    def test_only_tool_timeout_is_clamped(self):
        with patch("services.assistant_grounding.concurrent.futures.ThreadPoolExecutor") as executor:
            future = executor.return_value.submit.return_value
            run_with_timeout(str, 1, timeout_seconds=15)
            future.result.assert_called_once_with(timeout=5)
            future.result.reset_mock()
            run_llm_with_timeout(str, 1, timeout_seconds=15)
            future.result.assert_called_once_with(timeout=15)
