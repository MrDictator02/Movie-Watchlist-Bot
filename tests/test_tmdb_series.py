from __future__ import annotations

import os
import unittest
from unittest.mock import patch

from tmdb import (
    format_series,
    get_series_details,
    get_series_season,
    search_series,
)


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

    def get(self, url, params):
        self.calls.append((url, params))
        return FakeResponse(self.payload)


class TMDbSeriesTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.env = patch.dict(os.environ, {"TMDB_API_KEY": "test-key"})
        self.env.start()
        self.addCleanup(self.env.stop)

    async def test_search_series_uses_tv_endpoint_and_normalizes_paging(self):
        session = FakeSession({
            "page": 2,
            "total_pages": 700,
            "total_results": 9000,
            "results": [{"id": 42, "name": "Example Series"}],
        })

        result = await search_series("  Example  ", page=2, session=session)

        url, params = session.calls[0]
        self.assertTrue(url.endswith("/search/tv"))
        self.assertEqual(params["query"], "Example")
        self.assertEqual(params["page"], 2)
        self.assertEqual(params["include_adult"], "false")
        self.assertEqual(result["page"], 2)
        self.assertEqual(result["total_pages"], 500)
        self.assertEqual(result["results"][0]["name"], "Example Series")

    async def test_series_details_and_season_use_expected_endpoints(self):
        details_session = FakeSession({"id": 42, "number_of_episodes": 12})
        season_session = FakeSession({
            "season_number": 1,
            "episodes": [{"episode_number": 1, "name": "Pilot"}],
        })

        details = await get_series_details(42, session=details_session)
        season = await get_series_season(42, 1, session=season_session)

        self.assertTrue(details_session.calls[0][0].endswith("/tv/42"))
        self.assertTrue(season_session.calls[0][0].endswith("/tv/42/season/1"))
        self.assertEqual(details["number_of_episodes"], 12)
        self.assertEqual(season["episodes"][0]["name"], "Pilot")

    async def test_series_search_and_episode_endpoints_reject_invalid_inputs(self):
        session = FakeSession({"results": []})

        with self.assertRaises(ValueError):
            await search_series("Example", page=0, session=session)
        with self.assertRaises(ValueError):
            await get_series_details(0, session=session)
        with self.assertRaises(ValueError):
            await get_series_season(42, -1, session=session)

        self.assertEqual(session.calls, [])


    def test_format_series_truncates_long_overview(self):
        rendered = format_series({
            "name": "Long Series",
            "overview": "A detailed synopsis. " * 50,
        })
        overview = rendered.split("\\n\\n", 1)[1]
        self.assertLessEqual(len(overview), 360)
        self.assertTrue(overview.endswith("..."))

    def test_format_series_handles_missing_rating_and_date(self):
        rendered = format_series({
            "name": "Example Series",
            "vote_average": float("nan"),
            "overview": "A short synopsis.",
        })

        self.assertIn("Example Series (Unknown)", rendered)
        self.assertIn("Rating: N/A", rendered)
        self.assertIn("A short synopsis.", rendered)


if __name__ == "__main__":
    unittest.main()
