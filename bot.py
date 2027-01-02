"""Telegram Movie Watchlist Bot (version 2).

Features in this release:
- Inline TMDb search results and a movie-details -> Add -> choose-group flow.
- User-owned watchlist groups, with a General group for legacy data.
- Inline watched/unwatched and confirmed-remove actions; no movie IDs required.
- Shared aiohttp session, asynchronous database calls, pagination and safe callbacks.
"""

from __future__ import annotations

import asyncio
from datetime import date
import logging
import os
import re
import secrets
from typing import Any

import aiohttp
from dotenv import load_dotenv
from telegram import ForceReply, InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.constants import ParseMode
from telegram.error import BadRequest, TelegramError
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from database import (
    add_movie,
    add_tracked_show,
    close_pool,
    create_group,
    delete_group,
    delete_movie_group,
    find_group,
    get_group,
    get_library_page,
    get_movie_title,
    get_movie_preference,
    get_user_settings,
    get_watched_history_page,
    set_notification_preference,
    get_favourites_page,
    set_movie_favourite,
    set_movie_reaction,
    get_watchlist_page,
    init_db,
    list_groups,
    remove_movie,
    move_movie,
    rename_group,
    toggle_watched,
    set_movie_watched,
)
from tmdb import discover_movies, format_movie, get_movie_details, get_movie_genres, get_random_popular_movie, search_movie
from ui_format import (
    NO_LINK_PREVIEW,
    TELEGRAM_MESSAGE_LIMIT,
    bold,
    build_hub_message,
    build_pagination_row,
    code,
    esc,
    format_detail_card_html,
    home_link_preview_options,
    pick_quip,
    safe_caption,
    safe_edit_message,
    safe_text,
)
from v3_handlers import anime_command, history_command, library_command, series_command, shows_command, v3_callback_router
from utils import validate_group_name
from telegram_security import is_valid_callback_data

load_dotenv()

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
# httpx logs Telegram API request URLs at INFO level. Telegram bot tokens are
# embedded in those URLs, so suppress request logging to prevent token leaks.
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)
logger = logging.getLogger(__name__)


def _callback_int(
    value: str,
    *,
    minimum: int = 0,
    maximum: int = 2_147_483_647,
) -> int:
    """Parse a bounded ASCII decimal from untrusted movie callback data."""
    if not value or not value.isascii() or not value.isdecimal():
        raise ValueError("Invalid callback number")
    parsed = int(value)
    if not minimum <= parsed <= maximum:
        raise ValueError("Callback number outside allowed range")
    return parsed


MAX_QUERY_LENGTH = 100
SEARCH_PAGE_SIZE = 5
WATCHLIST_PAGE_SIZE = 5
MAX_SEARCH_SESSIONS = 8
MAX_TELEGRAM_TEXT_LENGTH = 3900


# ---------------------------------------------------------------------------
# Common helpers
# ---------------------------------------------------------------------------



def _get_user_sessions(context: ContextTypes.DEFAULT_TYPE) -> dict[str, dict[str, Any]]:
    sessions = context.user_data.setdefault("search_sessions", {})
    # Defensively prune stale in-memory button sessions. Old messages then
    # receive a clear "search expired" message rather than acting on new data.
    while len(sessions) > MAX_SEARCH_SESSIONS:
        sessions.pop(next(iter(sessions)))
    return sessions


def _new_search_session(
    context: ContextTypes.DEFAULT_TYPE,
    query: str,
    payload: dict[str, Any],
) -> str:
    sessions = _get_user_sessions(context)
    token = secrets.token_urlsafe(6).rstrip("=")
    while token in sessions:
        token = secrets.token_urlsafe(6).rstrip("=")
    sessions[token] = {
        "query": query,
        "tmdb_page": int(payload.get("page") or 1),
        "total_pages": int(payload.get("total_pages") or 1),
        "total_results": int(payload.get("total_results") or 0),
        "results": payload.get("results") or [],
        "offset": 0,
        "selected_movie": None,
    }
    while len(sessions) > MAX_SEARCH_SESSIONS:
        sessions.pop(next(iter(sessions)))
    return token


def _get_search_session(
    context: ContextTypes.DEFAULT_TYPE, token: str
) -> dict[str, Any] | None:
    return _get_user_sessions(context).get(token)

def _get_discover_sessions(context: ContextTypes.DEFAULT_TYPE) -> dict[str, dict[str, Any]]:
    sessions = context.user_data.setdefault("discover_sessions", {})
    while len(sessions) > MAX_SEARCH_SESSIONS:
        sessions.pop(next(iter(sessions)))
    return sessions


def _new_discover_session(context: ContextTypes.DEFAULT_TYPE, category: str, payload: dict[str, Any]) -> str:
    sessions = _get_discover_sessions(context)
    token = secrets.token_urlsafe(6).rstrip("=")
    while token in sessions:
        token = secrets.token_urlsafe(6).rstrip("=")
    sessions[token] = {
        "category": category,
        "page": int(payload.get("page") or 1),
        "total_pages": int(payload.get("total_pages") or 1),
        "total_results": int(payload.get("total_results") or 0),
        "results": payload.get("results") or [],
    }
    while len(sessions) > MAX_SEARCH_SESSIONS:
        sessions.pop(next(iter(sessions)))
    return token


def _discover_keyboard(token: str, state: dict[str, Any]) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    for index, movie in enumerate(state["results"][:SEARCH_PAGE_SIZE]):
        rows.append([InlineKeyboardButton(_movie_label(movie), callback_data=f"dr:{token}:{index}")])
    nav: list[InlineKeyboardButton] = []
    if int(state["page"]) > 1:
        nav.append(InlineKeyboardButton("⬅️ Previous", callback_data=f"dp:{token}:p"))
    if int(state["page"]) < int(state["total_pages"]):
        nav.append(InlineKeyboardButton("Next ➡️", callback_data=f"dp:{token}:n"))
    if nav:
        rows.append(nav)
    rows.append([InlineKeyboardButton("⬅️ Discover menu", callback_data="hm:discover")])
    return InlineKeyboardMarkup(rows)


def _discover_text(state: dict[str, Any]) -> str:
    labels = {
        "popular": "Popular Movies",
        "top_rated": "Top Rated Movies",
        "upcoming": "Upcoming Movies",
        "now_playing": "Now Playing in India",
        "genre": f"{state.get('genre_name', 'Genre')} Movies",
        "year": f"Movies Released in {state.get('year', 'Selected Year')}",
        "runtime": f"Movies • {state.get('runtime_label', 'Runtime Filter')}",
    }
    heading = esc(labels.get(state["category"], "Discover Movies").upper())
    return (
        f"🧭 {heading}\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"Page {esc(state['page'])} of {esc(state['total_pages'])} • {esc(state['total_results'])} results\n\n"
        "Choose a movie to view its details."
    )

def _runtime_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("Under 90 minutes", callback_data="drun:0:90")],
        [InlineKeyboardButton("91–120 minutes", callback_data="drun:91:120")],
        [InlineKeyboardButton("Over 120 minutes", callback_data="drun:121:0")],
        [InlineKeyboardButton("⬅️ Discover menu", callback_data="hm:discover")],
    ])


def _year_keyboard() -> InlineKeyboardMarkup:
    current_year = date.today().year
    rows: list[list[InlineKeyboardButton]] = []
    years = list(range(current_year, current_year - 6, -1))
    for index in range(0, len(years), 2):
        rows.append([
            InlineKeyboardButton(str(year), callback_data=f"dyr:{year}")
            for year in years[index:index + 2]
        ])
    rows.append([InlineKeyboardButton("⬅️ Discover menu", callback_data="hm:discover")])
    return InlineKeyboardMarkup(rows)


def _genre_keyboard(genres: list[dict[str, Any]]) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    row: list[InlineKeyboardButton] = []
    for genre in genres:
        genre_id = int(genre.get("id") or 0)
        name = str(genre.get("name") or "").strip()
        if genre_id <= 0 or not name:
            continue
        row.append(InlineKeyboardButton(name[:40], callback_data=f"dgen:{genre_id}"))
        if len(row) == 2:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    rows.append([InlineKeyboardButton("⬅️ Discover menu", callback_data="hm:discover")])
    return InlineKeyboardMarkup(rows)




def _movie_details_keyboard(
    token: str,
    movie: dict[str, Any],
    preference: tuple[bool, str | None],
    surprise: bool = False,
) -> InlineKeyboardMarkup:
    is_favorite, reaction = preference
    rows = [
        [InlineKeyboardButton("📥 Add to Watchlist", callback_data=f"ad:{token}")],
        [
            InlineKeyboardButton(
                "⭐ Favourited" if is_favorite else "⭐ Favourite",
                callback_data=f"mf:{token}",
            ),
            InlineKeyboardButton("👍 Liked" if reaction == "like" else "👍 Like", callback_data=f"mr:like:{token}"),
            InlineKeyboardButton("👎 Disliked" if reaction == "dislike" else "👎 Dislike", callback_data=f"mr:dislike:{token}"),
        ],
    ]
    if surprise:
        rows.append([
            InlineKeyboardButton("🎲 Next Surprise", callback_data="dsurprise:n"),
            InlineKeyboardButton("⬅️ Discover", callback_data="hm:discover"),
        ])
    else:
        rows.append([
            InlineKeyboardButton("⬅️ Back", callback_data=f"sback:{token}"),
            InlineKeyboardButton("🏠 Home", callback_data="hm:home"),
        ])
    return InlineKeyboardMarkup(rows)


