"""Episode-count fallbacks for ongoing anime.

AniList remains the search/identity provider. Simkl is preferred for dated,
explicitly-aired episode records when configured; Tenrai is the no-key fallback.
Only regular episodes are counted. Ongoing counts are always approximate.
"""
from __future__ import annotations

import asyncio
import logging
import os
import time
from collections import OrderedDict
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable
from urllib.parse import urlparse

import aiohttp

from api_http import request_json

logger = logging.getLogger(__name__)

TENRAI_API_URL = "https://api.tenrai.org/v1"
SIMKL_API_URL = "https://api.simkl.com"
SIMKL_APP_NAME = "movie-watchlist-bot"
SIMKL_APP_VERSION = "3.0"

# Process-local caches: Simkl invalidates its own catalogue cache when an
# episode changes; this short app cache prevents repeated lookups per search.
_CACHE_TTL_SECONDS = 6 * 60 * 60
_FAILURE_CACHE_TTL_SECONDS = 90
_CACHE_MAX_ENTRIES = 2048
_episode_cache: OrderedDict[tuple[str, int], tuple[float, dict[str, Any] | None]] = OrderedDict()
_inflight_lookups: dict[tuple[int, str, int], asyncio.Task[dict[str, Any] | None]] = {}


def _cached(provider: str, mal_id: int) -> dict[str, Any] | None | object:
    value = _episode_cache.get((provider, mal_id))
    if value is None:
        return _MISSING
    _episode_cache.move_to_end((provider, mal_id))
    expires, result = value
    if expires <= time.monotonic():
        _episode_cache.pop((provider, mal_id), None)
        return _MISSING
    return dict(result) if result is not None else None


def _store(
    provider: str,
    mal_id: int,
    result: dict[str, Any] | None,
    *,
    ttl_seconds: float | None = None,
) -> None:
    key = (provider, mal_id)
    ttl = _CACHE_TTL_SECONDS if ttl_seconds is None else ttl_seconds
    _episode_cache[key] = (
        time.monotonic() + ttl,
        dict(result) if result is not None else None,
    )
    _episode_cache.move_to_end(key)
    while len(_episode_cache) > _CACHE_MAX_ENTRIES:
        _episode_cache.popitem(last=False)


async def _run_deduped(
    provider: str,
    mal_id: int,
    loader: Callable[[], Awaitable[dict[str, Any] | None]],
) -> dict[str, Any] | None:
    loop_key = (id(asyncio.get_running_loop()), provider, mal_id)
    task = _inflight_lookups.get(loop_key)
    if task is None or task.done():
        async def _execute() -> dict[str, Any] | None:
            try:
                return await loader()
            finally:
                if _inflight_lookups.get(loop_key) is task_ref:
                    _inflight_lookups.pop(loop_key, None)

        task = asyncio.create_task(_execute())
        task_ref = task
        _inflight_lookups[loop_key] = task
    result = await asyncio.shield(task)
    return dict(result) if result is not None else None


_MISSING = object()


