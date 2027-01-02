"""Small asynchronous client for The Movie Database (TMDb) API."""

from __future__ import annotations

import math
import os
import secrets
from typing import Any

import aiohttp

from api_http import request_json

TMDB_BASE_URL = "https://api.themoviedb.org/3"
MAX_QUERY_LENGTH = 100


def _safe_int(value: Any, default: int, maximum: int | None = None) -> int:
    if isinstance(value, bool):
        return default
    try:
        normalized = int(value)
    except (TypeError, ValueError, OverflowError):
        return default
    if normalized < 0:
        return default
    return min(normalized, maximum) if maximum is not None else normalized


async def search_movie(
    query: str,
    page: int = 1,
    session: aiohttp.ClientSession | None = None,
) -> dict[str, Any]:
    """Search TMDb and return pagination metadata plus movie results.

    Pass the application's shared aiohttp session in production so TCP/TLS
    connections can be reused between commands.
    """
    api_key = os.getenv("TMDB_API_KEY")
    if not api_key:
        raise RuntimeError("Missing TMDB_API_KEY environment variable.")
    if not isinstance(query, str):
        raise ValueError("Movie query must be text.")

    query = query.strip()
    if not query:
        raise ValueError("Movie query cannot be empty.")
    if len(query) > MAX_QUERY_LENGTH:
        raise ValueError(f"Movie query cannot exceed {MAX_QUERY_LENGTH} characters.")
    if not 1 <= int(page) <= 500:
        raise ValueError("TMDb page must be between 1 and 500.")

    params = {
        "api_key": api_key,
        "query": query,
        "include_adult": "false",
        "language": "en-US",
        "page": int(page),
    }
    timeout = aiohttp.ClientTimeout(total=15, connect=5)

    async def request(active_session: aiohttp.ClientSession) -> dict[str, Any]:
        data = await request_json(
            active_session, "GET", f"{TMDB_BASE_URL}/search/movie", params=params,
            provider="TMDb", timeout=15,
        )
        if not isinstance(data, dict):
            raise RuntimeError("TMDb returned an unexpected response.")
        results = data.get("results", [])
        if not isinstance(results, list):
            results = []
        valid_results = [item for item in results if isinstance(item, dict)]
        return {
            "results": valid_results,
            "page": _safe_int(data.get("page"), page, 500) or page,
            "total_pages": _safe_int(data.get("total_pages"), 1, 500) or 1,
            "total_results": _safe_int(data.get("total_results"), len(valid_results)),
        }

    if session is not None and not session.closed:
        return await request(session)

    async with aiohttp.ClientSession(timeout=timeout) as own_session:
        return await request(own_session)


def format_movie(movie: dict[str, Any]) -> str:
    title = str(movie.get("title") or "Unknown")
    release_date = str(movie.get("release_date") or "")
    year = release_date[:4] if release_date[:4].isdigit() else "Unknown"

    rating = movie.get("vote_average")
    try:
        numeric_rating = float(rating)
        rating_text = (
            f"{numeric_rating:.1f}/10"
            if math.isfinite(numeric_rating)
            else "N/A"
        )
    except (TypeError, ValueError):
        rating_text = "N/A"

    lines = [f"🎬 {title} ({year})", f"⭐ Rating: {rating_text}"]
    runtime = movie.get("runtime")
    if (
        not isinstance(runtime, bool)
        and isinstance(runtime, (int, float))
        and math.isfinite(runtime)
        and runtime > 0
    ):
        lines.append(f"⏱ Runtime: {int(runtime)} minutes")
    genres = movie.get("genres") or []
    genre_names = [str(item.get("name")) for item in genres if isinstance(item, dict) and item.get("name")]
    if genre_names:
        lines.append(f"🎭 Genres: {', '.join(genre_names)}")
    overview = str(movie.get("overview") or "No overview available.").strip()
    # Keep the Telegram detail card compact; long plot summaries obscure actions.
    if len(overview) > 240:
        overview = overview[:237].rsplit(" ", 1)[0].rstrip(".,;: ") + "..."
    lines.extend(["", overview])
    return "\n".join(lines)


