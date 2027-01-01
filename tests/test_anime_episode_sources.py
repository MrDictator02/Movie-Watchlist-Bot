from __future__ import annotations

import asyncio
import os
import unittest
from unittest.mock import patch

import anime_episode_sources
from anime_episode_sources import (
    get_simkl_aired_episode_count,
    get_tenrai_aired_episode_count,
)


class FakeResponse:
    def __init__(self, payload=None, *, status=200, url="", headers=None):
        self.payload = payload
        self.status = status
        self.url = url
        self.headers = headers or {}

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, traceback):
        return False

    def raise_for_status(self):
        if self.status >= 400:
            raise RuntimeError("HTTP error")

    async def json(self):
        return self.payload


class FakeSimklSession:
    closed = False

    def __init__(self):
        self.calls = []

    def get(self, url, params=None, headers=None, allow_redirects=True):
        self.calls.append((url, params, allow_redirects))
        if url.endswith("/redirect"):
            return FakeResponse(
                status=302,
                url=url,
                headers={"Location": "https://simkl.com/anime/38636/one-piece"},
            )
        return FakeResponse([
            {"episode": 1180, "type": "episode", "aired": True},
            {"episode": 1181, "type": "episode", "aired": False},
            {"episode": 1182, "type": "special", "aired": True},
            {"episode": 1179, "type": "episode", "aired": True},
        ], url=url)


class FakeTenraiSession:
    closed = False

    def __init__(self):
        self.calls = []

    def get(self, url, params=None):
        self.calls.append((url, params))
        return FakeResponse({
            "data": [
                {"mal_id": 1181, "aired": "2999-01-01T00:00:00Z"},
                {"mal_id": 1180, "aired": "2000-01-01T00:00:00Z"},
                {"mal_id": 1179, "aired": "1999-01-01"},
                {"mal_id": 1182, "aired": None},
            ]
        })


class AnimeEpisodeSourceTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        anime_episode_sources._episode_cache.clear()
        anime_episode_sources._inflight_lookups.clear()

    def tearDown(self):
        anime_episode_sources._episode_cache.clear()
        anime_episode_sources._inflight_lookups.clear()

    def test_episode_cache_is_bounded_and_evicts_least_recently_used(self):
        cache = anime_episode_sources._episode_cache
        original_limit = anime_episode_sources._CACHE_MAX_ENTRIES
        try:
            anime_episode_sources._CACHE_MAX_ENTRIES = 2
            anime_episode_sources._store("tenrai", 1, {"count": 10})
            anime_episode_sources._store("tenrai", 2, {"count": 20})
            self.assertEqual(anime_episode_sources._cached("tenrai", 1), {"count": 10})
            anime_episode_sources._store("tenrai", 3, {"count": 30})
            self.assertEqual(len(cache), 2)
            self.assertIs(anime_episode_sources._cached("tenrai", 2), anime_episode_sources._MISSING)
            self.assertEqual(anime_episode_sources._cached("tenrai", 1), {"count": 10})
            self.assertEqual(anime_episode_sources._cached("tenrai", 3), {"count": 30})
        finally:
            anime_episode_sources._CACHE_MAX_ENTRIES = original_limit
            cache.clear()

    async def test_simkl_counts_only_aired_regular_episodes(self):
        session = FakeSimklSession()
        with patch.dict(os.environ, {"SIMKL_CLIENT_ID": "test-client"}):
            result = await get_simkl_aired_episode_count(21, session=session)

        self.assertEqual(result["count"], 1180)
        self.assertEqual(result["source"], "Simkl")
        self.assertEqual(result["url"], "https://simkl.com/anime/38636/one-piece")
        self.assertEqual(len(session.calls), 2)
        self.assertEqual(session.calls[0][1]["client_id"], "test-client")
        self.assertEqual(session.calls[1][1]["client_id"], "test-client")

    async def test_simkl_is_skipped_without_optional_client_id(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertIsNone(await get_simkl_aired_episode_count(21))

    async def test_tenrai_ignores_future_and_undated_episodes(self):
        session = FakeTenraiSession()
        result = await get_tenrai_aired_episode_count(21, session=session)

        self.assertEqual(result, {
            "count": 1180,
            "source": "MyAnimeList via Tenrai",
        })
        self.assertEqual(session.calls[0][1], {
            "order_by": "mal_id",
            "sort": "desc",
            "page": 1,
        })

    async def test_invalid_mal_id_does_not_make_a_request(self):
        session = FakeTenraiSession()
        self.assertIsNone(await get_tenrai_aired_episode_count(0, session=session))
        self.assertEqual(session.calls, [])

    async def test_transient_failures_enter_short_cooldown_cache(self):
        call_count = 0

        async def fail_request(*args, **kwargs):
            nonlocal call_count
            call_count += 1
            raise TimeoutError("timed out")

        with (
            patch.object(anime_episode_sources, "request_json", side_effect=fail_request),
            patch.object(anime_episode_sources, "_simkl_request", side_effect=fail_request),
            patch.dict(os.environ, {"SIMKL_CLIENT_ID": "test-client"}),
        ):
            self.assertIsNone(await get_tenrai_aired_episode_count(99))
            self.assertIsNone(await get_tenrai_aired_episode_count(99))
            self.assertIsNone(await get_simkl_aired_episode_count(99))
            self.assertIsNone(await get_simkl_aired_episode_count(99))

        self.assertEqual(call_count, 2)

    async def test_concurrent_tenrai_lookups_deduplicate_into_one_request(self):
        started = asyncio.Event()
        release = asyncio.Event()
        call_count = 0

        async def slow_request(*args, **kwargs):
            nonlocal call_count
            call_count += 1
            started.set()
            await release.wait()
            return {"data": [{"mal_id": 120, "aired": "2020-01-01T00:00:00Z"}]}

        with patch.object(anime_episode_sources, "request_json", side_effect=slow_request):
            task1 = asyncio.create_task(get_tenrai_aired_episode_count(777))
            await started.wait()
            task2 = asyncio.create_task(get_tenrai_aired_episode_count(777))
            await asyncio.sleep(0)
            task1.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task1
            release.set()
            result = await task2

        self.assertEqual(call_count, 1)
        self.assertEqual(result, {"count": 120, "source": "MyAnimeList via Tenrai"})
        self.assertEqual(anime_episode_sources._inflight_lookups, {})


if __name__ == "__main__":
    unittest.main()
