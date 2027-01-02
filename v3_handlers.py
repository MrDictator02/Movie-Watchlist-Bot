"""Telegram handlers for V3 series, anime and combined library browsing."""

from __future__ import annotations

import asyncio
from collections import OrderedDict
import logging
import secrets
import time
from typing import Any

from telegram import ForceReply, InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.constants import ParseMode
from telegram.error import BadRequest, TelegramError
from telegram.ext import ContextTypes

from anilist import anime_title, enrich_anime_results, format_anime, get_anime_details, search_anime
from database import (
    add_tracked_show, create_group, delete_group, find_group, get_library_page, move_tracked_show, get_watched_history_page,
    get_connection, get_group, get_tracked_show, list_groups, list_watched_seasons,
    remove_tracked_show, rename_group, set_show_status, toggle_season_watched,
    toggle_watched, update_tracked_show_totals, set_movie_watched, set_season_watched,
)
from tmdb import format_series, get_series_details, search_series
from telegram_security import is_valid_callback_data
from ui_format import (
    NO_LINK_PREVIEW,
    build_pagination_row,
    esc,
    format_detail_card_html,
    safe_caption,
    safe_edit_message,
)


logger = logging.getLogger(__name__)

SEARCH_LIMIT = 5
LIBRARY_PAGE_SIZE = 5
GROUP_PAGE_SIZE = 5
SEARCH_QUERY_MAX_LENGTH = 100

_CACHE_MAX_ENTRIES = 2048
_METADATA_CACHE_TTL_SECONDS = 6 * 60 * 60
_METADATA_FAILURE_TTL_SECONDS = 90
_SERIES_SEASONS_CACHE_TTL_SECONDS = 30 * 60
_MISSING = object()

_metadata_cache: OrderedDict[tuple[str, int], tuple[float, dict[str, Any] | None]] = OrderedDict()
_series_seasons_cache: OrderedDict[int, tuple[float, dict[str, Any]]] = OrderedDict()
_show_id_to_provider_key: OrderedDict[tuple[int, int], tuple[str, int]] = OrderedDict()
_inflight_metadata: dict[tuple[int, str, int], asyncio.Task[dict[str, Any] | None]] = {}
_inflight_callbacks: set[tuple[Any, ...]] = set()


def _clear_runtime_caches() -> None:
    """Reset process-local metadata caches and guards (used by tests)."""
    _metadata_cache.clear()
    _series_seasons_cache.clear()
    _show_id_to_provider_key.clear()
    _inflight_metadata.clear()
    _inflight_callbacks.clear()


def _positive_int(value: Any) -> int | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        return value if value > 0 else None
    if isinstance(value, str):
        stripped = value.strip()
        if stripped.isascii() and stripped.isdecimal():
            parsed = int(stripped)
            return parsed if parsed > 0 else None
    return None


def _cache_get(cache: OrderedDict[Any, tuple[float, Any]], key: Any) -> Any:
    entry = cache.get(key)
    if entry is None:
        return _MISSING
    cache.move_to_end(key)
    expires_at, value = entry
    if expires_at <= time.monotonic():
        cache.pop(key, None)
        return _MISSING
    return dict(value) if isinstance(value, dict) else value


def _cache_put(
    cache: OrderedDict[Any, tuple[float, Any]],
    key: Any,
    value: Any,
    ttl_seconds: float,
) -> None:
    stored = dict(value) if isinstance(value, dict) else value
    cache[key] = (time.monotonic() + ttl_seconds, stored)
    cache.move_to_end(key)
    while len(cache) > _CACHE_MAX_ENTRIES:
        cache.popitem(last=False)


def _remember_show_provider_key(
    user_id: int,
    tracked_show_id: int,
    provider: Any,
    external_id: Any,
) -> tuple[str, int] | None:
    prov = str(provider or "").strip().lower()
    ext_id = _positive_int(external_id)
    if prov not in {"anilist", "tmdb"} or ext_id is None:
        return None
    key = (int(user_id), int(tracked_show_id))
    value = (prov, ext_id)
    _show_id_to_provider_key[key] = value
    _show_id_to_provider_key.move_to_end(key)
    while len(_show_id_to_provider_key) > _CACHE_MAX_ENTRIES:
        _show_id_to_provider_key.popitem(last=False)
    return value


def _normalize_airing_status(
    provider: str,
    raw_status: Any,
    fallback_status: Any = None,
) -> str | None:
    status_text = str(raw_status or "").strip()
    if provider == "anilist":
        upper = status_text.upper()
        if upper == "RELEASING":
            return "Ongoing"
        if upper == "FINISHED":
            return "Completed"
        fallback = str(fallback_status or "").strip().lower()
        if "currently airing" in fallback:
            return "Ongoing"
        if "finished airing" in fallback:
            return "Completed"
        return None
    if provider == "tmdb":
        lower = status_text.lower()
        if lower in {"returning series", "in production"}:
            return "Ongoing"
        if lower == "ended":
            return "Completed"
        return None
    return None


def _extract_series_seasons(details: dict[str, Any]) -> list[dict[str, Any]]:
    seasons: list[dict[str, Any]] = []
    for item in details.get("seasons") or []:
        if not isinstance(item, dict):
            continue
        try:
            season_number = int(item.get("season_number", -1))
        except (TypeError, ValueError, OverflowError):
            continue
        if season_number >= 0:
            seasons.append({
                "number": season_number,
                "episodes": int(item.get("episode_count") or 0),
                "name": str(item.get("name") or f"Season {season_number}"),
            })
    return seasons


def _store_provider_metadata(
    provider: str,
    external_id: Any,
    payload: dict[str, Any],
) -> dict[str, Any] | None:
    ext_id = _positive_int(external_id)
    if provider not in {"anilist", "tmdb"} or ext_id is None or not isinstance(payload, dict):
        return None
    if provider == "tmdb":
        airing_status = _normalize_airing_status("tmdb", payload.get("status"))
        total_seasons = _positive_int(payload.get("number_of_seasons"))
        total_episodes = _positive_int(payload.get("number_of_episodes"))
        aired_episodes = None
        if isinstance(payload.get("seasons"), list) and payload.get("seasons"):
            _cache_put(
                _series_seasons_cache,
                ext_id,
                {
                    "title": str(payload.get("name") or "Series"),
                    "seasons": _extract_series_seasons(payload),
                    "total_episodes": total_episodes,
                },
                _SERIES_SEASONS_CACHE_TTL_SECONDS,
            )
    else:
        airing_status = _normalize_airing_status(
            "anilist",
            payload.get("status"),
            payload.get("tenrai_status"),
        )
        total_seasons = None
        total_episodes = _positive_int(payload.get("episodes"))
        aired_episodes = None if total_episodes else _positive_int(payload.get("aired_episodes"))

    fresh = {
        "airing_status": airing_status,
        "total_seasons": total_seasons,
        "total_episodes": total_episodes,
        "aired_episodes": aired_episodes,
    }
    if not any(value is not None for value in fresh.values()):
        return None
    existing = _cache_get(_metadata_cache, (provider, ext_id))
    if isinstance(existing, dict):
        merged = {
            "airing_status": fresh["airing_status"] or existing.get("airing_status"),
            "total_seasons": fresh["total_seasons"] or existing.get("total_seasons"),
            "total_episodes": fresh["total_episodes"] or existing.get("total_episodes"),
            "aired_episodes": (
                None
                if (fresh["total_episodes"] or existing.get("total_episodes"))
                else (fresh["aired_episodes"] or existing.get("aired_episodes"))
            ),
        }
    else:
        merged = fresh
    _cache_put(_metadata_cache, (provider, ext_id), merged, _METADATA_CACHE_TTL_SECONDS)
    return dict(merged)


def _store_metadata_failure(provider: str, external_id: Any) -> None:
    ext_id = _positive_int(external_id)
    if provider not in {"anilist", "tmdb"} or ext_id is None:
        return
    _cache_put(_metadata_cache, (provider, ext_id), None, _METADATA_FAILURE_TTL_SECONDS)


async def _fetch_provider_metadata(
    provider: str,
    external_id: int,
    session: Any = None,
    *,
    tracked_show_id: int | None = None,
) -> dict[str, Any] | None:
    ext_id = _positive_int(external_id)
    if provider not in {"anilist", "tmdb"} or ext_id is None:
        return None
    cached = _cache_get(_metadata_cache, (provider, ext_id))
    if cached is not _MISSING:
        return cached

    loop_key = (id(asyncio.get_running_loop()), provider, ext_id)
    task = _inflight_metadata.get(loop_key)
    if task is None or task.done():
        async def _load() -> dict[str, Any] | None:
            cached_inner = _cache_get(_metadata_cache, (provider, ext_id))
            if cached_inner is not _MISSING:
                return cached_inner
            try:
                if provider == "anilist":
                    details = await get_anime_details(ext_id, session=session)
                else:
                    details = await get_series_details(ext_id, session)
                if isinstance(details, dict):
                    stored = _store_provider_metadata(provider, ext_id, details)
                    if stored is not None:
                        return stored
                _store_metadata_failure(provider, ext_id)
                return None
            except Exception as exc:
                label = "Anime" if provider == "anilist" else "Series"
                if tracked_show_id is not None:
                    logger.warning(
                        "%s metadata refresh failed for tracked_show_id=%s (%s)",
                        label,
                        tracked_show_id,
                        type(exc).__name__,
                    )
                else:
                    logger.warning(
                        "%s metadata fetch failed for %s ID %s (%s)",
                        label,
                        provider,
                        ext_id,
                        type(exc).__name__,
                    )
                _store_metadata_failure(provider, ext_id)
                return None
            finally:
                if _inflight_metadata.get(loop_key) is task_ref:
                    _inflight_metadata.pop(loop_key, None)

        task = asyncio.create_task(_load())
        task_ref = task
        _inflight_metadata[loop_key] = task

    result = await asyncio.shield(task)
    return dict(result) if isinstance(result, dict) else None


def _format_library_metadata(
    year: Any,
    airing_status: str | None,
    total_seasons: Any,
    total_episodes: Any,
    aired_episodes: Any = None,
) -> str:
    """Format compact watchlist metadata without inventing unknown values."""
    year_int = _positive_int(year)
    year_text = str(year_int) if year_int else "?"
    status_text = airing_status if airing_status in {"Ongoing", "Completed"} else "?"
    seasons_int = _positive_int(total_seasons)
    if seasons_int:
        seasons_text = f"{seasons_int:,} {'season' if seasons_int == 1 else 'seasons'}"
    else:
        seasons_text = "? seasons"
    episodes_int = _positive_int(total_episodes)
    aired_int = _positive_int(aired_episodes)
    if episodes_int:
        episodes_text = f"{episodes_int:,} {'episode' if episodes_int == 1 else 'episodes'}"
    elif aired_int:
        episodes_text = f"~{aired_int:,} {'episode' if aired_int == 1 else 'episodes'}"
    else:
        episodes_text = "? episodes"
    return f"{year_text} · {status_text} · {seasons_text} · {episodes_text}"


