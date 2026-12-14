"""Send one minimal completion to each configured provider and print safe status."""
import os
import time
from urllib.parse import quote

import httpx
from django.conf import settings
from django.core.management.base import BaseCommand


PROMPT = "Reply with one short sentence confirming you can respond."
CHAT_URLS = {
    "OpenAI": "https://api.openai.com/v1/chat/completions",
    "Groq": "https://api.groq.com/openai/v1/chat/completions",
}


def check_provider(client, provider, key, model):
    if provider == "Gemini":
        model = quote(model.removeprefix("models/"), safe="")
        response = client.post(
            f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
            headers={"x-goog-api-key": key},
            json={"contents": [{"parts": [{"text": PROMPT}]}], "generationConfig": {"maxOutputTokens": 64}},
        )
    else:
        response = client.post(
            CHAT_URLS[provider],
            headers={"Authorization": f"Bearer {key}"},
            json={"model": model, "messages": [{"role": "user", "content": PROMPT}], "max_completion_tokens": 64},
        )
    code = response.status_code
    if code in (401, 403):
        return f"AUTH_ERROR (HTTP {code})"
    if code == 429:
        return "RATE_LIMITED (HTTP 429)"
    if code == 400 and provider == "Gemini":
        try:
            details = response.json().get("error", {}).get("details", [])
            if any(isinstance(entry, dict) and entry.get("reason") == "API_KEY_INVALID" for entry in details):
                return "AUTH_ERROR (HTTP 400)"
        except (ValueError, AttributeError, TypeError):
            pass
    if not response.is_success:
        return f"ERROR (HTTP {code})"
    try:
        data = response.json()
        if provider == "Gemini":
            parts = data["candidates"][0]["content"]["parts"]
            text = "".join(part.get("text", "") for part in parts if not part.get("thought"))
        else:
            text = data["choices"][0]["message"]["content"]
        return "OK" if isinstance(text, str) and text.strip() else "ERROR (no completion text)"
    except (ValueError, KeyError, IndexError, TypeError, AttributeError):
        return "ERROR (invalid completion)"


class Command(BaseCommand):
    help = "Check Gemini, OpenAI and Groq with one short completion each. Never prints credentials."
    requires_system_checks = []

    def handle(self, *args, **options):
        providers = (
            ("Gemini", "GEMINI_API_KEY", os.getenv("GEMINI_MODEL") or "gemma-4-26b-a4b-it"),
            ("OpenAI", "OPENAI_API_KEY", os.getenv("PLANNING_OPENAI_MODEL") or os.getenv("MODEL") or "gpt-4o"),
            ("Groq", "GROQ_API_KEY", os.getenv("GROQ_MODEL") or "qwen/qwen3.8-27b"),
        )
        with httpx.Client(timeout=settings.ASSISTANT_LLM_TIMEOUT_SECONDS) as client:
            for provider, env_name, model in providers:
                key = os.getenv(env_name, "").strip()
                display_model = model if not key or key not in model else "[redacted]"
                if not key:
                    self.stdout.write(f"{provider}: NOT_CONFIGURED | model={display_model} | latency=n/a")
                    continue
                started = time.perf_counter()
                try:
                    status = check_provider(client, provider, key, model)
                except httpx.TimeoutException:
                    status = "TIMEOUT"
                except httpx.RequestError:
                    status = "ERROR (connection)"
                latency = round((time.perf_counter() - started) * 1000)
                self.stdout.write(f"{provider}: {status} | model={display_model} | latency={latency} ms")
