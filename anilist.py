"""Small asynchronous AniList GraphQL client for anime search and airing data."""

from __future__ import annotations

import asyncio
import html
import re
from typing import Any

from anime_episode_sources import get_simkl_aired_episode_count, get_tenrai_aired_episode_count

import aiohttp

from api_http import request_json

TENRAI_API_URL = "https://api.tenrai.org/v1"

ANILIST_URL = "https://graphql.anilist.co"
MAX_QUERY_LENGTH = 100


def _safe_int(value: Any, default: int) -> int:
    if isinstance(value, bool):
        return default
    try:
        normalized = int(value)
    except (TypeError, ValueError, OverflowError):
        return default
    return normalized if normalized >= 0 else default


async def _graphql(
    query: str,
    variables: dict[str, Any],
    session: aiohttp.ClientSession | None = None,
) -> dict[str, Any]:
    """Execute a public AniList GraphQL query with bounded network timeouts."""
    payload = {"query": query, "variables": variables}

    async def request(active_session: aiohttp.ClientSession) -> dict[str, Any]:
        data = await request_json(
            active_session, "POST", ANILIST_URL,
            json_body=payload, provider="AniList", timeout=20,
        )
        if not isinstance(data, dict):
            raise RuntimeError("AniList returned an unexpected response.")
        errors = data.get("errors")
        if errors:
            first_error = errors[0] if isinstance(errors, list) and errors else {}
            message = (
                str(first_error.get("message") or "GraphQL request failed")
                if isinstance(first_error, dict)
                else "GraphQL request failed"
            )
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
          idMal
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
    page_data = data.get("Page")
    if not isinstance(page_data, dict):
        page_data = {}
    page_info = page_data.get("pageInfo")
    if not isinstance(page_info, dict):
        page_info = {}
    results = page_data.get("media")
    if not isinstance(results, list):
        results = []
    results = [item for item in results if isinstance(item, dict)]
    return {
        "results": results,
        "page": _safe_int(page_info.get("currentPage"), page) or page,
        "has_next_page": bool(page_info.get("hasNextPage")),
        "total_results": _safe_int(page_info.get("total"), len(results)),
    }

 
async def get_anime_details(
    media_id: int,
    session: aiohttp.ClientSession | None = None,
) -> dict[str, Any] | None:
    """Fetch one exact AniList media record and enrich its missing episode count."""
    media_id = int(media_id)
    if media_id <= 0:
        raise ValueError("AniList media ID must be positive.")
    query = """
    query ($id: Int) {
      Media(id: $id, type: ANIME) {
        id
        idMal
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
    """
    data = await _graphql(query, {"id": media_id}, session)
    media = data.get("Media")
    if not isinstance(media, dict):
        return None
    enriched = await enrich_anime_results([media], session=session)
    return enriched[0] if enriched else media