async def search_series(
    query: str,
    page: int = 1,
    session: aiohttp.ClientSession | None = None,
) -> dict[str, Any]:
    """Search TMDb TV series, returning the same paging shape as search_movie."""
    api_key = os.getenv("TMDB_API_KEY")
    if not api_key:
        raise RuntimeError("Missing TMDB_API_KEY environment variable.")
    if not isinstance(query, str):
        raise ValueError("Series query must be text.")
    query = query.strip()
    if not query:
        raise ValueError("Series query cannot be empty.")
    if len(query) > MAX_QUERY_LENGTH:
        raise ValueError(f"Series query cannot exceed {MAX_QUERY_LENGTH} characters.")
    page = int(page)
    if not 1 <= page <= 500:
        raise ValueError("TMDb page must be between 1 and 500.")

    params = {
        "api_key": api_key,
        "query": query,
        "include_adult": "false",
        "language": "en-US",
        "page": page,
    }

    async def request(active_session: aiohttp.ClientSession) -> dict[str, Any]:
        data = await request_json(
            active_session, "GET", f"{TMDB_BASE_URL}/search/tv", params=params,
            provider="TMDb", timeout=15,
        )
        if not isinstance(data, dict):
            raise RuntimeError("TMDb returned an unexpected TV response.")
        results = data.get("results", [])
        if not isinstance(results, list):
            results = []
        valid_results = [item for item in results if isinstance(item, dict)]
        return {
            "results": valid_results,
            "page": _safe_int(data.get("page"), page, 500) or page,
            "total_pages": _safe_int(data.get("total_pages"), 1, 500) or 1,
            "total_results": _safe_int(data.get("total_results"), len(valid_results)),
        }

    if session is not None and not session.closed:
        return await request(session)
    timeout = aiohttp.ClientTimeout(total=15, connect=5)
    async with aiohttp.ClientSession(timeout=timeout) as own_session:
        return await request(own_session)


async def get_series_details(
    series_id: int,
    session: aiohttp.ClientSession | None = None,
) -> dict[str, Any]:
    """Fetch TV series metadata, including season and episode totals."""
    api_key = os.getenv("TMDB_API_KEY")
    if not api_key:
        raise RuntimeError("Missing TMDB_API_KEY environment variable.")
    series_id = int(series_id)
    if series_id <= 0:
        raise ValueError("TMDb series ID must be positive.")
    params = {"api_key": api_key, "language": "en-US"}

    async def request(active_session: aiohttp.ClientSession) -> dict[str, Any]:
        data = await request_json(
            active_session, "GET", f"{TMDB_BASE_URL}/tv/{series_id}", params=params,
            provider="TMDb", timeout=15,
        )
        if not isinstance(data, dict):
            raise RuntimeError("TMDb returned an unexpected TV details response.")
        return data

    if session is not None and not session.closed:
        return await request(session)
    timeout = aiohttp.ClientTimeout(total=15, connect=5)
    async with aiohttp.ClientSession(timeout=timeout) as own_session:
        return await request(own_session)


async def get_series_season(
    series_id: int,
    season_number: int,
    session: aiohttp.ClientSession | None = None,
) -> dict[str, Any]:
    """Fetch the episodes belonging to one TMDb season."""
    api_key = os.getenv("TMDB_API_KEY")
    if not api_key:
        raise RuntimeError("Missing TMDB_API_KEY environment variable.")
    series_id = int(series_id)
    season_number = int(season_number)
    if series_id <= 0 or season_number < 0:
        raise ValueError("Series ID must be positive and season must be non-negative.")
    params = {"api_key": api_key, "language": "en-US"}

    async def request(active_session: aiohttp.ClientSession) -> dict[str, Any]:
        data = await request_json(
            active_session, "GET", f"{TMDB_BASE_URL}/tv/{series_id}/season/{season_number}",
            params=params,
            provider="TMDb", timeout=15,
        )
        if not isinstance(data, dict):
            raise RuntimeError("TMDb returned an unexpected season response.")
        return data

    if session is not None and not session.closed:
        return await request(session)
    timeout = aiohttp.ClientTimeout(total=15, connect=5)
    async with aiohttp.ClientSession(timeout=timeout) as own_session:
        return await request(own_session)