def _positive_int(value: Any) -> int | None:
    try:
        number = int(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if number > 0 else None


def _parse_air_date(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    normalized = value.strip().replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(normalized)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


async def _simkl_request(
    session: aiohttp.ClientSession | None,
    url: str,
    *,
    params: dict[str, Any] | None = None,
    follow_redirects: bool = True,
) -> tuple[Any, str]:
    headers = {"User-Agent": f"{SIMKL_APP_NAME}/{SIMKL_APP_VERSION} (anime metadata lookup)"}

    async def request(active: aiohttp.ClientSession) -> tuple[Any, str]:
        async with active.get(
            url, params=params, headers=headers,
            allow_redirects=follow_redirects,
        ) as response:
            if response.status >= 400:
                raise RuntimeError(f"Simkl returned HTTP {response.status}")
            final_url = str(response.url)
            if not follow_redirects:
                location = response.headers.get("Location")
                if location:
                    final_url = location
            if follow_redirects:
                return await response.json(), final_url
            return None, final_url

    if session is not None and not session.closed:
        return await request(session)
    timeout = aiohttp.ClientTimeout(total=12, connect=5)
    async with aiohttp.ClientSession(timeout=timeout) as own_session:
        return await request(own_session)


async def get_simkl_aired_episode_count(
    mal_id: int,
    session: aiohttp.ClientSession | None = None,
) -> dict[str, Any] | None:
    """Return the highest explicitly aired regular episode from Simkl.

    Simkl requires an application client ID. If it is not configured, this
    provider is skipped without affecting anime search.
    """
    mal_id = _positive_int(mal_id)
    client_id = os.getenv("SIMKL_CLIENT_ID", "").strip()
    if not mal_id or not client_id:
        return None

    cached = _cached("simkl", mal_id)
    if cached is not _MISSING:
        return cached

    async def _load() -> dict[str, Any] | None:
        cached_inner = _cached("simkl", mal_id)
        if cached_inner is not _MISSING:
            return cached_inner
        try:
            _, resolved_url = await _simkl_request(
                session,
                f"{SIMKL_API_URL}/redirect",
                params={
                    "to": "simkl",
                    "mal": str(mal_id),
                    "client_id": client_id,
                    "app-name": SIMKL_APP_NAME,
                    "app-version": SIMKL_APP_VERSION,
                },
                follow_redirects=False,
            )
            parsed = urlparse(resolved_url)
            parts = [part for part in parsed.path.split("/") if part]
            if len(parts) < 2 or parts[0] != "anime":
                logger.warning("Simkl redirect did not resolve MAL ID %s to an anime URL: %s", mal_id, resolved_url)
                _store("simkl", mal_id, None)
                return None
            simkl_id = _positive_int(parts[1])
            if not simkl_id:
                _store("simkl", mal_id, None)
                return None
            slug = parts[2] if len(parts) > 2 else ""
            payload, _ = await _simkl_request(
                session,
                f"{SIMKL_API_URL}/anime/episodes/{simkl_id}",
                params={
                    "client_id": client_id,
                    "app-name": SIMKL_APP_NAME,
                    "app-version": SIMKL_APP_VERSION,
                },
            )
            if not isinstance(payload, list):
                logger.warning("Simkl episode lookup returned %s for MAL ID %s (Simkl ID %s)", type(payload).__name__, mal_id, simkl_id)
                _store("simkl", mal_id, None)
                return None

            aired_numbers = [
                number
                for episode in payload
                if isinstance(episode, dict)
                and episode.get("type") == "episode"
                and episode.get("aired") is True
                and (number := _positive_int(episode.get("episode"))) is not None
            ]
            if not aired_numbers:
                logger.warning("Simkl returned no aired regular episodes for MAL ID %s (Simkl ID %s); records=%s", mal_id, simkl_id, len(payload))
                _store("simkl", mal_id, None)
                return None
            result = {
                "count": max(aired_numbers),
                "source": "Simkl",
                "url": f"https://simkl.com/anime/{simkl_id}/{slug}".rstrip("/"),
            }
            _store("simkl", mal_id, result)
            return result
        except Exception as exc:
            # Keep provider failures non-fatal and avoid hammering a downed API.
            logger.warning("Simkl aired-episode lookup failed for MAL ID %s: %s", mal_id, exc)
            _store("simkl", mal_id, None, ttl_seconds=_FAILURE_CACHE_TTL_SECONDS)
            return None

    return await _run_deduped("simkl", mal_id, _load)


async def get_tenrai_aired_episode_count(
    mal_id: int,
    session: aiohttp.ClientSession | None = None,
) -> dict[str, Any] | None:
    """Find the highest MAL episode number with a non-future airing date."""
    mal_id = _positive_int(mal_id)
    if not mal_id:
        return None
    cached = _cached("tenrai", mal_id)
    if cached is not _MISSING:
        return cached

    async def _load() -> dict[str, Any] | None:
        cached_inner = _cached("tenrai", mal_id)
        if cached_inner is not _MISSING:
            return cached_inner
        try:
            # The documented endpoint does not accept a custom page size. Sort by
            # MAL episode number (absolute numbering) so the newest numbered
            # episodes are examined first, then verify their actual aired dates.
            # A few pages cover titles with multiple announced-but-unaired records.
            now = datetime.now(timezone.utc)
            for page in range(1, 5):
                payload = await request_json(
                    session,
                    "GET",
                    f"{TENRAI_API_URL}/anime/{mal_id}/episodes",
                    provider="Tenrai",
                    timeout=12,
                    params={
                        "order_by": "mal_id",
                        "sort": "desc",
                        "page": page,
                    },
                )
                entries = payload.get("data") if isinstance(payload, dict) else None
                if not isinstance(entries, list) or not entries:
                    break
                numbers: list[int] = []
                for episode in entries:
                    if not isinstance(episode, dict):
                        continue
                    aired_at = _parse_air_date(episode.get("aired"))
                    number = _positive_int(episode.get("mal_id"))
                    if aired_at is not None and aired_at <= now and number is not None:
                        numbers.append(number)
                # Results are sorted by absolute episode number descending. Once
                # a page contains aired episodes, later pages cannot have a
                # higher episode number.
                if numbers:
                    result = {
                        "count": max(numbers),
                        "source": "MyAnimeList via Tenrai",
                    }
                    _store("tenrai", mal_id, result)
                    return result
                if len(entries) < 25:
                    break
            _store("tenrai", mal_id, None)
            return None
        except Exception as exc:
            logger.warning(
                "Tenrai aired-episode lookup failed for MAL ID %s: %s",
                mal_id,
                exc,
            )
            _store("tenrai", mal_id, None, ttl_seconds=_FAILURE_CACHE_TTL_SECONDS)
            return None

    return await _run_deduped("tenrai", mal_id, _load)
