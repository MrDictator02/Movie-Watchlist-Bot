import asyncio
import logging
import os
import re
from typing import Optional

from dotenv import load_dotenv
from telegram import Update
from telegram.error import TelegramError
from telegram.ext import Application, CommandHandler, ContextTypes

from database import (
    add_movie,
    get_watchlist,
    init_db,
    mark_watched,
    remove_movie,
)
from tmdb import format_movie, search_movie


# Load local .env values. Render environment variables take precedence.
load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger(__name__)

MAX_QUERY_LENGTH = 100
MAX_TELEGRAM_TEXT_LENGTH = 3900


async def get_movie_query(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    command_name: str,
) -> Optional[str]:
    """Validate and return the movie query supplied to /search or /add."""
    query = " ".join(context.args or []).strip()

    if not query:
        await update.effective_message.reply_text(
            f"Usage: /{command_name} movie name"
        )
        return None

    if len(query) > MAX_QUERY_LENGTH:
        await update.effective_message.reply_text(
            f"❌ Search queries must be {MAX_QUERY_LENGTH} characters or fewer."
        )
        return None

    return query


async def start_command(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
) -> None:
    await update.effective_message.reply_text(
        "🎬 Welcome to Movie Watchlist Bot!\n\n"
        "/search <movie> — Search TMDb\n"
        "/add <movie> — Add the first search result\n"
        "/watchlist — View your saved movies\n"
        "/watched <movie_id> — Mark a movie as watched\n"
        "/remove <movie_id> — Remove a movie\n"
        "/help — Show commands"
    )


async def search_command(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
) -> None:
    query = await get_movie_query(update, context, "search")
    if query is None:
        return

    try:
        movies = await search_movie(query)

        if not movies:
            await update.effective_message.reply_text("❌ No movies found.")
            return

        for movie in movies[:5]:
            caption = format_movie(movie)
            poster_path = movie.get("poster_path")

            if poster_path:
                poster_url = f"https://image.tmdb.org/t/p/w500{poster_path}"
                try:
                    await update.effective_message.reply_photo(
                        photo=poster_url,
                        caption=caption[:1024],
                    )
                except TelegramError:
                    logger.warning(
                        "Poster failed for movie %s; sending text instead.",
                        movie.get("title"),
                        exc_info=True,
                    )
                    await update.effective_message.reply_text(
                        caption[:MAX_TELEGRAM_TEXT_LENGTH]
                    )
            else:
                await update.effective_message.reply_text(
                    caption[:MAX_TELEGRAM_TEXT_LENGTH]
                )

    except Exception:
        logger.exception("Movie search failed")
        await update.effective_message.reply_text(
            "❌ Movie search failed. Check TMDB_API_KEY and try again later."
        )


async def add_command(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
) -> None:
    query = await get_movie_query(update, context, "add")
    if query is None:
        return

    # Keep TMDb errors separate from database errors so the user gets
    # an accurate message about which operation failed.
    try:
        movies = await search_movie(query)
    except Exception:
        logger.exception("TMDb search failed while adding a movie")
        await update.effective_message.reply_text(
            "❌ Movie search failed. Check TMDB_API_KEY and try again later."
        )
        return

    if not movies:
        await update.effective_message.reply_text("❌ Movie not found.")
        return

    movie = movies[0]
    title = str(movie.get("title") or "Unknown")
    release_date = str(movie.get("release_date") or "")
    release_year = (
        int(release_date[:4]) if release_date[:4].isdigit() else None
    )

    try:
        movie_id = int(movie.get("id") or 0)
        if movie_id <= 0:
            raise ValueError("TMDb returned an invalid movie ID")
    except (TypeError, ValueError):
        logger.exception("TMDb returned an invalid movie ID")
        await update.effective_message.reply_text(
            "❌ TMDb returned invalid movie information. Please try another search."
        )
        return

    try:
        added = await asyncio.to_thread(
            add_movie,
            user_id=update.effective_user.id,
            movie_id=movie_id,
            title=title,
            release_year=release_year,
            poster_path=movie.get("poster_path"),
        )
    except Exception:
        logger.exception("Database insert failed while adding a movie")
        await update.effective_message.reply_text(
            "❌ Could not save the movie. Please check the database connection."
        )
        return

    await update.effective_message.reply_text(
        f"✅ Added {title}!"
        if added
        else f"ℹ️ {title} is already in your watchlist."
    )


