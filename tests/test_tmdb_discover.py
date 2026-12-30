from __future__ import annotations

import os
import unittest
from unittest.mock import patch

from tmdb import discover_movies, search_series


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


class DiscoverMovieTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.env = patch.dict(os.environ, {"TMDB_API_KEY": "test-key"})
        self.env.start()
        self.addCleanup(self.env.stop)

    async def test_popular_uses_popular_endpoint_and_normalizes_paging(self):
        session = FakeSession({
            "page": 2,
            "total_pages": 9,
            "total_results": 401,
            "results": [{"id": 7, "title": "Example"}],
        })

        result = await discover_movies("popular", page=2, session=session)

        url, params = session.calls[0]
        self.assertTrue(url.endswith("/movie/popular"))
        self.assertEqual(params["page"], 2)
        self.assertNotIn("region", params)
        self.assertEqual(result["page"], 2)
        self.assertEqual(result["total_pages"], 9)
        self.assertEqual(result["total_results"], 401)
        self.assertEqual(result["results"][0]["title"], "Example")

    async def test_upcoming_and_now_playing_apply_india_region(self):
        for category in ("upcoming", "now_playing"):
            with self.subTest(category=category):
                session = FakeSession({"results": []})
                await discover_movies(category, region="in", session=session)
                url, params = session.calls[0]
                self.assertTrue(url.endswith(f"/movie/{category}"))
                self.assertEqual(params["region"], "IN")

    async def test_top_rated_uses_its_own_endpoint(self):
        session = FakeSession({"results": []})

        await discover_movies("top_rated", session=session)

        self.assertTrue(session.calls[0][0].endswith("/movie/top_rated"))

    async def test_rejects_invalid_category_page_and_region(self):
        session = FakeSession({"results": []})
        with self.assertRaises(ValueError):
            await discover_movies("trending", session=session)
        with self.assertRaises(ValueError):
            await discover_movies("popular", page=0, session=session)
        with self.assertRaises(ValueError):
            await discover_movies("upcoming", region="IND", session=session)
        with self.assertRaises(ValueError):
            await discover_movies("upcoming", region="ÉU", session=session)
        self.assertEqual(session.calls, [])

    async def test_movie_genre_catalogue_uses_tmdb_genre_endpoint(self):
        from tmdb import get_movie_genres

        session = FakeSession({"genres": [{"id": 28, "name": "Action"}]})

        genres = await get_movie_genres(session=session)

        self.assertTrue(session.calls[0][0].endswith("/genre/movie/list"))
        self.assertEqual(genres, [{"id": 28, "name": "Action"}])

    async def test_genre_discovery_uses_discover_endpoint_and_genre_filter(self):
        session = FakeSession({"results": [{"id": 9, "title": "Genre Film"}]})

        result = await discover_movies("genre", genre_id=28, page=3, session=session)

        url, params = session.calls[0]
        self.assertTrue(url.endswith("/discover/movie"))
        self.assertEqual(params["with_genres"], 28)
        self.assertEqual(params["sort_by"], "popularity.desc")
        self.assertEqual(params["page"], 3)
        self.assertEqual(result["results"][0]["title"], "Genre Film")

    async def test_genre_discovery_requires_a_valid_genre_id(self):
        session = FakeSession({"results": []})
        with self.assertRaises(ValueError):
            await discover_movies("genre", session=session)
        with self.assertRaises(ValueError):
            await discover_movies("genre", genre_id=0, session=session)
        with self.assertRaises(ValueError):
            await discover_movies("popular", genre_id=28, session=session)
        self.assertEqual(session.calls, [])

    async def test_year_discovery_uses_primary_release_year_filter(self):
        session = FakeSession({"results": [{"id": 10, "title": "Year Film"}]})

        result = await discover_movies("year", year=2024, page=2, session=session)

        url, params = session.calls[0]
        self.assertTrue(url.endswith("/discover/movie"))
        self.assertEqual(params["primary_release_year"], 2024)
        self.assertEqual(params["sort_by"], "popularity.desc")
        self.assertEqual(params["page"], 2)
        self.assertEqual(result["results"][0]["title"], "Year Film")

    async def test_year_discovery_requires_a_valid_year(self):
        session = FakeSession({"results": []})
        with self.assertRaises(ValueError):
            await discover_movies("year", session=session)
        with self.assertRaises(ValueError):
            await discover_movies("year", year=1800, session=session)
        with self.assertRaises(ValueError):
            await discover_movies("popular", year=2024, session=session)
        self.assertEqual(session.calls, [])

    async def test_runtime_discovery_applies_minimum_and_maximum(self):
        session = FakeSession({"results": [{"id": 11, "title": "Runtime Film"}]})

        result = await discover_movies(
            "runtime", runtime_min=91, runtime_max=120, session=session
        )

        url, params = session.calls[0]
        self.assertTrue(url.endswith("/discover/movie"))
        self.assertEqual(params["with_runtime.gte"], 91)
        self.assertEqual(params["with_runtime.lte"], 120)
        self.assertEqual(params["sort_by"], "popularity.desc")
        self.assertEqual(result["results"][0]["title"], "Runtime Film")

    async def test_runtime_discovery_supports_open_ended_ranges(self):
        short = FakeSession({"results": []})
        long = FakeSession({"results": []})

        await discover_movies("runtime", runtime_max=90, session=short)
        await discover_movies("runtime", runtime_min=121, session=long)

        self.assertEqual(short.calls[0][1]["with_runtime.lte"], 90)
        self.assertNotIn("with_runtime.gte", short.calls[0][1])
        self.assertEqual(long.calls[0][1]["with_runtime.gte"], 121)
        self.assertNotIn("with_runtime.lte", long.calls[0][1])

    async def test_runtime_discovery_rejects_invalid_ranges(self):
        session = FakeSession({"results": []})
        with self.assertRaises(ValueError):
            await discover_movies("runtime", session=session)
        with self.assertRaises(ValueError):
            await discover_movies("runtime", runtime_min=-1, session=session)
        with self.assertRaises(ValueError):
            await discover_movies("runtime", runtime_min=120, runtime_max=90, session=session)
        with self.assertRaises(ValueError):
            await discover_movies("popular", runtime_max=90, session=session)
        self.assertEqual(session.calls, [])

    async def test_surprise_me_selects_from_a_random_popular_page(self):
        from tmdb import get_random_popular_movie
        from unittest.mock import AsyncMock, patch

        discover = AsyncMock(side_effect=[
            {"page": 1, "total_pages": 8, "results": [{"id": 1}]},
            {"page": 4, "total_pages": 8, "results": [{"id": 4}, {"id": 5}]},
        ])
        with (
            patch("tmdb.discover_movies", discover),
            patch("tmdb.secrets.randbelow", return_value=3),
            patch("tmdb.secrets.choice", side_effect=lambda rows: rows[1]),
        ):
            movie = await get_random_popular_movie()

        self.assertEqual(movie, {"id": 5})
        self.assertEqual(discover.await_count, 2)
        self.assertEqual(discover.await_args_list[1].kwargs["page"], 4)

    async def test_surprise_me_returns_none_when_popular_list_is_empty(self):
        from tmdb import get_random_popular_movie
        from unittest.mock import AsyncMock, patch

        with patch("tmdb.discover_movies", new=AsyncMock(return_value={"total_pages": 1, "results": []})):
            movie = await get_random_popular_movie()

        self.assertIsNone(movie)

    async def test_movie_details_endpoint_requests_videos_and_external_ids(self):
        from tmdb import get_movie_details

        session = FakeSession({
            "id": 123,
            "runtime": 115,
            "external_ids": {"imdb_id": "tt1234567"},
            "videos": {"results": []},
        })

        details = await get_movie_details(123, session=session)

        url, params = session.calls[0]
        self.assertTrue(url.endswith("/movie/123"))
        self.assertEqual(params["append_to_response"], "videos,external_ids")
        self.assertEqual(details["runtime"], 115)
        self.assertEqual(details["external_ids"]["imdb_id"], "tt1234567")

    async def test_movie_formatter_includes_runtime_genres_imdb_and_trailer(self):
        from tmdb import format_movie

        text = format_movie({
            "title": "Example",
            "release_date": "2024-01-02",
            "vote_average": 8.25,
            "runtime": 118,
            "genres": [{"name": "Drama"}, {"name": "Thriller"}],
            "overview": "An example overview.",
            "external_ids": {"imdb_id": "tt1234567"},
            "videos": {"results": [
                {"site": "YouTube", "key": "trailer-key", "type": "Trailer", "official": True}
            ]},
        })

        self.assertIn("Runtime: 118 minutes", text)
        self.assertIn("Genres: Drama, Thriller", text)
        self.assertIn("https://www.imdb.com/title/tt1234567/", text)
        self.assertIn("https://www.youtube.com/watch?v=trailer-key", text)

    async def test_movie_formatter_handles_missing_extended_metadata(self):
        from tmdb import format_movie

        text = format_movie({"title": "Basic Movie", "release_date": "2020-01-01"})

        self.assertIn("Basic Movie (2020)", text)
        self.assertIn("No overview available.", text)
        self.assertNotIn("IMDb:", text)
        self.assertNotIn("Trailer:", text)


    async def test_discover_normalizes_malformed_paging_and_filters_invalid_rows(self):
        session = FakeSession({
            "page": "not-a-number",
            "total_pages": "invalid",
            "total_results": None,
            "results": ["not a movie", {"id": 12, "title": "Valid Movie"}],
        })

        result = await discover_movies("popular", page=3, session=session)

        self.assertEqual(result["page"], 3)
        self.assertEqual(result["total_pages"], 1)
        self.assertEqual(result["total_results"], 1)
        self.assertEqual(result["results"], [{"id": 12, "title": "Valid Movie"}])


    async def test_series_search_counts_only_valid_result_rows(self):
        session = FakeSession({
            "page": 1,
            "total_pages": 1,
            "total_results": None,
            "results": ["invalid row", {"id": 7, "name": "Valid Series"}],
        })

        result = await search_series("Example", session=session)

        self.assertEqual(result["results"], [{"id": 7, "name": "Valid Series"}])
        self.assertEqual(result["total_results"], 1)

    async def test_caps_tmdb_page_count_at_500(self):
        session = FakeSession({"page": 1, "total_pages": 999, "results": []})

        result = await discover_movies("popular", session=session)

        self.assertEqual(result["total_pages"], 500)


if __name__ == "__main__":
    unittest.main()
