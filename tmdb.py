"""Small asynchronous client for The Movie Database (TMDb) API."""

from __future__ import annotations

import math
import os
from typing import Any

import aiohttp

TMDB_BASE_URL = "https://api.themoviedb.org/3"
MAX_QUERY_LENGTH = 100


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
        async with active_session.get(
            f"{TMDB_BASE_URL}/search/movie", params=params
        ) as response:
            response.raise_for_status()
            data = await response.json()
        if not isinstance(data, dict):
            raise RuntimeError("TMDb returned an unexpected response.")
        results = data.get("results", [])
        if not isinstance(results, list):
            results = []
        return {
            "results": results,
            "page": int(data.get("page") or page),
            "total_pages": min(int(data.get("total_pages") or 1), 500),
            "total_results": int(data.get("total_results") or len(results)),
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

    overview = str(movie.get("overview") or "No overview available.").strip()
    return (
        f"🎬 {title} ({year})\n"
        f"⭐ Rating: {rating_text}\n\n"
        f"{overview}"
    )