async def _show_favourites(
    message: Any,
    user_id: int,
    page: int = 0,
    edit: bool = True,
) -> None:
    page = max(0, int(page))
    rows, total = await asyncio.to_thread(
        get_favourites_page, user_id, WATCHLIST_PAGE_SIZE, page * WATCHLIST_PAGE_SIZE
    )
    total_pages = max(1, (total + WATCHLIST_PAGE_SIZE - 1) // WATCHLIST_PAGE_SIZE)
    if page >= total_pages:
        page = total_pages - 1
        rows, total = await asyncio.to_thread(
            get_favourites_page, user_id, WATCHLIST_PAGE_SIZE, page * WATCHLIST_PAGE_SIZE
        )
    lines = [
        "⭐ FAVOURITES",
        "━━━━━━━━━━━━━━━━━━",
        f"{total} {'movie' if total == 1 else 'movies'} · Page {page + 1}/{total_pages}",
    ]
    keyboard_rows: list[list[InlineKeyboardButton]] = []
    if not rows:
        lines.append("No favourites yet. Open a movie and tap ⭐ Favourite.")
    else:
        for movie_id, title, year in rows:
            year_text = f" ({year})" if year else ""
            label = f"🎬 {title}{year_text}"
            if len(label) > 60:
                label = label[:57] + "..."
            keyboard_rows.append([
                InlineKeyboardButton(label, callback_data=f"mfo:{movie_id}")
            ])
    nav = build_pagination_row(page, total_pages, f"mfav:{page - 1}", f"mfav:{page + 1}")
    if nav:
        keyboard_rows.append(nav)
    keyboard_rows.append([
        InlineKeyboardButton("⬅️ My Lists", callback_data="hm:mylists"),
        InlineKeyboardButton("🏠 Home", callback_data="hm:home"),
    ])
    text = "\n".join(lines)
    if edit:
        await _edit_text_or_caption(message, text, reply_markup=InlineKeyboardMarkup(keyboard_rows))
    else:
        await message.reply_text(
            safe_text(text),
            reply_markup=InlineKeyboardMarkup(keyboard_rows),
            parse_mode=ParseMode.HTML,
            link_preview_options=NO_LINK_PREVIEW,
        )


def _movie_label(movie: dict[str, Any]) -> str:
    title = str(movie.get("title") or "Untitled movie")
    date = str(movie.get("release_date") or "")
    year = date[:4] if date[:4].isdigit() else "Year unknown"
    label = f"{title} ({year})"
    return label if len(label) <= 60 else label[:57] + "..."


def _search_results_keyboard(
    token: str,
    session: dict[str, Any],
) -> InlineKeyboardMarkup:
    results = session["results"]
    offset = int(session["offset"])
    rows: list[list[InlineKeyboardButton]] = []

    for absolute_index, movie in enumerate(
        results[offset : offset + SEARCH_PAGE_SIZE], start=offset
    ):
        rows.append(
            [
                InlineKeyboardButton(
                    _movie_label(movie),
                    callback_data=f"sr:{token}:{absolute_index}",
                )
            ]
        )

    nav: list[InlineKeyboardButton] = []
    if offset > 0 or int(session["tmdb_page"]) > 1:
        nav.append(
            InlineKeyboardButton("⬅️ Previous", callback_data=f"sp:{token}:p")
        )
    has_more_in_page = offset + SEARCH_PAGE_SIZE < len(results)
    has_more_tmdb_pages = int(session["tmdb_page"]) < int(session["total_pages"])
    if has_more_in_page or has_more_tmdb_pages:
        nav.append(InlineKeyboardButton("Next ➡️", callback_data=f"sp:{token}:n"))
    if nav:
        rows.append(nav)
    return InlineKeyboardMarkup(rows)


def _search_results_text(session: dict[str, Any]) -> str:
    return f"🔎 {esc(session['query'])}\nSelect a movie:"


def _group_keyboard(
    groups: list[tuple[int, str, int]],
    prefix: str = "wg",
    back_callback: str = "hm:home",
) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    row: list[InlineKeyboardButton] = []
    for group_id, name, count in groups:
        row.append(InlineKeyboardButton(
            f"📁 {name} ({count})",
            callback_data=f"{prefix}:{group_id}:0",
        ))
        if len(row) == 2:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    if back_callback == "hm:home":
        rows.append([InlineKeyboardButton("🏠 Home", callback_data="hm:home")])
    else:
        rows.append([
            InlineKeyboardButton("⬅️ Back", callback_data=back_callback),
            InlineKeyboardButton("🏠 Home", callback_data="hm:home"),
        ])
    return InlineKeyboardMarkup(rows)


def _add_to_group_keyboard(
    token: str,
    groups: list[tuple[int, str, int]],
) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    row: list[InlineKeyboardButton] = []
    for group_id, name, count in groups:
        row.append(InlineKeyboardButton(
            f"📁 {name} ({count})",
            callback_data=f"ag:{token}:{group_id}",
        ))
        if len(row) == 2:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    rows.extend([
        [InlineKeyboardButton("➕ Create New Group", callback_data=f"agnew:{token}")],
        [
            InlineKeyboardButton("⬅️ Back", callback_data=f"sback:{token}"),
            InlineKeyboardButton("🏠 Home", callback_data="hm:home"),
        ],
    ])
    return InlineKeyboardMarkup(rows)


async def _send_movie_details(
    message: Any,
    movie: dict[str, Any],
    token: str,
    session: aiohttp.ClientSession | None = None,
    user_id: int | None = None,
    surprise: bool = False,
) -> Any:
    movie_id = int(movie.get("id") or 0)
    if movie_id > 0:
        try:
            details = await get_movie_details(movie_id, session=session)
            if isinstance(details, dict):
                movie = {**movie, **details}
        except Exception:
            logger.warning("Could not load extended TMDb details for movie %s", movie_id, exc_info=True)
    text = format_detail_card_html(format_movie(movie))
    user_id = int(user_id or 0)
    preference = await asyncio.to_thread(get_movie_preference, user_id, movie_id) if user_id and movie_id > 0 else (False, None)
    keyboard = _movie_details_keyboard(token, movie, preference, surprise=surprise)
    poster_path = movie.get("poster_path")

    if poster_path:
        poster_url = f"https://image.tmdb.org/t/p/w500{poster_path}"
        # Keep the 2:3 TMDb poster and truncate HTML safely within Telegram's caption limit.
        try:
            return await message.reply_photo(
                photo=poster_url,
                caption=safe_caption(text),
                parse_mode=ParseMode.HTML,
                reply_markup=keyboard,
            )
        except TelegramError:
            logger.info("Poster could not be sent; falling back to text.")

    return await message.reply_text(
        safe_text(text),
        parse_mode=ParseMode.HTML,
        reply_markup=keyboard,
        link_preview_options=NO_LINK_PREVIEW,
    )


async def _edit_text_or_caption(
    message: Any,
    text: str,
    reply_markup: InlineKeyboardMarkup | None = None,
    *,
    link_preview_options: Any = NO_LINK_PREVIEW,
) -> Any:
    """Edit either a photo caption or a text message using safe Telegram HTML."""
    return await safe_edit_message(
        message,
        text,
        reply_markup=reply_markup,
        parse_mode=ParseMode.HTML,
        link_preview_options=link_preview_options,
    )


_HOME_QUIPS = (
    "Tip: Movies track watched status; Series and Anime track by season.",
    "One good pick beats an hour of scrolling.",
    "Tip: Open Discover when you want a fresh recommendation.",
    "Your next weekend watch might already be saved.",
)
_LIBRARY_QUIPS = (
    "Tip: Movies, Series, and Anime each keep their own separate groups.",
    "Favourites and Watched History stay saved even if you remove a title from a group.",
)
_DISCOVER_QUIPS = (
    "Tip: Upcoming and Now Playing default to India (IN) releases.",
    "Feeling indecisive? Surprise Me picks a popular movie in one tap.",
)
_SEARCH_QUIPS = (
    "Tip: Type a command followed by the title you want to add.",
    "Movies use TMDb, Series use TMDb TV, and Anime use AniList.",
)


def _recovery_markup(*rows: list[InlineKeyboardButton]) -> InlineKeyboardMarkup:
    if rows:
        return InlineKeyboardMarkup([list(row) for row in rows])
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🏠 Home", callback_data="hm:home")]
    ])


def _home_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("🔎 Search", callback_data="hm:search"),
            InlineKeyboardButton("🧭 Discover", callback_data="hm:discover"),
        ],
        [InlineKeyboardButton("📚 My Library", callback_data="hm:mylists")],
        [InlineKeyboardButton("⚙️ Settings", callback_data="hm:settings")],
    ])


def _load_library_snapshot(user_id: int, *, include_up_next: bool = False) -> dict[str, Any] | None:
    """Fetch live counts (and optional Up Next items) without failing hub rendering."""
    try:
        _m_rows, movies = get_library_page(user_id, None, "movie", 1, 0)
        _s_rows, series = get_library_page(user_id, None, "series", 1, 0)
        _a_rows, anime = get_library_page(user_id, None, "anime", 1, 0)
        _f_rows, favourites = get_favourites_page(user_id, 1, 0)
        _h_rows, history = get_watched_history_page(user_id, 1, 0)
        up_next: list[str] = []
        if include_up_next:
            watching_rows, _w_total = get_library_page(user_id, None, "shows", 3, 0, "watching")
            for row in watching_rows:
                item_type, _item_id, title, year, _status, watched, total_seasons = row[:7]
                icon = "📺" if item_type == "series" else "🎌"
                progress = (
                    f"{watched}/{total_seasons} seasons"
                    if total_seasons is not None
                    else f"{watched} seasons"
                )
                up_next.append(f"• {icon} {esc(title)} ({esc(progress)})")
            if not up_next:
                movie_rows, _u_total = get_library_page(user_id, None, "movie", 2, 0, "unwatched")
                for row in movie_rows:
                    _item_type, _item_id, title, year = row[:4]
                    year_text = f" ({esc(year)})" if year else ""
                    up_next.append(f"• 🎬 {esc(title)}{year_text}")
        return {
            "movies": int(movies),
            "series": int(series),
            "anime": int(anime),
            "favourites": int(favourites),
            "history": int(history),
            "up_next": up_next,
        }
    except Exception as exc:
        logger.warning("Could not load live hub counts (%s)", type(exc).__name__)
        return None


async def _build_home_view(user_id: int | None) -> tuple[str, InlineKeyboardMarkup, Any]:
    """Shared Home dashboard builder for /start and hm:home."""
    snapshot = await asyncio.to_thread(_load_library_snapshot, user_id, include_up_next=True) if user_id else None
    if snapshot is None:
        body = [
            "Live library stats are temporarily unavailable.",
            "You can still use Search, Discover, or My Library below.",
        ]
        seed = "home:unavailable"
    else:
        total_saved = snapshot["movies"] + snapshot["series"] + snapshot["anime"]
        if total_saved == 0 and snapshot["favourites"] == 0 and snapshot["history"] == 0:
            body = [
                "Your watchlist is empty.",
                "Use Search to save a title, or tap Discover to find something new.",
            ]
            seed = "home:empty"
        else:
            body = [
                (
                    f"📊 Movies: {bold(snapshot['movies'])} · "
                    f"Series: {bold(snapshot['series'])} · "
                    f"Anime: {bold(snapshot['anime'])}"
                ),
                (
                    f"⭐ Favourites: {bold(snapshot['favourites'])} · "
                    f"📜 History: {bold(snapshot['history'])}"
                ),
                "",
                f"▶️ {bold('Up Next')}",
            ]
            if snapshot["up_next"]:
                body.extend(snapshot["up_next"])
            else:
                body.append("You're all caught up. Open Discover for something new.")
            seed = (
                f"home:{snapshot['movies']}:{snapshot['series']}:{snapshot['anime']}:"
                f"{snapshot['favourites']}:{snapshot['history']}:{len(snapshot['up_next'])}"
            )
    text = build_hub_message(
        "🎬",
        "WATCHLIST",
        "Find something. Save it. Keep track.",
        body,
        pick_quip(_HOME_QUIPS, seed),
    )
    return text, _home_keyboard(), home_link_preview_options()


async def _build_library_hub_text(user_id: int) -> str:
    snapshot = await asyncio.to_thread(_load_library_snapshot, user_id, include_up_next=False)
    if snapshot is None:
        body = ["Choose a collection to browse."]
        seed = "library:unavailable"
    else:
        body = [
            (
                f"🎬 Movies: {bold(snapshot['movies'])} · "
                f"📺 Series: {bold(snapshot['series'])} · "
                f"🎌 Anime: {bold(snapshot['anime'])}"
            ),
            (
                f"⭐ Favourites: {bold(snapshot['favourites'])} · "
                f"📜 History: {bold(snapshot['history'])}"
            ),
        ]
        seed = f"library:{snapshot['movies']}:{snapshot['series']}:{snapshot['anime']}"
    return build_hub_message(
        "📚",
        "MY LIBRARY",
        "Your saved titles, all in one place.",
        body,
        pick_quip(_LIBRARY_QUIPS, seed),
    )


def _build_discover_hub_text() -> str:
    body = [
        "Browse Popular, Top Rated, Upcoming, or Now Playing (India).",
        "Narrow by genre, year, or runtime — or tap Surprise Me.",
    ]
    return build_hub_message(
        "🧭",
        "DISCOVER MOVIES",
        "Explore curated movie lists.",
        body,
        pick_quip(_DISCOVER_QUIPS, "discover:main"),
    )


def _build_search_hub_text(context: ContextTypes.DEFAULT_TYPE | None) -> str:
    body = [
        f"🎬 {code('/search Interstellar')}",
        f"📺 {code('/series Breaking Bad')}",
        f"🎌 {code('/anime Naruto')}",
    ]
    user_data = getattr(context, "user_data", None) if context is not None else None
    seed = "search:default"
    if isinstance(user_data, dict):
        movie_sessions = user_data.get("search_sessions") or {}
        v3_sessions = user_data.get("v3_search_sessions") or {}
        recent_state = None
        if isinstance(movie_sessions, dict) and movie_sessions:
            recent_state = list(movie_sessions.values())[-1]
        elif isinstance(v3_sessions, dict) and v3_sessions:
            recent_state = list(v3_sessions.values())[-1]
        if isinstance(recent_state, dict) and recent_state.get("query"):
            query = str(recent_state["query"]).strip()
            results = recent_state.get("results")
            count = len(results) if isinstance(results, list) else 0
            raw_total = recent_state.get("total_results")
            try:
                total = count if isinstance(raw_total, bool) else (int(raw_total) if raw_total else count)
            except (TypeError, ValueError):
                total = count
            if total < 0:
                total = count
            body.extend([
                "",
                f"Recent search: {bold(query)} ({esc(total)} {'result' if total == 1 else 'results'})",
            ])
            seed = f"search:{query}:{total}"
    return build_hub_message(
        "🔎",
        "SEARCH TITLES",
        "Find a movie or show by typing its name.",
        body,
        pick_quip(_SEARCH_QUIPS, seed),
    )


