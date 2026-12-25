"""Provider-independent LLM interface.

Providers: OpenAI-compatible APIs (vLLM, Together, Groq, DashScope/Qwen, OpenAI ...), Ollama
(local Qwen / Llama), Google Gemini. Credentials come only from environment variables and
are never logged. A circuit breaker stops hammering a failing provider so agents can
degrade gracefully (e.g. to extractive answers) instead of failing the application.
"""

from __future__ import annotations

import json
import re
import threading
import time
from dataclasses import dataclass
from functools import lru_cache
from typing import Protocol

import httpx

from app.core.config import get_settings
from app.core.logging import get_logger
from app.core.metrics import metrics

log = get_logger("llm")


class LLMUnavailableError(RuntimeError):
    """Provider not configured, unreachable, or circuit open."""


class LLMOutputError(ValueError):
    """Model output could not be parsed/validated."""


@dataclass
class LLMResponse:
    text: str
    prompt_tokens: int
    completion_tokens: int
    provider: str
    model: str
    duration_ms: int


class LLMProvider(Protocol):
    name: str
    model: str

    def complete(self, system: str, user: str, *, json_mode: bool = True, max_tokens: int | None = None,
                 temperature: float | None = None) -> LLMResponse: ...


class _CircuitBreaker:
    def __init__(self, threshold: int = 3, cooldown: float = 60.0) -> None:
        self.threshold, self.cooldown = threshold, cooldown
        self.failures = 0
        self.open_until = 0.0
        self._lock = threading.Lock()

    def check(self) -> None:
        if time.monotonic() < self.open_until:
            raise LLMUnavailableError("Language model temporarily unavailable (circuit open)")

    def success(self) -> None:
        with self._lock:
            self.failures = 0

    def failure(self) -> None:
        with self._lock:
            self.failures += 1
            if self.failures >= self.threshold:
                self.open_until = time.monotonic() + self.cooldown
                self.failures = 0
                log.warning("llm_circuit_open", cooldown_s=self.cooldown)


class _HTTPProvider:
    name = "base"

    def __init__(self, model: str, base_url: str | None, api_key: str | None, timeout: float) -> None:
        self.model = model
        self.base_url = (base_url or "").rstrip("/")
        self._api_key = api_key
        self._client = httpx.Client(timeout=httpx.Timeout(timeout, connect=10))
        self._breaker = _CircuitBreaker()

    def _post(self, url: str, payload: dict, headers: dict) -> dict:
        self._breaker.check()
        for attempt in range(3):
            try:
                resp = self._client.post(url, json=payload, headers=headers)
            except httpx.HTTPError as exc:
                self._breaker.failure()
                raise LLMUnavailableError(f"{self.name} request failed: {type(exc).__name__}") from exc
            if resp.status_code != 429 or attempt == 2:
                break
            # Rate limited (per-minute token quota): wait as asked, briefly, then try again.
            try:
                wait = float(resp.headers.get("retry-after", "3"))
            except ValueError:
                wait = 3.0
            time.sleep(min(max(wait, 1.0), 10.0))
        if resp.status_code == 429:
            raise LLMUnavailableError(f"{self.name} is rate limited (HTTP 429)")
        if resp.status_code >= 500 or resp.status_code == 408:
            self._breaker.failure()
            raise LLMUnavailableError(f"{self.name} returned HTTP {resp.status_code}")
        if resp.status_code >= 400:
            # do not echo the response body: it may include request details
            raise LLMUnavailableError(f"{self.name} rejected the request (HTTP {resp.status_code})")
        self._breaker.success()
        return resp.json()

    def _record(self, r: LLMResponse) -> LLMResponse:
        metrics.inc("llm_calls_total", {"provider": r.provider, "model": r.model})
        metrics.inc("llm_tokens_total", {"provider": r.provider, "kind": "prompt"}, r.prompt_tokens)
        metrics.inc("llm_tokens_total", {"provider": r.provider, "kind": "completion"}, r.completion_tokens)
        metrics.observe("llm_duration_seconds", r.duration_ms / 1000, {"provider": r.provider})
        return r


class OpenAICompatibleProvider(_HTTPProvider):
    name = "openai_compatible"

    def complete(self, system, user, *, json_mode=True, max_tokens=None, temperature=None) -> LLMResponse:
        s = get_settings()
        t = time.perf_counter()
        headers = {"Authorization": f"Bearer {self._api_key}"} if self._api_key else {}
        payload = {"model": self.model, "messages": [{"role": "system", "content": system},
                                                     {"role": "user", "content": user}],
                   "temperature": s.llm_temperature if temperature is None else temperature,
                   "max_tokens": max_tokens or s.llm_max_output_tokens}
        if json_mode:
            payload["response_format"] = {"type": "json_object"}
        data = self._post(f"{self.base_url}/chat/completions", payload, headers)
        usage = data.get("usage") or {}
        return self._record(LLMResponse(
            data["choices"][0]["message"].get("content") or "", int(usage.get("prompt_tokens", 0)),
            int(usage.get("completion_tokens", 0)), self.name, self.model, int((time.perf_counter() - t) * 1000)))


