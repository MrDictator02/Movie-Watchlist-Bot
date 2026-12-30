
import os

from telegram import Update
from telegram.ext import (
    Application,
    CommandHandler,
    ContextTypes,
)

from tmdb import search_movie, format_movie
from database import add_movie,get_watchlist, mark_watched

# =========================
# START COMMAND
# =========================

async def start_command(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):
    await update.message.reply_text(
        "🎬 Welcome to Movie Watchlist Bot!\n\n"
        "Search movies and save them to your personal watchlist.\n\n"
        "Commands:\n"
        "/search <movie name> - Search movies\n"
        "/add <movie name> - Add movie to watchlist\n"
        "/watchlist - View your watchlist\n"
        "/help - Show help"
    )


# =========================
# SEARCH COMMAND
# =========================

async def search_command(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):
    if not context.args:
        await update.message.reply_text(
            "Usage: /search movie name\n"
            "Example: /search Interstellar"
        )
        return

    query = " ".join(context.args)

    movies = await search_movie(query)

    if not movies:
        await update.message.reply_text(
            "❌ No movies found."
        )
        return

    for movie in movies[:5]:
        caption = format_movie(movie)

        poster_path = movie.get("poster_path")

        if poster_path:
            poster_url = (
                "https://image.tmdb.org/t/p/w500"
                + poster_path
            )

            await update.message.reply_photo(
                photo=poster_url,
                caption=caption[:1024]
            )
        else:
            await update.message.reply_text(
                caption[:4000]
            )


# =========================
# ADD MOVIE COMMAND
# =========================

async def add_command(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):
    if not context.args:
        await update.message.reply_text(
            "Usage: /add movie name\n"
            "Example: /add Interstellar"
        )
        return

    query = " ".join(context.args)

    movies = await search_movie(query)

    if not movies:
        await update.message.reply_text(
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

    add_movie(
        user_id=update.effective_user.id,
        movie_id=movie_id,
        title=title,
        release_year=release_year,
        poster_path=movie.get("poster_path")
    )

    await update.message.reply_text(
        f"✅ Added *{title}* to your watchlist!",
        parse_mode="Markdown"
    )


# =========================
# WATCHLIST COMMAND
# =========================

async def watchlist_command(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):
    movies = get_watchlist(
        update.effective_user.id
    )

    if not movies:
        await update.message.reply_text(
            "🍿 Your watchlist is empty.\n\n"
            "Use /add movie name to add movies."
        )
        return

    message = "🎬 Your Personal Watchlist:\n\n"

    for movie_id, title, year, watched in movies:
        status = (
            "✅ Watched"
            if watched
            else "🍿 Not watched"
        )

        year_text = f" ({year})" if year else ""

        message += (
            f"• {title}{year_text} — {status}\n"
        )

    await update.message.reply_text(
        message[:4000]
    )




async def watched_command(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):
    if not context.args:
        await update.message.reply_text(
            "Usage: /watched movie_id\n"
            "Example: /watched 157336"
        )
        return

    try:
        movie_id = int(context.args[0])
    except ValueError:
        await update.message.reply_text(
            "❌ Please enter a valid movie ID."
        )
        return

    success = mark_watched(
        user_id=update.effective_user.id,
        movie_id=movie_id
    )

    if success:
        await update.message.reply_text(
            "✅ Movie marked as watched!"
        )
    else:
        await update.message.reply_text(
            "❌ Movie not found in your watchlist."
        )

# =========================
# HELP COMMAND
# =========================

async def help_command(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):
    await update.message.reply_text(
        "🎬 Movie Watchlist Bot Help\n\n"
        "/start - Start bot\n"
        "/search <movie> - Search movies\n"
        "/add <movie> - Add movie to watchlist\n"
        "/watchlist - View saved movies\n"
        "/help - Show commands\n\n"
        "Example:\n"
        "/search Avatar\n"
        "/add Interstellar"
    )


# =========================
# MAIN FUNCTION
# =========================

def main():
    TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")

    if not TOKEN:
        raise ValueError(
            "TELEGRAM_BOT_TOKEN environment variable is missing."
        )

    app = Application.builder().token(TOKEN).build()

    app.add_handler(
        CommandHandler("start", start_command)
    )

    app.add_handler(
        CommandHandler("search", search_command)
    )

    app.add_handler(
        CommandHandler("add", add_command)
    )

    app.add_handler(
        CommandHandler("watchlist", watchlist_command)
    )

app.add_handler(
    CommandHandler("watched", watched_command)
)



    app.add_handler(
        CommandHandler("help", help_command)
    )

    print("🎬 Movie Watchlist Bot is running...")

    app.run_polling()


# =========================
# RUN BOT
# =========================

if __name__ == "__main__":
    main()
