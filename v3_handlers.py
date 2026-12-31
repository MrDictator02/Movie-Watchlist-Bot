"""Telegram handlers for V3 series, anime and combined library browsing."""

from __future__ import annotations

import asyncio
import secrets
from typing import Any

from telegram import ForceReply, InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.error import TelegramError
from telegram.ext import ContextTypes

from anilist import anime_title, format_anime, search_anime
from database import (
    add_tracked_show, delete_group, find_group, get_library_page, move_tracked_show, get_watched_history_page,
    get_connection, get_group, list_groups, list_watched_episodes, set_episode_watched,
    rename_group, set_show_status, toggle_episode_watched, toggle_watched,
)
from tmdb import format_series, get_series_details, get_series_season, search_series
from telegram_security import is_valid_callback_data


SEARCH_LIMIT = 5
LIBRARY_PAGE_SIZE = 5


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


async def _search_content(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    content_type: str,
) -> None:
    query = " ".join(context.args or []).strip()
    if not query:
        await update.effective_message.reply_text(f"Usage: /{content_type} title")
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
        "🔎 Searching " + ("TMDb" if content_type == "series" else "AniList") + "..."
    )
    session = context.application.bot_data.get("tmdb_session")
    try:
        payload = await search_series(query, session=session) if content_type == "series" else await search_anime(query, session=session)
        results = payload.get("results") or []
        if not results:
            await status.edit_text(f"No {content_type} results found for: {query}")
            return
        sessions[token]["results"] = results[:SEARCH_LIMIT]
        rows = []
        for index, item in enumerate(results[:SEARCH_LIMIT]):
            title = str(item.get("name") or "Unknown") if content_type == "series" else anime_title(item)
            rows.append([InlineKeyboardButton(title[:55], callback_data=f"v3pick:{token}:{index}")])
        rows.append([InlineKeyboardButton("⬅️ Home", callback_data="hm:home")])
        await status.edit_text(
            f"🔎 {content_type.title()} results for: {query}\nChoose the correct title:",
            reply_markup=InlineKeyboardMarkup(rows),
        )
    except Exception:
        # Keep provider details out of Telegram; retain the query for a safe retry.
        await status.edit_text(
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
        [InlineKeyboardButton("➕ Add to Library", callback_data=f"v3save:{token}")],
        [InlineKeyboardButton("⬅️ Back to Results", callback_data=f"v3results:{token}")],
        [InlineKeyboardButton("🏠 Home", callback_data="hm:home")],
    ])