def format_series(series: dict[str, Any]) -> str:
    title = str(series.get("name") or "Unknown")
    first_air_date = str(series.get("first_air_date") or "")
    year = first_air_date[:4] if first_air_date[:4].isdigit() else "Unknown"
    rating = series.get("vote_average")
    try:
        numeric_rating = float(rating)
        rating_text = f"{numeric_rating:.1f}/10" if math.isfinite(numeric_rating) else "N/A"
    except (TypeError, ValueError):
        rating_text = "N/A"
    lines = [f"📺 {title} ({year})", f"⭐ Rating: {rating_text}"]
    seasons = series.get("number_of_seasons")
    episodes = series.get("number_of_episodes")
    if seasons is not None or episodes is not None:
        season_count = _safe_int(seasons, 0)
        episode_count = _safe_int(episodes, 0)
        lines.append(
            f"📺 Seasons: {season_count if season_count > 0 else '?'} · "
            f"Episodes: {episode_count if episode_count > 0 else '?'}"
        )
    genres = series.get("genres") or []
    genre_names = [
        str(item.get("name")) for item in genres
        if isinstance(item, dict) and item.get("name")
    ]
    if genre_names:
        lines.append(f"🎭 Genres: {', '.join(genre_names)}")
    status = str(series.get("status") or "").strip()
    if status:
        lines.append(f"📌 Status: {status}")
    runtimes = series.get("episode_run_time") or []
    if isinstance(runtimes, list) and runtimes:
        valid = [
            int(value)
            for value in runtimes
            if not isinstance(value, bool)
            and isinstance(value, (int, float))
            and math.isfinite(value)
            and value > 0
        ]
        if valid:
            lines.append(f"🕒 Episode runtime: {min(valid)}–{max(valid)} minutes" if len(set(valid)) > 1 else f"🕒 Episode runtime: {valid[0]} minutes")
    overview = str(series.get("overview") or "No overview available.").strip()
    if len(overview) > 360:
        overview = overview[:357].rsplit(" ", 1)[0] + "..."
    lines.extend(["", overview])
    return "\n".join(lines)


DISCOVER_CATEGORIES = {"popular", "top_rated", "upcoming", "now_playing", "genre", "year", "runtime"}


async def get_movie_genres(
    session: aiohttp.ClientSession | None = None,
) -> list[dict[str, Any]]:
    """Return TMDb's current movie genre catalogue."""
    api_key = os.getenv("TMDB_API_KEY")
    if not api_key:
        raise RuntimeError("Missing TMDB_API_KEY environment variable.")
    params = {"api_key": api_key, "language": "en-US"}

    async def request(active_session: aiohttp.ClientSession) -> list[dict[str, Any]]:
        data = await request_json(
            active_session, "GET", f"{TMDB_BASE_URL}/genre/movie/list", params=params,
            provider="TMDb", timeout=15,
        )
        if not isinstance(data, dict) or not isinstance(data.get("genres"), list):
            raise RuntimeError("TMDb returned an unexpected genre response.")
        return [item for item in data["genres"] if isinstance(item, dict)]

    if session is not None and not session.closed:
        return await request(session)
    timeout = aiohttp.ClientTimeout(total=15, connect=5)
    async with aiohttp.ClientSession(timeout=timeout) as own_session:
        return await request(own_session)


