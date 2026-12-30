
import os
import aiohttp

TMDB_API_KEY = os.getenv("TMDB_API_KEY")
TMDB_BASE_URL = "https://api.themoviedb.org/3"


async def search_movie(query):
    if not TMDB_API_KEY:
        raise ValueError("TMDB_API_KEY is missing.")

    url = f"{TMDB_BASE_URL}/search/movie"

    params = {
        "api_key": TMDB_API_KEY,
        "query": query,
        "include_adult": "false",
        "language": "en-US",
        "page": 1,
    }

    timeout = aiohttp.ClientTimeout(total=20)

    async with aiohttp.ClientSession(timeout=timeout) as session:
        async with session.get(url, params=params) as response:
            response.raise_for_status()
            data = await response.json()

    return data.get("results", [])


def format_movie(movie):
    title = movie.get("title", "Unknown")

    release_date = movie.get("release_date", "")
    year = release_date[:4] if release_date else "Unknown"

    rating = movie.get("vote_average", 0)
    overview = movie.get("overview", "No overview available.")

    return (
        f"🎬 {title} ({year})\n"
        f"⭐ Rating: {rating}/10\n\n"
        f"{overview}"
    )
