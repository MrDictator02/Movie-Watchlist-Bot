from __future__ import annotations

import unittest
from unittest.mock import AsyncMock, patch

import anilist


class FakeResponse:
    def __init__(self, payload):
        self.payload = payload

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, traceback):
        return False

    def raise_for_status(self):
        return None

    async def json(self):
        return self.payload


class FakeSession:
    closed = False

    def __init__(self, payload):
        self.payload = payload
        self.calls = []

    def post(self, url, json):
        self.calls.append((url, json))
        return FakeResponse(self.payload)


class AniListSearchTests(unittest.IsolatedAsyncioTestCase):
    async def test_search_sends_trimmed_query_and_normalizes_results(self):
        session = FakeSession({
            "data": {
                "Page": {
                    "pageInfo": {
                        "currentPage": 2,
                        "hasNextPage": True,
                        "total": 31,
                    },
                    "media": [{"id": 42, "title": {"english": "Example"}}],
                }
            }
        })

        result = await anilist.search_anime(
            "  Example Anime  ", page=2, per_page=99, session=session
        )

        url, payload = session.calls[0]
        self.assertIn("idMal", payload["query"])
        self.assertEqual(url, anilist.ANILIST_URL)
        self.assertEqual(payload["variables"], {
            "search": "Example Anime",
            "page": 2,
            "perPage": 25,
        })
        self.assertEqual(result, {
            "results": [{"id": 42, "title": {"english": "Example"}}],
            "page": 2,
            "has_next_page": True,
            "total_results": 31,
        })

    async def test_search_rejects_invalid_query_and_page_before_network(self):
        session = FakeSession({"data": {"Page": {}}})

        for query, page in (("", 1), ("x" * 101, 1), ("Example", 0), ("Example", 501)):
            with self.subTest(query_length=len(query), page=page):
                with self.assertRaises(ValueError):
                    await anilist.search_anime(query, page=page, session=session)

        self.assertEqual(session.calls, [])

    async def test_search_surfaces_graphql_errors_without_exposing_full_payload(self):
        session = FakeSession({
            "errors": [{"message": "Provider is temporarily unavailable"}],
        })

        with self.assertRaisesRegex(
            RuntimeError, "AniList API error: Provider is temporarily unavailable"
        ):
            await anilist.search_anime("Example", session=session)


    async def test_search_handles_malformed_page_shape_without_crashing(self):
        session = FakeSession({"data": {"Page": "invalid"}})

        result = await anilist.search_anime("Example", session=session)

        self.assertEqual(result, {
            "results": [],
            "page": 1,
            "has_next_page": False,
            "total_results": 0,
        })

    async def test_search_handles_malformed_graphql_errors(self):
        session = FakeSession({"errors": "provider error"})

        with self.assertRaisesRegex(RuntimeError, "AniList API error: GraphQL request failed"):
            await anilist.search_anime("Example", session=session)


    def test_format_anime_hides_episode_provider_details_and_truncates_synopsis(self):
        rendered = anilist.format_anime({
            "title": {"english": "Example"},
            "episodes": None,
            "aired_episodes": 12,
            "aired_episode_source": "Simkl",
            "episode_source": "MyAnimeList via Tenrai",
            "episode_source_url": "https://example.com/source",
            "description": "A long synopsis. " * 60,
        })
        self.assertTrue(rendered.startswith("🍥 Example ("))
        self.assertIn("Episodes: ~12 aired", rendered)
        self.assertNotIn("Simkl", rendered)
        self.assertNotIn("Tenrai", rendered)
        self.assertNotIn("https://", rendered)
        synopsis = rendered.split("\n\n", 1)[1]
        self.assertLessEqual(len(synopsis), 360)
        self.assertTrue(synopsis.endswith("..."))

    def test_format_anime_falls_back_to_romaji_and_removes_html(self):
        rendered = anilist.format_anime({
            "title": {"romaji": "Example Title"},
            "startDate": {"year": 2024},
            "episodes": 12,
            "averageScore": 85,
            "status": "FINISHED",
            "description": "<b>Good</b> story<br>with action.",
        })

        self.assertIn("Example Title (2024)", rendered)
        self.assertIn("Rating: 8.5/10", rendered)
        self.assertIn("Good story with action.", rendered)
        self.assertNotIn("<b>", rendered)
        self.assertNotIn("<br>", rendered)

    def test_format_anime_identifies_tenrai_episode_fallback(self):
        rendered = anilist.format_anime({
            "title": {"english": "Example"},
            "episodes": 24,
            "episode_source": "MyAnimeList via Tenrai",
        })
        self.assertIn("Episodes: 24", rendered)
        self.assertNotIn("Tenrai", rendered)


class AniListDetailsTests(unittest.IsolatedAsyncioTestCase):
    async def test_fetches_exact_media_id_then_enriches_episode_count(self):
        class Session(FakeSession):
            def post(self, url, json):
                self.calls.append((url, json))
                return FakeResponse({"data": {"Media": {
                    "id": 42, "idMal": 21, "episodes": None, "status": "RELEASING",
                    "title": {"english": "Example"},
                }}})

        session = Session({})
        with patch.object(
            anilist, "enrich_anime_results",
            new=AsyncMock(return_value=[
                {"id": 42, "episodes": None, "aired_episodes": 1180}
            ]),
        ) as enrich:
            result = await anilist.get_anime_details(42, session=session)

        self.assertEqual(result["aired_episodes"], 1180)
        self.assertEqual(session.calls[0][1]["variables"], {"id": 42})
        self.assertIn("Media(id: $id, type: ANIME)", session.calls[0][1]["query"])
        enrich.assert_awaited_once()


