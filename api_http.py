"""Bounded, defensive JSON requests for external API providers."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any

import aiohttp

RETRYABLE_STATUSES = {429, 500, 502, 503, 504}
MAX_ATTEMPTS = 3
MAX_RETRY_DELAY = 30.0


def _retry_delay(response: Any, attempt: int) -> float:
    """Return a bounded Retry-After delay or a short exponential fallback."""
    headers = getattr(response, "headers", {}) or {}
    raw = headers.get("Retry-After") or headers.get("retry-after")
    if raw:
        try:
            return min(MAX_RETRY_DELAY, max(0.0, float(raw)))
        except (TypeError, ValueError):
            try:
                retry_at = parsedate_to_datetime(str(raw))
                if retry_at.tzinfo is None:
                    retry_at = retry_at.replace(tzinfo=timezone.utc)
                seconds = (retry_at - datetime.now(timezone.utc)).total_seconds()
                return min(MAX_RETRY_DELAY, max(0.0, seconds))
            except (TypeError, ValueError, OverflowError):
                pass
    return min(MAX_RETRY_DELAY, 0.25 * (2 ** attempt))


async def _request_with_retries(
    session: aiohttp.ClientSession,
    method: str,
    url: str,
    *,
    provider: str,
    timeout: float,
    params: dict[str, Any] | None,
    json_body: dict[str, Any] | None,
    max_attempts: int,
) -> Any:
    for attempt in range(max_attempts):
        try:
            async with asyncio.timeout(timeout):
                # Use ClientSession.request in production; the fallback keeps
                # lightweight test doubles compatible with the public client API.
                request = getattr(session, "request", None)
                if request is not None:
                    pending = request(method, url, params=params, json=json_body)
                elif method.upper() == "GET":
                    pending = session.get(url, params=params)
                else:
                    pending = session.post(url, json=json_body)
                async with pending as response:
                    status = getattr(response, "status", 200)
                    if status in RETRYABLE_STATUSES:
                        if attempt + 1 >= max_attempts:
                            raise RuntimeError(
                                f"{provider} returned HTTP {status}."
                            ) from None
                        delay = _retry_delay(response, attempt)
                    else:
                        response.raise_for_status()
                        try:
                            return await response.json()
                        except (aiohttp.ContentTypeError, aiohttp.ClientPayloadError, ValueError, UnicodeError) as exc:
                            if attempt + 1 >= max_attempts:
                                raise RuntimeError(
                                    f"{provider} returned invalid JSON after {max_attempts} attempts."
                                ) from None
                            delay = min(MAX_RETRY_DELAY, 0.25 * (2 ** attempt))
            await asyncio.sleep(delay)
        except aiohttp.ClientResponseError as exc:
            # Never propagate request_info/URL: TMDb API keys are query params.
            raise RuntimeError(
                f"{provider} returned HTTP {exc.status}."
            ) from None
        except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
            if attempt + 1 >= max_attempts:
                raise RuntimeError(
                    f"{provider} request failed after {max_attempts} attempts ({type(exc).__name__})."
                ) from None
            await asyncio.sleep(min(MAX_RETRY_DELAY, 0.25 * (2 ** attempt)))
    raise RuntimeError(f"{provider} request failed without a response.")


async def request_json(
    session: aiohttp.ClientSession | None,
    method: str,
    url: str,
    *,
    provider: str,
    timeout: float,
    params: dict[str, Any] | None = None,
    json_body: dict[str, Any] | None = None,
    max_attempts: int = MAX_ATTEMPTS,
) -> Any:
    """Fetch JSON with per-request timeout, bounded retries and safe errors.

    This helper is intended only for idempotent reads (TMDb GET and AniList
    read-only GraphQL POST). A supplied shared session is never closed.
    """
    if max_attempts < 1 or max_attempts > MAX_ATTEMPTS:
        raise ValueError(f"max_attempts must be between 1 and {MAX_ATTEMPTS}.")
    if timeout <= 0:
        raise ValueError("timeout must be positive.")
    if session is not None and not session.closed:
        return await _request_with_retries(
            session, method, url, provider=provider, timeout=timeout,
            params=params, json_body=json_body, max_attempts=max_attempts,
        )

    client_timeout = aiohttp.ClientTimeout(
        total=timeout, connect=min(timeout, 5.0)
    )
    async with aiohttp.ClientSession(timeout=client_timeout) as own_session:
        return await _request_with_retries(
            own_session, method, url, provider=provider, timeout=timeout,
            params=params, json_body=json_body, max_attempts=max_attempts,
        )