class OllamaProvider(_HTTPProvider):
    name = "ollama"

    def complete(self, system, user, *, json_mode=True, max_tokens=None, temperature=None) -> LLMResponse:
        s = get_settings()
        t = time.perf_counter()
        payload = {"model": self.model, "stream": False,
                   "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
                   "options": {"temperature": s.llm_temperature if temperature is None else temperature,
                               "num_predict": max_tokens or s.llm_max_output_tokens, "num_ctx": 16384}}
        if json_mode:
            payload["format"] = "json"
        data = self._post(f"{self.base_url}/api/chat", payload, {})
        return self._record(LLMResponse(
            data.get("message", {}).get("content", ""), int(data.get("prompt_eval_count", 0)),
            int(data.get("eval_count", 0)), self.name, self.model, int((time.perf_counter() - t) * 1000)))


class GeminiProvider(_HTTPProvider):
    name = "gemini"

    def complete(self, system, user, *, json_mode=True, max_tokens=None, temperature=None) -> LLMResponse:
        s = get_settings()
        t = time.perf_counter()
        if not self._api_key:
            raise LLMUnavailableError("Gemini API key not configured")
        base = self.base_url or "https://generativelanguage.googleapis.com/v1beta"
        payload = {"systemInstruction": {"parts": [{"text": system}]},
                   "contents": [{"role": "user", "parts": [{"text": user}]}],
                   "generationConfig": {"temperature": s.llm_temperature if temperature is None else temperature,
                                        "maxOutputTokens": max_tokens or s.llm_max_output_tokens}}
        if json_mode:
            payload["generationConfig"]["responseMimeType"] = "application/json"
        if not re.fullmatch(r"[A-Za-z0-9.\-_]+", self.model):
            raise LLMUnavailableError("Invalid Gemini model name")
        data = self._post(f"{base}/models/{self.model}:generateContent", payload,
                          {"x-goog-api-key": self._api_key})
        cands = data.get("candidates") or []
        text = "".join(p.get("text", "") for p in (cands[0].get("content", {}).get("parts", []) if cands else []))
        usage = data.get("usageMetadata") or {}
        return self._record(LLMResponse(text, int(usage.get("promptTokenCount", 0)),
                                        int(usage.get("candidatesTokenCount", 0)), self.name, self.model,
                                        int((time.perf_counter() - t) * 1000)))


class DisabledProvider:
    name = "none"
    model = "none"

    def complete(self, system, user, *, json_mode=True, max_tokens=None, temperature=None) -> LLMResponse:
        raise LLMUnavailableError("No language model provider is configured (LLM_PROVIDER=none)")


@lru_cache
def get_llm() -> LLMProvider:
    s = get_settings()
    key = s.llm_api_key.get_secret_value() if s.llm_api_key else None
    if s.llm_provider == "openai_compatible":
        if not s.llm_base_url:
            raise RuntimeError("LLM_BASE_URL is required for openai_compatible provider")
        return OpenAICompatibleProvider(s.llm_model, s.llm_base_url, key, s.llm_timeout_seconds)
    if s.llm_provider == "ollama":
        return OllamaProvider(s.llm_model, s.llm_base_url or "http://localhost:11434", None, s.llm_timeout_seconds)
    if s.llm_provider == "gemini":
        return GeminiProvider(s.llm_model, s.llm_base_url, key, s.llm_timeout_seconds)
    return DisabledProvider()


_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.M)


def parse_json(text: str) -> dict:
    """Parse model JSON robustly (strip fences / think blocks); raise LLMOutputError otherwise."""
    cleaned = re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()
    cleaned = _FENCE.sub("", cleaned).strip()
    try:
        obj = json.loads(cleaned)
    except json.JSONDecodeError:
        start, end = cleaned.find("{"), cleaned.rfind("}")
        if start == -1 or end <= start:
            raise LLMOutputError("Model did not return JSON") from None
        try:
            obj = json.loads(cleaned[start:end + 1])
        except json.JSONDecodeError as exc:
            raise LLMOutputError("Model returned malformed JSON") from exc
    if not isinstance(obj, dict):
        raise LLMOutputError("Model JSON must be an object")
    return obj