async def _show_library(
    message: Any,
    user_id: int,
    content_type: str,
    group_id: int,
    offset: int = 0,
) -> None:
    """Render the separate Series & Anime library."""
    if content_type not in {"all", "movie", "shows", "series", "anime"}:
        await message.edit_text("Invalid list filter. Open My Lists and try again.")
        return

    rows, total = await asyncio.to_thread(
        get_library_page,
        user_id,
        group_id or None,
        content_type,
        LIBRARY_PAGE_SIZE,
        offset,
    )
    labels = {"all": "All Items", "movie": "Movies", "shows": "Series & Anime", "series": "Series", "anime": "Anime"}
    title = f"📚 My Lists — {labels[content_type]}"

    group_scope = None
    if group_id:
        if content_type == "movie":
            group_scope = "movie"
        elif content_type in {"series", "anime"}:
            group_scope = content_type
        else:
            await message.edit_text("Choose Series or Anime to open its separate groups.")
            return
        group = await asyncio.to_thread(get_group, user_id, group_id, group_scope)
        if group is None:
            await message.edit_text("That group is no longer available. Open My Lists and choose a group again.")
            return
        title += f" · {group[1]}"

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

    lines = [title, f"{total} title(s)", ""]
    # Category selection happens in My Library. Keep each opened list focused
    # on its chosen category instead of repeating cross-category filter buttons.
    keyboard: list[list[InlineKeyboardButton]] = []

    if not rows:
        empty_messages = {
            "all": "Nothing here yet. Search for a movie, TV series or anime to add.",
            "movie": "No movies yet. Search for a movie and add it to a watchlist.",
            "shows": "No series or anime yet. Use /series or /anime to add one.",
            "series": "No TV series yet. Use /series title to add one.",
            "anime": "No anime yet. Use /anime title to add one.",
        }
        lines.append(empty_messages[content_type])
    for item_type, item_id, name, year, status, watched, total_eps, item_group, item_group_id in rows:
        icon = "🎬" if item_type == "movie" else ("📺" if item_type == "series" else "🎌")
        year_text = f" ({year})" if year else ""
        status_text = status.replace("_", " ").title()
        if total_eps is not None:
            progress = f"{watched}/{total_eps} eps"
        else:
            progress = f"{watched} eps"
        group_text = f" · {item_group}" if not group_id else ""
        lines.append(
            f"{icon} {name[:100]}{year_text}\n"
            f"   {status_text} · {progress}{group_text}"
        )
        if item_type == "movie":
            keyboard.append([InlineKeyboardButton(
                "↩️ Unwatch" if watched else "✅ Watched",
                callback_data=f"v3mw:{item_id}:{item_group_id}:{group_id}:{page_offset}:{content_type}",
            )])
        else:
            keyboard.append([
                InlineKeyboardButton("📖 Episodes", callback_data=f"v3ep:{item_id}:{item_type}:{group_id}:{page_offset}"),
                InlineKeyboardButton("⚙️ Status", callback_data=f"v3sm:{item_id}:{item_type}:{group_id}:{page_offset}"),
            ])
            keyboard.append([
                InlineKeyboardButton("↔ Move", callback_data=f"v3move:{item_id}:{content_type}:{group_id}:{page_offset}")
            ])

    nav: list[InlineKeyboardButton] = []
    if page > 0:
        nav.append(
            InlineKeyboardButton(
                "⬅️ Previous",
                callback_data=f"lib:{content_type}:{group_id}:{(page - 1) * LIBRARY_PAGE_SIZE}",
            )
        )
    if page + 1 < total_pages:
        nav.append(
            InlineKeyboardButton(
                "Next ➡️",
                callback_data=f"lib:{content_type}:{group_id}:{(page + 1) * LIBRARY_PAGE_SIZE}",
            )
        )
    if nav:
        keyboard.append(nav)

    keyboard.append([
        InlineKeyboardButton("📁 Change group", callback_data=f"v3groups:{content_type}"),
        InlineKeyboardButton("⬅️ My Lists", callback_data="hm:mylists"),
    ])
    await message.edit_text(
        "\n".join(lines),
        reply_markup=InlineKeyboardMarkup(keyboard),
        disable_web_page_preview=True,
    )



