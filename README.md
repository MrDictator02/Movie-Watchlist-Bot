
# Movie Watchlist Telegram Bot (Render Webhook)

Telegram bot that searches TMDb and stores a per-user watchlist in Neon PostgreSQL.

## Commands
- `/start` or `/help`
- `/search movie name`
- `/add movie name` (adds the first TMDb search result)
- `/watchlist`
- `/watched movie_id`
- `/remove movie_id`

## Render setup
Create a **Web Service** from this repository (Free plan), not a Background Worker.
Build command: `pip install -r requirements.txt`
Start command: `python bot.py`

Set these environment variables in Render:
- `TELEGRAM_BOT_TOKEN` — bot token from BotFather
- `TMDB_API_KEY` — TMDb API key
- `DATABASE_URL` — Neon PostgreSQL connection string (use SSL)
- `TELEGRAM_WEBHOOK_SECRET` — random secret string, 1–256 characters (letters/numbers recommended)

Render supplies `PORT` and `RENDER_EXTERNAL_HOSTNAME` automatically for a Web Service.
Do not put secrets into Git or commit a `.env` file.

## Notes
The Free Web Service can spin down when idle, so the bot may have a delay on the first request after inactivity.
