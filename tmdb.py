
import os
import aiohttp

TMDB_API_KEY = os.getenv("TMDB_API_KEY")

BASE_URL = "https://api.themoviedb.org/3"


async def search_movie(query):
    url = f"{BASE_URL}/search/movie"

    params = {
        "api_key": TMDB_API_KEY,
        "query": query,
        "language": "en-US"
    }

    async with aiohttp.ClientSession() as session:
        async with session.get(url, params=params) as response:
            if response.status != 200:
                return []

            data = await response.json()
            return data.get("results", [])


def format_movie(movie):
    title = movie.get("title", "Unknown")
    release_date = movie.get("release_date", "")
    rating = movie.get("vote_average", 0)
    overview = movie.get("overview", "No overview available.")

    year = release_date[:4] if release_date else "N/A"

    return (
        f"🎬 {title} ({year})\n"
        f"⭐ Rating: {rating}/10\n\n"
        f"{overview}"
    )
