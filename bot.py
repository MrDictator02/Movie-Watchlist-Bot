import asyncio
import logging
import os
import re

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


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger(__name__)


async def start_command(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
) -> None:
    await update.effective_message.reply_text(
        "🎬 Welcome to Movie Watchlist Bot!\n\n"
        "/search <movie> — Search TMDb\n"
        "/add <movie> — Add the first result\n"
        "/watchlist — View your saved movies\n"
        "/watched <movie_id> — Mark as watched\n"
        "/remove <movie_id> — Remove a movie\n"
        "/help — Show commands"
    )


async def search_command(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
) -> None:
    if not context.args:
        await update.effective_message.reply_text(
            "Usage: /search movie name"
        )
        return

    try:
        movies = await search_movie(" ".join(context.args))

        if not movies:
            await update.effective_message.reply_text(
                "❌ No movies found."
            )
            return

        for movie in movies[:5]:
            caption = format_movie(movie)
            poster_path = movie.get("poster_path")

            if poster_path:
                poster_url = (
                    f"https://image.tmdb.org/t/p/w500{poster_path}"
                )

                try:
                    await update.effective_message.reply_photo(
                        photo=poster_url,
                        caption=caption[:1024],
                    )

                except TelegramError:
                    logger.warning(
                        "Poster failed for movie: %s",
                        movie.get("title"),
                        exc_info=True,
                    )
                    await update.effective_message.reply_text(
                        caption[:4000]
                    )

            else:
                await update.effective_message.reply_text(
                    caption[:4000]
                )

    except Exception:
        logger.exception("Movie search failed")
        await update.effective_message.reply_text(
            "❌ Movie search failed. Check TMDB_API_KEY "
            "and try again later."
        )

async def add_command(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
) -> None:
    if not context.args:
        await update.effective_message.reply_text(
            "Usage: /add movie name"
        )
        return

    try:
        movies = await search_movie(" ".join(context.args))
        if not movies:
            await update.effective_message.reply_text("❌ Movie not found.")
            return

        movie = movies[0]
        release_date = movie.get("release_date") or ""
        release_year = (
            int(release_date[:4]) if release_date[:4].isdigit() else None
        )
        title = movie.get("title") or "Unknown"

        added = await asyncio.to_thread(
            add_movie,
            user_id=update.effective_user.id,
            movie_id=int(movie["id"]),
            title=title,
            release_year=release_year,
            poster_path=movie.get("poster_path"),
        )

        await update.effective_message.reply_text(
            f"✅ Added {title}!"
            if added
            else f"ℹ️ {title} is already in your watchlist."
        )

    except Exception:
        logger.exception("Adding movie failed")
        await update.effective_message.reply_text(
            "❌ Could not add the movie. Check the database connection."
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
            entry = (
                f"• {title}{year_text}\n"
                f"  ID: {movie_id} — {status}\n\n"
            )

            if len(current) + len(entry) > 3900:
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
            "❌ Could not load your watchlist. Check the database connection."
        )


async def watched_command(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
) -> None:
    if not context.args:
        await update.effective_message.reply_text(
            "Usage: /watched movie_id"
        )
        return

    try:
        movie_id = int(context.args[0])
        if movie_id <= 0:
            raise ValueError
    except ValueError:
        await update.effective_message.reply_text(
            "❌ Enter a positive movie ID."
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
            "❌ Could not update the movie."
        )


async def remove_command(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
) -> None:
    if not context.args:
        await update.effective_message.reply_text(
            "Usage: /remove movie_id"
        )
        return

    try:
        movie_id = int(context.args[0])
        if movie_id <= 0:
            raise ValueError
    except ValueError:
        await update.effective_message.reply_text(
            "❌ Enter a positive movie ID."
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
            "❌ Could not remove the movie."
        )


async def help_command(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
) -> None:
    await start_command(update, context)


def main() -> None:
    token = os.getenv("TELEGRAM_BOT_TOKEN")
    external_hostname = os.getenv("RENDER_EXTERNAL_HOSTNAME")
    port = int(os.getenv("PORT", "10000"))
    secret_token = os.getenv("TELEGRAM_WEBHOOK_SECRET")

    if not token:
        raise RuntimeError("Missing TELEGRAM_BOT_TOKEN environment variable.")

    if not external_hostname:
        raise RuntimeError(
            "Missing RENDER_EXTERNAL_HOSTNAME. "
            "Deploy this app as a Render Web Service."
        )

    if not secret_token or not re.fullmatch(
        r"[A-Za-z0-9_-]{1,256}",
        secret_token,
    ):
        raise RuntimeError(
            "TELEGRAM_WEBHOOK_SECRET must be 1–256 characters "
            "using only letters, numbers, underscores, or hyphens."
        )

    init_db()

    app = Application.builder().token(token).build()
    app.add_handler(CommandHandler("start", start_command))
    app.add_handler(CommandHandler("search", search_command))
    app.add_handler(CommandHandler("add", add_command))
    app.add_handler(CommandHandler("watchlist", watchlist_command))
    app.add_handler(CommandHandler("watched", watched_command))
    app.add_handler(CommandHandler("remove", remove_command))
    app.add_handler(CommandHandler("help", help_command))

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
