"""Rate limiting and error recovery, with fake time and fake HTTP."""
import io
import json
import unittest
import urllib.error

from expense_pipeline.llm import FatalLLMError, GeminiClient, LLMError, RateLimiter


class FakeClock:
    def __init__(self):
        self.now = 0.0

    def time(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


def http_error(code):
    return urllib.error.HTTPError("u", code, "x", {}, io.BytesIO(b"{}"))


def client_with(responses, attempts=4):
    def opener(request, timeout):
        response = responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return io.BytesIO(json.dumps(response).encode())

    return GeminiClient("k", "m", RateLimiter(100), attempts, lambda s: None, opener)


OK = {"candidates": [{"content": {"parts": [{"text": "{\"a\": 1}"}]}}]}


class LLMClient(unittest.TestCase):
    def test_rate_limit_waits_for_the_window(self):
        clock = FakeClock()
        limiter = RateLimiter(2, 60, clock.time, clock.sleep)
        for _ in range(3):
            limiter.acquire()
        self.assertEqual(clock.now, 60)

    def test_recovers_from_429_and_503(self):
        client = client_with([http_error(429), http_error(503), OK])
        self.assertEqual(client.generate_json("p", b"%PDF", {}), {"a": 1})

    def test_gives_up_without_crashing_the_process(self):
        with self.assertRaises(LLMError):
            client_with([http_error(503)] * 2, attempts=2).generate_json("p", b"", {})

    def test_bad_key_is_fatal(self):
        with self.assertRaises(FatalLLMError):
            client_with([http_error(403)]).generate_json("p", b"", {})


if __name__ == "__main__":
    unittest.main()