async def watchlist_command(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
) -> None:
    try:
        movies = await asyncio.to_thread(
            get_watchlist,
            update.effective_user.id,
        )

        if not movies:
            await update.effective_message.reply_text(
                "🍿 Your watchlist is empty.\n"
                "Use /add movie name to add movies."
            )
            return

        chunks = []
        current = "🎬 Your Personal Watchlist:\n\n"

        for movie_id, title, year, watched in movies:
            status = "✅ Watched" if watched else "🍿 Not watched"
            year_text = f" ({year})" if year else ""
            # TMDb titles are normally short; the cap also protects Telegram
            # message length if a database row contains unexpected text.
            safe_title = str(title)[:300]
            entry = (
                f"• {safe_title}{year_text}\n"
                f"  ID: {movie_id} — {status}\n\n"
            )

            if len(current) + len(entry) > MAX_TELEGRAM_TEXT_LENGTH:
                if current:
                    chunks.append(current)
                current = ""

            current += entry

        if current:
            chunks.append(current)

        for chunk in chunks:
            await update.effective_message.reply_text(chunk)

    except Exception:
        logger.exception("Watchlist retrieval failed")
        await update.effective_message.reply_text(
            "❌ Could not load your watchlist. Please check the database connection."
        )


def parse_single_positive_id(args: list[str]) -> int:
    """Return one positive integer ID, rejecting missing/extra arguments."""
    if len(args) != 1:
        raise ValueError("Exactly one movie ID is required")

    movie_id = int(args[0])
    if movie_id <= 0:
        raise ValueError("Movie ID must be positive")

    return movie_id


async def watched_command(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
) -> None:
    try:
        movie_id = parse_single_positive_id(context.args or [])
    except (TypeError, ValueError):
        await update.effective_message.reply_text(
            "Usage: /watched movie_id\n❌ Enter one positive movie ID."
        )
        return

    try:
        success = await asyncio.to_thread(
            mark_watched,
            update.effective_user.id,
            movie_id,
        )
        await update.effective_message.reply_text(
            "✅ Movie marked as watched!"
            if success
            else "❌ Movie not found in your watchlist."
        )
    except Exception:
        logger.exception("Mark watched failed")
        await update.effective_message.reply_text(
            "❌ Could not update the movie. Please try again later."
        )


async def remove_command(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
) -> None:
    try:
        movie_id = parse_single_positive_id(context.args or [])
    except (TypeError, ValueError):
        await update.effective_message.reply_text(
            "Usage: /remove movie_id\n❌ Enter one positive movie ID."
        )
        return

    try:
        success = await asyncio.to_thread(
            remove_movie,
            update.effective_user.id,
            movie_id,
        )
        await update.effective_message.reply_text(
            "🗑️ Movie removed from your watchlist."
            if success
            else "❌ Movie not found in your watchlist."
        )
    except Exception:
        logger.exception("Remove movie failed")
        await update.effective_message.reply_text(
            "❌ Could not remove the movie. Please try again later."
        )


async def help_command(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
) -> None:
    await start_command(update, context)


async def error_handler(
    update: object,
    context: ContextTypes.DEFAULT_TYPE,
) -> None:
    logger.error(
        "Unhandled exception while processing an update",
        exc_info=context.error,
    )


def main() -> None:
    token = os.getenv("TELEGRAM_BOT_TOKEN")
    run_mode = os.getenv("RUN_MODE", "webhook").strip().lower()

    if not token:
        raise RuntimeError("Missing TELEGRAM_BOT_TOKEN environment variable.")

    if run_mode not in {"webhook", "polling"}:
        raise RuntimeError("RUN_MODE must be either 'webhook' or 'polling'.")

    external_hostname = None
    port = 10000
    secret_token = None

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
                "TELEGRAM_WEBHOOK_SECRET must be 1–256 characters "
                "using only letters, numbers, underscores, or hyphens."
            )

    # Validate the deployment mode before opening the database connection.
    init_db()

    app = Application.builder().token(token).build()
    app.add_handler(CommandHandler("start", start_command))
    app.add_handler(CommandHandler("search", search_command))
    app.add_handler(CommandHandler("add", add_command))
    app.add_handler(CommandHandler("watchlist", watchlist_command))
    app.add_handler(CommandHandler("watched", watched_command))
    app.add_handler(CommandHandler("remove", remove_command))
    app.add_handler(CommandHandler("help", help_command))
    app.add_error_handler(error_handler)

    if run_mode == "polling":
        logger.info("Starting Telegram bot in polling mode")
        app.run_polling(allowed_updates=Update.ALL_TYPES)
    else:
        webhook_url = f"https://{external_hostname}/telegram"
        logger.info("Starting Telegram webhook server on port %s", port)
        app.run_webhook(
            listen="0.0.0.0",
            port=port,
            url_path="telegram",
            webhook_url=webhook_url,
            secret_token=secret_token,
            allowed_updates=Update.ALL_TYPES,
        )


if __name__ == "__main__":
    main()