def _is_not_modified_error(exc: Exception) -> bool:
    return isinstance(exc, BadRequest) and "message is not modified" in str(exc).lower()


async def _safe_answer_query(
    query: Any,
    text: str | None = None,
    *,
    show_alert: bool = False,
) -> None:
    try:
        if text is None:
            await query.answer()
        else:
            await query.answer(text, show_alert=show_alert)
    except TelegramError as exc:
        logger.debug("Callback query answer skipped (%s)", type(exc).__name__)


def _callback_int(
    value: str,
    *,
    minimum: int = 0,
    maximum: int = 2_147_483_647,
) -> int:
    """Parse a bounded ASCII decimal from untrusted callback data."""
    if not value or not value.isascii() or not value.isdecimal():
        raise ValueError("Invalid callback number")
    parsed = int(value)
    if not minimum <= parsed <= maximum:
        raise ValueError("Callback number outside allowed range")
    return parsed


def _sessions(context: ContextTypes.DEFAULT_TYPE) -> dict[str, dict[str, Any]]:
    sessions = context.user_data.setdefault("v3_search_sessions", {})
    while len(sessions) > 8:
        sessions.pop(next(iter(sessions)))
    return sessions


def _session_token(sessions: dict[str, dict[str, Any]]) -> str:
    """Create a short callback token that cannot overwrite an active session."""
    while True:
        token = secrets.token_urlsafe(5).replace("-", "").replace("_", "")[:8]
        if token and token not in sessions:
            return token


def _recovery_markup() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🏠 Home", callback_data="hm:home")]
    ])


async def _edit_message_text_or_caption(
    message: Any,
    text: str,
    reply_markup: InlineKeyboardMarkup | None = None,
    *,
    disable_web_page_preview: bool = True,
) -> Any:
    """Edit either a photo caption or a text message using safe Telegram HTML."""
    return await safe_edit_message(
        message,
        text,
        reply_markup=reply_markup,
        parse_mode=ParseMode.HTML,
        link_preview_options=NO_LINK_PREVIEW if disable_web_page_preview else None,
    )


async def _edit_query_text_or_caption(
    query: Any,
    text: str,
    reply_markup: InlineKeyboardMarkup | None = None,
    *,
    disable_web_page_preview: bool = True,
) -> Any:
    """Edit either a photo caption or text message for a callback query."""
    return await safe_edit_message(
        query,
        text,
        reply_markup=reply_markup,
        parse_mode=ParseMode.HTML,
        link_preview_options=NO_LINK_PREVIEW if disable_web_page_preview else None,
    )


async def _render_search_results(
    message: Any,
    context: ContextTypes.DEFAULT_TYPE,
    state: dict[str, Any],
    token: str,
    offset: int,
    enrich: bool = True,
) -> None:
    """Render one five-result page while retaining the complete provider result set."""
    results = state.get("results") or []
    if not results:
        await _edit_message_text_or_caption(
            message,
            f"No {esc(state['content_type'])} results found for: {esc(state['query'])}",
            reply_markup=_recovery_markup(),
        )
        return
    last_offset = ((len(results) - 1) // SEARCH_LIMIT) * SEARCH_LIMIT
    offset = max(0, min(int(offset), last_offset))
    offset = (offset // SEARCH_LIMIT) * SEARCH_LIMIT
    state["offset"] = offset
    page = results[offset:offset + SEARCH_LIMIT]
    content_type = state["content_type"]
    application = getattr(context, "application", None)
    session = getattr(application, "bot_data", {}).get("tmdb_session")

    if enrich:
        enriched_indices = state.setdefault("enriched_indices", set())
        missing_positions = [
            idx for idx in range(len(page))
            if (offset + idx) not in enriched_indices
        ]
        if missing_positions:
            if content_type == "series":
                async def enrich_series(item: dict[str, Any]) -> dict[str, Any]:
                    try:
                        details = await get_series_details(int(item.get("id") or 0), session)
                        merged = {**item, **details}
                        _store_provider_metadata("tmdb", merged.get("id"), merged)
                        return merged
                    except Exception as exc:
                        logger.warning("Series metadata enrichment failed for TMDb ID %s (%s)", item.get("id"), type(exc).__name__)
                        return item
                enriched_items = await asyncio.gather(*(enrich_series(page[pos]) for pos in missing_positions))
                for pos, enriched_item in zip(missing_positions, enriched_items):
                    page[pos] = enriched_item
                    enriched_indices.add(offset + pos)
            else:
                subset = [page[pos] for pos in missing_positions]
                enriched_items = await enrich_anime_results(subset, session=session)
                for pos, enriched_item in zip(missing_positions, enriched_items):
                    page[pos] = enriched_item
                    enriched_indices.add(offset + pos)
                    _store_provider_metadata("anilist", enriched_item.get("id"), enriched_item)
            state["results"][offset:offset + len(page)] = page
    else:
        provider = "tmdb" if content_type == "series" else "anilist"
        for item in page:
            if isinstance(item, dict):
                _store_provider_metadata(provider, item.get("id"), item)

    rows = []
    for index, item in enumerate(page, start=offset):
        if content_type == "series":
            title = str(item.get("name") or "Unknown")
            first_air = str(item.get("first_air_date") or "")
            year = first_air[:4] if first_air[:4].isdigit() else "Year unknown"
            episodes = item.get("number_of_episodes")
            if episodes is not None and str(episodes).isdigit() and int(episodes) > 0:
                episode_text = f"{int(episodes)} episodes"
            else:
                episode_text = "episode count unavailable"
            year_text = f" ({year})" if year != "Year unknown" else ""
            label = f"{title[:35]}{year_text} · {episode_text}"
        else:
            title = anime_title(item)
            start_date = item.get("startDate") or {}
            year = start_date.get("year") if isinstance(start_date, dict) else None
            episodes = item.get("episodes")
            if episodes is not None and str(episodes).isdigit() and int(episodes) > 0:
                episode_text = f"{int(episodes)} episodes"
            else:
                aired_episodes = item.get("aired_episodes")
                if aired_episodes is not None and str(aired_episodes).isdigit() and int(aired_episodes) > 0:
                    episode_text = f"~{int(aired_episodes)} episodes"
                else:
                    episode_text = "episode count unavailable"
            year_text = f" ({year})" if year else ""
            label = f"{title[:35]}{year_text} · {episode_text}"
        rows.append([InlineKeyboardButton(label[:64], callback_data=f"v3pick:{token}:{index}")])

    navigation = []
    if offset > 0:
        navigation.append(InlineKeyboardButton("⬅️ Previous", callback_data=f"v3sresults:{token}:{offset - SEARCH_LIMIT}"))
    if offset + len(page) < len(results) or state.get("has_more"):
        navigation.append(InlineKeyboardButton("Next ➡️", callback_data=f"v3sresults:{token}:{offset + SEARCH_LIMIT}"))
    if navigation:
        rows.append(navigation)
    rows.append([InlineKeyboardButton("🏠 Home", callback_data="hm:home")])

    page_label = f" (page {offset // SEARCH_LIMIT + 1})" if offset > 0 else ""
    results_text = f"🔎 {content_type.title()} results for: {esc(state['query'])}{page_label}\nChoose the correct title:"

    if getattr(message, "photo", None):
        await message.delete()
        await message.reply_text(
            results_text,
            reply_markup=InlineKeyboardMarkup(rows),
            parse_mode=ParseMode.HTML,
            link_preview_options=NO_LINK_PREVIEW,
        )
    else:
        await _edit_message_text_or_caption(
            message,
            results_text,
            reply_markup=InlineKeyboardMarkup(rows),
        )


async def _search_content(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    content_type: str,
) -> None:
    query = " ".join(context.args or []).strip()
    if not query:
        await update.effective_message.reply_text(
            f"Usage: /{content_type} title",
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("🏠 Home", callback_data="hm:home")]
            ]),
        )
        return
    if len(query) > SEARCH_QUERY_MAX_LENGTH:
        await update.effective_message.reply_text(
            f"Search queries must be {SEARCH_QUERY_MAX_LENGTH} characters or fewer.",
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("🏠 Home", callback_data="hm:home")]
            ]),
        )
        return
    sessions = _sessions(context)
    token = _session_token(sessions)
    sessions[token] = {
        "user_id": update.effective_user.id,
        "content_type": content_type,
        "query": query,
        "results": [],
    }
    while len(sessions) > 8:
        sessions.pop(next(iter(sessions)))
    status = await update.effective_message.reply_text(
        "🔎 Searching..."
    )
    session = context.application.bot_data.get("tmdb_session")
    try:
        payload = await search_series(query, session=session) if content_type == "series" else await search_anime(query, session=session)
        results = payload.get("results") or []
        if not results:
            await _edit_message_text_or_caption(
                status,
                f"No {esc(content_type)} results found for: {esc(query)}",
                reply_markup=_recovery_markup(),
            )
            return
        sessions[token]["results"] = results
        sessions[token]["offset"] = 0
        sessions[token]["provider_page"] = int(payload.get("page") or 1)
        sessions[token]["has_more"] = (
            bool(payload.get("has_next_page"))
            if content_type == "anime"
            else int(payload.get("page") or 1) < int(payload.get("total_pages") or 1)
        )
        await _render_search_results(status, context, sessions[token], token, 0)
    except Exception as exc:
        logger.warning("%s search failed (%s)", content_type, type(exc).__name__)
        # Keep provider details out of Telegram; retain the query for a safe retry.
        await _edit_message_text_or_caption(
            status,
            f"❌ {content_type.title()} search is temporarily unavailable.",
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("🔄 Retry", callback_data=f"v3retry:{token}")],
                [InlineKeyboardButton("🏠 Home", callback_data="hm:home")],
            ]),
        )


async def series_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await _search_content(update, context, "series")


async def anime_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await _search_content(update, context, "anime")


def _show_add_keyboard(token: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("📥 Add to Watchlist", callback_data=f"v3save:{token}")],
        [InlineKeyboardButton("⬅️ Back to Results", callback_data=f"v3results:{token}")],
        [InlineKeyboardButton("🏠 Home", callback_data="hm:home")],
    ])


