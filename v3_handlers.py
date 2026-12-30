"""Telegram handlers for V3 series, anime and combined library browsing."""

from __future__ import annotations

import asyncio
import secrets
from typing import Any

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.error import TelegramError
from telegram.ext import ContextTypes

from anilist import anime_title, format_anime, search_anime
from database import (
    add_tracked_show, find_group, get_library_page,
    get_connection, list_groups, list_watched_episodes, set_episode_watched,
    set_show_status, toggle_episode_watched,
)
from tmdb import format_series, get_series_details, get_series_season, search_series


SEARCH_LIMIT = 5
LIBRARY_PAGE_SIZE = 5


def _sessions(context: ContextTypes.DEFAULT_TYPE) -> dict[str, dict[str, Any]]:
    sessions = context.user_data.setdefault("v3_search_sessions", {})
    while len(sessions) > 8:
        sessions.pop(next(iter(sessions)))
    return sessions


def _session_token() -> str:
    return secrets.token_urlsafe(5).replace("-", "").replace("_", "")[:8]


async def _search_content(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    content_type: str,
) -> None:
    query = " ".join(context.args or []).strip()
    if not query:
        await update.effective_message.reply_text(
            f"Usage: /{content_type} title"
        )
        return

    status = await update.effective_message.reply_text(
        "🔎 Searching " + ("TMDb" if content_type == "series" else "AniList") + "..."
    )
    session = context.application.bot_data.get("tmdb_session")
    try:
        if content_type == "series":
            payload = await search_series(query, session=session)
        else:
            payload = await search_anime(query, session=session)
        results = payload.get("results") or []
        if not results:
            await status.edit_text(f"No {content_type} results found for: {query}")
            return

        token = _session_token()
        _sessions(context)[token] = {
            "user_id": update.effective_user.id,
            "content_type": content_type,
            "query": query,
            "results": results[:SEARCH_LIMIT],
        }
        rows = []
        for index, item in enumerate(results[:SEARCH_LIMIT]):
            title = (
                str(item.get("name") or "Unknown")
                if content_type == "series"
                else anime_title(item)
            )
            rows.append(
                [
                    InlineKeyboardButton(
                        title[:55],
                        callback_data=f"v3pick:{token}:{index}",
                    )
                ]
            )
        await status.edit_text(
            f"🔎 {content_type.title()} results for: {query}\nChoose the correct title:",
            reply_markup=InlineKeyboardMarkup(rows),
        )
    except Exception:
        # Avoid leaking provider response bodies or request details to Telegram.
        await status.edit_text(
            f"❌ {content_type.title()} search failed. Please try again later."
        )


async def series_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await _search_content(update, context, "series")


async def anime_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await _search_content(update, context, "anime")


def _show_add_keyboard(token: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [[InlineKeyboardButton("➕ Add to Library", callback_data=f"v3save:{token}")]]
    )


