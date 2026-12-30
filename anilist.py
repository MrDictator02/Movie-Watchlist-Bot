"""Small asynchronous AniList GraphQL client for anime search and airing data."""

from __future__ import annotations

import re
from typing import Any

import aiohttp

ANILIST_URL = "https://graphql.anilist.co"
MAX_QUERY_LENGTH = 100


async def _graphql(
    query: str,
    variables: dict[str, Any],
    session: aiohttp.ClientSession | None = None,
) -> dict[str, Any]:
    """Execute a public AniList GraphQL query with bounded network timeouts."""
    payload = {"query": query, "variables": variables}

    async def request(active_session: aiohttp.ClientSession) -> dict[str, Any]:
        async with active_session.post(ANILIST_URL, json=payload) as response:
            response.raise_for_status()
            data = await response.json()
        if not isinstance(data, dict):
            raise RuntimeError("AniList returned an unexpected response.")
        errors = data.get("errors")
        if errors:
            message = str(errors[0].get("message") or "GraphQL request failed")
            raise RuntimeError(f"AniList API error: {message[:240]}")
        result = data.get("data")
        if not isinstance(result, dict):
            raise RuntimeError("AniList response did not contain data.")
        return result

    if session is not None and not session.closed:
        return await request(session)

    timeout = aiohttp.ClientTimeout(total=20, connect=7)
    async with aiohttp.ClientSession(timeout=timeout) as own_session:
        return await request(own_session)


async def search_anime(
    search: str,
    page: int = 1,
    per_page: int = 10,
    session: aiohttp.ClientSession | None = None,
) -> dict[str, Any]:
    """Search AniList anime and return normalized pagination and media data."""
    if not isinstance(search, str):
        raise ValueError("Anime query must be text.")
    search = search.strip()
    if not search:
        raise ValueError("Anime query cannot be empty.")
    if len(search) > MAX_QUERY_LENGTH:
        raise ValueError(f"Anime query cannot exceed {MAX_QUERY_LENGTH} characters.")
    page = int(page)
    per_page = max(1, min(int(per_page), 25))
    if page < 1 or page > 500:
        raise ValueError("AniList page must be between 1 and 500.")

    query = """
    query ($search: String, $page: Int, $perPage: Int) {
      Page(page: $page, perPage: $perPage) {
        pageInfo { currentPage hasNextPage total }
        media(search: $search, type: ANIME, sort: SEARCH_MATCH) {
          id
          title { romaji english native }
          startDate { year }
          episodes
          status
          format
          averageScore
          description(asHtml: false)
          coverImage { large }
          nextAiringEpisode { airingAt episode }
        }
      }
    }
    """
    data = await _graphql(
        query,
        {"search": search, "page": page, "perPage": per_page},
        session,
    )
    page_data = data.get("Page") or {}
    page_info = page_data.get("pageInfo") or {}
    results = page_data.get("media") or []
    if not isinstance(results, list):
        results = []
    return {
        "results": results,
        "page": int(page_info.get("currentPage") or page),
        "has_next_page": bool(page_info.get("hasNextPage")),
        "total_results": int(page_info.get("total") or len(results)),
    }


async def get_anime_airing_schedule(
    media_id: int,
    page: int = 1,
    per_page: int = 50,
    session: aiohttp.ClientSession | None = None,
) -> list[dict[str, int]]:
    """Return future airing timestamps known to AniList for one anime.

    AniList timestamps are Unix seconds. No local timezone conversion is done
    here; callers should store UTC instants and format for the user's timezone.
    """
    media_id = int(media_id)
    if media_id <= 0:
        raise ValueError("AniList media ID must be positive.")
    page = max(1, min(int(page), 500))
    per_page = max(1, min(int(per_page), 50))

    query = """
    query ($mediaId: Int, $page: Int, $perPage: Int) {
      Page(page: $page, perPage: $perPage) {
        airingSchedules(
          mediaId: $mediaId,
          notYetAired: true,
          sort: TIME
        ) {
          nodes { airingAt episode }
        }
      }
    }
    """
    data = await _graphql(
        query,
        {"mediaId": media_id, "page": page, "perPage": per_page},
        session,
    )
    page_data = data.get("Page") or {}
    schedule = page_data.get("airingSchedules") or {}
    nodes = schedule.get("nodes") or []
    normalized: list[dict[str, int]] = []
    for node in nodes:
        if not isinstance(node, dict):
            continue
        try:
            airing_at = int(node.get("airingAt") or 0)
            episode = int(node.get("episode") or 0)
        except (TypeError, ValueError):
            continue
        if airing_at > 0 and episode > 0:
            normalized.append({"airing_at": airing_at, "episode": episode})
    return normalized


def anime_title(anime: dict[str, Any]) -> str:
    """Choose the best available readable title from an AniList media object."""
    titles = anime.get("title") or {}
    if not isinstance(titles, dict):
        titles = {}
    return str(
        titles.get("english")
        or titles.get("romaji")
        or titles.get("native")
        or "Unknown"
    )


def format_anime(anime: dict[str, Any]) -> str:
    """Format an AniList search result for Telegram."""
    title = anime_title(anime)
    start_date = anime.get("startDate") or {}
    year = start_date.get("year") if isinstance(start_date, dict) else None
    episodes = anime.get("episodes")
    score = anime.get("averageScore")
    try:
        score_text = f"{float(score) / 10:.1f}/10" if score is not None else "N/A"
    except (TypeError, ValueError):
        score_text = "N/A"
    episode_text = str(episodes) if episodes is not None else "Unknown"
    status = str(anime.get("status") or "Unknown").replace("_", " ").title()
    description = str(anime.get("description") or "No synopsis available.")
    description = re.sub(r"<[^>]*>", " ", description)
    description = re.sub(r"\s+", " ", description).strip()
    if len(description) > 1200:
        description = description[:1197].rstrip() + "..."
    year_text = str(year) if year else "Unknown"
    return (
        f"🎌 {title} ({year_text})\n"
        f"⭐ Rating: {score_text} | Episodes: {episode_text}\n"
        f"📡 Status: {status}\n\n{description}"
    )