async def enrich_anime_results(
    results: list[dict[str, Any]],
    session: aiohttp.ClientSession | None = None,
) -> list[dict[str, Any]]:
    """Fill missing AniList episode totals from Tenrai's MyAnimeList catalogue.

    Matching is by AniList's official MyAnimeList (idMal) cross-reference,
    never by fuzzy title. Tenrai's public API is read-only and needs no key.
    It does not provide dependable season boundaries, so this only enriches
    episode totals and leaves the one-season tracking convention unchanged.
    """
    normalized = [dict(item) for item in results if isinstance(item, dict)]
    ids: list[int] = []
    for item in normalized:
        try:
            mal_id = int(item.get("idMal") or 0)
        except (TypeError, ValueError, OverflowError):
            continue
        if mal_id > 0 and (item.get("episodes") is None or int(item.get("episodes") or 0) <= 0):
            ids.append(mal_id)
    ids = list(dict.fromkeys(ids))
    if not ids:
        return normalized

    # Tenrai supports a batch of up to 25 MAL IDs on the full-details endpoint.
    # Search results are capped at five in the bot, but keep this helper bounded.
    batch = ids[:25]
    try:
        payload = await request_json(
            session,
            "GET",
            f"{TENRAI_API_URL}/anime/{batch[0]}/full",
            provider="Tenrai",
            timeout=15,
            params={"ids": ",".join(str(value) for value in batch[1:])} if len(batch) > 1 else None,
        )
    except Exception:
        # Keep AniList usable if Tenrai is unavailable; continue with episode-level fallbacks.
        payload = {}

    entries: dict[int, dict[str, Any]] = {}
    if isinstance(payload, dict):
        first = payload.get("data")
        if isinstance(first, dict):
            try:
                entries[int(first.get("mal_id") or 0)] = first
            except (TypeError, ValueError, OverflowError):
                pass
        included = payload.get("included")
        if isinstance(included, list):
            for entry in included:
                if not isinstance(entry, dict):
                    continue
                try:
                    entries[int(entry.get("mal_id") or 0)] = entry
                except (TypeError, ValueError, OverflowError):
                    continue

    for item in normalized:
        try:
            mal_id = int(item.get("idMal") or 0)
        except (TypeError, ValueError, OverflowError):
            continue
        extra = entries.get(mal_id)
        if not extra:
            continue
        try:
            episodes = int(extra.get("episodes") or 0)
        except (TypeError, ValueError, OverflowError):
            episodes = 0
        if episodes > 0 and (item.get("episodes") is None or int(item.get("episodes") or 0) <= 0):
            item["episodes"] = episodes
            item["episode_source"] = "MyAnimeList via Tenrai"
        item["mal_id"] = mal_id
        # Preserve useful fallback metadata without replacing AniList's title/art.
        if not item.get("description") and extra.get("synopsis"):
            item["description"] = extra["synopsis"]
        item["tenrai_status"] = extra.get("status")

    # Resolve an aired count separately from the final episode total.
    # Simkl is preferred when configured; Tenrai episode history is the no-key fallback.
    async def _populate_aired_count(item: dict[str, Any]) -> None:
        try:
            current_total = int(item.get("episodes") or 0)
            mal_id = int(item.get("idMal") or item.get("mal_id") or 0)
        except (TypeError, ValueError, OverflowError):
            return
        if current_total > 0 or mal_id <= 0:
            return
        aired = await get_simkl_aired_episode_count(mal_id, session=session)
        if aired is None:
            aired = await get_tenrai_aired_episode_count(mal_id, session=session)
        if aired and int(aired.get("count") or 0) > 0:
            aired_count = int(aired["count"])
            source_name = str(aired.get("source") or "Episode history")
            provider_status = str(item.get("status") or "").upper()
            mal_status = str(item.get("tenrai_status") or "").lower()
            is_finished = provider_status == "FINISHED" or "finished airing" in mal_status
            if is_finished:
                # A completed title's last aired regular episode is its final
                # total when the provider has no separate total field.
                item["episodes"] = aired_count
                item["episode_source"] = source_name
            else:
                item["aired_episodes"] = aired_count
                item["aired_episode_source"] = source_name
            if aired.get("url"):
                item["episode_source_url"] = str(aired["url"])

    await asyncio.gather(*(_populate_aired_count(item) for item in normalized))
    return normalized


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
    page_data = data.get("Page")
    if not isinstance(page_data, dict):
        return []
    schedule = page_data.get("airingSchedules")
    if not isinstance(schedule, dict):
        return []
    nodes = schedule.get("nodes")
    if not isinstance(nodes, list):
        return []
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
    """Format a compact, user-facing anime detail card."""
    title = anime_title(anime)
    start_date = anime.get("startDate") or {}
    year = start_date.get("year") if isinstance(start_date, dict) else None
    episodes = anime.get("episodes")
    score = anime.get("averageScore")
    try:
        score_text = f"{float(score) / 10:.1f}/10" if score is not None else "N/A"
    except (TypeError, ValueError):
        score_text = "N/A"
    episode_count = _safe_int(episodes, 0)
    episode_text = str(episode_count) if episode_count > 0 else "Unknown"
    if episode_count <= 0 and _safe_int(anime.get("aired_episodes"), 0) > 0:
        episode_text = f"~{_safe_int(anime.get('aired_episodes'), 0)} aired"
    status = str(anime.get("status") or "Unknown").replace("_", " ").title()
    description = str(anime.get("description") or "No synopsis available.")
    description = re.sub(r"<[^>]*>", " ", description)
    description = re.sub(r"\s+", " ", html.unescape(description)).strip()
    if not description:
        description = "No synopsis available."
    if len(description) > 360:
        description = description[:357].rsplit(" ", 1)[0].rstrip() + "..."
    year_text = str(year) if year else "Unknown"
    return (
        f"🎌 {title} ({year_text})\n"
        f"⭐ Rating: {score_text} · Episodes: {episode_text}\n"
        f"📌 Status: {status}\n\n{description}"
    )