async def _show_library(
    message: Any,
    user_id: int,
    content_type: str,
    group_id: int,
    offset: int = 0,
) -> None:
    kind = None if content_type == "all" else content_type
    rows, total = await asyncio.to_thread(
        get_library_page,
        user_id,
        group_id or None,
        kind,
        LIBRARY_PAGE_SIZE,
        offset,
    )
    labels = {
        "all": "All",
        "movie": "Movies",
        "series": "Series",
        "anime": "Anime",
    }
    title = f"📚 Library — {labels[content_type]}"
    if group_id:
        groups = await asyncio.to_thread(list_groups, user_id)
        group_name = next((name for gid, name, _ in groups if gid == group_id), None)
        if group_name is None:
            await message.edit_text("That group is no longer available. Use /library again.")
            return
        title += f" ({group_name})"

    total_pages = max(1, (total + LIBRARY_PAGE_SIZE - 1) // LIBRARY_PAGE_SIZE)
    page = min(offset // LIBRARY_PAGE_SIZE, total_pages - 1)
    if page != offset // LIBRARY_PAGE_SIZE:
        rows, total = await asyncio.to_thread(
            get_library_page,
            user_id,
            group_id or None,
            kind,
            LIBRARY_PAGE_SIZE,
            page * LIBRARY_PAGE_SIZE,
        )

    lines = [title, f"{total} item(s)", ""]
    if not rows:
        lines.append("🍿 Nothing here yet. Use /search, /series or /anime to add something.")
    for item_type, item_id, name, year, status, watched, total_eps, group_name in rows:
        year_text = f" ({year})" if year else ""
        if item_type == "movie":
            detail = "✅ Watched" if status == "watched" else "🍿 Unwatched"
            icon = "🎬"
        else:
            detail = status.replace("_", " ").title()
            if total_eps is not None:
                detail += f" · {watched}/{total_eps} episodes"
            else:
                detail += f" · {watched} watched"
            icon = "📺" if item_type == "series" else "🎌"
        group_text = f" · {group_name}" if not group_id else ""
        lines.append(f"{icon} {name[:100]}{year_text} [ID: {item_id}]\n   {detail}{group_text}")

    filter_row = [
        InlineKeyboardButton(
            label,
            callback_data=f"lib:{filter_type}:{group_id}:0",
        )
        for filter_type, label in (
            ("all", "All"),
            ("movie", "Movies"),
            ("series", "Series"),
            ("anime", "Anime"),
        )
    ]
    keyboard = [filter_row]
    for item_type, item_id, name, year, status, watched, total_eps, group_name in rows:
        if item_type == "movie":
            continue
        status_buttons = [
            InlineKeyboardButton("Plan", callback_data=f"v3st:{item_id}:plan_to_watch"),
            InlineKeyboardButton("Watching", callback_data=f"v3st:{item_id}:watching"),
            InlineKeyboardButton("Done", callback_data=f"v3st:{item_id}:completed"),
        ]
        status_buttons.append(
            InlineKeyboardButton("Hold", callback_data=f"v3st:{item_id}:on_hold")
        )
        status_buttons.append(
            InlineKeyboardButton("Drop", callback_data=f"v3st:{item_id}:dropped")
        )
        keyboard.append(status_buttons)
        keyboard.append([InlineKeyboardButton("📖 Episodes", callback_data=f"v3ep:{item_id}:0")])
    nav = []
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
    await message.edit_text(
        "\n".join(lines),
        reply_markup=InlineKeyboardMarkup(keyboard),
        disable_web_page_preview=True,
    )


async def library_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    group_id = 0
    if context.args:
        group_name = " ".join(context.args).strip()
        group = await asyncio.to_thread(find_group, update.effective_user.id, group_name)
        if not group:
            await update.effective_message.reply_text(
                f"Group '{group_name}' was not found. Use /groups."
            )
            return
        group_id = group[0]
        loading = await update.effective_message.reply_text("📚 Loading this group...")
        await _show_library(
            loading,
            update.effective_user.id,
            "all",
            group_id,
            0,
        )
        return
    groups = await asyncio.to_thread(list_groups, update.effective_user.id)
    keyboard = [
        [
            InlineKeyboardButton(
                f"📁 {name} ({count})",
                callback_data=f"lib:all:{gid}:0",
            )
        ]
        for gid, name, count in groups
    ]
    keyboard.insert(
        0,
        [
            InlineKeyboardButton(
                "All groups",
                callback_data="lib:all:0:0",
            )
        ],
    )
    await update.effective_message.reply_text(
        "📚 Choose a group, or view all groups:",
        reply_markup=InlineKeyboardMarkup(keyboard),
    )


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


async def _show_episode_page(message: Any, user_id: int, tracked_show_id: int, season_number: int, offset: int = 0) -> None:
    show = await _get_owned_show(user_id, tracked_show_id)
    if not show:
        await message.edit_text("This series/anime is no longer in your library.")
        return
    provider, external_id, content_type, total_episodes = show
    if content_type == "series":
        season = await get_series_season(external_id, season_number, None)
        episode_rows = [(int(ep.get("episode_number") or 0), str(ep.get("name") or "Episode")) for ep in (season.get("episodes") or []) if int(ep.get("episode_number") or 0) > 0]
        season_name = str(season.get("name") or f"Season {season_number}")
    else:
        episode_rows = [(n, f"Episode {n}") for n in range(1, max(0, int(total_episodes or 0)) + 1)]
        season_name = "Anime episodes"
    watched = await asyncio.to_thread(list_watched_episodes, user_id, tracked_show_id, season_number)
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
    buttons = []
    for number, name in episode_rows[start:start + size]:
        done = number in watched_set
        lines.append(f"{'✅' if done else '⬜'} Episode {number}: {name[:70]}")
        buttons.append([InlineKeyboardButton(("↩️ Unwatch " if done else "✅ Watched ") + f"E{number}", callback_data=f"v3toggle:{tracked_show_id}:{season_number}:{number}:{start}")])
    if not episode_rows:
        if content_type == "anime" and total_episodes is None:
            lines.append(
                "AniList has not provided the episode count for this anime.\n"
                f"To track an episode manually, use:\n"
                f"/episode {tracked_show_id} 0 EPISODE_NUMBER watched"
            )
        else:
            lines.append("No episodes are listed by the provider yet.")
    nav = []
    if start > 0:
        nav.append(InlineKeyboardButton("⬅️ Previous", callback_data=f"v3page:{tracked_show_id}:{season_number}:{start-size}"))
    if start + size < total:
        nav.append(InlineKeyboardButton("Next ➡️", callback_data=f"v3page:{tracked_show_id}:{season_number}:{start+size}"))
    if nav:
        buttons.append(nav)
    buttons.append([InlineKeyboardButton("⬅️ Back to Library", callback_data="lib:all:0:0")])
    await message.edit_text("\n".join(lines), reply_markup=InlineKeyboardMarkup(buttons))


async def v3_callback_router(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
) -> None:
    query = update.callback_query
    if query is None or not query.data:
        return
    data = query.data.split(":")
    action = data[0]
    user_id = query.from_user.id
    await query.answer()

    try:
        if action == "v3pick" and len(data) == 3:
            token, index = data[1], int(data[2])
            state = _sessions(context).get(token)
            if not state or state.get("user_id") != user_id:
                await query.edit_message_text("This search expired. Please search again.")
                return
            results = state["results"]
            if not 0 <= index < len(results):
                await query.edit_message_text("This selection is no longer valid.")
                return
            selected = results[index]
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
            groups = await asyncio.to_thread(list_groups, user_id)
            keyboard = [
                [
                    InlineKeyboardButton(
                        f"📁 {name} ({count})",
                        callback_data=f"v3grp:{token}:{group_id}",
                    )
                ]
                for group_id, name, count in groups
            ]
            await query.edit_message_text(
                "Choose a group for this title:",
                reply_markup=InlineKeyboardMarkup(keyboard),
            )
            return

        if action == "v3grp" and len(data) == 3:
            token, group_id = data[1], int(data[2])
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

        if action == "v3ep" and len(data) == 3:
            tracked_show_id = int(data[1])
            show = await _get_owned_show(user_id, tracked_show_id)
            if not show:
                await query.edit_message_text("This series/anime is no longer in your library.")
                return
            _, external_id, content_type, _ = show
            if content_type == "series":
                details = await get_series_details(external_id, context.application.bot_data.get("tmdb_session"))
                seasons = [x for x in (details.get("seasons") or []) if int(x.get("season_number", -1)) >= 0]
                rows = [[InlineKeyboardButton(f"Season {int(x.get('season_number', 0))} · {int(x.get('episode_count') or 0)} eps", callback_data=f"v3page:{tracked_show_id}:{int(x.get('season_number', 0))}:0")] for x in seasons]
                rows.append([InlineKeyboardButton("⬅️ Back to Library", callback_data="lib:all:0:0")])
                await query.edit_message_text(
                    f"📺 {details.get('name') or 'Series'}\nChoose a season:",
                    reply_markup=InlineKeyboardMarkup(rows),
                )
            else:
                await _show_episode_page(query.message, user_id, tracked_show_id, 0, 0)
            return

        if action == "v3page" and len(data) == 4:
            await _show_episode_page(query.message, user_id, int(data[1]), int(data[2]), int(data[3]))
            return

        if action == "v3toggle" and len(data) == 5:
            tracked_show_id, season_number, episode_number, offset = map(int, data[1:])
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
            await _show_episode_page(query.message, user_id, tracked_show_id, season_number, offset)
            return

        if action == "v3st" and len(data) == 3:
            tracked_show_id = int(data[1])
            status = data[2]
            changed = await asyncio.to_thread(
                set_show_status, user_id, tracked_show_id, status
            )
            if changed:
                await query.edit_message_text(
                    f"✅ Tracking status updated to {status.replace('_', ' ').title()}. Open /library to refresh."
                )
            else:
                await query.edit_message_text("That series/anime is no longer in your library.")
            return

        if action == "lib" and len(data) == 4:
            content_type, group_id, offset = data[1], int(data[2]), int(data[3])
            if content_type not in {"all", "movie", "series", "anime"}:
                await query.edit_message_text("Invalid library filter.")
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
