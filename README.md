# Movie Watchlist Telegram Bot

A Telegram bot that searches movies with TMDb and stores each user's personal watchlist in PostgreSQL (Neon works well).

## Commands

- `/start` or `/help` — show the command list
- `/search movie name` — search TMDb and show up to five results
- `/add movie name` — add the first TMDb search result
- `/watchlist` — show your saved movies
- `/watched movie_id` — mark one saved movie as watched
- `/remove movie_id` — remove one saved movie

The `/search` and `/add` queries are limited to 100 characters. `/add` deliberately adds the first TMDb result; check the title returned by `/search` if you want to make sure it is the correct movie.

## Required environment variables

- `TELEGRAM_BOT_TOKEN` — token created with BotFather
- `TMDB_API_KEY` — TMDb API key
- `DATABASE_URL` — PostgreSQL connection string; for Neon, use its SSL-enabled connection string (`sslmode=require`)
- `TELEGRAM_WEBHOOK_SECRET` — required in webhook mode; 1–256 letters, numbers, underscores, or hyphens
- `RUN_MODE` — `webhook` or `polling`; defaults to `webhook`

Render supplies `PORT` and `RENDER_EXTERNAL_HOSTNAME` automatically for a Web Service.

## Local run (Windows PowerShell)

1. Create a virtual environment:

   ```powershell
   py -m venv .venv
   .venv\Scripts\Activate.ps1
   ```

2. Install packages:

   ```powershell
   python -m pip install -r requirements.txt
   ```

3. Copy `.env.example` to `.env` and fill in your own values:

   ```powershell
   Copy-Item .env.example .env
   ```

4. Keep `RUN_MODE=polling` in your local `.env`, then run:

   ```powershell
   python bot.py
   ```

Do not run a local polling instance at the same time as the deployed webhook instance for the same bot token. Stop the Render service before local polling tests.

## Deploy to Render

1. Push the project files to your GitHub repository.
2. In Render, create a **Web Service** connected to that repository.
3. Use the commands in `render.yaml` (build: `pip install -r requirements.txt`; start: `python bot.py`).
4. Add the four required secrets in the Render Environment settings.
5. Set `RUN_MODE=webhook` in Render, or leave it unset (webhook is the default).
6. Deploy.

Never commit a real `.env` file or any API keys, bot tokens, or database passwords to GitHub.

## Database notes

The app creates the `watchlist` table and a per-user lookup index on startup. Movie rows are unique per `(user_id, movie_id)`, so adding the same movie twice does not create duplicates. SQL values are passed as parameters rather than interpolated into SQL strings.

If your database already has the original `watchlist` table, this code keeps using it. The `CREATE TABLE IF NOT EXISTS` statement does not alter existing columns; it only creates the table when it is absent.

## Deployment notes

- Render's free Web Services may spin down while idle, so the first interaction after inactivity can be delayed.
- This package has been syntax-checked, but successful live operation still depends on valid Telegram/TMDb credentials, a reachable Neon database, and a successful Render deployment.
