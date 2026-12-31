from __future__ import annotations

import unittest
from unittest.mock import patch

import aiohttp

from api_http import request_json


class FakeResponse:
    def __init__(self, payload=None, status=200, headers=None, error=None):
        self.payload = payload
        self.status = status
        self.headers = headers or {}
        self.error = error

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, traceback):
        return False

    def raise_for_status(self):
        if self.error:
            raise self.error
        if self.status >= 400:
            raise aiohttp.ClientResponseError(
                request_info=None, history=(), status=self.status,
                message="provider error",
            )

    async def json(self):
        if isinstance(self.payload, Exception):
            raise self.payload
        return self.payload


class FakeSession:
    closed = False

    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def request(self, method, url, **kwargs):
        self.calls.append((method, url, kwargs))
        return self.responses.pop(0)


class ApiHttpReliabilityTests(unittest.IsolatedAsyncioTestCase):
    async def test_retry_attempts_cannot_exceed_global_bound(self):
        with self.assertRaisesRegex(ValueError, "between 1 and 3"):
            await request_json(
                None, "GET", "https://provider.invalid/test",
                provider="test provider", timeout=1, max_attempts=4,
            )

    async def test_retries_transient_server_error_then_succeeds(self):
        session = FakeSession([
            FakeResponse(status=503),
            FakeResponse({"ok": True}),
        ])
        with patch("api_http.asyncio.sleep", new=unittest.mock.AsyncMock()):
            result = await request_json(
                session, "GET", "https://provider.invalid/test",
                provider="test provider", timeout=1,
            )
        self.assertEqual(result, {"ok": True})
        self.assertEqual(len(session.calls), 2)

    async def test_honours_bounded_retry_after_for_rate_limit(self):
        session = FakeSession([
            FakeResponse(status=429, headers={"Retry-After": "30"}),
            FakeResponse({"ok": True}),
        ])
        with patch("api_http.asyncio.sleep", new=unittest.mock.AsyncMock()) as sleep:
            await request_json(
                session, "GET", "https://provider.invalid/test",
                provider="test provider", timeout=1,
            )
        self.assertEqual(sleep.await_args.args[0], 30.0)

    async def test_retry_after_is_capped_at_thirty_seconds(self):
        session = FakeSession([
            FakeResponse(status=429, headers={"Retry-After": "300"}),
            FakeResponse({"ok": True}),
        ])
        with patch("api_http.asyncio.sleep", new=unittest.mock.AsyncMock()) as sleep:
            await request_json(
                session, "GET", "https://provider.invalid/test",
                provider="test provider", timeout=1,
            )
        self.assertEqual(sleep.await_args.args[0], 30.0)

    async def test_does_not_retry_or_expose_url_for_permanent_http_error(self):
        session = FakeSession([FakeResponse(status=401)])
        with self.assertRaisesRegex(RuntimeError, "test provider returned HTTP 401") as caught:
            await request_json(
                session, "GET", "https://provider.invalid/test?api_key=secret-value",
                provider="test provider", timeout=1,
            )
        self.assertNotIn("secret-value", str(caught.exception))
        self.assertNotIn("provider.invalid", str(caught.exception))
        self.assertIsNone(caught.exception.__cause__)
        self.assertTrue(caught.exception.__suppress_context__)
        self.assertEqual(len(session.calls), 1)

    async def test_exhausted_retryable_http_error_is_sanitized(self):
        session = FakeSession([FakeResponse(status=503) for _ in range(3)])
        with self.assertRaisesRegex(RuntimeError, "test provider returned HTTP 503") as caught:
            with patch("api_http.asyncio.sleep", new=unittest.mock.AsyncMock()):
                await request_json(
                    session, "GET", "https://provider.invalid/test?api_key=secret-value",
                    provider="test provider", timeout=1,
                )
        self.assertNotIn("secret-value", str(caught.exception))
        self.assertNotIn("provider.invalid", str(caught.exception))
        self.assertIsNone(caught.exception.__cause__)
        self.assertTrue(caught.exception.__suppress_context__)
        self.assertEqual(len(session.calls), 3)

    async def test_retries_malformed_json_then_succeeds(self):
        session = FakeSession([
            FakeResponse(ValueError("invalid JSON")),
            FakeResponse({"ok": True}),
        ])
        with patch("api_http.asyncio.sleep", new=unittest.mock.AsyncMock()):
            result = await request_json(
                session, "POST", "https://provider.invalid/graphql",
                json_body={"query": "query { health }"},
                provider="test provider", timeout=1,
            )
        self.assertEqual(result, {"ok": True})
        self.assertEqual(len(session.calls), 2)

    async def test_shared_session_request_has_a_per_attempt_timeout(self):
        class SlowResponse(FakeResponse):
            async def __aenter__(self):
                import asyncio
                await asyncio.Event().wait()
                return self

        session = FakeSession([SlowResponse({}) for _ in range(3)])
        with patch("api_http.asyncio.sleep", new=unittest.mock.AsyncMock()):
            with self.assertRaisesRegex(RuntimeError, "request failed after 3 attempts"):
                await request_json(
                    session, "GET", "https://provider.invalid/test",
                    provider="test provider", timeout=0.001,
                )
        self.assertEqual(len(session.calls), 3)

    async def test_exhausted_network_errors_are_sanitized(self):
        session = FakeSession([
            FakeResponse(error=aiohttp.ClientConnectionError("private details")),
            FakeResponse(error=aiohttp.ClientConnectionError("private details")),
            FakeResponse(error=aiohttp.ClientConnectionError("private details")),
        ])
        with patch("api_http.asyncio.sleep", new=unittest.mock.AsyncMock()):
            with self.assertRaisesRegex(RuntimeError, "test provider request failed after 3 attempts"):
                await request_json(
                    session, "GET", "https://provider.invalid/test",
                    provider="test provider", timeout=1,
                )


if __name__ == "__main__":
    unittest.main()