async def _show_library(
    message: Any,
    user_id: int,
    content_type: str,
    group_id: int,
    offset: int = 0,
    session: Any = None,
) -> None:
    """Render the separate Series & Anime library."""
    if content_type not in {"all", "movie", "shows", "series", "anime"}:
        await _edit_message_text_or_caption(
            message,
            "Invalid list filter. Open My Lists and try again.",
            reply_markup=_recovery_markup(),
        )
        return

    rows, total = await asyncio.to_thread(
        get_library_page,
        user_id,
        group_id or None,
        content_type,
        LIBRARY_PAGE_SIZE,
        offset,
    )
    labels = {
        "all": "All Items", "movie": "Movies", "shows": "Series & Anime",
        "series": "Series", "anime": "Anime",
    }
    icons = {"all": "📚", "movie": "🎬", "shows": "📚", "series": "📺", "anime": "🎌"}
    title = f"{icons[content_type]} {labels[content_type]} Watchlist" if content_type not in {"all", "shows"} else f"{icons[content_type]} {labels[content_type]}"

    group_scope = None
    group_name = None
    if group_id:
        if content_type == "movie":
            group_scope = "movie"
        elif content_type in {"series", "anime"}:
            group_scope = content_type
        else:
            await _edit_message_text_or_caption(
                message,
                "Choose Series or Anime to open its separate groups.",
                reply_markup=_recovery_markup(),
            )
            return
        group = await asyncio.to_thread(get_group, user_id, group_id, group_scope)
        if group is None:
            await _edit_message_text_or_caption(
                message,
                "That group is no longer available. Open My Lists and choose a group again.",
                reply_markup=_recovery_markup(),
            )
            return
        group_name = group[1]

    total_pages = max(1, (total + LIBRARY_PAGE_SIZE - 1) // LIBRARY_PAGE_SIZE)
    page = min(max(0, offset // LIBRARY_PAGE_SIZE), total_pages - 1)
    page_offset = page * LIBRARY_PAGE_SIZE
    if page_offset != offset:
        rows, total = await asyncio.to_thread(
            get_library_page,
            user_id,
            group_id or None,
            content_type,
            LIBRARY_PAGE_SIZE,
            page_offset,
        )

    display_meta: dict[tuple[str, int], dict[str, Any]] = {}

    # Repair missing totals lazily and concurrently for the visible page only,
    # reusing bounded runtime metadata caches to avoid hammering APIs on every tap.
    async def _refresh_row(row: tuple[Any, ...]) -> tuple[Any, ...]:
        item_type, item_id, name, year, status, watched, total_seasons, total_eps, item_group, item_group_id = row
        existing_seasons = _positive_int(total_seasons)
        existing_eps = _positive_int(total_eps)
        provider_key = _show_id_to_provider_key.get((user_id, item_id))
        if item_type == "anime":
            if existing_eps is None:
                fetched_total = None
                ext_id = provider_key[1] if provider_key and provider_key[0] == "anilist" else None
                if ext_id is None:
                    try:
                        saved = await asyncio.to_thread(get_tracked_show, user_id, item_id)
                        if saved:
                            remembered = _remember_show_provider_key(user_id, item_id, saved[2], saved[4])
                            ext_id = remembered[1] if remembered and remembered[0] == "anilist" else _positive_int(saved[4])
                    except Exception as exc:
                        logger.warning("Anime metadata refresh failed for tracked_show_id=%s (%s)", item_id, type(exc).__name__)
                if ext_id is not None:
                    meta = await _fetch_provider_metadata(
                        "anilist", ext_id, session=session, tracked_show_id=item_id,
                    )
                    if isinstance(meta, dict):
                        display_meta[(item_type, item_id)] = meta
                        fetched_total = _positive_int(meta.get("total_episodes"))
                if fetched_total is not None and fetched_total != existing_eps:
                    await asyncio.to_thread(
                        update_tracked_show_totals, user_id, item_id,
                        None, fetched_total,
                    )
                    total_eps = fetched_total
            elif provider_key and provider_key[0] == "anilist":
                cached = _cache_get(_metadata_cache, provider_key)
                if isinstance(cached, dict):
                    display_meta[(item_type, item_id)] = cached
        elif item_type == "series":
            if existing_seasons is None or existing_eps is None:
                ext_id = provider_key[1] if provider_key and provider_key[0] == "tmdb" else None
                if ext_id is None:
                    try:
                        saved = await asyncio.to_thread(get_tracked_show, user_id, item_id)
                        if saved:
                            remembered = _remember_show_provider_key(user_id, item_id, saved[2], saved[4])
                            ext_id = remembered[1] if remembered and remembered[0] == "tmdb" else _positive_int(saved[4])
                    except Exception as exc:
                        logger.warning("Series metadata refresh failed for tracked_show_id=%s (%s)", item_id, type(exc).__name__)
                if ext_id is not None:
                    meta = await _fetch_provider_metadata(
                        "tmdb", ext_id, session=session, tracked_show_id=item_id,
                    )
                    if isinstance(meta, dict):
                        display_meta[(item_type, item_id)] = meta
                        fetched_seasons = _positive_int(meta.get("total_seasons"))
                        fetched_episodes = _positive_int(meta.get("total_episodes"))
                        next_seasons = fetched_seasons if fetched_seasons is not None else existing_seasons
                        next_episodes = fetched_episodes if fetched_episodes is not None else existing_eps
                        if next_seasons is not None and (
                            next_seasons != existing_seasons
                            or (fetched_episodes is not None and next_episodes != existing_eps)
                        ):
                            await asyncio.to_thread(
                                update_tracked_show_totals, user_id, item_id,
                                next_seasons,
                                fetched_episodes if fetched_episodes is not None else total_eps,
                            )
                            total_seasons = next_seasons
                            if fetched_episodes is not None:
                                total_eps = fetched_episodes
            elif provider_key and provider_key[0] == "tmdb":
                cached = _cache_get(_metadata_cache, provider_key)
                if isinstance(cached, dict):
                    display_meta[(item_type, item_id)] = cached
        return (
            item_type, item_id, name, year, status, watched,
            total_seasons, total_eps, item_group, item_group_id,
        )

    if rows:
        rows = list(await asyncio.gather(*(_refresh_row(row) for row in rows)))

    page_size_label = "movie" if content_type == "movie" else "title"
    count_label = f"{total} {page_size_label if total == 1 else page_size_label + 's'}"
    context_label = f" · {esc(group_name)}" if group_name else ""
    lines = [title, f"{count_label}{context_label} · Page {page + 1}/{total_pages}"]
    if rows:
        lines.append("Choose a title to manage it.")
    # Keep each list focused on its category; navigation stays below the titles.
    keyboard: list[list[InlineKeyboardButton]] = []
    show_button_row: list[InlineKeyboardButton] = []
    if not rows:
        empty_messages = {
            "all": "Your library is empty. Search for a movie, series or anime to add.",
            "movie": "No movies yet. Search for a movie to add one.",
            "shows": "No series or anime yet. Add a title from Search.",
            "series": "No series yet. Search for a series to add one.",
            "anime": "No anime yet. Search for an anime to add one.",
        }
        lines.append(empty_messages[content_type])
    for (
        item_type, item_id, name, year, status, watched,
        total_seasons, total_eps, item_group, item_group_id,
    ) in rows:
        icon = "🎬" if item_type == "movie" else ("📺" if item_type == "series" else "🎌")
        year_text = f" ({year})" if year else ""
        status_text = status.replace("_", " ").title()
        if item_type == "movie":
            status_label = "✅ Watched" if watched else "🍿 Unwatched"
            label = f"🎬 {name}{year_text} · {status_label}"
            if len(label) > 60:
                label = label[:57] + "..."
            # Reuse the approved Movie management screen and its existing
            # watched/remove/move actions; page is the legacy watchlist page index.
            movie_group_id = int(item_group_id or group_id or 0)
            keyboard.append([InlineKeyboardButton(
                label,
                callback_data=f"wi:{item_id}:{movie_group_id}:{page}",
            )])
            continue

        meta = display_meta.get((item_type, item_id)) or {}
        effective_total_eps = _positive_int(total_eps) or _positive_int(meta.get("total_episodes"))
        effective_aired_eps = None if effective_total_eps else _positive_int(meta.get("aired_episodes"))
        # Anime rows store a synthetic 1-season tracking bucket, not a verified
        # real-season count; show "? seasons" unless provider metadata verifies one.
        effective_seasons = (
            _positive_int(meta.get("total_seasons"))
            if item_type == "anime"
            else (_positive_int(total_seasons) or _positive_int(meta.get("total_seasons")))
        )
        meta_line = _format_library_metadata(
            year,
            meta.get("airing_status"),
            effective_seasons,
            effective_total_eps,
            effective_aired_eps,
        )
        lines.extend(["", esc(name), esc(meta_line)])

        status_label = {
            "plan_to_watch": "Plan to Watch",
            "watching": "Watching",
            "completed": "Completed",
            "on_hold": "On Hold",
            "dropped": "Dropped",
        }.get(status, status_text)
        # Compact status marker + two columns avoid full-width title bars.
        status_icon = {
            "plan_to_watch": "📌", "watching": "▶️", "completed": "✅",
            "on_hold": "⏸", "dropped": "🚫",
        }.get(status, "•")
        compact_title = str(name)
        max_title = 23 if year else 27
        if len(compact_title) > max_title:
            compact_title = compact_title[:max_title - 1].rstrip() + "…"
        button_label = f"{status_icon} {compact_title}{year_text}"
        show_button_row.append(InlineKeyboardButton(
            button_label,
            callback_data=f"v3item:{item_id}:{item_type}:{group_id}:{page_offset}",
        ))
        if len(show_button_row) == 2:
            keyboard.append(show_button_row)
            show_button_row = []

    if show_button_row:
        keyboard.append(show_button_row)


    nav = build_pagination_row(
        page,
        total_pages,
        f"lib:{content_type}:{group_id}:{(page - 1) * LIBRARY_PAGE_SIZE}",
        f"lib:{content_type}:{group_id}:{(page + 1) * LIBRARY_PAGE_SIZE}",
    )
    if nav:
        keyboard.append(nav)

    keyboard.append([
        InlineKeyboardButton("📁 Change group", callback_data=f"v3groups:{content_type}"),
        InlineKeyboardButton("⬅️ My Lists", callback_data="hm:mylists"),
    ])
    keyboard.append([InlineKeyboardButton("🏠 Home", callback_data="hm:home")])
    await _edit_message_text_or_caption(
        message,
        "\n".join(lines),
        reply_markup=InlineKeyboardMarkup(keyboard),
    )



async def _show_manage_category_groups(
    message: Any, user_id: int, content_type: str, offset: int = 0
) -> None:
    groups = await asyncio.to_thread(list_groups, user_id, content_type)
    last_offset = ((len(groups) - 1) // GROUP_PAGE_SIZE) * GROUP_PAGE_SIZE if groups else 0
    offset = max(0, min(int(offset), last_offset))
    offset = (offset // GROUP_PAGE_SIZE) * GROUP_PAGE_SIZE
    page_groups = groups[offset:offset + GROUP_PAGE_SIZE]
    rows = [
        [InlineKeyboardButton(
            f"📁 {name} · {count} {'title' if count == 1 else 'titles'}",
            callback_data=f"v3mgs:{content_type}:{group_id}",
        )]
        for group_id, name, count in page_groups
    ]
    total_pages = max(1, (len(groups) + GROUP_PAGE_SIZE - 1) // GROUP_PAGE_SIZE)
    page = offset // GROUP_PAGE_SIZE
    nav = build_pagination_row(
        page,
        total_pages,
        f"v3mg:{content_type}:{offset - GROUP_PAGE_SIZE}",
        f"v3mg:{content_type}:{offset + GROUP_PAGE_SIZE}",
    )
    if nav:
        rows.append(nav)
    rows.extend([
        [InlineKeyboardButton(f"⬅️ Back to {content_type.title()} Groups", callback_data=f"v3groups:{content_type}")],
        [InlineKeyboardButton("🏠 Home", callback_data="hm:home")],
    ])
    await _edit_message_text_or_caption(
        message,
        f"⚙️ Manage {content_type.title()} Groups\n"
        f"{len(groups)} {'group' if len(groups) == 1 else 'groups'} · Page {page + 1}/{total_pages}\n"
        "Choose a group to rename or delete it.",
        reply_markup=InlineKeyboardMarkup(rows),
    )


async def _show_category_group_actions(
    message: Any, user_id: int, content_type: str, group_id: int
) -> None:
    groups = await asyncio.to_thread(list_groups, user_id, content_type)
    group = next((item for item in groups if item[0] == group_id), None)
    if group is None:
        await _show_manage_category_groups(message, user_id, content_type)
        return
    _group_id, name, count = group
    protected = name.casefold() == "general"
    rows = []
    if not protected:
        rows.extend([
            [InlineKeyboardButton("✏️ Rename Group", callback_data=f"v3mgr:{content_type}:{group_id}")],
            [InlineKeyboardButton("🗑 Delete Group", callback_data=f"v3mgd:{content_type}:{group_id}")],
        ])
    note = "\n\nThis is the protected General group." if protected else ""
    rows.extend([
        [InlineKeyboardButton(f"⬅️ Back to Manage {content_type.title()} Groups", callback_data=f"v3mg:{content_type}")],
        [InlineKeyboardButton("🏠 Home", callback_data="hm:home")],
    ])
    await _edit_message_text_or_caption(
        message,
        f"📁 {esc(name)}{note}\n{count} {'title' if count == 1 else 'titles'}\n"
        "Choose an action:",
        reply_markup=InlineKeyboardMarkup(rows),
    )


async def _show_library_group_picker(
    message: Any,
    user_id: int,
    content_type: str = "shows",
) -> None:
    """Show separate group choices while preserving the library content filter."""
    label = {
        "movie": "movies", "shows": "series and anime",
        "series": "series", "anime": "anime",
    }.get(content_type, "all items")
    if content_type == "all":
        keyboard = [
            [InlineKeyboardButton("🎬 Movie Groups", callback_data="v3groups:movie")],
            [
                InlineKeyboardButton("📺 Series Groups", callback_data="v3groups:series"),
                InlineKeyboardButton("🎌 Anime Groups", callback_data="v3groups:anime"),
            ],
            [InlineKeyboardButton("⬅️ My Lists", callback_data="hm:mylists")],
        ]
        await _edit_message_text_or_caption(
            message,
            "Choose which category's groups to manage:",
            reply_markup=InlineKeyboardMarkup(keyboard),
        )
        return

    if content_type == "shows":
        await _edit_message_text_or_caption(
            message,
            "Series and Anime have separate groups. Choose a category:",
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("📺 Series Groups", callback_data="v3groups:series")],
                [InlineKeyboardButton("🎌 Anime Groups", callback_data="v3groups:anime")],
                [InlineKeyboardButton("⬅️ My Lists", callback_data="hm:mylists")],
            ]),
        )
        return

    group_scope = content_type
    groups = await asyncio.to_thread(list_groups, user_id, group_scope)
    keyboard: list[list[InlineKeyboardButton]] = [[
        InlineKeyboardButton("📚 All titles", callback_data=f"lib:{content_type}:0:0")
    ]]
    group_row: list[InlineKeyboardButton] = []
    for group_id, name, count in groups:
        group_row.append(InlineKeyboardButton(
            f"📁 {name} ({count})",
            callback_data=f"lib:{content_type}:{group_id}:0",
        ))
        if len(group_row) == 2:
            keyboard.append(group_row)
            group_row = []
    if group_row:
        keyboard.append(group_row)
    if content_type in {"series", "anime"}:
        keyboard.append([
            InlineKeyboardButton("➕ Create Group", callback_data=f"v3ng:{content_type}"),
            InlineKeyboardButton("⚙️ Manage Groups", callback_data=f"v3mg:{content_type}"),
        ])
        keyboard.append([InlineKeyboardButton("▶️ Continue Watching", callback_data=f"v3continue:{content_type}:0")])
    keyboard.append([
        InlineKeyboardButton("⬅️ My Lists", callback_data="hm:mylists"),
        InlineKeyboardButton("🏠 Home", callback_data="hm:home"),
    ])
    instructions = (
        f"📁 {content_type.title()} Groups\n"
        f"{len(groups)} {'group' if len(groups) == 1 else 'groups'}\n"
        f"Choose a group to view your {label}."
    )
    await _edit_message_text_or_caption(message, instructions, reply_markup=InlineKeyboardMarkup(keyboard))

async def _show_tracked_show_actions(
    message: Any,
    user_id: int,
    tracked_show_id: int,
    content_type: str,
    group_id: int,
    offset: int,
) -> None:
    """Show the selected Series/Anime title's available management actions."""
    show = await asyncio.to_thread(get_tracked_show, user_id, tracked_show_id)
    if not show or show[3] != content_type or (group_id and show[1] != group_id):
        await _edit_message_text_or_caption(
            message,
            f"That {content_type} title is no longer in this watchlist.",
            reply_markup=InlineKeyboardMarkup([[
                InlineKeyboardButton(
                    f"⬅️ Back to {content_type.title()} Watchlist",
                    callback_data=f"lib:{content_type}:{group_id}:{offset}",
                )
            ]]),
        )
        return
    if len(show) >= 5:
        _remember_show_provider_key(user_id, tracked_show_id, show[2], show[4])
    title = str(show[5] or content_type.title())
    rows = [
        [InlineKeyboardButton(
            "📚 Seasons",
            callback_data=f"v3ep:{tracked_show_id}:{content_type}:{group_id}:{offset}",
        )],
        [
            InlineKeyboardButton(
                "⚙️ Status",
                callback_data=f"v3sm:{tracked_show_id}:{content_type}:{group_id}:{offset}",
            ),
            InlineKeyboardButton(
                "🗑 Remove",
                callback_data=f"v3rm:{tracked_show_id}:{content_type}:{group_id}:{offset}",
            ),
        ],
        [InlineKeyboardButton(
            "↔ Move Group",
            callback_data=f"v3move:{tracked_show_id}:{content_type}:{group_id}:{offset}",
        )],
        [InlineKeyboardButton(
            f"⬅️ Back to {content_type.title()} List",
            callback_data=f"lib:{content_type}:{group_id}:{offset}",
        )],
    ]
    await _edit_message_text_or_caption(
        message,
        f"{'📺' if content_type == 'series' else '🎌'} {esc(title)}\n\nManage this {content_type}:",
        reply_markup=InlineKeyboardMarkup(rows),
    )


async def _show_status_menu(
    message: Any,
    tracked_show_id: int,
    content_type: str,
    group_id: int,
    offset: int,
) -> None:
    """Show status choices only after the user opens a title's status menu."""
    rows = [
        [
            InlineKeyboardButton(
                "📌 Plan to Watch",
                callback_data=f"v3st:{tracked_show_id}:p:{content_type}:{group_id}:{offset}",
            ),
            InlineKeyboardButton(
                "▶️ Watching",
                callback_data=f"v3st:{tracked_show_id}:w:{content_type}:{group_id}:{offset}",
            ),
        ],
        [
            InlineKeyboardButton(
                "✅ Completed",
                callback_data=f"v3st:{tracked_show_id}:c:{content_type}:{group_id}:{offset}",
            ),
            InlineKeyboardButton(
                "⏸ On Hold",
                callback_data=f"v3st:{tracked_show_id}:h:{content_type}:{group_id}:{offset}",
            ),
        ],
        [
            InlineKeyboardButton(
                "🚫 Dropped",
                callback_data=f"v3st:{tracked_show_id}:d:{content_type}:{group_id}:{offset}",
            )
        ],
        [
            InlineKeyboardButton(
                "⬅️ Back",
                callback_data=(
                    f"v3item:{tracked_show_id}:{content_type}:{group_id}:{offset}"
                    if content_type in {"series", "anime"}
                    else f"lib:{content_type}:{group_id}:{offset}"
                ),
            )
        ],
    ]
    await _edit_message_text_or_caption(
        message,
        "Choose a tracking status:",
        reply_markup=InlineKeyboardMarkup(rows),
    )


async def shows_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user_id = update.effective_user.id
    group_name = " ".join(context.args or []).strip()
    if group_name:
        series_group = await asyncio.to_thread(find_group, user_id, group_name, "series")
        anime_group = await asyncio.to_thread(find_group, user_id, group_name, "anime")
        if series_group and anime_group:
            await update.effective_message.reply_text(
                f"'{group_name}' exists in both Series and Anime. Use My Library to choose the category."
            )
            return
        group = series_group or anime_group
        content_type = "series" if series_group else "anime"
        if not group:
            await update.effective_message.reply_text(
                f"Group '{group_name}' was not found in Series or Anime."
            )
            return
        loading = await update.effective_message.reply_text("📺 Loading shows...")
        await _show_library(
            loading, user_id, content_type, group[0], 0,
            session=context.application.bot_data.get("tmdb_session"),
        )
        return

    loading = await update.effective_message.reply_text("📺 Loading shows...")
    await _show_library(
        loading, user_id, "shows", 0, 0,
        session=context.application.bot_data.get("tmdb_session"),
    )


async def library_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Backward-compatible alias for /shows."""
    await shows_command(update, context)




async def _get_owned_show(user_id: int, tracked_show_id: int):
    def read():
        with get_connection() as conn:
            return conn.execute(
                "SELECT provider, external_id, content_type, total_episodes FROM tracked_shows WHERE user_id = %s AND id = %s",
                (user_id, tracked_show_id),
            ).fetchone()
    row = await asyncio.to_thread(read)
    if not row:
        return None
    _remember_show_provider_key(user_id, tracked_show_id, row[0], row[1])
    return str(row[0]), int(row[1]), str(row[2]), int(row[3]) if row[3] is not None else None


async def _show_season_page(
    message: Any,
    user_id: int,
    tracked_show_id: int,
    offset: int = 0,
    return_type: str = "series",
    return_group_id: int = 0,
    return_offset: int = 0,
    session: Any = None,
    *,
    refresh_totals: bool = True,
) -> None:
    """Render season-only progress; no individual episode controls."""
    show = await _get_owned_show(user_id, tracked_show_id)
    if not show:
        await _edit_message_text_or_caption(
            message,
            "This series/anime is no longer in your library.",
            reply_markup=_recovery_markup(),
        )
        return
    provider, external_id, content_type, total_episodes = show
    _remember_show_provider_key(user_id, tracked_show_id, provider, external_id)
    if content_type == "series":
        cached_seasons = _cache_get(_series_seasons_cache, _positive_int(external_id))
        if isinstance(cached_seasons, dict):
            title = str(cached_seasons.get("title") or "Series")
            seasons = list(cached_seasons.get("seasons") or [])
        else:
            try:
                details = await get_series_details(external_id, session)
            except Exception as exc:
                logger.warning(
                    "Series season fetch failed for tracked_show_id=%s (%s)",
                    tracked_show_id,
                    type(exc).__name__,
                )
                _store_metadata_failure("tmdb", external_id)
                await _edit_message_text_or_caption(
                    message,
                    "Season details are temporarily unavailable. Please try again.",
                    reply_markup=InlineKeyboardMarkup([[
                        InlineKeyboardButton(
                            f"⬅️ Back to {content_type.title()} Watchlist",
                            callback_data=f"lib:{return_type}:{return_group_id}:{return_offset}",
                        )
                    ]]),
                )
                return
            if isinstance(details, dict):
                _store_provider_metadata("tmdb", external_id, details)
            else:
                details = {}
            title = str(details.get("name") or "Series")
            seasons = _extract_series_seasons(details)
            if refresh_totals:
                fetched_episodes = _positive_int(details.get("number_of_episodes"))
                await asyncio.to_thread(
                    update_tracked_show_totals,
                    user_id,
                    tracked_show_id,
                    len(seasons),
                    fetched_episodes if fetched_episodes is not None else total_episodes,
                )
    else:
        saved_show = await asyncio.to_thread(get_tracked_show, user_id, tracked_show_id)
        title = str(saved_show[5] or "Anime") if saved_show else "Anime"
        # AniList supplies an overall episode count, not reliable season
        # boundaries. Represent it as one provider-defined season rather
        # than inventing season splits. For older saved entries with no
        # total, refresh the exact AniList record so Simkl/Tenrai can supply
        # an explicitly aired count for display without storing it as a
        # completed-series total.
        season_episode_count: int | str | None = total_episodes
        if total_episodes is None:
            meta = await _fetch_provider_metadata(
                "anilist",
                external_id,
                session=session,
                tracked_show_id=tracked_show_id,
            )
            if isinstance(meta, dict):
                candidate = _positive_int(meta.get("total_episodes"))
                if candidate is not None:
                    season_episode_count = candidate
                else:
                    aired = _positive_int(meta.get("aired_episodes"))
                    if aired is not None:
                        season_episode_count = f"~{aired}"
        seasons = [{
            "number": 1,
            "episodes": season_episode_count,
            "name": "Season 1",
        }]
        # Persist only AniList's actual total; an approximate aired count
        # must never become the saved final episode total.
        if refresh_totals:
            await asyncio.to_thread(
                update_tracked_show_totals,
                user_id,
                tracked_show_id,
                1 if total_episodes is not None else None,
                total_episodes,
            )

    watched = await asyncio.to_thread(list_watched_seasons, user_id, tracked_show_id)
    if watched is None:
        await _edit_message_text_or_caption(
            message,
            "This series/anime is no longer in your library.",
            reply_markup=_recovery_markup(),
        )
        return
    watched_set = set(watched)
    size = 6
    total = len(seasons)
    page = min(max(0, int(offset) // size), max(0, (total - 1) // size))
    start = page * size
    page_seasons = seasons[start:start + size]
    completed = sum(1 for item in seasons if item["number"] in watched_set)
    lines = [
        f"📺 {esc(title)}",
        f"Season progress: {completed}/{total} watched",
        *(
            ["Anime progress is tracked as one season.", ""]
            if content_type == "anime" else [""]
        ),
    ]
    buttons: list[list[InlineKeyboardButton]] = []
    for item in page_seasons:
        number = item["number"]
        done = number in watched_set
        buttons.append([InlineKeyboardButton(
            f"{'✅' if done else '⬜'} {item['name']} · {item['episodes'] if item['episodes'] is not None else '?'} eps"[:64],
            callback_data=(
                f"v3toggle:{tracked_show_id}:{number}:{start}:"
                f"{return_type}:{return_group_id}:{return_offset}:{'0' if done else '1'}"
            ),
        )])
    if not seasons:
        lines.append(
            "Season information is not available from the provider yet."
        )
    nav = []
    if start > 0:
        nav.append(InlineKeyboardButton(
            "⬅️ Previous",
            callback_data=(
                f"v3page:{tracked_show_id}:{start-size}:"
                f"{return_type}:{return_group_id}:{return_offset}"
            ),
        ))
    if start + size < total:
        nav.append(InlineKeyboardButton(
            "Next ➡️",
            callback_data=(
                f"v3page:{tracked_show_id}:{start+size}:"
                f"{return_type}:{return_group_id}:{return_offset}"
            ),
        ))
    if nav:
        buttons.append(nav)
    buttons.append([InlineKeyboardButton(
        f"⬅️ Back to {content_type.title()} Watchlist",
        callback_data=f"lib:{return_type}:{return_group_id}:{return_offset}",
    )])
    await _edit_message_text_or_caption(message, "\n".join(lines), reply_markup=InlineKeyboardMarkup(buttons))


async def history_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Show watched movies and shows, including items removed from the library."""
    loading = await update.effective_message.reply_text("📜 Loading your watched history...")
    await _show_history(loading, update.effective_user.id, 0)


async def _show_history(message: Any, user_id: int, offset: int = 0) -> None:
    page_size = 5
    requested_offset = max(0, offset)
    rows, total = await asyncio.to_thread(
        get_watched_history_page, user_id, page_size, requested_offset
    )
    total_pages = max(1, (total + page_size - 1) // page_size)
    page = min(requested_offset // page_size, total_pages - 1)
    page_offset = page * page_size
    if page_offset != requested_offset:
        rows, total = await asyncio.to_thread(
            get_watched_history_page, user_id, page_size, page_offset
        )

    lines = [
        "📜 Watched History",
        f"{total} {'title' if total == 1 else 'titles'} · Page {page + 1}/{total_pages}",
    ]
    if not rows:
        lines.append("You haven't watched anything yet.")
    for content_type, provider, external_id, title, year, watched_count, watched_at in rows:
        icon = "🎬" if content_type == "movie" else ("🎌" if content_type == "anime" else "📺")
        year_text = f" ({year})" if year else ""
        progress = "Watched" if content_type == "movie" else f"{watched_count} seasons"
        lines.append(f"{icon} {esc(title[:100])}{year_text} · {progress}")
    buttons: list[list[InlineKeyboardButton]] = []
    nav = build_pagination_row(
        page,
        total_pages,
        f"hist:{(page - 1) * page_size}",
        f"hist:{(page + 1) * page_size}",
    )
    if nav:
        buttons.append(nav)
    buttons.append([InlineKeyboardButton("🏠 Home", callback_data="hm:home")])
    await _edit_message_text_or_caption(message, "\n".join(lines), reply_markup=InlineKeyboardMarkup(buttons))

async def _show_continue_watching(
    message: Any, user_id: int, content_type: str, offset: int = 0
) -> None:
    """Show one category's currently watching titles with season progress."""
    if content_type not in {"series", "anime"}:
        await _edit_message_text_or_caption(
            message,
            "Choose Series or Anime to continue watching.",
            reply_markup=_recovery_markup(),
        )
        return
    page_size = LIBRARY_PAGE_SIZE
    rows, total = await asyncio.to_thread(
        get_library_page, user_id, None, content_type, page_size, offset, "watching"
    )
    total_pages = max(1, (total + page_size - 1) // page_size)
    page = min(max(0, offset // page_size), total_pages - 1)
    page_offset = page * page_size
    if page_offset != offset:
        rows, total = await asyncio.to_thread(
            get_library_page, user_id, None, content_type, page_size, page_offset, "watching"
        )
    icon = "📺" if content_type == "series" else "🎌"
    lines = [
        f"{icon} Continue Watching",
        f"{total} {'title' if total == 1 else 'titles'} · Page {page + 1}/{total_pages}",
    ]
    keyboard: list[list[InlineKeyboardButton]] = []
    if not rows:
        lines.append("No titles are currently marked as Watching.")
    for item_type, item_id, title, year, status, watched, total_seasons, total_eps, group_name, _group_id in rows:
        item_icon = "📺" if item_type == "series" else "🎌"
        year_text = f" ({year})" if year else ""
        progress = (
            f"{watched}/{total_seasons} seasons"
            if total_seasons is not None else f"{watched} seasons"
        )
        suffix = f" · {progress}"
        prefix = f"{item_icon} "
        available_title = max(8, 60 - len(prefix) - len(year_text) - len(suffix))
        compact_title = str(title)
        if len(compact_title) > available_title:
            compact_title = compact_title[:available_title - 1].rstrip() + "…"
        label = f"{prefix}{compact_title}{year_text}{suffix}"
        keyboard.append([InlineKeyboardButton(
            label,
            callback_data=f"v3ep:{item_id}:{item_type}:0:0",
        )])
    nav = build_pagination_row(
        page,
        total_pages,
        f"v3continue:{content_type}:{(page - 1) * page_size}",
        f"v3continue:{content_type}:{(page + 1) * page_size}",
    )
    if nav:
        keyboard.append(nav)
    keyboard.append([InlineKeyboardButton(f"⬅️ Back to {content_type.title()} Groups", callback_data=f"v3groups:{content_type}")])
    await _edit_message_text_or_caption(message, "\n".join(lines), reply_markup=InlineKeyboardMarkup(keyboard))


async def v3_callback_router(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
) -> None:
    query = update.callback_query
    if query is None:
        return
    if not is_valid_callback_data(query.data):
        await _safe_answer_query(query, "Invalid button. Please reopen the menu.", show_alert=True)
        return
    data = query.data.split(":")
    action = data[0]
    user_id = query.from_user.id
    message_id = getattr(getattr(query, "message", None), "message_id", None)
    inflight_key: tuple[Any, ...] = (
        (user_id, "msg", message_id)
        if isinstance(message_id, int)
        else (user_id, "data", query.data)
    )
    if inflight_key in _inflight_callbacks:
        await _safe_answer_query(query)
        return
    _inflight_callbacks.add(inflight_key)

    try:
        await _safe_answer_query(query)
        if action == "v3continue" and len(data) == 3:
            content_type = data[1]
            if content_type not in {"series", "anime"}:
                raise ValueError("Invalid continue-watching category")
            await _show_continue_watching(
                query.message, user_id, content_type,
                _callback_int(data[2], maximum=1_000_000),
            )
            return
        if action == "v3continue" and len(data) == 2:
            await _show_library_group_picker(query.message, user_id, "shows")
            return

        if action == "hist" and len(data) == 2:
            if data[1] == "home":
                await _edit_query_text_or_caption(
                    query,
                    "📜 Watched History",
                    reply_markup=_recovery_markup(),
                )
                return
            await _show_history(query.message, user_id, _callback_int(data[1], maximum=1_000_000))
            return

        if action == "v3retry" and len(data) == 2:
            token = data[1]
            state = _sessions(context).get(token)
            if not state or state.get("user_id") != user_id:
                await _edit_query_text_or_caption(
                    query,
                    "This search expired. Please search again.",
                    reply_markup=_recovery_markup(),
                )
                return
            content_type = state["content_type"]
            session = context.application.bot_data.get("tmdb_session")
            payload = await search_series(state["query"], session=session) if content_type == "series" else await search_anime(state["query"], session=session)
            results = payload.get("results") or []
            if not results:
                await _edit_query_text_or_caption(
                    query,
                    f"No {esc(content_type)} results found for: {esc(state['query'])}",
                    reply_markup=_recovery_markup(),
                )
                return
            state["results"] = results
            state["enriched_indices"] = set()
            state["offset"] = 0
            state["provider_page"] = int(payload.get("page") or 1)
            state["has_more"] = (
                bool(payload.get("has_next_page"))
                if content_type == "anime"
                else int(payload.get("page") or 1) < int(payload.get("total_pages") or 1)
            )
            await _render_search_results(query.message, context, state, token, 0)
            return

        if action == "v3sresults" and len(data) == 3:
            token = data[1]
            offset = _callback_int(data[2], maximum=1_000_000)
            state = _sessions(context).get(token)
            if not state or state.get("user_id") != user_id:
                await _edit_query_text_or_caption(
                    query,
                    "This search expired. Please search again.",
                    reply_markup=_recovery_markup(),
                )
                return
            if offset >= len(state.get("results") or []) and state.get("has_more"):
                next_page = int(state.get("provider_page") or 1) + 1
                session = context.application.bot_data.get("tmdb_session")
                payload = (
                    await search_series(state["query"], page=next_page, session=session)
                    if state["content_type"] == "series"
                    else await search_anime(state["query"], page=next_page, session=session)
                )
                new_results = payload.get("results") or []
                existing_ids = {
                    str(item.get("id")) for item in state["results"]
                    if isinstance(item, dict) and item.get("id") is not None
                }
                state["results"].extend(
                    item for item in new_results
                    if not isinstance(item, dict)
                    or item.get("id") is None
                    or str(item.get("id")) not in existing_ids
                )
                state["provider_page"] = int(payload.get("page") or next_page)
                state["has_more"] = (
                    bool(payload.get("has_next_page"))
                    if state["content_type"] == "anime"
                    else int(payload.get("page") or next_page) < int(payload.get("total_pages") or next_page)
                )
                if not new_results:
                    state["has_more"] = False
            callback_message = getattr(query, "message", None) or query
            await _render_search_results(callback_message, context, state, token, offset)
            return

        if action == "v3results" and len(data) == 2:
            token = data[1]
            state = _sessions(context).get(token)
            if not state or state.get("user_id") != user_id:
                await _edit_query_text_or_caption(
                    query,
                    "This search expired. Please search again.",
                    reply_markup=_recovery_markup(),
                )
                return
            callback_message = getattr(query, "message", None) or query
            await _render_search_results(
                callback_message, context, state, token, state.get("offset", 0),
                enrich=False,
            )
            return

        if action == "v3detail" and len(data) == 2:
            token = data[1]
            state = _sessions(context).get(token)
            if not state or state.get("user_id") != user_id or not state.get("selected"):
                await _edit_query_text_or_caption(
                    query,
                    "This selection expired. Please search again.",
                    reply_markup=_recovery_markup(),
                )
                return
            selected = state["selected"]
            plain_card = format_series(selected) if state["content_type"] == "series" else format_anime(selected)
            description = format_detail_card_html(plain_card)
            await _edit_query_text_or_caption(
                query,
                description,
                reply_markup=_show_add_keyboard(token),
                disable_web_page_preview=True,
            )
            return

        if action == "v3pick" and len(data) == 3:
            token, index = data[1], _callback_int(data[2], maximum=1_000_000)
            state = _sessions(context).get(token)
            if not state or state.get("user_id") != user_id:
                await _edit_query_text_or_caption(
                    query,
                    "This search expired. Please search again.",
                    reply_markup=_recovery_markup(),
                )
                return
            results = state["results"]
            if not 0 <= index < len(results):
                await _edit_query_text_or_caption(
                    query,
                    "This selection is no longer valid.",
                    reply_markup=_recovery_markup(),
                )
                return
            selected = results[index]
            state["selected_index"] = index
            state["selected"] = selected
            if state["content_type"] == "series":
                seasons = selected.get("number_of_seasons")
                has_seasons = (
                    not isinstance(seasons, bool)
                    and isinstance(seasons, (int, str))
                    and str(seasons).strip().isascii()
                    and str(seasons).strip().isdecimal()
                    and int(str(seasons).strip()) > 0
                )
                status = selected.get("status")
                has_status = isinstance(status, str) and bool(status.strip())
                genres = selected.get("genres")
                has_genres = isinstance(genres, list) and any(
                    isinstance(item, dict) and isinstance(item.get("name"), str) and item["name"].strip()
                    for item in genres
                )
                if not (has_seasons and has_status and has_genres):
                    try:
                        details = await get_series_details(
                            int(selected["id"]),
                            context.application.bot_data.get("tmdb_session"),
                        )
                        if isinstance(details, dict):
                            selected = {**selected, **details}
                    except Exception as exc:
                        logger.warning(
                            "Series details fetch failed for TMDb ID %s (%s); using search result data",
                            selected.get("id"),
                            type(exc).__name__,
                        )
                state["selected"] = selected
                _store_provider_metadata("tmdb", selected.get("id"), selected)
                description = format_detail_card_html(format_series(selected))
            else:
                _store_provider_metadata("anilist", selected.get("id"), selected)
                description = format_detail_card_html(format_anime(selected))
            poster_path = selected.get("poster_path") if state["content_type"] == "series" else None
            if poster_path:
                try:
                    await query.message.reply_photo(
                        photo=f"https://image.tmdb.org/t/p/w500{poster_path}",
                        caption=safe_caption(description),
                        parse_mode=ParseMode.HTML,
                        reply_markup=_show_add_keyboard(token),
                    )
                    await query.message.delete()
                except TelegramError:
                    await _edit_query_text_or_caption(
                        query,
                        description,
                        reply_markup=_show_add_keyboard(token),
                        disable_web_page_preview=True,
                    )
            else:
                await _edit_query_text_or_caption(
                    query,
                    description,
                    reply_markup=_show_add_keyboard(token),
                    disable_web_page_preview=True,
                )
            return

        if action == "v3save" and len(data) == 2:
            token = data[1]
            state = _sessions(context).get(token)
            if not state or state.get("user_id") != user_id or not state.get("selected"):
                await _edit_query_text_or_caption(
                    query,
                    "This selection expired. Please search again.",
                    reply_markup=_recovery_markup(),
                )
                return
            groups = await asyncio.to_thread(list_groups, user_id, state["content_type"])
            keyboard: list[list[InlineKeyboardButton]] = []
            group_row: list[InlineKeyboardButton] = []
            for group_id, name, count in groups:
                group_row.append(InlineKeyboardButton(
                    f"📁 {name} ({count})",
                    callback_data=f"v3grp:{token}:{group_id}",
                ))
                if len(group_row) == 2:
                    keyboard.append(group_row)
                    group_row = []
            if group_row:
                keyboard.append(group_row)
            keyboard.extend([
                [InlineKeyboardButton(
                    f"➕ Create New {state['content_type'].title()} Group",
                    callback_data=f"v3ngsave:{state['content_type']}:{token}",
                )],
                [
                    InlineKeyboardButton("⬅️ Back to Details", callback_data=f"v3detail:{token}"),
                    InlineKeyboardButton("🏠 Home", callback_data="hm:home"),
                ],
            ])
            await _edit_query_text_or_caption(
                query,
                "Choose a group for this title:",
                reply_markup=InlineKeyboardMarkup(keyboard),
            )
            return

        if action == "v3grp" and len(data) == 3:
            token, group_id = data[1], _callback_int(data[2])
            state = _sessions(context).get(token)
            if not state or state.get("user_id") != user_id or not state.get("selected"):
                await _edit_query_text_or_caption(
                    query,
                    "This selection expired. Please search again.",
                    reply_markup=_recovery_markup(),
                )
                return
            item = state["selected"]
            content_type = state["content_type"]
            if content_type == "series":
                title = str(item.get("name") or "Unknown")
                first_air = str(item.get("first_air_date") or "")
                year = int(first_air[:4]) if first_air[:4].isdigit() else None
                poster = item.get("poster_path")
                total_episodes = item.get("number_of_episodes")
                total_seasons = item.get("number_of_seasons")
                provider = "tmdb"
            else:
                title = anime_title(item)
                start_date = item.get("startDate") or {}
                year = start_date.get("year") if isinstance(start_date, dict) else None
                cover = item.get("coverImage") or {}
                poster = cover.get("large") if isinstance(cover, dict) else None
                total_episodes = item.get("episodes")
                # AniList provides total episodes but not consistent season
                # boundaries; the UI exposes this as one provider-defined season.
                total_seasons = 1
                provider = "anilist"
            result, existing_group = await asyncio.to_thread(
                add_tracked_show,
                user_id,
                group_id,
                provider,
                content_type,
                int(item.get("id") or 0),
                title,
                int(year) if year else None,
                poster,
                int(total_episodes) if total_episodes is not None else None,
                int(total_seasons) if total_seasons is not None else None,
            )
            if result == "added":
                group = await asyncio.to_thread(get_group, user_id, group_id, content_type)
                group_name = group[1] if group else "Selected group"
                await _edit_query_text_or_caption(
                    query,
                    f"✅ {esc(title)} added to {content_type.title()} Watchlist.\n"
                    f"Group: {esc(group_name)} · Status: Plan To Watch",
                    reply_markup=InlineKeyboardMarkup([
                        [InlineKeyboardButton(
                            f"📚 Open {content_type.title()} Watchlist",
                            callback_data=f"lib:{content_type}:{group_id}:0",
                        )],
                        [InlineKeyboardButton("🏠 Home", callback_data="hm:home")],
                    ]),
                )
            elif result == "exists":
                existing = (
                    await asyncio.to_thread(find_group, user_id, existing_group, content_type)
                    if existing_group else None
                )
                target_group_id = existing[0] if existing else 0
                button_label = "📂 Open existing group" if existing else f"📚 Open {content_type.title()} Watchlist"
                await _edit_query_text_or_caption(
                    query,
                    f"ℹ️ {esc(title)} is already saved in '{esc(existing_group or 'another group')}'.",
                    reply_markup=InlineKeyboardMarkup([
                        [InlineKeyboardButton(button_label, callback_data=f"lib:{content_type}:{target_group_id}:0")],
                        [InlineKeyboardButton("🏠 Home", callback_data="hm:home")],
                    ]),
                )
            else:
                await _edit_query_text_or_caption(
                    query,
                    "❌ Could not add this title. Check the group and try again.",
                    reply_markup=InlineKeyboardMarkup([
                        [
                            InlineKeyboardButton("⬅️ Back", callback_data=f"v3save:{token}"),
                            InlineKeyboardButton("🏠 Home", callback_data="hm:home"),
                        ]
                    ]),
                )
            return

        if action == "v3item" and len(data) == 5:
            tracked_show_id = _callback_int(data[1], minimum=1)
            content_type = data[2]
            group_id = _callback_int(data[3])
            offset = _callback_int(data[4], maximum=1_000_000)
            if content_type not in {"series", "anime"}:
                raise ValueError("Invalid show type")
            await _show_tracked_show_actions(
                query.message, user_id, tracked_show_id,
                content_type, group_id, offset,
            )
            return

        if action == "v3ep" and len(data) in {3, 5}:
            tracked_show_id = _callback_int(data[1], minimum=1)
            return_type = data[2] if len(data) == 5 else "series"
            return_group_id = _callback_int(data[3]) if len(data) == 5 else 0
            return_offset = _callback_int(data[4], maximum=1_000_000) if len(data) == 5 else 0
            if return_type not in {"all", "series", "anime"}:
                raise ValueError("Invalid return filter")
            await _show_season_page(
                query.message,
                user_id,
                tracked_show_id,
                0,
                return_type,
                return_group_id,
                return_offset,
                context.application.bot_data.get("tmdb_session"),
            )
            return

        if action == "v3page" and len(data) == 6:
            tracked_show_id = _callback_int(data[1], minimum=1)
            page_offset = _callback_int(data[2], maximum=1_000_000)
            return_type = data[3]
            return_group_id = _callback_int(data[4])
            return_offset = _callback_int(data[5], maximum=1_000_000)
            if return_type not in {"all", "series", "anime"}:
                raise ValueError("Invalid return filter")
            await _show_season_page(
                query.message,
                user_id,
                tracked_show_id,
                page_offset,
                return_type,
                return_group_id,
                return_offset,
                context.application.bot_data.get("tmdb_session"),
                refresh_totals=False,
            )
            return

        if action == "v3toggle" and len(data) in {7, 8}:
            tracked_show_id = _callback_int(data[1], minimum=1)
            season_number = _callback_int(data[2], maximum=999)
            page_offset = _callback_int(data[3], maximum=1_000_000)
            return_type = data[4]
            return_group_id = _callback_int(data[5])
            return_offset = _callback_int(data[6], maximum=1_000_000)
            if return_type not in {"all", "series", "anime"}:
                raise ValueError("Invalid return filter")
            if len(data) == 8:
                if data[7] not in {"0", "1"}:
                    raise ValueError("Invalid watched state")
                changed = await asyncio.to_thread(
                    set_season_watched, user_id, tracked_show_id, season_number, data[7] == "1"
                )
            else:
                changed = await asyncio.to_thread(
                    toggle_season_watched, user_id, tracked_show_id, season_number
                )
            if changed is None:
                await _edit_query_text_or_caption(
                    query,
                    "This series/anime is no longer in your library.",
                    reply_markup=_recovery_markup(),
                )
                return
            await _show_season_page(
                query.message,
                user_id,
                tracked_show_id,
                page_offset,
                return_type,
                return_group_id,
                return_offset,
                context.application.bot_data.get("tmdb_session"),
                refresh_totals=False,
            )
            return

        if action == "v3sm" and len(data) == 5:
            tracked_show_id = _callback_int(data[1], minimum=1)
            content_type = data[2]
            group_id = _callback_int(data[3])
            offset = _callback_int(data[4], maximum=1_000_000)
            if content_type not in {"all", "shows", "series", "anime"}:
                await _edit_query_text_or_caption(
                    query,
                    "Invalid list filter.",
                    reply_markup=_recovery_markup(),
                )
                return
            if not await _get_owned_show(user_id, tracked_show_id):
                await _edit_query_text_or_caption(
                    query,
                    "That series/anime is no longer in your library.",
                    reply_markup=_recovery_markup(),
                )
                return
            await _show_status_menu(
                query.message, tracked_show_id, content_type, group_id, offset
            )
            return

        if action == "v3st" and len(data) in {3, 6}:
            tracked_show_id = _callback_int(data[1], minimum=1)
            if len(data) == 3:
                # Compatibility with status buttons in older /library messages.
                status = data[2]
                changed = await asyncio.to_thread(
                    set_show_status, user_id, tracked_show_id, status
                )
                if changed:
                    await _edit_query_text_or_caption(
                        query,
                        f"✅ Tracking status updated to {esc(status.replace('_', ' ').title())}. Open /shows to refresh.",
                        reply_markup=_recovery_markup(),
                    )
                else:
                    await _edit_query_text_or_caption(
                        query,
                        "That series/anime is no longer in your library.",
                        reply_markup=_recovery_markup(),
                    )
                return

            status_codes = {
                "p": "plan_to_watch",
                "w": "watching",
                "c": "completed",
                "h": "on_hold",
                "d": "dropped",
            }
            status = status_codes.get(data[2])
            content_type = data[3]
            group_id = _callback_int(data[4])
            offset = _callback_int(data[5], maximum=1_000_000)
            if status is None or content_type not in {"all", "shows", "series", "anime"}:
                await _edit_query_text_or_caption(
                    query,
                    "Invalid status selection.",
                    reply_markup=_recovery_markup(),
                )
                return
            changed = await asyncio.to_thread(
                set_show_status, user_id, tracked_show_id, status
            )
            if changed:
                await _show_library(
                    query.message, user_id, content_type, group_id, offset,
                    session=context.application.bot_data.get("tmdb_session"),
                )
            else:
                await _edit_query_text_or_caption(
                    query,
                    "That series/anime is no longer in your library.",
                    reply_markup=_recovery_markup(),
                )
            return

        if action == "v3groups" and len(data) == 2:
            content_type = data[1]
            if content_type not in {"all", "movie", "shows", "series", "anime"}:
                content_type = "all"
            await _show_library_group_picker(query.message, user_id, content_type)
            return

        if action == "v3ngsave" and len(data) == 3:
            content_type, token = data[1], data[2]
            state = _sessions(context).get(token)
            if content_type not in {"series", "anime"} or not state or state.get("user_id") != user_id or not state.get("selected"):
                await _edit_query_text_or_caption(query, "This selection expired. Please search again.")
                return
            prompt = await query.message.reply_text(
                f"➕ Enter a name for your new {content_type} group:",
                reply_markup=ForceReply(selective=True),
            )
            context.user_data["pending_category_group_create"] = {
                "content_type": content_type,
                "token": token,
                "prompt_message_id": prompt.message_id,
            }
            return

        if action == "v3ng" and len(data) == 2:
            content_type = data[1]
            if content_type not in {"series", "anime"}:
                raise ValueError("Invalid group category")
            prompt = await query.message.reply_text(
                f"➕ Enter a name for your new {content_type} group:",
                reply_markup=ForceReply(selective=True),
            )
            context.user_data["pending_category_group_create"] = {
                "content_type": content_type,
                "prompt_message_id": prompt.message_id,
            }
            return

        if action == "v3mg" and len(data) in {2, 3}:
            content_type = data[1]
            offset = _callback_int(data[2], maximum=1_000_000) if len(data) == 3 else 0
            if content_type not in {"series", "anime"}:
                raise ValueError("Invalid group category")
            await _show_manage_category_groups(query.message, user_id, content_type, offset)
            return

        if action == "v3mgs" and len(data) == 3:
            content_type = data[1]
            group_id = _callback_int(data[2], minimum=1)
            if content_type not in {"series", "anime"}:
                raise ValueError("Invalid group category")
            await _show_category_group_actions(query.message, user_id, content_type, group_id)
            return

        if action == "v3mgr" and len(data) == 3:
            content_type = data[1]
            group_id = _callback_int(data[2], minimum=1)
            if content_type not in {"series", "anime"}:
                raise ValueError("Invalid group category")
            group = await asyncio.to_thread(get_group, user_id, group_id, content_type)
            if group is None or group[1].casefold() == "general":
                await _show_category_group_actions(query.message, user_id, content_type, group_id)
                return
            prompt = await query.message.reply_text(
                f"✏️ Enter a new name for the {content_type} group '{group[1]}':",
                reply_markup=ForceReply(selective=True),
            )
            context.user_data["pending_category_group_rename"] = {
                "group_id": group_id,
                "content_type": content_type,
                "prompt_message_id": prompt.message_id,
            }
            return

        if action == "v3mgd" and len(data) == 3:
            content_type = data[1]
            group_id = _callback_int(data[2], minimum=1)
            if content_type not in {"series", "anime"}:
                raise ValueError("Invalid group category")
            groups = await asyncio.to_thread(list_groups, user_id, content_type)
            group = next((item for item in groups if item[0] == group_id), None)
            if group is None:
                await _show_manage_category_groups(query.message, user_id, content_type)
                return
            if group[1].casefold() == "general":
                await _show_category_group_actions(query.message, user_id, content_type, group_id)
                return
            await _edit_query_text_or_caption(
                query,
                f"⚠️ DELETE {content_type.upper()} GROUP\n\n"
                f"Delete '{esc(group[1])}' and move its {group[2]} {'title' if group[2] == 1 else 'titles'} to General?\n\n"
                "Other categories, Favourites, and History remain unchanged.",
                reply_markup=InlineKeyboardMarkup([
                    [
                        InlineKeyboardButton("Yes, Delete Group", callback_data=f"v3mgc:{content_type}:{group_id}"),
                        InlineKeyboardButton("Cancel", callback_data=f"v3mgs:{content_type}:{group_id}"),
                    ]
                ]),
            )
            return

        if action == "v3mgc" and len(data) == 3:
            content_type = data[1]
            group_id = _callback_int(data[2], minimum=1)
            if content_type not in {"series", "anime"}:
                raise ValueError("Invalid group category")
            success, removed_count, name = await asyncio.to_thread(
                delete_group, user_id, group_id, content_type
            )
            if not success:
                await _edit_query_text_or_caption(
                    query,
                    "❌ The General group cannot be deleted."
                    if name and name.casefold() == "general"
                    else "❌ That group no longer exists.",
                    reply_markup=InlineKeyboardMarkup([
                        [
                            InlineKeyboardButton("⬅️ Back", callback_data=f"v3mg:{content_type}"),
                            InlineKeyboardButton("🏠 Home", callback_data="hm:home"),
                        ]
                    ]),
                )
                return
            await _edit_query_text_or_caption(
                query,
                f"✅ Deleted '{esc(name)}'. Moved {removed_count} {content_type} {'title' if removed_count == 1 else 'titles'} to General.\n\n"
                "Other categories, Favourites, and History remain unchanged.",
                reply_markup=InlineKeyboardMarkup([
                    [InlineKeyboardButton(f"Back to Manage {content_type.title()} Groups", callback_data=f"v3mg:{content_type}")],
                    [InlineKeyboardButton("🏠 Home", callback_data="hm:home")],
                ]),
            )
            return

        if action == "v3rm" and len(data) == 5:
            tracked_show_id = _callback_int(data[1], minimum=1)
            content_type = data[2]
            source_group = _callback_int(data[3])
            offset = _callback_int(data[4], maximum=1_000_000)
            if content_type not in {"series", "anime"}:
                raise ValueError("Invalid show type")
            show = await asyncio.to_thread(get_tracked_show, user_id, tracked_show_id)
            if not show or show[3] != content_type or (source_group and show[1] != source_group):
                await _edit_query_text_or_caption(
                    query,
                    "That series/anime is no longer in this watchlist.",
                    reply_markup=InlineKeyboardMarkup([
                        [InlineKeyboardButton(
                            f"⬅️ Back to {content_type.title()} Watchlist",
                            callback_data=f"lib:{content_type}:{source_group}:{offset}",
                        )],
                        [InlineKeyboardButton("🏠 Home", callback_data="hm:home")],
                    ]),
                )
                return
            group = await asyncio.to_thread(get_group, user_id, show[1], content_type)
            if group is None:
                await _edit_query_text_or_caption(
                    query,
                    "That group is no longer available. Open the watchlist again.",
                    reply_markup=InlineKeyboardMarkup([
                        [
                            InlineKeyboardButton("📚 My Library", callback_data="hm:mylists"),
                            InlineKeyboardButton("🏠 Home", callback_data="hm:home"),
                        ]
                    ]),
                )
                return
            label = "Series" if content_type == "series" else "Anime"
            await _edit_query_text_or_caption(
                query,
                f"🗑️ Remove {label}?\n\n"
                f"Are you sure you want to remove {esc(show[5])} from {esc(group[1])}?\n\n"
                f"This removes it from your {label} watchlist. Other categories, Favourites, and History remain unchanged.",
                reply_markup=InlineKeyboardMarkup([
                    [
                        InlineKeyboardButton(
                            "🗑️ Yes, Remove",
                            callback_data=f"v3rmc:{tracked_show_id}:{content_type}:{show[1]}:{source_group}:{offset}",
                        ),
                        InlineKeyboardButton(
                            "❌ Cancel",
                            callback_data=f"lib:{content_type}:{source_group}:{offset}",
                        ),
                    ],
                ]),
            )
            return

        if action == "v3rmc" and len(data) == 6:
            tracked_show_id = _callback_int(data[1], minimum=1)
            content_type = data[2]
            expected_group = _callback_int(data[3], minimum=1)
            source_group = _callback_int(data[4])
            offset = _callback_int(data[5], maximum=1_000_000)
            if content_type not in {"series", "anime"}:
                raise ValueError("Invalid show type")
            show = await asyncio.to_thread(get_tracked_show, user_id, tracked_show_id)
            if (
                not show or show[3] != content_type or show[1] != expected_group
                or (source_group and show[1] != source_group)
            ):
                await _edit_query_text_or_caption(
                    query,
                    "This title or group changed before removal. Nothing was removed.",
                    reply_markup=InlineKeyboardMarkup([
                        [InlineKeyboardButton(
                            f"⬅️ Back to {content_type.title()} Watchlist",
                            callback_data=f"lib:{content_type}:{source_group}:{offset}",
                        )],
                        [InlineKeyboardButton("🏠 Home", callback_data="hm:home")],
                    ]),
                )
                return
            group = await asyncio.to_thread(get_group, user_id, expected_group, content_type)
            if group is None:
                await _edit_query_text_or_caption(
                    query,
                    "That group is no longer available. Nothing was removed.",
                    reply_markup=InlineKeyboardMarkup([
                        [
                            InlineKeyboardButton(
                                f"⬅️ Back to {content_type.title()} Watchlist",
                                callback_data=f"lib:{content_type}:{source_group}:{offset}",
                            ),
                            InlineKeyboardButton("🏠 Home", callback_data="hm:home"),
                        ]
                    ]),
                )
                return
            removed = await asyncio.to_thread(remove_tracked_show, user_id, tracked_show_id)
            if not removed:
                await _edit_query_text_or_caption(
                    query,
                    "❌ Could not remove this title. Please reopen the watchlist.",
                    reply_markup=InlineKeyboardMarkup([
                        [
                            InlineKeyboardButton(
                                f"⬅️ Back to {content_type.title()} Watchlist",
                                callback_data=f"lib:{content_type}:{source_group}:{offset}",
                            ),
                            InlineKeyboardButton("🏠 Home", callback_data="hm:home"),
                        ]
                    ]),
                )
                return
            _show_id_to_provider_key.pop((user_id, tracked_show_id), None)
            label = "Series" if content_type == "series" else "Anime"
            back_label = "📺 Back to Series Watchlist" if content_type == "series" else "🎌 Back to Anime Watchlist"
            await _edit_query_text_or_caption(
                query,
                f"✅ {label} Removed Successfully\n\n"
                f"{esc(show[5])} has been removed from {esc(group[1])}. "
                "Other categories, Favourites, and History remain unchanged.",
                reply_markup=InlineKeyboardMarkup([
                    [InlineKeyboardButton(
                        back_label,
                        callback_data=f"lib:{content_type}:{source_group}:{offset}",
                    )],
                    [InlineKeyboardButton("🏠 Home", callback_data="hm:home")],
                ]),
            )
            return

        if action == "v3move" and len(data) == 5:
            tracked_show_id = _callback_int(data[1], minimum=1)
            content_type = data[2]
            source_group = _callback_int(data[3])
            offset = _callback_int(data[4], maximum=1_000_000)
            if content_type not in {"series", "anime"}:
                raise ValueError("Invalid show type")
            groups = await asyncio.to_thread(list_groups, user_id, content_type)
            choices = [
                [InlineKeyboardButton(f"📁 {name} ({count})", callback_data=f"v3moveto:{tracked_show_id}:{target}:{content_type}:{source_group}:{offset}")]
                for target, name, count in groups if target != source_group
            ]
            choices.append([InlineKeyboardButton("⬅️ Back", callback_data=f"v3item:{tracked_show_id}:{content_type}:{source_group}:{offset}")])
            await _edit_query_text_or_caption(
                query,
                f"Move this title to which {content_type.title()} group?",
                reply_markup=InlineKeyboardMarkup(choices),
            )
            return

        if action == "v3moveto" and len(data) == 6:
            tracked_show_id = _callback_int(data[1], minimum=1)
            target_group = _callback_int(data[2])
            content_type = data[3]
            source_group = _callback_int(data[4])
            offset = _callback_int(data[5], maximum=1_000_000)
            if content_type not in {"series", "anime"}:
                raise ValueError("Invalid show type")
            moved = await asyncio.to_thread(move_tracked_show, user_id, tracked_show_id, target_group)
            if not moved:
                await _edit_query_text_or_caption(
                    query,
                    "❌ Could not move this title. It may no longer be in your library.",
                    reply_markup=InlineKeyboardMarkup([
                        [
                            InlineKeyboardButton("⬅️ Back", callback_data=f"lib:{content_type}:{source_group}:{offset}"),
                            InlineKeyboardButton("🏠 Home", callback_data="hm:home"),
                        ]
                    ]),
                )
                return
            await _show_library(
                query.message, user_id, content_type, source_group, offset,
                session=context.application.bot_data.get("tmdb_session"),
            )
            return

        if action == "v3mw" and len(data) in {6, 7}:
            movie_id = _callback_int(data[1], minimum=1)
            movie_group_id = _callback_int(data[2])
            group_id = _callback_int(data[3])
            offset = _callback_int(data[4], maximum=1_000_000)
            content_type = data[5]
            if content_type not in {"all", "movie", "shows", "series", "anime"}:
                raise ValueError("Invalid list filter")
            if len(data) == 7:
                if data[6] not in {"0", "1"}:
                    raise ValueError("Invalid watched state")
                changed = await asyncio.to_thread(
                    set_movie_watched, user_id, movie_id, movie_group_id, data[6] == "1"
                )
            else:
                changed = await asyncio.to_thread(
                    toggle_watched, user_id, movie_id, movie_group_id
                )
            if changed is None:
                await _edit_query_text_or_caption(
                    query,
                    "That movie is no longer in your list.",
                    reply_markup=_recovery_markup(),
                )
                return
            await _show_library(
                query.message, user_id, content_type, group_id, offset,
                session=context.application.bot_data.get("tmdb_session"),
            )
            return

        if action == "lib" and len(data) == 4:
            content_type, group_id, offset = data[1], _callback_int(data[2]), _callback_int(data[3], maximum=1_000_000)
            if content_type not in {"all", "movie", "shows", "series", "anime"}:
                await _edit_query_text_or_caption(
                    query,
                    "Invalid list filter. Open My Lists and try again.",
                    reply_markup=_recovery_markup(),
                )
                return
            await _show_library(
                query.message, user_id, content_type, group_id, offset,
                session=context.application.bot_data.get("tmdb_session"),
            )
            return

        await _edit_query_text_or_caption(
            query,
            "This button is no longer valid. Please open /library.",
            reply_markup=_recovery_markup(),
        )
    except (ValueError, TypeError, IndexError):
        await _edit_query_text_or_caption(
            query,
            "This button is invalid or expired. Please try again.",
            reply_markup=_recovery_markup(),
        )
    except TelegramError as exc:
        if _is_not_modified_error(exc):
            return
        raise
    except Exception as exc:
        logger.error("V3 callback failed for action=%s (%s)", action, type(exc).__name__)
        try:
            await _edit_query_text_or_caption(
                query,
                "❌ Something went wrong. Please try again.",
                reply_markup=InlineKeyboardMarkup([
                    [InlineKeyboardButton("🏠 Home", callback_data="hm:home")]
                ]),
            )
        except TelegramError as edit_exc:
            if not _is_not_modified_error(edit_exc):
                logger.debug("V3 error message edit failed (%s)", type(edit_exc).__name__)
    finally:
        _inflight_callbacks.discard(inflight_key)
