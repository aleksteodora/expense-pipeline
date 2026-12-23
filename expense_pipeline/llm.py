"""Minimal Gemini REST client: rate limiting, retries, structured output.

Standard library only, so there is nothing to install.
"""
from __future__ import annotations

import base64
import http.client
import json
import random
import re
import time
import urllib.error
import urllib.request
from collections import deque
from typing import Callable

API_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
RETRYABLE_STATUS = {408, 429, 500, 502, 503, 504}


class LLMError(Exception):
    """This request failed; other documents may still succeed."""


class FatalLLMError(LLMError):
    """Configuration problem (bad key or model). Continuing is pointless."""


class InvalidResponse(LLMError):
    """The model answered, but the answer cannot be used. Worth asking once more."""


class RateLimiter:
    """Sliding window: at most `max_calls` in any `period` seconds."""

    def __init__(self, max_calls: int, period: float = 60.0,
                 clock: Callable[[], float] = time.monotonic,
                 sleep: Callable[[float], None] = time.sleep):
        self.max_calls, self.period = max_calls, period
        self.clock, self.sleep = clock, sleep
        self.calls: deque = deque()

    def acquire(self) -> None:
        while True:
            now = self.clock()
            while self.calls and now - self.calls[0] >= self.period:
                self.calls.popleft()
            if len(self.calls) < self.max_calls:
                self.calls.append(now)
                return
            self.sleep(self.period - (now - self.calls[0]))


class GeminiClient:
    def __init__(self, api_key: str, model: str, limiter: RateLimiter,
                 max_attempts: int = 6, sleep: Callable[[float], None] = time.sleep,
                 opener=urllib.request.urlopen):
        self.api_key, self.model, self.limiter = api_key, model, limiter
        self.max_attempts, self.sleep, self.opener = max_attempts, sleep, opener

    def generate_json(self, prompt: str, pdf: bytes, schema: dict) -> dict:
        body = json.dumps({
            "contents": [{"role": "user", "parts": [
                {"inline_data": {"mime_type": "application/pdf",
                                 "data": base64.b64encode(pdf).decode("ascii")}},
                {"text": prompt},
            ]}],
            "generationConfig": {
                "temperature": 0,
                "responseMimeType": "application/json",
                "responseSchema": schema,
            },
        }).encode("utf-8")
        payload = self._post(body)
        try:
            parts = payload["candidates"][0]["content"]["parts"]
            return json.loads("".join(p.get("text", "") for p in parts))
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            raise InvalidResponse(f"unusable model response: {exc!r}") from exc

    def _post(self, body: bytes) -> dict:
        last_error = "unknown error"
        for attempt in range(1, self.max_attempts + 1):
            self.limiter.acquire()
            request = urllib.request.Request(
                API_URL.format(model=self.model), data=body, method="POST",
                # The key travels in a header so it never shows up in URLs or logs.
                headers={"Content-Type": "application/json",
                         "x-goog-api-key": self.api_key})
            retry_after = 0.0
            try:
                with self.opener(request, timeout=60) as response:
                    return json.loads(response.read().decode("utf-8"))
            except urllib.error.HTTPError as exc:
                detail = exc.read().decode("utf-8", "replace")
                last_error = f"HTTP {exc.code}"
                if exc.code in (401, 403, 404) or "API_KEY_INVALID" in detail:
                    raise FatalLLMError(
                        f"HTTP {exc.code}: check GEMINI_API_KEY and GEMINI_MODEL") from exc
                if exc.code not in RETRYABLE_STATUS:
                    raise LLMError(f"HTTP {exc.code}: {detail[:200]}") from exc
                retry_after = _retry_delay(exc, detail)
            except (OSError, http.client.HTTPException, ValueError) as exc:
                last_error = type(exc).__name__
            if attempt < self.max_attempts:
                # Exponential backoff with jitter; the server's hint wins if longer.
                delay = max(retry_after, min(60.0, 2.0 ** attempt)) + random.uniform(0, 1)
                print(f"  {last_error}, retry {attempt}/{self.max_attempts - 1} in {delay:.0f}s")
                self.sleep(delay)
        raise LLMError(f"gave up after {self.max_attempts} attempts ({last_error})")


def _retry_delay(exc: urllib.error.HTTPError, detail: str) -> float:
    header = exc.headers.get("Retry-After") if exc.headers else None
    if header and header.isdigit():
        return float(header)
    match = re.search(r'"retryDelay":\s*"(\d+(?:\.\d+)?)s"', detail)
    return float(match.group(1)) if match else 0.0
