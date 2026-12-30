import os

import aiohttp


TMDB_BASE_URL = "https://api.themoviedb.org/3"


async def search_movie(query):
    api_key = os.getenv("TMDB_API_KEY")
    if not api_key:
        raise RuntimeError("Missing TMDB_API_KEY environment variable.")

    params = {
        "api_key": api_key,
        "query": query,
        "include_adult": "false",
        "language": "en-US",
        "page": 1,
    }

    timeout = aiohttp.ClientTimeout(total=20)

    async with aiohttp.ClientSession(timeout=timeout) as session:
        async with session.get(
            f"{TMDB_BASE_URL}/search/movie",
            params=params,
        ) as response:
            response.raise_for_status()
            data = await response.json()

    return data.get("results", [])


def format_movie(movie):
    title = movie.get("title") or "Unknown"
    release_date = movie.get("release_date") or ""
    year = release_date[:4] if release_date else "Unknown"

    rating = movie.get("vote_average")
    try:
        rating_text = f"{float(rating):.1f}/10" if rating is not None else "N/A"
    except (TypeError, ValueError):
        rating_text = "N/A"

    overview = movie.get("overview") or "No overview available."

    return (
        f"🎬 {title} ({year})\n"
        f"⭐ Rating: {rating_text}\n\n"
        f"{overview}"
    )
