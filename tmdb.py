import math
import os

import aiohttp


TMDB_BASE_URL = "https://api.themoviedb.org/3"
MAX_QUERY_LENGTH = 100


async def search_movie(query: str) -> list[dict]:
    """Search TMDb and return its movie result list."""
    api_key = os.getenv("TMDB_API_KEY")
    if not api_key:
        raise RuntimeError("Missing TMDB_API_KEY environment variable.")

    if not isinstance(query, str):
        raise ValueError("Movie query must be text.")

    query = query.strip()
    if not query:
        raise ValueError("Movie query cannot be empty.")
    if len(query) > MAX_QUERY_LENGTH:
        raise ValueError(
            f"Movie query cannot exceed {MAX_QUERY_LENGTH} characters."
        )

    params = {
        "api_key": api_key,
        "query": query,
        "include_adult": "false",
        "language": "en-US",
        "page": 1,
    }
    timeout = aiohttp.ClientTimeout(total=20, connect=10)

    async with aiohttp.ClientSession(timeout=timeout) as session:
        async with session.get(
            f"{TMDB_BASE_URL}/search/movie",
            params=params,
        ) as response:
            response.raise_for_status()
            data = await response.json()

    if not isinstance(data, dict):
        raise RuntimeError("TMDb returned an unexpected response.")

    results = data.get("results", [])
    return results if isinstance(results, list) else []


def format_movie(movie: dict) -> str:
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

    overview = str(movie.get("overview") or "No overview available.")

    return (
        f"🎬 {title} ({year})\n"
        f"⭐ Rating: {rating_text}\n\n"
        f"{overview}"
    )
