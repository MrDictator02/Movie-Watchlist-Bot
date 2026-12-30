# Movie Watchlist Telegram Bot

Telegram bot for searching movies with TMDb and maintaining a personal watchlist in Neon PostgreSQL.

## Commands

- `/start` or `/help` — show commands
- `/search movie name` — search TMDb
- `/add movie name` — add the first TMDb result
- `/watchlist` — show your saved movies
- `/watched movie_id` — mark a saved movie as watched
- `/remove movie_id` — remove a saved movie

## Render deployment

Create a **Web Service**, not a Background Worker.

- Build command: `pip install -r requirements.txt`
- Start command: `python bot.py`

Set these environment variables in the Render dashboard:

- `TELEGRAM_BOT_TOKEN`
- `TMDB_API_KEY`
- `DATABASE_URL` (use the Neon connection string with SSL)
- `TELEGRAM_WEBHOOK_SECRET` (1–256 letters, numbers, underscores, or hyphens)

Render provides `PORT` and `RENDER_EXTERNAL_HOSTNAME` automatically to Web Services.

Never commit a real `.env` file or secrets to GitHub.

## Notes

Render Free Web Services can spin down when idle. The first bot interaction after inactivity may be delayed while the service wakes.