async def _show_notifications_screen(message: Any, user_id: int) -> None:
    settings = await asyncio.to_thread(get_user_settings, user_id)
    movie_enabled = settings["movie_reminders_enabled"]
    updates_enabled = settings["bot_updates_enabled"]
    await _edit_text_or_caption(
        message,
        "🔔 NOTIFICATIONS\n"
        "━━━━━━━━━━━━━━━━━━\n"
        "Manage each notification preference independently.\n\n"
        f"🎬 Movie Reminders: {'ON' if movie_enabled else 'OFF'}\n"
        f"📣 General Bot Updates: {'ON' if updates_enabled else 'OFF'}\n\n"
        "TV-series and Anime reminders are postponed.\n"
        "Your preferences are saved separately; notification delivery services are not active yet.",
        InlineKeyboardMarkup([
            [InlineKeyboardButton(
                f"{'🔕 Turn Off' if movie_enabled else '🔔 Turn On'} Movie Reminders",
                callback_data=f"sett:movie:{0 if movie_enabled else 1}",
            )],
            [InlineKeyboardButton(
                f"{'🔕 Turn Off' if updates_enabled else '🔔 Turn On'} General Bot Updates",
                callback_data=f"sett:updates:{0 if updates_enabled else 1}",
            )],
            [
                InlineKeyboardButton("⬅️ Settings", callback_data="hm:settings"),
                InlineKeyboardButton("🏠 Home", callback_data="hm:home"),
            ],
        ]),
    )


async def _show_group_menu(
    message: Any,
    user_id: int,
    edit: bool = False,
    intro: str = "📚 Choose a watchlist group:",
    back_callback: str = "hm:home",
) -> None:
    groups = await asyncio.to_thread(list_groups, user_id)
    markup = _group_keyboard(groups, back_callback=back_callback)
    keyboard_rows = [list(row) for row in markup.inline_keyboard]
    keyboard_rows.insert(
        max(0, len(keyboard_rows) - 1),
        [
            InlineKeyboardButton("➕ Create Group", callback_data="ng"),
            InlineKeyboardButton("⚙️ Manage Groups", callback_data="mg"),
        ],
    )
    markup = InlineKeyboardMarkup(keyboard_rows)
    help_text = esc(intro) + "\nSelect a group to open its watchlist."
    if edit:
        await _edit_text_or_caption(message, help_text, reply_markup=markup)
    else:
        await message.reply_text(
            safe_text(help_text),
            reply_markup=markup,
            parse_mode=ParseMode.HTML,
            link_preview_options=NO_LINK_PREVIEW,
        )



async def _show_manage_movie_groups(message: Any, user_id: int) -> None:
    groups = await asyncio.to_thread(list_groups, user_id, "movie")
    rows: list[list[InlineKeyboardButton]] = []
    group_row: list[InlineKeyboardButton] = []
    for group_id, name, count in groups:
        group_row.append(InlineKeyboardButton(
            f"📁 {name} · {count} {'movie' if count == 1 else 'movies'}",
            callback_data=f"mgs:{group_id}",
        ))
        if len(group_row) == 2:
            rows.append(group_row)
            group_row = []
    if group_row:
        rows.append(group_row)
    rows.append([
        InlineKeyboardButton("⬅️ Back", callback_data="hm:moviegroups"),
        InlineKeyboardButton("🏠 Home", callback_data="hm:home"),
    ])
    await _edit_text_or_caption(
        message,
        "⚙️ MANAGE MOVIE GROUPS\n"
        "━━━━━━━━━━━━━━━━━━\n"
        "Select a group to rename or delete it.",
        reply_markup=InlineKeyboardMarkup(rows),
    )


async def _show_movie_group_actions(message: Any, user_id: int, group_id: int) -> None:
    groups = await asyncio.to_thread(list_groups, user_id, "movie")
    group = next((item for item in groups if item[0] == group_id), None)
    if group is None:
        await _show_manage_movie_groups(message, user_id)
        return
    _group_id, name, count = group
    protected = name.casefold() == "general"
    rows = []
    if not protected:
        rows.extend([
            [InlineKeyboardButton("✏️ Rename Group", callback_data=f"mgr:{group_id}")],
            [InlineKeyboardButton("🗑 Delete Group", callback_data=f"mgd:{group_id}")],
        ])
    rows.append([
        InlineKeyboardButton("⬅️ Back", callback_data="mg"),
        InlineKeyboardButton("🏠 Home", callback_data="hm:home"),
    ])
    protected_note = "\n\nThis is the protected General group." if protected else ""
    await _edit_text_or_caption(
        message,
        f"📁 {esc(name)}{protected_note}\n\nMovies: {count}\n\nChoose a group action:",
        reply_markup=InlineKeyboardMarkup(rows),
    )


async def movie_group_rename_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.effective_message is None or update.effective_user is None:
        return
    reply = update.effective_message.reply_to_message
    if not reply:
        return
    pending_key = None
    pending = None
    for key in (
        "pending_movie_group_rename",
        "pending_movie_group_create",
        "pending_category_group_rename",
        "pending_category_group_create",
    ):
        candidate = context.user_data.get(key)
        if candidate and reply.message_id == candidate.get("prompt_message_id"):
            pending_key, pending = key, candidate
            break
    if not pending:
        return
    context.user_data.pop(pending_key, None)
    group_type = str(pending.get("content_type") or "movie")
    try:
        new_name = validate_group_name(update.effective_message.text or "")
    except ValueError as exc:
        await update.effective_message.reply_text(
            f"{exc}\nPlease select Rename Group again to retry."
        )
        return
    if pending_key == "pending_movie_group_create":
        token = str(pending.get("token") or "")
        state = _get_search_session(context, token) if token else None
        movie = state.get("selected_movie") if state else None
        created = await asyncio.to_thread(
            create_group, update.effective_user.id, new_name, "movie"
        )
        if not created:
            await update.effective_message.reply_text(
                f"ℹ️ A Movie group named '{new_name}' already exists. Reopen Add to Watchlist to choose it."
            )
            return
        group_id, group_name = created
        if not token:
            await update.effective_message.reply_text(
                f"✅ Created Movie group '{group_name}'.",
                reply_markup=InlineKeyboardMarkup([
                    [InlineKeyboardButton("Back to Movie Groups", callback_data="hm:moviegroups")],
                    [InlineKeyboardButton("🏠 Home", callback_data="hm:home")],
                ]),
            )
            return
        if not movie:
            await asyncio.to_thread(delete_group, update.effective_user.id, group_id, "movie")
            await update.effective_message.reply_text(
                "⌛ This movie selection expired. Please search again."
            )
            return
        movie_id = int(movie.get("id") or 0)
        release_date = str(movie.get("release_date") or "")
        release_year = int(release_date[:4]) if release_date[:4].isdigit() else None
        status, existing_group = await asyncio.to_thread(
            add_movie,
            update.effective_user.id,
            movie_id,
            str(movie.get("title") or "Unknown"),
            release_year,
            movie.get("poster_path"),
            group_id,
        )
        if status != "added":
            await asyncio.to_thread(delete_group, update.effective_user.id, group_id, "movie")
            await update.effective_message.reply_text(
                f"ℹ️ This movie could not be added to '{group_name}'. "
                f"It may already be saved in '{existing_group or 'another group'}'."
            )
            return
        await update.effective_message.reply_text(
            f"✅ {str(movie.get('title') or 'Movie')} added to '{group_name}'.",
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("📂 Open Movie Group", callback_data=f"wg:{group_id}:0")],
                [InlineKeyboardButton("🏠 Home", callback_data="hm:home")],
            ]),
        )
        return

    if pending_key == "pending_category_group_create":
        created = await asyncio.to_thread(
            create_group, update.effective_user.id, new_name, group_type
        )
        token = str(pending.get("token") or "")
        state = context.user_data.get("v3_search_sessions", {}).get(token) if token else None
        item = state.get("selected") if state and state.get("user_id") == update.effective_user.id else None
        if not created:
            markup = InlineKeyboardMarkup([
                [InlineKeyboardButton(
                    "⬅️ Back to Group Selection",
                    callback_data=f"v3save:{token}",
                )],
                [InlineKeyboardButton("🏠 Home", callback_data="hm:home")],
            ]) if item else InlineKeyboardMarkup([
                [InlineKeyboardButton(f"Back to {group_type.title()} Groups", callback_data=f"v3groups:{group_type}")],
                [InlineKeyboardButton("🏠 Home", callback_data="hm:home")],
            ])
            await update.effective_message.reply_text(
                f"ℹ️ A {group_type} group named '{new_name}' already exists.",
                reply_markup=markup,
            )
            return
        group_id, group_name = created
        if item:
            if group_type == "series":
                title = str(item.get("name") or "Unknown")
                release_date = str(item.get("first_air_date") or "")
                year = int(release_date[:4]) if release_date[:4].isdigit() else None
                total_episodes = item.get("number_of_episodes")
                total_seasons = item.get("number_of_seasons")
                poster = item.get("poster_path")
                provider = "tmdb"
            else:
                anime_titles = item.get("title") or {}
                title = str(anime_titles.get("english") or anime_titles.get("romaji") or "Unknown")
                start_date = item.get("startDate") or {}
                year = start_date.get("year") if isinstance(start_date, dict) else None
                total_episodes = item.get("episodes")
                total_seasons = 1 if total_episodes is not None else None
                cover = item.get("coverImage") or {}
                poster = cover.get("large") if isinstance(cover, dict) else None
                provider = "anilist"
            result, existing_group = await asyncio.to_thread(
                add_tracked_show,
                update.effective_user.id,
                group_id,
                provider,
                group_type,
                int(item.get("id") or 0),
                title,
                int(year) if year else None,
                poster,
                int(total_episodes) if total_episodes is not None else None,
                int(total_seasons) if total_seasons is not None else None,
            )
            if result != "added":
                await asyncio.to_thread(delete_group, update.effective_user.id, group_id, group_type)
                await update.effective_message.reply_text(
                    f"❌ {title} could not be added to '{group_name}'. "
                    f"It may already be saved in '{existing_group or 'another group'}'."
                )
                return
            await update.effective_message.reply_text(
                f"✅ {title} added to {group_type.title()} → '{group_name}'.",
                reply_markup=InlineKeyboardMarkup([
                    [InlineKeyboardButton(f"📂 Open {group_type.title()} Group", callback_data=f"lib:{group_type}:{group_id}:0")],
                    [InlineKeyboardButton("🏠 Home", callback_data="hm:home")],
                ]),
            )
            return
        await update.effective_message.reply_text(
            f"✅ Created {group_type.title()} group '{group_name}'.",
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton(f"Back to {group_type.title()} Groups", callback_data=f"v3groups:{group_type}")],
                [InlineKeyboardButton("🏠 Home", callback_data="hm:home")],
            ]),
        )
        return
    group_id = int(pending["group_id"])
    result = await asyncio.to_thread(
        rename_group, update.effective_user.id, group_id, new_name, group_type
    )
    label = "Movie" if group_type == "movie" else group_type.title()
    messages = {
        "renamed": f"✅ {label} group renamed to '{new_name}'.",
        "duplicate": f"ℹ️ A {group_type} group named '{new_name}' already exists.",
        "protected": "❌ The General group cannot be renamed.",
        "missing": f"❌ That {group_type} group no longer exists.",
    }
    await update.effective_message.reply_text(
        messages.get(result, f"❌ Could not rename that {group_type} group.")
    )