class TenraiEnrichmentTests(unittest.IsolatedAsyncioTestCase):
    async def test_enriches_missing_episode_count_by_mal_cross_reference(self):
        class GetSession:
            closed = False
            def __init__(self):
                self.calls = []
            def get(self, url, params=None):
                self.calls.append((url, params))
                return FakeResponse({
                    "data": {"mal_id": 21, "episodes": 24, "synopsis": "Tenrai synopsis"},
                    "included": [{"mal_id": 22, "episodes": 12, "status": "Finished Airing"}],
                })

        session = GetSession()
        results = await anilist.enrich_anime_results([
            {"id": 1, "idMal": 21, "episodes": None, "title": {"english": "A"}},
            {"id": 2, "idMal": 22, "episodes": 0, "title": {"english": "B"}},
            {"id": 3, "idMal": 23, "episodes": 13, "title": {"english": "C"}},
        ], session=session)

        self.assertEqual(results[0]["episodes"], 24)
        self.assertEqual(results[0]["episode_source"], "MyAnimeList via Tenrai")
        self.assertEqual(results[0]["description"], "Tenrai synopsis")
        self.assertEqual(results[1]["episodes"], 12)
        self.assertEqual(results[2]["episodes"], 13)
        self.assertEqual(len(session.calls), 1)
        self.assertEqual(session.calls[0][1], {"ids": "22"})

    async def test_uses_simkl_aired_count_for_ongoing_anime_without_total(self):
        with (
            patch.object(anilist, "request_json", new=AsyncMock(return_value={})),
            patch.object(anilist, "get_simkl_aired_episode_count", new=AsyncMock(
                return_value={
                    "count": 1155,
                    "source": "Simkl",
                    "url": "https://simkl.com/anime/38636/one-piece",
                }
            )) as simkl,
            patch.object(anilist, "get_tenrai_aired_episode_count", new=AsyncMock()) as tenrai,
        ):
            results = await anilist.enrich_anime_results([{
                "id": 21,
                "idMal": 21,
                "episodes": None,
                "status": "RELEASING",
            }])

        self.assertEqual(results[0]["aired_episodes"], 1155)
        self.assertEqual(results[0]["aired_episode_source"], "Simkl")
        self.assertEqual(
            results[0]["episode_source_url"],
            "https://simkl.com/anime/38636/one-piece",
        )
        simkl.assert_awaited_once_with(21, session=None)
        tenrai.assert_not_awaited()

    async def test_uses_tenrai_aired_history_when_simkl_has_no_result(self):
        with (
            patch.object(anilist, "request_json", new=AsyncMock(return_value={})),
            patch.object(anilist, "get_simkl_aired_episode_count", new=AsyncMock(return_value=None)) as simkl,
            patch.object(anilist, "get_tenrai_aired_episode_count", new=AsyncMock(
                return_value={"count": 1155, "source": "MyAnimeList via Tenrai"}
            )) as tenrai,
        ):
            results = await anilist.enrich_anime_results([{
                "id": 21,
                "idMal": 21,
                "episodes": None,
                "status": "RELEASING",
            }])

        self.assertEqual(results[0]["aired_episodes"], 1155)
        self.assertEqual(
            results[0]["aired_episode_source"],
            "MyAnimeList via Tenrai",
        )
        simkl.assert_awaited_once_with(21, session=None)
        tenrai.assert_awaited_once_with(21, session=None)

    async def test_tenrai_failure_keeps_anilist_results_usable(self):
        class BrokenSession:
            closed = False
            def get(self, url, params=None):
                raise RuntimeError("offline")

        original = [{"id": 1, "idMal": 21, "episodes": None}]
        result = await anilist.enrich_anime_results(original, session=BrokenSession())
        self.assertEqual(result, original)

    async def test_skips_tenrai_when_anilist_episode_count_is_known(self):
        class NeverCalled:
            closed = False
            def get(self, url, params=None):
                raise AssertionError("Tenrai should not be called")
        result = await anilist.enrich_anime_results(
            [{"id": 1, "idMal": 21, "episodes": 12}], session=NeverCalled()
        )
        self.assertEqual(result[0]["episodes"], 12)


    def test_format_anime_marks_ongoing_episode_count_as_approximate(self):
        rendered = anilist.format_anime({
            "title": {"english": "One Piece"},
            "status": "RELEASING",
            "episodes": None,
            "aired_episodes": 1180,
            "aired_episode_source": "Simkl",
            "episode_source_url": "https://simkl.com/anime/38636/one-piece",
        })

        self.assertIn("Episodes: ~1180 aired", rendered)
        self.assertNotIn("Simkl", rendered)
        self.assertNotIn("https://simkl.com/anime/38636/one-piece", rendered)


if __name__ == "__main__":
    unittest.main()
