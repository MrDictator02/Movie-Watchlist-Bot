
import os
import logging

from telegram import Update
from telegram.ext import (
    Application,
    CommandHandler,
    ContextTypes,
)

from tmdb import search_movie, format_movie
from database import (
    init_db,
    add_movie,
    get_watchlist,
    mark_watched,
    remove_movie,
)


logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)

logger = logging.getLogger(__name__)


# =========================
# START
# =========================

async def start_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.effective_message.reply_text(
        "🎬 Welcome to Movie Watchlist Bot!\n\n"
        "Commands:\n"
        "/search movie - Search movies\n"
        "/add movie - Add a movie\n"
        "/watchlist - View your watchlist\n"
        "/watched movie_id - Mark as watched\n"
        "/remove movie_id - Remove a movie\n"
        "/help - Show commands"
    )


# =========================
# SEARCH
# =========================

async def search_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.args:
        await update.effective_message.reply_text(
            "Usage: /search movie name\n"
            "Example: /search Interstellar"
        )
        return

    query = " ".join(context.args)

    try:
        movies = await search_movie(query)
    except Exception:
        logger.exception("Movie search failed")
        await update.effective_message.reply_text(
            "❌ Movie search failed. Please try again later."
        )
        return

    if not movies:
        await update.effective_message.reply_text("❌ No movies found.")
        return

    for movie in movies[:5]:
        caption = format_movie(movie)
        poster_path = movie.get("poster_path")

        if poster_path:
            poster_url = (
                "https://image.tmdb.org/t/p/w500" + poster_path
            )

            await update.effective_message.reply_photo(
                photo=poster_url,
                caption=caption[:1024],
            )
        else:
            await update.effective_message.reply_text(
                caption[:4000]
            )


# =========================
# ADD MOVIE
# =========================

async def add_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.args:
        await update.effective_message.reply_text(
            "Usage: /add movie name\n"
            "Example: /add Interstellar"
        )
        return

    query = " ".join(context.args)

    try:
        movies = await search_movie(query)

        if not movies:
            await update.effective_message.reply_text(
                "❌ Movie not found."
            )
            return

        movie = movies[0]

        title = movie.get("title", "Unknown")
        movie_id = movie["id"]

        release_date = movie.get("release_date", "")
        release_year = (
            int(release_date[:4])
            if release_date[:4].isdigit()
            else None
        )

        added = add_movie(
            user_id=update.effective_user.id,
            movie_id=movie_id,
            title=title,
            release_year=release_year,
            poster_path=movie.get("poster_path"),
        )

        if added:
            await update.effective_message.reply_text(
                f"✅ Added {title} to your watchlist!"
            )
        else:
            await update.effective_message.reply_text(
                f"ℹ️ {title} is already in your watchlist."
            )

    except Exception:
        logger.exception("Adding movie failed")
        await update.effective_message.reply_text(
            "❌ Could not add the movie. Please try again."
        )


# =========================
# VIEW WATCHLIST
# =========================

async def watchlist_command(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):
    try:
        movies = get_watchlist(update.effective_user.id)

        if not movies:
            await update.effective_message.reply_text(
                "🍿 Your watchlist is empty.\n"
                "Use /add movie name to add movies."
            )
            return

        message = "🎬 Your Personal Watchlist:\n\n"

        for movie_id, title, year, watched in movies:
            status = "✅ Watched" if watched else "🍿 Not watched"
            year_text = f" ({year})" if year else ""

            message += (
                f"• {title}{year_text}\n"
                f"  ID: {movie_id} — {status}\n\n"
            )

        # Telegram message size limit
        await update.effective_message.reply_text(
            message[:4000]
        )

    except Exception:
        logger.exception("Watchlist retrieval failed")
        await update.effective_message.reply_text(
            "❌ Could not load your watchlist."
        )


# =========================
# MARK WATCHED
# =========================

async def watched_command(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):
    if not context.args:
        await update.effective_message.reply_text(
            "Usage: /watched movie_id\n"
            "Example: /watched 157336"
        )
        return

    try:
        movie_id = int(context.args[0])
    except ValueError:
        await update.effective_message.reply_text(
            "❌ Enter a valid movie ID."
        )
        return

    try:
        success = mark_watched(
            user_id=update.effective_user.id,
            movie_id=movie_id,
        )

        if success:
            await update.effective_message.reply_text(
                "✅ Movie marked as watched!"
            )
        else:
            await update.effective_message.reply_text(
                "❌ Movie not found in your watchlist."
            )

    except Exception:
        logger.exception("Mark watched failed")
        await update.effective_message.reply_text(
            "❌ Could not update the movie."
        )


# =========================
# REMOVE MOVIE
# =========================

async def remove_command(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):
    if not context.args:
        await update.effective_message.reply_text(
            "Usage: /remove movie_id\n"
            "Example: /remove 157336"
        )
        return

    try:
        movie_id = int(context.args[0])
    except ValueError:
        await update.effective_message.reply_text(
            "❌ Enter a valid movie ID."
        )
        return

    try:
        success = remove_movie(
            user_id=update.effective_user.id,
            movie_id=movie_id,
        )

        if success:
            await update.effective_message.reply_text(
                "🗑️ Movie removed from your watchlist."
            )
        else:
            await update.effective_message.reply_text(
                "❌ Movie not found in your watchlist."
            )

    except Exception:
        logger.exception("Remove movie failed")
        await update.effective_message.reply_text(
            "❌ Could not remove the movie."
        )


# =========================
# HELP
# =========================

async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.effective_message.reply_text(
        "🎬 Movie Watchlist Bot Help\n\n"
        "/start - Start bot\n"
        "/search <movie> - Search movies\n"
        "/add <movie> - Add movie to watchlist\n"
        "/watchlist - View your saved movies\n"
        "/watched <movie_id> - Mark as watched\n"
        "/remove <movie_id> - Remove movie\n"
        "/help - Show commands\n\n"
        "Example:\n"
        "/search Avatar\n"
        "/add Interstellar"
    )


# =========================
# MAIN
# =========================

def main():
    token = os.getenv("TELEGRAM_BOT_TOKEN")

    if not token:
        raise ValueError("TELEGRAM_BOT_TOKEN is missing.")

    # Create the database table if it doesn't exist
    init_db()

    app = Application.builder().token(token).build()

    app.add_handler(CommandHandler("start", start_command))
    app.add_handler(CommandHandler("search", search_command))
    app.add_handler(CommandHandler("add", add_command))
    app.add_handler(CommandHandler("watchlist", watchlist_command))
    app.add_handler(CommandHandler("watched", watched_command))
    app.add_handler(CommandHandler("remove", remove_command))
    app.add_handler(CommandHandler("help", help_command))

    print("🎬 Movie Watchlist Bot is running...")

    app.run_polling()


if __name__ == "__main__":
    main()