async def _show_watchlist(
    message: Any,
    user_id: int,
    group_id: int,
    page: int = 0,
    edit: bool = False,
) -> None:
    page = max(0, int(page))
    data = await asyncio.to_thread(
        get_watchlist_page,
        user_id,
        group_id,
        WATCHLIST_PAGE_SIZE,
        page * WATCHLIST_PAGE_SIZE,
    )
    if data is None:
        text = "❌ This watchlist group is unavailable. Use /groups to see your groups."
        if edit:
            await _edit_text_or_caption(message, text)
        else:
            await message.reply_text(text)
        return

    group_name, movies, total = data
    total_pages = max(1, (total + WATCHLIST_PAGE_SIZE - 1) // WATCHLIST_PAGE_SIZE)
    if page >= total_pages:
        page = total_pages - 1
        data = await asyncio.to_thread(
            get_watchlist_page,
            user_id,
            group_id,
            WATCHLIST_PAGE_SIZE,
            page * WATCHLIST_PAGE_SIZE,
        )
        if data is None:
            return
        group_name, movies, total = data

    text_lines = [
        "🎬 MOVIES",
        "━━━━━━━━━━━━━━━━━━",
        f"{total} {'movie' if total == 1 else 'movies'} · {esc(group_name)} · Page {page + 1}/{total_pages}",
    ]
    keyboard_rows: list[list[InlineKeyboardButton]] = []

    if not movies:
        text_lines.extend([
            "",
            "🍿 This Group Is Empty.",
            "Use /search to find a movie and add it here.",
        ])
    else:
        for movie_id, title, year, watched in movies:
            year_text = f" ({year})" if year else ""
            status = "✅ Watched" if watched else "🍿 Unwatched"

            label = f"🎬 {title}{year_text} · {status}"
            if len(label) > 60:
                label = label[:57] + "..."
            keyboard_rows.append([
                InlineKeyboardButton(
                    label,
                    callback_data=f"wi:{movie_id}:{group_id}:{page}",
                )
            ])

    nav = build_pagination_row(page, total_pages, f"pg:{group_id}:{page - 1}", f"pg:{group_id}:{page + 1}")
    if nav:
        keyboard_rows.append(nav)
    keyboard_rows.append([
        InlineKeyboardButton("⬅️ Back to groups", callback_data="gl"),
        InlineKeyboardButton("🏠 Home", callback_data="hm:home"),
    ])
    markup = InlineKeyboardMarkup(keyboard_rows)
    text = "\n".join(text_lines)

    if edit:
        await _edit_text_or_caption(message, text, markup)
    else:
        await message.reply_text(
            safe_text(text),
            reply_markup=markup,
            parse_mode=ParseMode.HTML,
            link_preview_options=NO_LINK_PREVIEW,
        )


async def _show_movie_actions(
    message: Any,
    user_id: int,
    movie_id: int,
    group_id: int,
    page: int,
) -> None:
    data = await asyncio.to_thread(
        get_watchlist_page,
        user_id,
        group_id,
        WATCHLIST_PAGE_SIZE,
        page * WATCHLIST_PAGE_SIZE,
    )
    if data is None:
        await _edit_text_or_caption(
            message,
            "❌ This watchlist group is unavailable.",
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("⬅️ Back to groups", callback_data="gl")]
            ]),
        )
        return
    group_name, movies, total = data
    selected = next((item for item in movies if int(item[0]) == movie_id), None)
    if selected is None:
        await _show_watchlist(message, user_id, group_id, page, edit=True)
        return

    _movie_id, title, year, watched = selected
    year_text = f" ({year})" if year else ""
    status_text = "✅ Watched" if watched else "🍿 Unwatched"
    toggle_label = "↶ Unwatch" if watched else "✓ Mark Watched"
    text = (
        f"🎬 {esc(title)}{year_text}\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"Group: {esc(group_name)}\n"
        f"Status: {status_text}\n\n"
        "Choose an action:"
    )
    markup = InlineKeyboardMarkup([
        [
            InlineKeyboardButton(
                toggle_label,
                callback_data=f"wt:{movie_id}:{group_id}:{page}:{'0' if watched else '1'}",
            ),
            InlineKeyboardButton(
                "✕ Remove",
                callback_data=f"rm:{movie_id}:{group_id}:{page}",
            ),
        ],
        [InlineKeyboardButton(
            "↔ Move to Another Group",
            callback_data=f"mv:{movie_id}:{group_id}:{page}",
        )],
        [InlineKeyboardButton(
            "⬅️ Back to Movie List",
            callback_data=f"rn:{group_id}:{page}",
        )],
    ])
    await _edit_text_or_caption(message, text, reply_markup=markup)




async def _edit_remove_confirmation(
    query: Any,
    user_id: int,
    movie_id: int,
    group_id: int,
    page: int,
) -> None:
    title = await asyncio.to_thread(get_movie_title, user_id, movie_id, group_id)
    group = await asyncio.to_thread(get_group, user_id, group_id)
    if title is None or group is None:
        await _show_watchlist(query.message, user_id, group_id, page, edit=True)
        return
    group_name = group[1]
    markup = InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(
                    "Yes, remove",
                    callback_data=f"rc:{movie_id}:{group_id}:{page}",
                ),
                InlineKeyboardButton(
                    "Cancel",
                    callback_data=f"wi:{movie_id}:{group_id}:{page}",
                ),
            ]
        ]
    )
    await _edit_text_or_caption(
        query.message,
        f"Remove {esc(title)} from '{esc(group_name)}'?\n\nThis removes it from your watchlist. Favourites and History will remain unchanged.",
        reply_markup=markup,
    )


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------


async def start_command(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    user = getattr(update, "effective_user", None)
    user_id = getattr(user, "id", None)
    text, reply_markup, preview_options = await _build_home_view(user_id)
    await update.effective_message.reply_text(
        safe_text(text),
        reply_markup=reply_markup,
        parse_mode=ParseMode.HTML,
        link_preview_options=preview_options,
    )


async def _search_command(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
) -> None:
    query_text = " ".join(context.args or []).strip()
    if not query_text:
        await update.effective_message.reply_text(
            "Usage: /search movie name\nExample: /search Interstellar",
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("🏠 Home", callback_data="hm:home")]
            ]),
        )
        return
    if len(query_text) > MAX_QUERY_LENGTH:
        await update.effective_message.reply_text(
            f"❌ Search queries must be {MAX_QUERY_LENGTH} characters or fewer."
        )
        return

    status_message = await update.effective_message.reply_text("🔎 Searching…")
    try:
        session = context.application.bot_data.get("tmdb_session")
        payload = await search_movie(query_text, page=1, session=session)
        movies = payload["results"]
        if not movies:
            await status_message.edit_text(
                "❌ No movies found. Try another title.",
                reply_markup=InlineKeyboardMarkup([
                    [InlineKeyboardButton("🏠 Home", callback_data="hm:home")]
                ]),
            )
            return

        token = _new_search_session(context, query_text, payload)
        search_state = _get_search_session(context, token)
        assert search_state is not None

        if int(payload.get("total_results") or len(movies)) == 1 and movies:
            search_state["selected_movie"] = movies[0]
            try:
                await status_message.delete()
            except TelegramError:
                logger.debug("Could not remove the temporary search status message")
            await _send_movie_details(
                update.effective_message,
                movies[0],
                token,
                session=context.application.bot_data.get("tmdb_session"),
                user_id=update.effective_user.id,
            )
            return

        await status_message.edit_text(
            _search_results_text(search_state),
            reply_markup=_search_results_keyboard(token, search_state),
            parse_mode=ParseMode.HTML,
            link_preview_options=NO_LINK_PREVIEW,
        )
    except (aiohttp.ClientError, asyncio.TimeoutError):
        logger.exception("TMDb request timed out or failed")
        token = _new_search_session(
            context, query_text, {"results": [], "page": 1, "total_pages": 1, "total_results": 0}
        )
        await status_message.edit_text(
            "❌ Search is temporarily unavailable. Your search is saved; try again.",
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("🔄 Retry search", callback_data=f"sretry:{token}")],
                [InlineKeyboardButton("🏠 Home", callback_data="hm:home")],
            ]),
        )
    except Exception:
        logger.exception("Movie search failed")
        token = _new_search_session(
            context, query_text, {"results": [], "page": 1, "total_pages": 1, "total_results": 0}
        )
        await status_message.edit_text(
            "❌ Search failed. Please try again.",
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("🔄 Retry search", callback_data=f"sretry:{token}")],
                [InlineKeyboardButton("🏠 Home", callback_data="hm:home")],
            ]),
        )


