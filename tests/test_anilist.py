from __future__ import annotations

import unittest
from unittest.mock import patch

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


if __name__ == "__main__":
    unittest.main()