async def discover_movies(
    category: str,
    page: int = 1,
    region: str = "IN",
    session: aiohttp.ClientSession | None = None,
    genre_id: int | None = None,
    year: int | None = None,
    runtime_min: int | None = None,
    runtime_max: int | None = None,
) -> dict[str, Any]:
    """Fetch a paginated TMDb movie-discovery collection."""
    api_key = os.getenv("TMDB_API_KEY")
    if not api_key:
        raise RuntimeError("Missing TMDB_API_KEY environment variable.")
    category = str(category).strip().lower()
    if category not in DISCOVER_CATEGORIES:
        raise ValueError("Unsupported movie discovery category.")
    if category == "genre":
        if genre_id is None or int(genre_id) <= 0:
            raise ValueError("A positive genre ID is required for genre discovery.")
        genre_id = int(genre_id)
    elif genre_id is not None:
        raise ValueError("Genre ID can only be used with genre discovery.")
    if category == "year":
        if year is None or not 1870 <= int(year) <= 2100:
            raise ValueError("A valid release year is required for year discovery.")
        year = int(year)
    elif year is not None:
        raise ValueError("Release year can only be used with year discovery.")
    if category == "runtime":
        if runtime_min is None and runtime_max is None:
            raise ValueError("A runtime range is required for runtime discovery.")
        if runtime_min is not None and int(runtime_min) < 0:
            raise ValueError("Minimum runtime cannot be negative.")
        if runtime_max is not None and int(runtime_max) <= 0:
            raise ValueError("Maximum runtime must be positive.")
        if runtime_min is not None and runtime_max is not None and int(runtime_min) > int(runtime_max):
            raise ValueError("Minimum runtime cannot exceed maximum runtime.")
    elif runtime_min is not None or runtime_max is not None:
        raise ValueError("Runtime limits can only be used with runtime discovery.")
    page = int(page)
    if not 1 <= page <= 500:
        raise ValueError("TMDb page must be between 1 and 500.")
    region = str(region).strip().upper()
    if len(region) != 2 or not region.isascii() or not region.isalpha():
        raise ValueError("Region must be a two-letter country code.")

    params: dict[str, Any] = {
        "api_key": api_key,
        "language": "en-US",
        "page": page,
    }
    if category in {"upcoming", "now_playing"}:
        params["region"] = region
    if category == "genre":
        params.update({"with_genres": int(genre_id), "sort_by": "popularity.desc"})
    if category == "year":
        params.update({"primary_release_year": int(year), "sort_by": "popularity.desc"})
    if category == "runtime":
        if runtime_min is not None:
            params["with_runtime.gte"] = int(runtime_min)
        if runtime_max is not None:
            params["with_runtime.lte"] = int(runtime_max)
        params["sort_by"] = "popularity.desc"

    endpoint = f"{TMDB_BASE_URL}/discover/movie" if category in {"genre", "year", "runtime"} else f"{TMDB_BASE_URL}/movie/{category}"

    async def request(active_session: aiohttp.ClientSession) -> dict[str, Any]:
        data = await request_json(
            active_session, "GET", endpoint, params=params,
            provider="TMDb", timeout=15,
        )
        if not isinstance(data, dict):
            raise RuntimeError("TMDb returned an unexpected discovery response.")
        results = data.get("results", [])
        if not isinstance(results, list):
            results = []
        valid_results = [item for item in results if isinstance(item, dict)]
        return {
            "results": valid_results,
            "page": _safe_int(data.get("page"), page, 500) or page,
            "total_pages": _safe_int(data.get("total_pages"), 1, 500) or 1,
            "total_results": _safe_int(data.get("total_results"), len(valid_results)),
        }

    if session is not None and not session.closed:
        return await request(session)
    timeout = aiohttp.ClientTimeout(total=15, connect=5)
    async with aiohttp.ClientSession(timeout=timeout) as own_session:
        return await request(own_session)



async def get_random_popular_movie(
    session: aiohttp.ClientSession | None = None,
) -> dict[str, Any] | None:
    """Choose a random movie from a bounded sample of TMDb's popular pages."""
    first_page = await discover_movies("popular", page=1, session=session)
    total_pages = max(1, int(first_page.get("total_pages") or 1))
    sample_pages = min(total_pages, 20)
    selected_page = secrets.randbelow(sample_pages) + 1
    payload = first_page
    if selected_page != 1:
        payload = await discover_movies(
            "popular", page=selected_page, session=session
        )
    results = payload.get("results") or []
    if not results:
        return None
    return secrets.choice(results)


async def get_movie_details(
    movie_id: int,
    session: aiohttp.ClientSession | None = None,
) -> dict[str, Any]:
    """Fetch movie details used by the compact Telegram detail card."""
    api_key = os.getenv("TMDB_API_KEY")
    if not api_key:
        raise RuntimeError("Missing TMDB_API_KEY environment variable.")
    movie_id = int(movie_id)
    if movie_id <= 0:
        raise ValueError("TMDb movie ID must be positive.")
    params = {
        "api_key": api_key,
        "language": "en-US",
    }

    async def request(active_session: aiohttp.ClientSession) -> dict[str, Any]:
        data = await request_json(
            active_session, "GET", f"{TMDB_BASE_URL}/movie/{movie_id}", params=params,
            provider="TMDb", timeout=15,
        )
        if not isinstance(data, dict):
            raise RuntimeError("TMDb returned an unexpected movie details response.")
        return data

    if session is not None and not session.closed:
        return await request(session)
    timeout = aiohttp.ClientTimeout(total=15, connect=5)
    async with aiohttp.ClientSession(timeout=timeout) as own_session:
        return await request(own_session)