async def search_command(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    await _search_command(update, context)


async def add_command(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    # /add intentionally uses the same safe selection flow as /search; it no
    # longer silently adds the first TMDb result.
    await _search_command(update, context)


async def groups_command(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    await _show_group_menu(
        update.effective_message,
        update.effective_user.id,
        intro="📚 Your watchlist groups. Choose one to open:",
    )


async def watchlist_command(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    user_id = update.effective_user.id
    group_name = " ".join(context.args or []).strip()
    if not group_name:
        await _show_group_menu(
            update.effective_message,
            user_id,
            intro="📚 Choose a group to view its watchlist:",
        )
        return

    group = await asyncio.to_thread(find_group, user_id, group_name)
    if not group:
        await update.effective_message.reply_text(
            f"❌ I couldn't find a group named '{group_name}'. Use /groups to see your groups."
        )
        return
    await _show_watchlist(update.effective_message, user_id, group[0], page=0)


async def _parse_group_scope(args: list[str]) -> tuple[str, str]:
    values = list(args)
    group_type = "movie"
    if values and values[0].lower() in {"movie", "movies", "show", "shows", "series", "anime"}:
        scope = values.pop(0).lower()
        group_type = "shows" if scope in {"show", "shows"} else (
            "movie" if scope in {"movie", "movies"} else scope
        )
    return group_type, " ".join(values).strip()


async def newgroup_command(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    group_type, raw_name = await _parse_group_scope(context.args or [])
    if group_type == "shows":
        await update.effective_message.reply_text("Specify either 'series' or 'anime'; their groups are separate.")
        return
    try:
        name = validate_group_name(raw_name)
    except ValueError as exc:
        await update.effective_message.reply_text(
            f"{exc}\nUsage: /newgroup [movies|series|anime] group name"
        )
        return
    try:
        created = await asyncio.to_thread(
            create_group, update.effective_user.id, name, group_type
        )
    except Exception:
        logger.exception("Could not create a watchlist group")
        await update.effective_message.reply_text("❌ Could not create the group. Please try again.")
        return
    label = group_type.title() if group_type in {"series", "anime"} else "Movies"
    if created is None:
        await update.effective_message.reply_text(
            f"ℹ️ A {label} group named '{name}' already exists."
        )
    else:
        await update.effective_message.reply_text(
            f"✅ Created the {label} group '{created[1]}'."
        )


async def renamegroup_command(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    raw = " ".join(context.args or [])
    if "|" not in raw:
        await update.effective_message.reply_text(
            "Usage: /renamegroup [movies|series|anime] old group name | new group name"
        )
        return
    left, new_name = (part.strip() for part in raw.split("|", 1))
    group_type, old_name = await _parse_group_scope(left.split())
    if group_type == "shows":
        await update.effective_message.reply_text("Specify either 'series' or 'anime'; their groups are separate.")
        return
    try:
        new_name = validate_group_name(new_name)
    except ValueError as exc:
        await update.effective_message.reply_text(str(exc))
        return
    group = await asyncio.to_thread(find_group, update.effective_user.id, old_name, group_type)
    if not group:
        await update.effective_message.reply_text(f"❌ Group '{old_name}' was not found.")
        return
    result = await asyncio.to_thread(
        rename_group, update.effective_user.id, group[0], new_name, group_type
    )
    messages = {
        "renamed": f"✅ Renamed '{old_name}' to '{new_name}'.",
        "duplicate": f"ℹ️ A group named '{new_name}' already exists in this section.",
        "protected": "❌ The General group cannot be renamed.",
        "missing": "❌ That group no longer exists.",
    }
    await update.effective_message.reply_text(messages.get(result, "❌ Could not rename that group."))


async def deletegroup_command(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    group_type, raw_name = await _parse_group_scope(context.args or [])
    if group_type == "shows":
        await update.effective_message.reply_text("Specify either 'series' or 'anime'; their groups are separate.")
        return
    if not raw_name:
        await update.effective_message.reply_text(
            "Usage: /deletegroup [movies|series|anime] group name\nItems move to that section's General group."
        )
        return
    group = await asyncio.to_thread(find_group, update.effective_user.id, raw_name, group_type)
    if not group:
        section = {"movie": "Movies", "series": "Series", "anime": "Anime"}.get(group_type, "this section")
        await update.effective_message.reply_text(
            f"❌ Group '{raw_name}' was not found in {section}."
        )
        return
    if group[1].casefold() == "general":
        await update.effective_message.reply_text("❌ The General group cannot be deleted.")
        return
    if group_type == "movie":
        markup = InlineKeyboardMarkup([
            [
                InlineKeyboardButton("Continue to Delete Confirmation", callback_data=f"mgd:{group[0]}"),
                InlineKeyboardButton("Cancel", callback_data="mg"),
            ]
        ])
        await update.effective_message.reply_text(
            f"Delete the '{group[1]}' movie group? Its movies will be moved to General. "
            "Favourites and History will remain unchanged.",
            reply_markup=markup,
        )
        return

    label = "Series" if group_type == "series" else "Anime"
    markup = InlineKeyboardMarkup([
        [
            InlineKeyboardButton(
                "Delete group",
                callback_data=f"dg:{group_type}:{group[0]}",
            ),
            InlineKeyboardButton("Cancel", callback_data="dn"),
        ]
    ])
    await update.effective_message.reply_text(
        f"Delete the '{group[1]}' {label} group? Its {label} titles will be moved to General. "
        "Other categories, Favourites, and History remain unchanged.",
        reply_markup=markup,
    )


async def remove_command(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    await update.effective_message.reply_text(
        "To remove a movie, open /watchlist and tap its 🗑 Remove button. No movie ID is needed."
    )


async def watched_command(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    await update.effective_message.reply_text(
        "To mark or unmark a movie, open /watchlist and tap its Watched button. No movie ID is needed."
    )


async def help_command(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    await start_command(update, context)


# ---------------------------------------------------------------------------
# Inline button router
# ---------------------------------------------------------------------------


async def callback_router(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    query = update.callback_query
    if query is None:
        return
    if not is_valid_callback_data(query.data):
        await query.answer("Invalid button. Please reopen the menu.", show_alert=True)
        return

    data = query.data.split(":")
    action = data[0]
    user_id = query.from_user.id
    message = query.message

    try:
        await query.answer()

        if action == "hm" and len(data) == 2:
            choice = data[1]
            if choice == "movies":
                await _show_group_menu(
                    message, user_id, edit=True,
                    intro="🎬 Choose a movie watchlist group:",
                )
                return
            if choice == "moviegroups":
                await _show_group_menu(
                    message, user_id, edit=True,
                    intro="🎬 Choose a movie watchlist group:",
                    back_callback="hm:mylists",
                )
                return
            if choice == "mylists":
                await _edit_text_or_caption(
                    message,
                    await _build_library_hub_text(user_id),
                    reply_markup=InlineKeyboardMarkup([
                        [InlineKeyboardButton("🎬 Movies", callback_data="hm:moviegroups")],
                        [
                            InlineKeyboardButton("📺 Series", callback_data="lib:series:0:0"),
                            InlineKeyboardButton("🎌 Anime", callback_data="lib:anime:0:0"),
                        ],
                        [
                            InlineKeyboardButton("⭐ Favourites", callback_data="mfav:0"),
                            InlineKeyboardButton("📜 History", callback_data="hist:0"),
                        ],
                        [InlineKeyboardButton("⬅️ Home", callback_data="hm:home")],
                    ]),
                )
                return
            if choice == "search":
                await _edit_text_or_caption(
                    message,
                    _build_search_hub_text(context),
                    reply_markup=InlineKeyboardMarkup([
                        [InlineKeyboardButton("⬅️ Home", callback_data="hm:home")]
                    ]),
                )
                return
            if choice == "discover":
                await _edit_text_or_caption(
                    message,
                    _build_discover_hub_text(),
                    reply_markup=InlineKeyboardMarkup([
                        [
                            InlineKeyboardButton("🔥 Popular", callback_data="dcat:popular"),
                            InlineKeyboardButton("⭐ Top Rated", callback_data="dcat:top_rated"),
                        ],
                        [
                            InlineKeyboardButton("🗓 Upcoming", callback_data="dcat:upcoming"),
                            InlineKeyboardButton("🎟 Now Playing", callback_data="dcat:now_playing"),
                        ],
                        [
                            InlineKeyboardButton("🎭 Genre", callback_data="dgenres"),
                            InlineKeyboardButton("📅 Release Year", callback_data="dyears"),
                        ],
                        [
                            InlineKeyboardButton("⏱ Runtime", callback_data="druntimes"),
                            InlineKeyboardButton("🎲 Surprise Me", callback_data="dsurprise"),
                        ],
                        [InlineKeyboardButton("⬅️ Home", callback_data="hm:home")],
                    ]),
                )
                return
            if choice == "settings":
                await _edit_text_or_caption(
                    message,
                    "⚙️ SETTINGS\n"
                    "━━━━━━━━━━━━━━━━━━\n"
                    "Manage your bot experience.",
                    InlineKeyboardMarkup([
                        [InlineKeyboardButton("🔔 Notifications", callback_data="sett:notifications")],
                        [InlineKeyboardButton("📚 Watchlist Preferences", callback_data="sett:watchlist")],
                        [InlineKeyboardButton("ℹ️ About & Help", callback_data="sett:about")],
                        [InlineKeyboardButton("⬅️ Home", callback_data="hm:home")],
                    ]),
                )
                return
            if choice == "home":
                home_text, home_markup, preview_options = await _build_home_view(user_id)
                await _edit_text_or_caption(
                    message,
                    home_text,
                    reply_markup=home_markup,
                    link_preview_options=preview_options,
                )
                return

        if action == "sett" and len(data) == 2 and data[1] == "notifications":
            await _show_notifications_screen(message, user_id)
            return

        if action == "sett" and len(data) == 3 and data[1] in {"movie", "updates"}:
            enabled = bool(_callback_int(data[2], maximum=1))
            await asyncio.to_thread(set_notification_preference, user_id, data[1], enabled)
            await _show_notifications_screen(message, user_id)
            return

        if action == "sett" and len(data) == 2 and data[1] == "watchlist":
            await _edit_text_or_caption(
                message,
                "📚 WATCHLIST PREFERENCES\n"
                "━━━━━━━━━━━━━━━━━━\n"
                "• 5 titles per page\n"
                "• Movies, Series and Anime use separate groups.\n"
                "• Series and Anime progress is tracked by season, not episode.\n"
                "• Favourites and History stay separate from watchlists.",
                InlineKeyboardMarkup([
                    [
                        InlineKeyboardButton("⬅️ Settings", callback_data="hm:settings"),
                        InlineKeyboardButton("🏠 Home", callback_data="hm:home"),
                    ],
                ]),
            )
            return

        if action == "sett" and len(data) == 2 and data[1] == "about":
            await _edit_text_or_caption(
                message,
                "ℹ️ MOVIE WATCHLIST BOT V3\n"
                "━━━━━━━━━━━━━━━━━━\n"
                "Save movies, TV series and anime in separate watchlists. Track movie watches and season-level Series/Anime progress.\n\n"
                "Features: Search, Discover, Groups, Favourites, History and Notifications.\n\n"
                "Help: Use the Home menu to open Search, Discover, My Library or Settings.\n\n"
                "Movie and TV metadata and images are provided by The Movie Database (TMDB).\n"
                "This product uses the TMDB API but is not endorsed or certified by TMDB.\n"
                "Anime metadata is provided by AniList. Ongoing anime episode counts may use Simkl (when configured) or Tenrai (MyAnimeList episode history).",
                InlineKeyboardMarkup([
                    [InlineKeyboardButton(
                        "📖 Help & Commands",
                        url="https://github.com/MrDictator02/Movie-Watchlist-Bot/blob/feature/v3-series-anime/README.md",
                    )],
                    [
                        InlineKeyboardButton(
                            "TMDB Logo & Attribution",
                            url="https://www.themoviedb.org/about/logos-attribution",
                        ),
                        InlineKeyboardButton("AniList", url="https://anilist.co"),
                    ],
                    [
                        InlineKeyboardButton("⬅️ Settings", callback_data="hm:settings"),
                        InlineKeyboardButton("🏠 Home", callback_data="hm:home"),
                    ],
                ]),
            )
            return

        if action == "sett" and len(data) == 3 and data[1] == "reminders":
            # Old Telegram messages may still contain this callback. Never let
            # a stale button re-enable reminder behaviour that is postponed.
            await _edit_text_or_caption(
                message,
                "⏸️ Anime and TV-series reminders are postponed. This old setting is no longer available.",
                InlineKeyboardMarkup([
                    [
                        InlineKeyboardButton("⚙️ Settings", callback_data="hm:settings"),
                        InlineKeyboardButton("🏠 Home", callback_data="hm:home"),
                    ],
                ]),
            )
            return

        if action == "dsurprise" and (len(data) == 1 or (len(data) == 2 and data[1] == "n")):
            movie = await get_random_popular_movie(
                session=context.application.bot_data.get("tmdb_session")
            )
            if not movie:
                await _edit_text_or_caption(
                    message, "TMDb did not return a movie. Please try again.",
                    InlineKeyboardMarkup([
                        [
                            InlineKeyboardButton("🎲 Try Again", callback_data="dsurprise"),
                            InlineKeyboardButton("⬅️ Discover", callback_data="hm:discover"),
                        ],
                    ]),
                )
                return
            search_token = _new_search_session(
                context, "Surprise Me",
                {"results": [movie], "page": 1, "total_pages": 1, "total_results": 1},
            )
            search_state = _get_search_session(context, search_token)
            assert search_state is not None
            search_state["selected_movie"] = movie
            search_state["surprise"] = True
            sent = await _send_movie_details(
                message, movie, search_token,
                session=context.application.bot_data.get("tmdb_session"),
                user_id=user_id, surprise=True,
            )
            if len(data) == 2 and data[1] == "n" and getattr(message, "message_id", None):
                try:
                    await message.delete()
                except TelegramError:
                    logger.debug("Could not remove previous Surprise Me card", exc_info=True)
            return

        if action == "druntimes" and len(data) == 1:
            await _edit_text_or_caption(
                message,
                "⏱ FILTER MOVIES BY RUNTIME\n"
                "━━━━━━━━━━━━━━━━━━\n"
                "Choose a length:",
                reply_markup=_runtime_keyboard(),
            )
            return

        if action == "drun" and len(data) == 3:
            runtime_min, runtime_max = _callback_int(data[1], maximum=999), _callback_int(data[2], maximum=999)
            valid_ranges = {(0, 90), (91, 120), (121, 0)}
            if (runtime_min, runtime_max) not in valid_ranges:
                await _edit_text_or_caption(
                    message,
                    "That runtime filter is not available. Open Discover again.",
                    reply_markup=_recovery_markup([
                        InlineKeyboardButton("⬅️ Discover", callback_data="hm:discover"),
                        InlineKeyboardButton("🏠 Home", callback_data="hm:home"),
                    ]),
                )
                return
            payload = await discover_movies(
                "runtime", page=1, region="IN",
                runtime_min=runtime_min or None,
                runtime_max=runtime_max or None,
                session=context.application.bot_data.get("tmdb_session"),
            )
            if not payload["results"]:
                await _edit_text_or_caption(
                    message,
                    "No movies found for that runtime.",
                    reply_markup=InlineKeyboardMarkup([
                        [
                            InlineKeyboardButton("⬅️ Runtime filters", callback_data="druntimes"),
                            InlineKeyboardButton("⬅️ Discover", callback_data="hm:discover"),
                        ],
                    ]),
                )
                return
            token = _new_discover_session(context, "runtime", payload)
            state = _get_discover_sessions(context).get(token)
            assert state is not None
            labels = {(0, 90): "Under 90 Minutes", (91, 120): "91–120 Minutes", (121, 0): "Over 120 Minutes"}
            state["runtime_label"] = labels[(runtime_min, runtime_max)]
            state["runtime_min"] = runtime_min or None
            state["runtime_max"] = runtime_max or None
            await _edit_text_or_caption(
                message,
                _discover_text(state),
                reply_markup=_discover_keyboard(token, state),
            )
            return

        if action == "dyears" and len(data) == 1:
            await _edit_text_or_caption(
                message,
                "📅 BROWSE MOVIES BY RELEASE YEAR\n"
                "━━━━━━━━━━━━━━━━━━\n"
                "Choose a year:",
                reply_markup=_year_keyboard(),
            )
            return

        if action == "dyr" and len(data) == 2:
            year = _callback_int(data[1], minimum=1900, maximum=date.today().year)
            current_year = date.today().year
            if not current_year - 5 <= year <= current_year:
                await _edit_text_or_caption(
                    message,
                    "That year is no longer available. Open Discover again.",
                    reply_markup=_recovery_markup([
                        InlineKeyboardButton("⬅️ Discover", callback_data="hm:discover"),
                        InlineKeyboardButton("🏠 Home", callback_data="hm:home"),
                    ]),
                )
                return
            payload = await discover_movies(
                "year", page=1, region="IN", year=year,
                session=context.application.bot_data.get("tmdb_session"),
            )
            if not payload["results"]:
                await _edit_text_or_caption(
                    message,
                    f"No movies found for {year}.",
                    reply_markup=InlineKeyboardMarkup([
                        [
                            InlineKeyboardButton("⬅️ Years", callback_data="dyears"),
                            InlineKeyboardButton("⬅️ Discover", callback_data="hm:discover"),
                        ],
                    ]),
                )
                return
            token = _new_discover_session(context, "year", payload)
            state = _get_discover_sessions(context).get(token)
            assert state is not None
            state["year"] = year
            await _edit_text_or_caption(
                message,
                _discover_text(state),
                reply_markup=_discover_keyboard(token, state),
            )
            return

        if action == "dgenres" and len(data) == 1:
            genres = await get_movie_genres(
                session=context.application.bot_data.get("tmdb_session")
            )
            await _edit_text_or_caption(
                message,
                "🎭 BROWSE MOVIES BY GENRE\n"
                "━━━━━━━━━━━━━━━━━━\n"
                "Choose a genre:",
                reply_markup=_genre_keyboard(genres),
            )
            return

        if action == "dgen" and len(data) == 2:
            genre_id = _callback_int(data[1], minimum=1, maximum=1_000_000)
            genres = await get_movie_genres(
                session=context.application.bot_data.get("tmdb_session")
            )
            genre = next((item for item in genres if int(item.get("id") or 0) == genre_id), None)
            if genre is None:
                await _edit_text_or_caption(
                    message,
                    "That genre is no longer available. Open Discover again.",
                    reply_markup=_recovery_markup([
                        InlineKeyboardButton("⬅️ Discover", callback_data="hm:discover"),
                        InlineKeyboardButton("🏠 Home", callback_data="hm:home"),
                    ]),
                )
                return
            payload = await discover_movies(
                "genre", page=1, region="IN", genre_id=genre_id,
                session=context.application.bot_data.get("tmdb_session"),
            )
            if not payload["results"]:
                await _edit_text_or_caption(
                    message,
                    f"No {esc(genre['name'])} movies found.",
                    reply_markup=InlineKeyboardMarkup([
                        [
                            InlineKeyboardButton("⬅️ Genres", callback_data="dgenres"),
                            InlineKeyboardButton("⬅️ Discover", callback_data="hm:discover"),
                        ],
                    ]),
                )
                return
            token = _new_discover_session(context, "genre", payload)
            state = _get_discover_sessions(context).get(token)
            assert state is not None
            state.update({"genre_id": genre_id, "genre_name": str(genre["name"])})
            await _edit_text_or_caption(
                message,
                _discover_text(state),
                reply_markup=_discover_keyboard(token, state),
            )
            return

        if action == "dcat" and len(data) == 2:
            category = data[1]
            if category not in {"popular", "top_rated", "upcoming", "now_playing"}:
                await _edit_text_or_caption(
                    message,
                    "That Discover category is not available.",
                    reply_markup=_recovery_markup([
                        InlineKeyboardButton("⬅️ Discover", callback_data="hm:discover"),
                        InlineKeyboardButton("🏠 Home", callback_data="hm:home"),
                    ]),
                )
                return
            status_message = await _edit_text_or_caption(message, "🧭 Loading movies…")
            payload = await discover_movies(
                category, page=1, region="IN",
                session=context.application.bot_data.get("tmdb_session"),
            )
            if not payload["results"]:
                await _edit_text_or_caption(
                    status_message,
                    "No movies found in this collection.",
                    reply_markup=InlineKeyboardMarkup([
                        [InlineKeyboardButton("⬅️ Discover menu", callback_data="hm:discover")]
                    ]),
                )
                return
            token = _new_discover_session(context, category, payload)
            state = _get_discover_sessions(context).get(token)
            assert state is not None
            await _edit_text_or_caption(
                status_message,
                _discover_text(state),
                reply_markup=_discover_keyboard(token, state),
            )
            return

        if action == "dp" and len(data) == 3:
            token, direction = data[1], data[2]
            state = _get_discover_sessions(context).get(token)
            if not state:
                await _edit_text_or_caption(
                    message,
                    "⌛ This Discover page expired. Open Discover again.",
                    reply_markup=_recovery_markup([
                        InlineKeyboardButton("⬅️ Discover", callback_data="hm:discover"),
                        InlineKeyboardButton("🏠 Home", callback_data="hm:home"),
                    ]),
                )
                return
            next_page = int(state["page"]) + (1 if direction == "n" else -1)
            if direction not in {"n", "p"} or not 1 <= next_page <= int(state["total_pages"]):
                return
            payload = await discover_movies(
                state["category"], page=next_page, region="IN",
                genre_id=state.get("genre_id"),
                year=state.get("year"),
                runtime_min=state.get("runtime_min"),
                runtime_max=state.get("runtime_max"),
                session=context.application.bot_data.get("tmdb_session"),
            )
            state.update({
                "page": int(payload.get("page") or next_page),
                "total_pages": int(payload.get("total_pages") or next_page),
                "total_results": int(payload.get("total_results") or 0),
                "results": payload.get("results") or [],
            })
            await _edit_text_or_caption(
                message,
                _discover_text(state),
                reply_markup=_discover_keyboard(token, state),
            )
            return

        if action == "dr" and len(data) == 3:
            token, index = data[1], _callback_int(data[2], maximum=SEARCH_PAGE_SIZE - 1)
            state = _get_discover_sessions(context).get(token)
            if not state or not 0 <= index < len(state["results"]):
                await _edit_text_or_caption(
                    message,
                    "⌛ This Discover selection expired. Open Discover again.",
                    reply_markup=_recovery_markup([
                        InlineKeyboardButton("⬅️ Discover", callback_data="hm:discover"),
                        InlineKeyboardButton("🏠 Home", callback_data="hm:home"),
                    ]),
                )
                return
            movie = state["results"][index]
            search_token = _new_search_session(
                context, str(movie.get("title") or "Discover selection"),
                {"results": [movie], "page": 1, "total_pages": 1, "total_results": 1},
            )
            search_state = _get_search_session(context, search_token)
            assert search_state is not None
            search_state["selected_movie"] = movie
            await _send_movie_details(message, movie, search_token, session=context.application.bot_data.get("tmdb_session"), user_id=user_id)
            return

        if action == "mfav" and len(data) == 2:
            await _show_favourites(message, user_id, _callback_int(data[1], maximum=1_000_000), edit=True)
            return

        if action == "mfo" and len(data) == 2:
            movie_id = _callback_int(data[1], minimum=1, maximum=2_147_483_647)
            movie = await get_movie_details(
                movie_id, session=context.application.bot_data.get("tmdb_session")
            )
            token = _new_search_session(
                context, str(movie.get("title") or "Favourite"),
                {"results": [movie], "page": 1, "total_pages": 1, "total_results": 1},
            )
            state = _get_search_session(context, token)
            assert state is not None
            state["selected_movie"] = movie
            await _send_movie_details(
                message, movie, token,
                session=context.application.bot_data.get("tmdb_session"),
                user_id=user_id,
            )
            return

        if action == "mf" and len(data) == 2:
            token = data[1]
            state = _get_search_session(context, token)
            movie = state.get("selected_movie") if state else None
            if not movie:
                await _edit_text_or_caption(
                    message,
                    "⌛ This movie selection expired. Search again.",
                    reply_markup=_recovery_markup(),
                )
                return
            current_favourite, _reaction = await asyncio.to_thread(
                get_movie_preference, user_id, int(movie.get("id") or 0)
            )
            await asyncio.to_thread(
                set_movie_favourite,
                user_id, int(movie.get("id") or 0),
                str(movie.get("title") or "Unknown"),
                int(str(movie.get("release_date") or "")[:4]) if str(movie.get("release_date") or "")[:4].isdigit() else None,
                movie.get("poster_path"), not current_favourite,
            )
            preference = await asyncio.to_thread(get_movie_preference, user_id, int(movie.get("id") or 0))
            await query.edit_message_reply_markup(
                reply_markup=_movie_details_keyboard(
                    token, movie, preference, surprise=bool(state.get("surprise"))
                )
            )
            return

        if action == "mr" and len(data) == 3:
            reaction, token = data[1], data[2]
            if reaction not in {"like", "dislike"}:
                await _edit_text_or_caption(
                    message,
                    "That reaction is not available.",
                    reply_markup=_recovery_markup(),
                )
                return
            state = _get_search_session(context, token)
            movie = state.get("selected_movie") if state else None
            if not movie:
                await _edit_text_or_caption(
                    message,
                    "⌛ This movie selection expired. Search again.",
                    reply_markup=_recovery_markup(),
                )
                return
            _favourite, current_reaction = await asyncio.to_thread(
                get_movie_preference, user_id, int(movie.get("id") or 0)
            )
            new_reaction = None if current_reaction == reaction else reaction
            await asyncio.to_thread(
                set_movie_reaction,
                user_id, int(movie.get("id") or 0),
                str(movie.get("title") or "Unknown"),
                int(str(movie.get("release_date") or "")[:4]) if str(movie.get("release_date") or "")[:4].isdigit() else None,
                movie.get("poster_path"), new_reaction,
            )
            preference = await asyncio.to_thread(get_movie_preference, user_id, int(movie.get("id") or 0))
            await query.edit_message_reply_markup(
                reply_markup=_movie_details_keyboard(
                    token, movie, preference, surprise=bool(state.get("surprise"))
                )
            )
            return

        if action == "sr" and len(data) == 3:
            token, index = data[1], _callback_int(data[2], maximum=1_000_000)
            state = _get_search_session(context, token)
            results = state.get("results") if isinstance(state, dict) else None
            if (
                not isinstance(state, dict)
                or not isinstance(results, list)
                or not 0 <= index < len(results)
                or not isinstance(results[index], dict)
            ):
                await _edit_text_or_caption(
                    message,
                    "⌛ This search expired. Please run /search again.",
                    reply_markup=_recovery_markup(),
                )
                return
            movie = results[index]
            state["selected_movie"] = movie
            try:
                await query.edit_message_reply_markup(reply_markup=None)
            except BadRequest:
                pass
            await _send_movie_details(message, movie, token, session=context.application.bot_data.get("tmdb_session"), user_id=user_id)
            return

        if action == "sback" and len(data) == 2:
            token = data[1]
            state = _get_search_session(context, token)
            if not state:
                await _edit_text_or_caption(
                    message,
                    "⌛ This search expired. Please run /search again.",
                    reply_markup=_recovery_markup(),
                )
                return
            try:
                await message.delete()
            except TelegramError:
                pass
            await message.reply_text(
                _search_results_text(state),
                reply_markup=_search_results_keyboard(token, state),
                parse_mode=ParseMode.HTML,
                link_preview_options=NO_LINK_PREVIEW,
            )
            return

        if action == "sp" and len(data) == 3:
            token, direction = data[1], data[2]
            state = _get_search_session(context, token)
            if not state:
                await _edit_text_or_caption(
                    message,
                    "⌛ This search expired. Please run /search again.",
                    reply_markup=_recovery_markup(),
                )
                return

            if direction == "n":
                offset = int(state["offset"])
                if offset + SEARCH_PAGE_SIZE < len(state["results"]):
                    state["offset"] = offset + SEARCH_PAGE_SIZE
                elif int(state["tmdb_page"]) < int(state["total_pages"]):
                    next_page = int(state["tmdb_page"]) + 1
                    payload = await search_movie(
                        state["query"],
                        page=next_page,
                        session=context.application.bot_data.get("tmdb_session"),
                    )
                    state.update(
                        {
                            "tmdb_page": next_page,
                            "total_pages": int(payload.get("total_pages") or next_page),
                            "total_results": int(payload.get("total_results") or 0),
                            "results": payload.get("results") or [],
                            "offset": 0,
                        }
                    )
            elif direction == "p":
                offset = int(state["offset"])
                if offset > 0:
                    state["offset"] = max(0, offset - SEARCH_PAGE_SIZE)
                elif int(state["tmdb_page"]) > 1:
                    previous_page = int(state["tmdb_page"]) - 1
                    payload = await search_movie(
                        state["query"],
                        page=previous_page,
                        session=context.application.bot_data.get("tmdb_session"),
                    )
                    results = payload.get("results") or []
                    state.update(
                        {
                            "tmdb_page": previous_page,
                            "total_pages": int(payload.get("total_pages") or previous_page),
                            "total_results": int(payload.get("total_results") or 0),
                            "results": results,
                            "offset": max(0, ((len(results) - 1) // SEARCH_PAGE_SIZE) * SEARCH_PAGE_SIZE),
                        }
                    )
            await _edit_text_or_caption(
                message,
                _search_results_text(state),
                reply_markup=_search_results_keyboard(token, state),
            )
            return

        if action == "ad" and len(data) == 2:
            token = data[1]
            state = _get_search_session(context, token)
            movie = state.get("selected_movie") if state else None
            if not movie:
                await _edit_text_or_caption(
                    message,
                    "⌛ This selection expired. Please search again.",
                    reply_markup=_recovery_markup(),
                )
                return
            groups = await asyncio.to_thread(list_groups, user_id)
            await _edit_text_or_caption(
                message,
                f"📁 Choose where to save {esc(movie.get('title') or 'this movie')}:",
                _add_to_group_keyboard(token, groups),
            )
            return

        if action == "sretry" and len(data) == 2:
            token = data[1]
            state = _get_search_session(context, token)
            if not state:
                await _edit_text_or_caption(
                    message,
                    "⌛ This search expired. Please search again.",
                    reply_markup=_recovery_markup(),
                )
                return
            payload = await search_movie(
                state["query"], page=1,
                session=context.application.bot_data.get("tmdb_session"),
            )
            movies = payload.get("results") or []
            if not movies:
                await _edit_text_or_caption(
                    message,
                    "❌ No movies found. Try a different title.",
                    reply_markup=_recovery_markup(),
                )
                return
            state.update({
                "results": movies,
                "tmdb_page": int(payload.get("page") or 1),
                "total_pages": int(payload.get("total_pages") or 1),
                "total_results": int(payload.get("total_results") or len(movies)),
                "offset": 0,
            })
            await _edit_text_or_caption(
                message,
                _search_results_text(state),
                reply_markup=_search_results_keyboard(token, state),
            )
            return

        if action == "agnew" and len(data) == 2:
            token = data[1]
            state = _get_search_session(context, token)
            movie = state.get("selected_movie") if state else None
            if not movie:
                await _edit_text_or_caption(
                    message,
                    "⌛ This selection expired. Please search again.",
                    reply_markup=_recovery_markup(),
                )
                return
            prompt = await message.reply_text(
                "➕ Enter a name for your new Movie group:",
                reply_markup=ForceReply(selective=True),
            )
            context.user_data["pending_movie_group_create"] = {
                "token": token,
                "prompt_message_id": prompt.message_id,
            }
            return

        if action == "ag" and len(data) == 3:
            token, group_id = data[1], _callback_int(data[2], minimum=1, maximum=9_223_372_036_854_775_807)
            state = _get_search_session(context, token)
            movie = state.get("selected_movie") if state else None
            if not movie:
                await _edit_text_or_caption(
                    message,
                    "⌛ This selection expired. Please search again.",
                    reply_markup=_recovery_markup(),
                )
                return
            movie_id = int(movie.get("id") or 0)
            if movie_id <= 0:
                await _edit_text_or_caption(
                    message,
                    "❌ TMDb returned an invalid movie ID.",
                    reply_markup=_recovery_markup(),
                )
                return
            release_date = str(movie.get("release_date") or "")
            release_year = int(release_date[:4]) if release_date[:4].isdigit() else None
            status, existing_group = await asyncio.to_thread(
                add_movie,
                user_id,
                movie_id,
                str(movie.get("title") or "Unknown"),
                release_year,
                movie.get("poster_path"),
                group_id,
            )
            title = str(movie.get("title") or "Unknown")
            if status == "added":
                group = await asyncio.to_thread(get_group, user_id, group_id)
                group_name = group[1] if group else "your watchlist"
                await _edit_text_or_caption(
                    message,
                    f"✅ {esc(title)} added to {esc(group_name)}.",
                    reply_markup=InlineKeyboardMarkup([
                        [InlineKeyboardButton("📂 Open Group", callback_data=f"wg:{group_id}:0")],
                        [InlineKeyboardButton("🏠 Home", callback_data="hm:home")],
                    ]),
                )
                return
            elif status == "exists":
                existing = await asyncio.to_thread(
                    find_group, user_id, existing_group or "General", "movie"
                )
                result_text = f"ℹ️ {esc(title)} is already saved in Movies → {esc(existing_group or 'your watchlist')}."
                rows = (
                    [[InlineKeyboardButton("📂 Open existing group", callback_data=f"wg:{existing[0]}:0")]]
                    if existing else []
                )
                rows.append([InlineKeyboardButton("🏠 Home", callback_data="hm:home")])
                await _edit_text_or_caption(message, result_text, reply_markup=InlineKeyboardMarkup(rows))
                return
            else:
                await _edit_text_or_caption(
                    message,
                    "❌ That movie group is no longer available. Reopen Movies and try again.",
                    reply_markup=InlineKeyboardMarkup([
                        [
                            InlineKeyboardButton("⬅️ Back", callback_data="hm:moviegroups"),
                            InlineKeyboardButton("🏠 Home", callback_data="hm:home"),
                        ]
                    ]),
                )
            return

        if action == "wg" and len(data) == 3:
            await _show_watchlist(message, user_id, _callback_int(data[1], minimum=1, maximum=9_223_372_036_854_775_807), _callback_int(data[2], maximum=1_000_000), edit=True)
            return

        if action == "wi" and len(data) == 4:
            movie_id, group_id, page = (
                _callback_int(data[1], minimum=1, maximum=2_147_483_647),
                _callback_int(data[2], minimum=1, maximum=9_223_372_036_854_775_807),
                _callback_int(data[3], maximum=1_000_000),
            )
            await _show_movie_actions(message, user_id, movie_id, group_id, page)
            return

        if action == "gl" and len(data) == 1:
            await _show_group_menu(message, user_id, edit=True)
            return

        if action == "ng" and len(data) == 1:
            prompt = await message.reply_text(
                "➕ Enter a name for your new Movie group:",
                reply_markup=ForceReply(selective=True),
            )
            context.user_data["pending_movie_group_create"] = {
                "prompt_message_id": prompt.message_id,
            }
            return

        if action == "mg" and len(data) == 1:
            await _show_manage_movie_groups(message, user_id)
            return

        if action == "mgs" and len(data) == 2:
            group_id = _callback_int(data[1], minimum=1, maximum=9_223_372_036_854_775_807)
            await _show_movie_group_actions(message, user_id, group_id)
            return

        if action == "mgr" and len(data) == 2:
            group_id = _callback_int(data[1], minimum=1, maximum=9_223_372_036_854_775_807)
            group = await asyncio.to_thread(get_group, user_id, group_id, "movie")
            if group is None:
                await _show_manage_movie_groups(message, user_id)
                return
            if group[1].casefold() == "general":
                await _edit_text_or_caption(
                    message,
                    "❌ The General group cannot be renamed.",
                    reply_markup=InlineKeyboardMarkup([
                        [
                            InlineKeyboardButton("⬅️ Back", callback_data="mg"),
                            InlineKeyboardButton("🏠 Home", callback_data="hm:home"),
                        ]
                    ]),
                )
                return
            prompt = await message.reply_text(
                f"✏️ Enter a new name for '{group[1]}':",
                reply_markup=ForceReply(selective=True),
            )
            context.user_data["pending_movie_group_rename"] = {
                "group_id": group_id,
                "prompt_message_id": prompt.message_id,
            }
            return

        if action == "mgd" and len(data) == 2:
            group_id = _callback_int(data[1], minimum=1, maximum=9_223_372_036_854_775_807)
            group = await asyncio.to_thread(get_group, user_id, group_id, "movie")
            if group is None:
                await _show_manage_movie_groups(message, user_id)
                return
            if group[1].casefold() == "general":
                await _edit_text_or_caption(
                    message,
                    "❌ The General group cannot be deleted.",
                    reply_markup=InlineKeyboardMarkup([
                        [
                            InlineKeyboardButton("⬅️ Back", callback_data="mg"),
                            InlineKeyboardButton("🏠 Home", callback_data="hm:home"),
                        ]
                    ]),
                )
                return
            counts = await asyncio.to_thread(list_groups, user_id, "movie")
            count = next((item[2] for item in counts if item[0] == group_id), 0)
            await _edit_text_or_caption(
                message,
                f"⚠️ DELETE MOVIE GROUP\n\n"
                f"Delete '{esc(group[1])}' and move its {count} {'movie' if count == 1 else 'movies'} to General?\n\n"
                "Favourites and History will remain unchanged.",
                reply_markup=InlineKeyboardMarkup([
                    [
                        InlineKeyboardButton("Yes, Delete Group", callback_data=f"mgc:{group_id}"),
                        InlineKeyboardButton("Cancel", callback_data=f"mgs:{group_id}"),
                    ]
                ]),
            )
            return

        if action == "mgc" and len(data) == 2:
            group_id = _callback_int(data[1], minimum=1, maximum=9_223_372_036_854_775_807)
            success, removed_count, name = await asyncio.to_thread(
                delete_movie_group, user_id, group_id
            )
            if not success:
                await _edit_text_or_caption(
                    message,
                    "❌ The General group cannot be deleted."
                    if name and name.casefold() == "general"
                    else "❌ That movie group no longer exists.",
                    reply_markup=InlineKeyboardMarkup([
                        [
                            InlineKeyboardButton("⬅️ Back", callback_data="mg"),
                            InlineKeyboardButton("🏠 Home", callback_data="hm:home"),
                        ]
                    ]),
                )
                return
            await _edit_text_or_caption(
                message,
                f"✅ Deleted '{esc(name)}'. Moved {removed_count} {'movie' if removed_count == 1 else 'movies'} to General.\n\n"
                "Favourites and History are unchanged.",
                reply_markup=InlineKeyboardMarkup([
                    [InlineKeyboardButton("Back to Manage Movie Groups", callback_data="mg")],
                    [InlineKeyboardButton("🏠 Home", callback_data="hm:home")],
                ]),
            )
            return

        if action == "pg" and len(data) == 3:
            await _show_watchlist(message, user_id, _callback_int(data[1], minimum=1, maximum=9_223_372_036_854_775_807), _callback_int(data[2], maximum=1_000_000), edit=True)
            return

        if action == "mv" and len(data) == 4:
            movie_id, source_group, page = (_callback_int(data[1], minimum=1, maximum=2_147_483_647), _callback_int(data[2], minimum=1, maximum=9_223_372_036_854_775_807), _callback_int(data[3], maximum=1_000_000))
            groups = await asyncio.to_thread(list_groups, user_id, "movie")
            choices = [
                [InlineKeyboardButton(f"📁 {name} ({count})", callback_data=f"mvt:{movie_id}:{target}:{source_group}:{page}")]
                for target, name, count in groups if target != source_group
            ]
            choices.append([InlineKeyboardButton("⬅️ Back", callback_data=f"wi:{movie_id}:{source_group}:{page}")])
            await _edit_text_or_caption(message, "Move this movie to which group?", reply_markup=InlineKeyboardMarkup(choices))
            return

        if action == "mvt" and len(data) == 5:
            movie_id, target_group, source_group, page = (_callback_int(data[1], minimum=1, maximum=2_147_483_647), _callback_int(data[2], minimum=1, maximum=9_223_372_036_854_775_807), _callback_int(data[3], minimum=1, maximum=9_223_372_036_854_775_807), _callback_int(data[4], maximum=1_000_000))
            moved = await asyncio.to_thread(move_movie, user_id, movie_id, target_group)
            if not moved:
                await _edit_text_or_caption(
                    message,
                    "❌ Could not move this movie. It may no longer be in your list.",
                    reply_markup=InlineKeyboardMarkup([
                        [
                            InlineKeyboardButton("⬅️ Back", callback_data=f"pg:{source_group}:{page}"),
                            InlineKeyboardButton("🏠 Home", callback_data="hm:home"),
                        ]
                    ]),
                )
                return
            await _show_watchlist(message, user_id, source_group, page, edit=True)
            return

        if action == "wt" and len(data) in {4, 5}:
            movie_id, group_id, page = (_callback_int(data[1], minimum=1, maximum=2_147_483_647), _callback_int(data[2], minimum=1, maximum=9_223_372_036_854_775_807), _callback_int(data[3], maximum=1_000_000))
            if len(data) == 5:
                if data[4] not in {"0", "1"}:
                    raise ValueError("Invalid watched state")
                new_state = await asyncio.to_thread(
                    set_movie_watched, user_id, movie_id, group_id, data[4] == "1"
                )
            else:
                new_state = await asyncio.to_thread(
                    toggle_watched, user_id, movie_id, group_id
                )
            if new_state is None:
                await _show_watchlist(message, user_id, group_id, page, edit=True)
                return
            await _show_movie_actions(message, user_id, movie_id, group_id, page)
            return

        if action == "rm" and len(data) == 4:
            movie_id, group_id, page = (_callback_int(data[1], minimum=1, maximum=2_147_483_647), _callback_int(data[2], minimum=1, maximum=9_223_372_036_854_775_807), _callback_int(data[3], maximum=1_000_000))
            await _edit_remove_confirmation(query, user_id, movie_id, group_id, page)
            return

        if action == "rc" and len(data) == 4:
            movie_id, group_id, page = (_callback_int(data[1], minimum=1, maximum=2_147_483_647), _callback_int(data[2], minimum=1, maximum=9_223_372_036_854_775_807), _callback_int(data[3], maximum=1_000_000))
            title = await asyncio.to_thread(get_movie_title, user_id, movie_id, group_id)
            group = await asyncio.to_thread(get_group, user_id, group_id)
            removed = await asyncio.to_thread(
                remove_movie, user_id, movie_id, group_id
            )
            if not removed:
                logger.info("Remove action found no owned movie for user %s", user_id)
                await _show_watchlist(message, user_id, group_id, page, edit=True)
                return
            group_name = group[1] if group else "this group"
            await _edit_text_or_caption(
                message,
                f"✅ Removed {esc(title or 'the movie')} from '{esc(group_name)}'.\n\n"
                "It has been removed from your watchlist. Favourites and History are unchanged.",
                reply_markup=InlineKeyboardMarkup([
                    [InlineKeyboardButton("⬅️ Back to Movie List", callback_data=f"rn:{group_id}:{page}")],
                    [InlineKeyboardButton("🏠 Home", callback_data="hm:home")],
                ]),
            )
            return

        if action == "rn" and len(data) == 3:
            group_id, page = (_callback_int(data[1], minimum=1, maximum=9_223_372_036_854_775_807), _callback_int(data[2], maximum=1_000_000))
            await _show_watchlist(message, user_id, group_id, page, edit=True)
            return

        if action == "dg" and len(data) in {2, 3}:
            group_type = data[1] if len(data) == 3 else "movie"
            group_id = _callback_int(data[2] if len(data) == 3 else data[1], minimum=1, maximum=9_223_372_036_854_775_807)
            if group_type not in {"movie", "series", "anime"}:
                raise ValueError("Invalid group section")
            success, moved_count, group_name = await asyncio.to_thread(
                delete_group, user_id, group_id, group_type
            )
            if success:
                category = group_type.title()
                await _edit_text_or_caption(
                    message,
                    f"✅ Deleted '{esc(group_name)}'. Moved {moved_count} {category} {'title' if moved_count == 1 else 'titles'} to General.\n\n"
                    "Other categories, Favourites, and History are unchanged.",
                    reply_markup=InlineKeyboardMarkup([
                        [InlineKeyboardButton("Back to My Library", callback_data="hm:mylists")],
                        [InlineKeyboardButton("🏠 Home", callback_data="hm:home")],
                    ]),
                )
            elif group_name and group_name.casefold() == "general":
                await _edit_text_or_caption(
                    message,
                    "❌ The General group cannot be deleted.",
                    reply_markup=InlineKeyboardMarkup([
                        [
                            InlineKeyboardButton("📚 My Library", callback_data="hm:mylists"),
                            InlineKeyboardButton("🏠 Home", callback_data="hm:home"),
                        ]
                    ]),
                )
            else:
                await _edit_text_or_caption(
                    message,
                    "❌ That group no longer exists.",
                    reply_markup=InlineKeyboardMarkup([
                        [
                            InlineKeyboardButton("📚 My Library", callback_data="hm:mylists"),
                            InlineKeyboardButton("🏠 Home", callback_data="hm:home"),
                        ]
                    ]),
                )
            return

        if action == "dn" and len(data) == 1:
            await _edit_text_or_caption(
                message,
                "Deletion cancelled.",
                reply_markup=InlineKeyboardMarkup([
                    [
                        InlineKeyboardButton("📚 My Library", callback_data="hm:mylists"),
                        InlineKeyboardButton("🏠 Home", callback_data="hm:home"),
                    ]
                ]),
            )
            return

        await _edit_text_or_caption(
            message,
            "This button is no longer valid. Open the bot menu and try again.",
            reply_markup=_recovery_markup(),
        )

    except (aiohttp.ClientError, asyncio.TimeoutError):
        logger.exception("TMDb request failed during an inline action")
        try:
            await _edit_text_or_caption(
                message,
                "❌ Search service is temporarily unavailable. Please try again.",
                reply_markup=_recovery_markup(),
            )
        except TelegramError:
            pass
    except (ValueError, TypeError, IndexError):
        logger.exception("Invalid inline callback data")
        try:
            await _edit_text_or_caption(
                message,
                "❌ This button is invalid or expired. Please open the menu again.",
                reply_markup=_recovery_markup(),
            )
        except TelegramError:
            pass
    except TelegramError:
        logger.exception("Telegram API error while processing an inline action")
    except Exception:
        logger.exception("Unexpected error while processing an inline action")
        try:
            await _edit_text_or_caption(
                message,
                "❌ Something went wrong. Please try again.",
                reply_markup=_recovery_markup(),
            )
        except TelegramError:
            pass


async def error_handler(
    update: object,
    context: ContextTypes.DEFAULT_TYPE,
) -> None:
    logger.error(
        "Unhandled exception while processing an update",
        exc_info=context.error,
    )


# ---------------------------------------------------------------------------
# Application lifecycle and startup
# ---------------------------------------------------------------------------


async def post_init(application: Application) -> None:
    timeout = aiohttp.ClientTimeout(total=15, connect=5)
    connector = aiohttp.TCPConnector(limit=20, ttl_dns_cache=300)
    application.bot_data["tmdb_session"] = aiohttp.ClientSession(
        timeout=timeout,
        connector=connector,
    )
    me = await application.bot.get_me()
    logger.info(
        "Telegram bot identity verified: @%s (id=%s)",
        me.username or "no_username",
        me.id,
    )
    logger.info("Reusable TMDb HTTP session initialized")


async def post_shutdown(application: Application) -> None:
    session = application.bot_data.get("tmdb_session")
    if session and not session.closed:
        await session.close()
    await asyncio.to_thread(close_pool)
    logger.info("TMDb HTTP session and PostgreSQL pool closed")


def main() -> None:
    token = os.getenv("TELEGRAM_BOT_TOKEN")
    run_mode = os.getenv("RUN_MODE", "webhook").strip().lower()
    if not token:
        raise RuntimeError("Missing TELEGRAM_BOT_TOKEN environment variable.")
    if run_mode not in {"webhook", "polling"}:
        raise RuntimeError("RUN_MODE must be either 'webhook' or 'polling'.")

    external_hostname: str | None = None
    port = 10000
    secret_token: str | None = None

    if run_mode == "webhook":
        external_hostname = os.getenv("RENDER_EXTERNAL_HOSTNAME", "").strip()
        if not external_hostname:
            raise RuntimeError(
                "Missing RENDER_EXTERNAL_HOSTNAME. Deploy as a Render Web Service."
            )
        external_hostname = external_hostname.removeprefix("https://").rstrip("/")
        try:
            port = int(os.getenv("PORT", "10000"))
            if not 1 <= port <= 65535:
                raise ValueError
        except ValueError as exc:
            raise RuntimeError("PORT must be a valid TCP port number.") from exc
        secret_token = os.getenv("TELEGRAM_WEBHOOK_SECRET", "")
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,256}", secret_token):
            raise RuntimeError(
                "TELEGRAM_WEBHOOK_SECRET must be 1–256 characters using only "
                "letters, numbers, underscores, or hyphens."
            )

    logger.info("Running idempotent database migration")
    init_db()

    application = (
        Application.builder()
        .token(token)
        .concurrent_updates(8)
        .post_init(post_init)
        .post_shutdown(post_shutdown)
        .build()
    )
    application.add_handler(CommandHandler("start", start_command))
    application.add_handler(CommandHandler("help", help_command))
    application.add_handler(CommandHandler("search", search_command))
    application.add_handler(CommandHandler("series", series_command))
    application.add_handler(CommandHandler("anime", anime_command))
    application.add_handler(CommandHandler("shows", shows_command))
    application.add_handler(CommandHandler("library", library_command))
    application.add_handler(CommandHandler("history", history_command))
    application.add_handler(CallbackQueryHandler(v3_callback_router, pattern=r"^(v3pick|v3save|v3grp|v3st|v3sm|v3item|v3groups|v3ng|v3ngsave|v3mg|v3mgs|v3mgr|v3mgd|v3mgc|v3ep|v3page|v3toggle|v3mw|v3rm|v3rmc|v3move|v3moveto|v3continue|v3retry|v3results|v3sresults|v3detail|lib|hist):"))
    application.add_handler(CommandHandler("add", add_command))
    application.add_handler(CommandHandler("groups", groups_command))
    application.add_handler(CommandHandler("watchlist", watchlist_command))
    application.add_handler(CommandHandler("newgroup", newgroup_command))
    application.add_handler(CommandHandler("deletegroup", deletegroup_command))
    application.add_handler(CommandHandler("renamegroup", renamegroup_command))
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, movie_group_rename_text))
    application.add_handler(CommandHandler("remove", remove_command))
    application.add_handler(CommandHandler("watched", watched_command))
    application.add_handler(CallbackQueryHandler(callback_router))
    application.add_error_handler(error_handler)

    if run_mode == "polling":
        logger.info("Starting Telegram bot in polling mode")
        application.run_polling(allowed_updates=Update.ALL_TYPES)
    else:
        webhook_url = f"https://{external_hostname}/telegram"
        logger.info(
            "Starting Telegram webhook endpoint at https://%s/telegram",
            external_hostname,
        )
        logger.info("Starting Telegram webhook server on port %s", port)
        application.run_webhook(
            listen="0.0.0.0",
            port=port,
            url_path="telegram",
            webhook_url=webhook_url,
            secret_token=secret_token,
            allowed_updates=Update.ALL_TYPES,
        )


if __name__ == "__main__":
    main()
