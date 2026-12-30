
import os
from telegram import Update
from telegram.ext import (
    Application,
    CommandHandler,
    ContextTypes,
)
from tmdb import search_movie, format_movie

BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "🎬 Welcome to Movie Watchlist Bot!\n\n"
        "Search for movies using:\n"
        "/search movie_name\n\n"
        "Example:\n"
        "/search Inception"
    )


async def search(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.args:
        await update.message.reply_text(
            "Please enter a movie name.\n"
            "Example: /search Leo"
        )
        return

    query = " ".join(context.args)

    await update.message.reply_text(
        f"🔎 Searching for {query}..."
    )

    movies = await search_movie(query)

    if not movies:
        await update.message.reply_text(
            "❌ No movies found. Try another title."
        )
        return

    for movie in movies[:5]:
        details = format_movie(movie)

        poster_path = movie.get("poster_path")

        if poster_path:
            poster_url = (
                "https://image.tmdb.org/t/p/w500"
                + poster_path
            )

            await update.message.reply_photo(
                photo=poster_url,
                caption=details[:1024]
            )
        else:
            await update.message.reply_text(
                details[:4000]
            )


def main():
    if not BOT_TOKEN:
        raise ValueError(
            "TELEGRAM_BOT_TOKEN environment variable is missing"
        )

    app = Application.builder().token(BOT_TOKEN).build()

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("search", search))

    print("Movie Bot is starting...")

    app.run_polling()


if __name__ == "__main__":
    main()