async def _show_manage_category_groups(message: Any, user_id: int, content_type: str) -> None:
    groups = await asyncio.to_thread(list_groups, user_id, content_type)
    rows = [
        [InlineKeyboardButton(
            f"📁 {name} · {count} titles",
            callback_data=f"v3mgs:{content_type}:{group_id}",
        )]
        for group_id, name, count in groups
    ]
    rows.extend([
        [InlineKeyboardButton(f"⬅️ Back to {content_type.title()} Groups", callback_data=f"v3groups:{content_type}")],
        [InlineKeyboardButton("🏠 Home", callback_data="hm:home")],
    ])
    await message.edit_text(
        f"⚙️ MANAGE {content_type.upper()} GROUPS\n"
        "━━━━━━━━━━━━━━━━━━\n"
        "Select a group to rename or delete it.",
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
    await message.edit_text(
        f"📁 {name}{note}\n\nTitles: {count}\n\nChoose a group action:",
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
        await message.edit_text(
            "Choose which category's groups to manage:",
            reply_markup=InlineKeyboardMarkup(keyboard),
        )
        return

    if content_type == "shows":
        await message.edit_text(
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
    keyboard = [[
        InlineKeyboardButton("📚 All groups", callback_data=f"lib:{content_type}:0:0")
    ]]
    for group_id, name, _count in groups:
        keyboard.append([
            InlineKeyboardButton(f"📁 {name}", callback_data=f"lib:{content_type}:{group_id}:0")
        ])
    if content_type in {"series", "anime"}:
        keyboard.append([InlineKeyboardButton(f"⚙️ Manage {content_type.title()} Groups", callback_data=f"v3mg:{content_type}")])
    if content_type in {"shows", "series", "anime"}:
        keyboard.append([InlineKeyboardButton("▶️ Continue Watching", callback_data="v3continue:0")])
    keyboard.append([InlineKeyboardButton("⬅️ My Lists", callback_data="hm:mylists")])
    instructions = (
        f"Choose a group to view your {label}.\n"
        "Manage groups with /newgroup, /renamegroup or /deletegroup."
    )
    await message.edit_text(instructions, reply_markup=InlineKeyboardMarkup(keyboard))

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
                callback_data=f"lib:{content_type}:{group_id}:{offset}",
            )
        ],
    ]
    await message.edit_text(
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
        await _show_library(loading, user_id, content_type, group[0], 0)
        return

    loading = await update.effective_message.reply_text("📺 Loading shows...")
    await _show_library(loading, user_id, "shows", 0, 0)


async def library_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Backward-compatible alias for /shows."""
    await shows_command(update, context)


async def episode_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Set or toggle an episode using a library show ID."""
    args = context.args or []
    if len(args) not in {3, 4}:
        await update.effective_message.reply_text(
            "Usage: /episode show_id season episode [watched|unwatched]\n"
            "For anime, use season 0. For TV series, use the TMDb season number."
        )
        return
    try:
        show_id, season, episode = map(int, args[:3])
        if len(args) == 3:
            state = await asyncio.to_thread(
                toggle_episode_watched,
                update.effective_user.id,
                show_id,
                season,
                episode,
            )
        else:
            choice = args[3].strip().lower()
            if choice not in {"watched", "unwatched"}:
                raise ValueError("State must be watched or unwatched.")
            state = await asyncio.to_thread(
                set_episode_watched,
                update.effective_user.id,
                show_id,
                season,
                episode,
                choice == "watched",
            )
    except (ValueError, TypeError):
        await update.effective_message.reply_text(
            "Invalid episode details. Example: /episode 42 1 3 watched"
        )
        return
    if state is None:
        await update.effective_message.reply_text(
            "That series/anime ID was not found in your library. Use /library to find its ID."
        )
        return
    await update.effective_message.reply_text(
        f"✅ Season {season}, episode {episode}: {'Watched' if state else 'Unwatched'}."
    )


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
    return str(row[0]), int(row[1]), str(row[2]), int(row[3]) if row[3] is not None else None


async def _show_episode_page(
    message: Any,
    user_id: int,
    tracked_show_id: int,
    season_number: int,
    offset: int = 0,
    return_type: str = "shows",
    return_group_id: int = 0,
    return_offset: int = 0,
    session: Any = None,
) -> None:
    show = await _get_owned_show(user_id, tracked_show_id)
    if not show:
        await message.edit_text("This series/anime is no longer in your library.")
        return
    provider, external_id, content_type, total_episodes = show
    if content_type == "series":
        season = await get_series_season(external_id, season_number, session)
        episode_rows = [
            (
                int(ep.get("episode_number") or 0),
                str(ep.get("name") or "Episode"),
            )
            for ep in (season.get("episodes") or [])
            if int(ep.get("episode_number") or 0) > 0
        ]
        season_name = str(season.get("name") or f"Season {season_number}")
    else:
        episode_rows = [
            (n, f"Episode {n}")
            for n in range(1, max(0, int(total_episodes or 0)) + 1)
        ]
        season_name = "Anime episodes"

    watched = await asyncio.to_thread(
        list_watched_episodes, user_id, tracked_show_id, season_number
    )
    if watched is None:
        await message.edit_text("This series/anime is no longer in your library.")
        return
    watched_set = set(watched)
    size = 8
    total = len(episode_rows)
    page = min(max(0, offset // size), max(0, (total - 1) // size))
    start = page * size
    progress_line = (
        f"{len(watched_set)}/{total} episodes watched"
        if content_type == "anime"
        else f"Season {season_number} · {len(watched_set)} watched · {total} listed"
    )
    lines = [f"📖 {season_name}", progress_line, ""]
    buttons: list[list[InlineKeyboardButton]] = []
    for number, name in episode_rows[start : start + size]:
        done = number in watched_set
        lines.append(f"{'✅' if done else '⬜'} Episode {number}: {name[:70]}")
        buttons.append(
            [
                InlineKeyboardButton(
                    ("↩️ Unwatch " if done else "✅ Watched ") + f"E{number}",
                    callback_data=(
                        f"v3toggle:{tracked_show_id}:{season_number}:{number}:{start}:"
                        f"{return_type}:{return_group_id}:{return_offset}"
                    ),
                )
            ]
        )

    if not episode_rows:
        if content_type == "anime" and not total_episodes:
            lines.append(
                "AniList has not provided the episode count for this anime.\n"
                f"To track an episode manually, use:\n"
                f"/episode {tracked_show_id} 0 EPISODE_NUMBER watched"
            )
        else:
            lines.append("No episodes are listed by the provider yet.")

    nav: list[InlineKeyboardButton] = []
    if start > 0:
        nav.append(
            InlineKeyboardButton(
                "⬅️ Previous",
                callback_data=(
                    f"v3page:{tracked_show_id}:{season_number}:{start-size}:"
                    f"{return_type}:{return_group_id}:{return_offset}"
                ),
            )
        )
    if start + size < total:
        nav.append(
            InlineKeyboardButton(
                "Next ➡️",
                callback_data=(
                    f"v3page:{tracked_show_id}:{season_number}:{start+size}:"
                    f"{return_type}:{return_group_id}:{return_offset}"
                ),
            )
        )
    if nav:
        buttons.append(nav)
    buttons.append(
        [
            InlineKeyboardButton(
                "⬅️ Back to Shows",
                callback_data=f"lib:{return_type}:{return_group_id}:{return_offset}",
            )
        ]
    )
    await message.edit_text("\n".join(lines), reply_markup=InlineKeyboardMarkup(buttons))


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

    lines = ["📜 Watched History", f"{total} title(s)", ""]
    if not rows:
        lines.append("You haven't watched anything yet.")
    for content_type, provider, external_id, title, year, watched_count, watched_at in rows:
        label = "🎬 Movie" if content_type == "movie" else ("🎌 Anime" if content_type == "anime" else "📺 Series")
        year_text = f" ({year})" if year else ""
        progress = "Watched" if content_type == "movie" else f"{watched_count} episode(s) watched"
        lines.append(f"{label}: {title[:120]}{year_text}\n   {progress}")
    buttons: list[list[InlineKeyboardButton]] = []
    if page > 0:
        buttons.append([InlineKeyboardButton("⬅️ Previous", callback_data=f"hist:{(page - 1) * page_size}")])
    if page + 1 < total_pages:
        buttons.append([InlineKeyboardButton("Next ➡️", callback_data=f"hist:{(page + 1) * page_size}")])
    buttons.append([InlineKeyboardButton("⬅️ Home", callback_data="hist:home")])
    await message.edit_text("\n".join(lines), reply_markup=InlineKeyboardMarkup(buttons))

async def _show_continue_watching(message: Any, user_id: int, offset: int = 0) -> None:
    """Show tracked series/anime with status=watching and their episode progress."""
    page_size = LIBRARY_PAGE_SIZE
    rows, total = await asyncio.to_thread(
        get_library_page, user_id, None, "shows", page_size, offset, "watching"
    )
    total_pages = max(1, (total + page_size - 1) // page_size)
    page = min(max(0, offset // page_size), total_pages - 1)
    page_offset = page * page_size
    if page_offset != offset:
        rows, total = await asyncio.to_thread(
            get_library_page, user_id, None, "shows", page_size, page_offset, "watching"
        )
    lines = ["▶️ Continue Watching", f"{total} title(s)", ""]
    keyboard: list[list[InlineKeyboardButton]] = []
    if not rows:
        lines.append("Nothing is marked as Watching yet. Open a series or anime and set its status to Watching.")
    for item_type, item_id, title, year, status, watched, total_eps, group_name, _group_id in rows:
        icon = "📺" if item_type == "series" else "🎌"
        year_text = f" ({year})" if year else ""
        progress = f"{watched}/{total_eps} episodes" if total_eps is not None else f"{watched} episodes watched"
        lines.append(f"{icon} {title[:100]}{year_text}\n   {progress} · {group_name}")
        keyboard.append([InlineKeyboardButton("📖 Continue", callback_data=f"v3ep:{item_id}:{item_type}:0:0")])
    nav = []
    if page > 0:
        nav.append(InlineKeyboardButton("⬅️ Previous", callback_data=f"v3continue:{(page - 1) * page_size}"))
    if page + 1 < total_pages:
        nav.append(InlineKeyboardButton("Next ➡️", callback_data=f"v3continue:{(page + 1) * page_size}"))
    if nav:
        keyboard.append(nav)
    keyboard.append([InlineKeyboardButton("⬅️ Back to Groups", callback_data="v3groups:shows")])
    await message.edit_text("\n".join(lines), reply_markup=InlineKeyboardMarkup(keyboard))


async def v3_callback_router(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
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
    await query.answer()

    try:
        if action == "v3continue" and len(data) == 2:
            await _show_continue_watching(
                query.message, user_id, _callback_int(data[1], maximum=1_000_000)
            )
            return

        if action == "hist" and len(data) == 2:
            if data[1] == "home":
                await query.edit_message_text(
                    "📜 Watched History",
                    reply_markup=InlineKeyboardMarkup([
                        [InlineKeyboardButton("🏠 Home", callback_data="hm:home")]
                    ]),
                )
                return
            await _show_history(query.message, user_id, _callback_int(data[1], maximum=1_000_000))
            return

        if action == "v3retry" and len(data) == 2:
            token = data[1]
            state = _sessions(context).get(token)
            if not state or state.get("user_id") != user_id:
                await query.edit_message_text("This search expired. Please search again.")
                return
            content_type = state["content_type"]
            session = context.application.bot_data.get("tmdb_session")
            payload = await search_series(state["query"], session=session) if content_type == "series" else await search_anime(state["query"], session=session)
            results = payload.get("results") or []
            if not results:
                await query.edit_message_text(f"No {content_type} results found for: {state['query']}")
                return
            state["results"] = results[:SEARCH_LIMIT]
            rows = []
            for index, item in enumerate(state["results"]):
                title = str(item.get("name") or "Unknown") if content_type == "series" else anime_title(item)
                rows.append([InlineKeyboardButton(title[:55], callback_data=f"v3pick:{token}:{index}")])
            rows.append([InlineKeyboardButton("⬅️ Home", callback_data="hm:home")])
            await query.edit_message_text(
                f"🔎 {content_type.title()} results for: {state['query']}\nChoose the correct title:",
                reply_markup=InlineKeyboardMarkup(rows),
            )
            return

        if action == "v3results" and len(data) == 2:
            token = data[1]
            state = _sessions(context).get(token)
            if not state or state.get("user_id") != user_id:
                await query.edit_message_text("This search expired. Please search again.")
                return
            rows = []
            for index, item in enumerate(state["results"]):
                title = str(item.get("name") or "Unknown") if state["content_type"] == "series" else anime_title(item)
                rows.append([InlineKeyboardButton(title[:55], callback_data=f"v3pick:{token}:{index}")])
            rows.append([InlineKeyboardButton("⬅️ Home", callback_data="hm:home")])
            await query.edit_message_text(
                f"🔎 {state['content_type'].title()} results for: {state['query']}\nChoose the correct title:",
                reply_markup=InlineKeyboardMarkup(rows),
            )
            return

        if action == "v3detail" and len(data) == 2:
            token = data[1]
            state = _sessions(context).get(token)
            if not state or state.get("user_id") != user_id or not state.get("selected"):
                await query.edit_message_text("This selection expired. Please search again.")
                return
            selected = state["selected"]
            description = format_series(selected) if state["content_type"] == "series" else format_anime(selected)
            await query.edit_message_text(
                description[:3900],
                reply_markup=_show_add_keyboard(token),
                disable_web_page_preview=True,
            )
            return

        if action == "v3pick" and len(data) == 3:
            token, index = data[1], _callback_int(data[2], maximum=SEARCH_LIMIT - 1)
            state = _sessions(context).get(token)
            if not state or state.get("user_id") != user_id:
                await query.edit_message_text("This search expired. Please search again.")
                return
            results = state["results"]
            if not 0 <= index < len(results):
                await query.edit_message_text("This selection is no longer valid.")
                return
            selected = results[index]
            state["selected_index"] = index
            state["selected"] = selected
            if state["content_type"] == "series":
                details = await get_series_details(
                    int(selected["id"]),
                    context.application.bot_data.get("tmdb_session"),
                )
                state["selected"] = details
                description = format_series(details)
            else:
                description = format_anime(selected)
            await query.edit_message_text(
                description[:3900],
                reply_markup=_show_add_keyboard(token),
                disable_web_page_preview=True,
            )
            return

        if action == "v3save" and len(data) == 2:
            token = data[1]
            state = _sessions(context).get(token)
            if not state or state.get("user_id") != user_id or not state.get("selected"):
                await query.edit_message_text("This selection expired. Please search again.")
                return
            groups = await asyncio.to_thread(list_groups, user_id, state["content_type"])
            keyboard = [
                [
                    InlineKeyboardButton(
                        f"📁 {name} ({count})",
                        callback_data=f"v3grp:{token}:{group_id}",
                    )
                ]
                for group_id, name, count in groups
            ]
            keyboard.extend([
                [InlineKeyboardButton("⬅️ Back to Details", callback_data=f"v3detail:{token}")],
                [InlineKeyboardButton("🏠 Home", callback_data="hm:home")],
            ])
            await query.edit_message_text(
                "Choose a group for this title:",
                reply_markup=InlineKeyboardMarkup(keyboard),
            )
            return

        if action == "v3grp" and len(data) == 3:
            token, group_id = data[1], _callback_int(data[2])
            state = _sessions(context).get(token)
            if not state or state.get("user_id") != user_id or not state.get("selected"):
                await query.edit_message_text("This selection expired. Please search again.")
                return
            item = state["selected"]
            content_type = state["content_type"]
            if content_type == "series":
                title = str(item.get("name") or "Unknown")
                first_air = str(item.get("first_air_date") or "")
                year = int(first_air[:4]) if first_air[:4].isdigit() else None
                poster = item.get("poster_path")
                total_episodes = item.get("number_of_episodes")
                provider = "tmdb"
            else:
                title = anime_title(item)
                start_date = item.get("startDate") or {}
                year = start_date.get("year") if isinstance(start_date, dict) else None
                cover = item.get("coverImage") or {}
                poster = cover.get("large") if isinstance(cover, dict) else None
                total_episodes = item.get("episodes")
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
            )
            if result == "added":
                await query.edit_message_text(f"✅ {title} added to your library.")
            elif result == "exists":
                await query.edit_message_text(
                    f"ℹ️ {title} is already saved in '{existing_group or 'another group'}'."
                )
            else:
                await query.edit_message_text("❌ Could not add this title. Check the group and try again.")
            return

        if action == "v3ep" and len(data) in {3, 5}:
            tracked_show_id = _callback_int(data[1], minimum=1)
            return_type = data[2] if len(data) == 5 else "shows"
            return_group_id = _callback_int(data[3]) if len(data) == 5 else 0
            return_offset = _callback_int(data[4], maximum=1_000_000) if len(data) == 5 else 0
            if return_type not in {"all", "shows", "series", "anime"}:
                raise ValueError("Invalid return filter")
            if return_type not in {"all", "shows", "series", "anime"}:
                return_type = "all"
            show = await _get_owned_show(user_id, tracked_show_id)
            if not show:
                await query.edit_message_text("This series/anime is no longer in your library.")
                return
            _, external_id, content_type, _ = show
            if content_type == "series":
                details = await get_series_details(
                    external_id,
                    context.application.bot_data.get("tmdb_session"),
                )
                seasons = [
                    x for x in (details.get("seasons") or [])
                    if int(x.get("season_number", -1)) >= 0
                ]
                rows = [
                    [
                        InlineKeyboardButton(
                            f"Season {int(x.get('season_number', 0))} · {int(x.get('episode_count') or 0)} eps",
                            callback_data=(
                                f"v3page:{tracked_show_id}:{int(x.get('season_number', 0))}:0:"
                                f"{return_type}:{return_group_id}:{return_offset}"
                            ),
                        )
                    ]
                    for x in seasons
                ]
                rows.append(
                    [
                        InlineKeyboardButton(
                            "⬅️ Back to Shows",
                            callback_data=f"lib:{return_type}:{return_group_id}:{return_offset}",
                        )
                    ]
                )
                await query.edit_message_text(
                    f"📺 {details.get('name') or 'Series'}\nChoose a season:",
                    reply_markup=InlineKeyboardMarkup(rows),
                )
            else:
                await _show_episode_page(
                    query.message,
                    user_id,
                    tracked_show_id,
                    0,
                    0,
                    return_type,
                    return_group_id,
                    return_offset,
                    context.application.bot_data.get("tmdb_session"),
                )
            return

        if action == "v3page" and len(data) in {4, 7}:
            tracked_show_id = _callback_int(data[1], minimum=1)
            season_number = _callback_int(data[2], maximum=999)
            page_offset = _callback_int(data[3], maximum=1_000_000)
            return_type = data[4] if len(data) == 7 else "shows"
            return_group_id = _callback_int(data[5]) if len(data) == 7 else 0
            return_offset = _callback_int(data[6], maximum=1_000_000) if len(data) == 7 else 0
            if return_type not in {"all", "shows", "series", "anime"}:
                raise ValueError("Invalid return filter")
            await _show_episode_page(
                query.message,
                user_id,
                tracked_show_id,
                season_number,
                page_offset,
                return_type,
                return_group_id,
                return_offset,
                context.application.bot_data.get("tmdb_session"),
            )
            return

        if action == "v3toggle" and len(data) in {5, 8}:
            tracked_show_id = _callback_int(data[1], minimum=1)
            season_number = _callback_int(data[2], maximum=999)
            episode_number = _callback_int(data[3], minimum=1, maximum=100_000)
            page_offset = _callback_int(data[4], maximum=1_000_000)
            return_type = data[5] if len(data) == 8 else "shows"
            return_group_id = _callback_int(data[6]) if len(data) == 8 else 0
            return_offset = _callback_int(data[7], maximum=1_000_000) if len(data) == 8 else 0
            if return_type not in {"all", "shows", "series", "anime"}:
                raise ValueError("Invalid return filter")
            changed = await asyncio.to_thread(
                toggle_episode_watched,
                user_id,
                tracked_show_id,
                season_number,
                episode_number,
            )
            if changed is None:
                await query.edit_message_text("This series/anime is no longer in your library.")
                return
            await _show_episode_page(
                query.message,
                user_id,
                tracked_show_id,
                season_number,
                page_offset,
                return_type,
                return_group_id,
                return_offset,
                context.application.bot_data.get("tmdb_session"),
            )
            return

        if action == "v3sm" and len(data) == 5:
            tracked_show_id = _callback_int(data[1], minimum=1)
            content_type = data[2]
            group_id = _callback_int(data[3])
            offset = _callback_int(data[4], maximum=1_000_000)
            if content_type not in {"all", "shows", "series", "anime"}:
                await query.edit_message_text("Invalid list filter.")
                return
            if not await _get_owned_show(user_id, tracked_show_id):
                await query.edit_message_text("That series/anime is no longer in your library.")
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
                    await query.edit_message_text(
                        f"✅ Tracking status updated to {status.replace('_', ' ').title()}. Open /shows to refresh."
                    )
                else:
                    await query.edit_message_text("That series/anime is no longer in your library.")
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
                await query.edit_message_text("Invalid status selection.")
                return
            changed = await asyncio.to_thread(
                set_show_status, user_id, tracked_show_id, status
            )
            if changed:
                await _show_library(
                    query.message, user_id, content_type, group_id, offset
                )
            else:
                await query.edit_message_text("That series/anime is no longer in your library.")
            return

        if action == "v3groups" and len(data) == 2:
            content_type = data[1]
            if content_type not in {"all", "movie", "shows", "series", "anime"}:
                content_type = "all"
            await _show_library_group_picker(query.message, user_id, content_type)
            return

        if action == "v3mg" and len(data) == 2:
            content_type = data[1]
            if content_type not in {"series", "anime"}:
                raise ValueError("Invalid group category")
            await _show_manage_category_groups(query.message, user_id, content_type)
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
            await query.edit_message_text(
                f"⚠️ DELETE {content_type.upper()} GROUP\n\n"
                f"Delete '{group[1]}' and remove its {group[2]} title(s) from this group?\n\n"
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
                await query.edit_message_text(
                    "❌ The General group cannot be deleted."
                    if name and name.casefold() == "general"
                    else "❌ That group no longer exists."
                )
                return
            await query.edit_message_text(
                f"✅ Deleted '{name}'. Removed {removed_count} {content_type} title(s) from that group.\n\n"
                "Other categories, Favourites, and History remain unchanged.",
                reply_markup=InlineKeyboardMarkup([
                    [InlineKeyboardButton(f"Back to Manage {content_type.title()} Groups", callback_data=f"v3mg:{content_type}")],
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
            choices.append([InlineKeyboardButton("⬅️ Back", callback_data=f"lib:{content_type}:{source_group}:{offset}")])
            await query.edit_message_text(f"Move this title to which {content_type.title()} group?", reply_markup=InlineKeyboardMarkup(choices))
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
                await query.edit_message_text("❌ Could not move this title. It may no longer be in your library.")
                return
            await _show_library(query.message, user_id, content_type, source_group, offset)
            return

        if action == "v3mw" and len(data) == 6:
            movie_id = _callback_int(data[1], minimum=1)
            movie_group_id = _callback_int(data[2])
            group_id = _callback_int(data[3])
            offset = _callback_int(data[4], maximum=1_000_000)
            content_type = data[5]
            if content_type not in {"all", "movie", "shows", "series", "anime"}:
                raise ValueError("Invalid list filter")
            changed = await asyncio.to_thread(toggle_watched, user_id, movie_id, movie_group_id)
            if changed is None:
                await query.edit_message_text("That movie is no longer in your list.")
                return
            await _show_library(query.message, user_id, content_type, group_id, offset)
            return

        if action == "lib" and len(data) == 4:
            content_type, group_id, offset = data[1], _callback_int(data[2]), _callback_int(data[3], maximum=1_000_000)
            if content_type not in {"all", "movie", "shows", "series", "anime"}:
                await query.edit_message_text("Invalid list filter. Open My Lists and try again.")
                return
            await _show_library(query.message, user_id, content_type, group_id, offset)
            return

        await query.edit_message_text("This button is no longer valid. Please open /library.")
    except (ValueError, TypeError, IndexError):
        await query.edit_message_text("This button is invalid or expired. Please try again.")
    except TelegramError:
        raise
    except Exception:
        await query.edit_message_text("❌ Something went wrong. Please try again.")
