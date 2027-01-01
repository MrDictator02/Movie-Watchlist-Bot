# Movie Watchlist Telegram Bot — V3 development branch

A single Telegram bot for Movies, TV Series and Anime. Movies, TV Series and Anime each have independent user-owned groups. Movies use whole-title watched status; Series and Anime use season-level progress only.

## V3 features implemented on this branch

- `/search movie name` and `/add movie name` keep the existing TMDb movie flow.
- `/series title` searches TMDb TV series and lets the user save a selected series to a group.
- `/anime title` searches AniList anime and lets the user save a selected title to a group.
- `/library` is a backward-compatible alias for the Series & Anime library (`/shows`); `/library group name` opens a Series & Anime group. The combined Movies + Series + Anime library is available from My Lists.
- `/history` shows watched movies and watched seasons for Series/Anime, with pagination. History remains available after an item is removed from the active library.
- The Home menu has Search and Discover side by side, with full-width My Library and Settings buttons below. My Library separates Movies, Series and Anime; Favourites and History remain separate. Settings provides independent Movie Reminders and General Bot Updates preferences, Watchlist Preferences, and About & Help. Notification delivery integrations are still separate work; TV-series and Anime reminders remain postponed.
- Discover includes Popular, Top Rated, Upcoming and Now Playing collections, plus Genre, Release Year, Runtime and Surprise Me filters. Upcoming and Now Playing default to India (IN).
- Movie Favourites are separate from watchlist/watched status; Like and Dislike are separate, mutually exclusive reactions.
- My Library keeps Movies, Series and Anime separate, with no All category. Favourites and Watched History have their own screens; each opened list stays focused on its selected category.
- Movie, Series and Anime groups are fully separate. A group created in one category never appears in another.
- Series/Anime tracking statuses and season-level progress are supported. Each season is marked watched or unwatched as a whole; individual episode progress is not part of V3. AniList currently supplies an overall episode count but no reliable season breakdown, so an Anime title is shown as one provider-defined season rather than inventing season boundaries. For ongoing titles with no final total, V3 resolves the latest aired regular episode from Simkl when `SIMKL_CLIENT_ID` is configured, then falls back to Tenrai's dated MAL episode history. Such counts are shown with `~` to distinguish aired-so-far from final totals; specials are excluded from Simkl counts.
- Series and Anime library entries provide View Seasons, Remove (with category-specific confirmation and success screens), Status and Move actions. Removal is confirmed, applies only to the selected title, and preserves watched-season history and other library data.
- **Episode reminders are postponed:** both anime and TV-series reminder features are outside the active V3 scope. Do not enable, test as a release feature, or rely on scheduled reminder delivery unless the user explicitly reopens this work.
- Older reminder-worker code and related settings/database structures may still exist on this development branch. Their presence is historical/unfinished code, not approval to run them or change production behaviour.
- Existing movie watchlist flows and records are retained.

## Existing movie features

- `/search movie name` displays inline TMDb results. Select a movie to see its details and poster, then tap **Add to Watchlist** and choose a group.
- `/add movie name` uses the same interactive flow. It no longer silently adds the first search result.
- Create movie groups with `/newgroup Tollywood`, Series groups with `/newgroup series K-Drama`, and Anime groups with `/newgroup anime Isekai`.
- `/groups` shows movie groups. The Series & Anime menu has its own separate group picker and group-management commands. `/watchlist` opens movie groups; `/watchlist Hollywood` opens a movie group directly.
- Movie watchlists show up to five selectable titles per page in one editable message. Selecting a movie opens its action screen with **Watched/Unwatch** and **Remove** side by side, plus **Move to Another Group**. Removing asks for confirmation. Duplicate additions are detected and offer a shortcut to the existing group.
- Group management screens support rename and confirmed deletion. Deleting a custom group removes that group's entries only; copies in other groups, Favourites and History remain unchanged. General groups are protected.
- Rename with `/renamegroup movies Old Name | New Name`, `/renamegroup series Old Name | New Name` or `/renamegroup anime Old Name | New Name`. Move individual movies, series and anime between groups using their inline **Move** buttons.
- Search and watchlists are paginated. Failed movie, series and anime searches now offer a Retry button.
- Series & Anime group browsing includes a Continue Watching view for titles marked Watching.
- The bot reuses one asynchronous HTTP session for TMDb requests, uses a small PostgreSQL connection pool, and runs database calls off the Telegram event loop.

## Commands

| Command | Description |
|---|---|
| `/start` or `/help` | Show help |
| `/search movie name` | Search and choose a movie |
| `/series title` | Search and save a TV series |
| `/anime title` | Search and save an anime |
| `/shows [group name]` | Browse Series groups or open one directly |
| `/library [group name]` | Backward-compatible alias for `/shows` |
| `/history` | Browse watched movies and watched-season history |
| `/add movie name` | Search and add using the interactive flow |
| `/groups` | List movie watchlist groups |
| `/newgroup [movies|series|anime] group name` | Create a group for the selected category (up to 40 characters) |
| `/watchlist` | Choose a group |
| `/watchlist group name` | Open a group directly |
| `/deletegroup [movies|series|anime] group name` | Confirm deletion; removes entries from that group only |
| `/renamegroup [movies|series|anime] old name | new name` | Rename a group |
| `/watched` | Show how to use inline watched actions |
| `/remove` | Show how to use inline remove actions |

## Database migration and preservation

On startup, `init_db()` creates `watchlist_groups` and adds `group_id` to the existing `watchlist` table when needed. Every pre-existing movie is assigned to its owner's `General` group. The migration is idempotent, preserves movie rows and their watched states, and adds a composite foreign key so a movie cannot reference another user's group. A movie remains unique per Telegram user across all groups.

Deleting a custom group removes only its own category's entries and group inside one database transaction; copies in other groups, Favourites and History are preserved. Movie, Series and Anime group names can be identical without crossing sections. The General group cannot be deleted.

**Back up your Neon database before deploying any schema migration.** The startup migration is transactional: a failed migration rolls back its schema and data changes as a unit. This does not replace a backup. For a production rollback, restore a pre-migration Neon snapshot/backup using the provider's documented restore process; do not try to reverse the migration by manually dropping columns, constraints, or tables. Rehearse the snapshot/restore procedure against a disposable database before any production release. No production migration or restore is authorized by this development work.

## Required environment variables

- `TELEGRAM_BOT_TOKEN` — token from BotFather.
- `TMDB_API_KEY` — TMDb API Key (v3 auth).
- `DATABASE_URL` — PostgreSQL connection string. For Neon, keep `sslmode=require`.
- `SIMKL_CLIENT_ID` — optional Simkl developer application client ID. When configured, V3 uses Simkl's explicitly `aired` regular-episode records first for ongoing anime; otherwise it falls back to Tenrai's dated MyAnimeList episode history. Create an app in Simkl developer settings. Simkl-sourced counts include a per-title source link in the bot. Check Simkl's API rules and licensing terms before using it commercially.
- `TELEGRAM_WEBHOOK_SECRET` — 1–256 characters using letters, numbers, `_` or `-` when using webhook mode.
- `RUN_MODE` — `webhook` or `polling`; defaults to `webhook`.

Render supplies `PORT` and `RENDER_EXTERNAL_HOSTNAME` automatically for a Web Service. Do not add them manually.

## Safe Telegram connectivity test

The feature branch includes `telegram_delivery_test.py`, a one-message connectivity check. It does not import or connect to PostgreSQL, does not read `DATABASE_URL`, and refuses to send unless the destination is a private Telegram chat. It sends exactly one fixed test message.

To run it locally after checking out this branch:

1. Start a private chat with your bot by opening it in Telegram and tapping **Start**.
2. Set `TELEGRAM_BOT_TOKEN` in your local shell using the bot token stored securely in your password manager or BotFather. Do not paste it into chat or commit it.
3. Set `TELEGRAM_TEST_CHAT_ID` to your own private Telegram user/chat ID.
4. Install the project dependencies with `python -m pip install -r requirements.txt`.
5. Run `python telegram_delivery_test.py`.

PowerShell example (replace the placeholders locally; do not commit these values):

```powershell
$env:TELEGRAM_BOT_TOKEN = "<your bot token>"
$env:TELEGRAM_TEST_CHAT_ID = "<your private chat ID>"
python telegram_delivery_test.py
```

A successful run sends one message to that private chat and prints a confirmation. The script does not enable reminder scheduling or send messages to other users.

## Episode reminders — postponed

Anime and TV-series episode reminders are postponed by product decision and are not part of the active V3 release scope. Do not enable scheduled workflows, add production secrets for reminder delivery, or rely on reminder-worker behaviour. Older workflow/code may remain in the branch for historical context; it is not approved for use. Revisit this section only if the user explicitly reopens episode reminders.

### Test bot

The Render test service currently runs as @Movie_Watchlist1_Bot:
https://t.me/Movie_Watchlist1_Bot

Do not assume the test bot is the same as the production bot. Verify the bot identity in Render startup logs (Telegram bot identity verified) before asking someone to test a deployment. The test service is movie-watchlist-v3-test and deploys from feature/v3-series-anime; production remains separate and must not be changed without explicit approval.

## Render deployment

- Build command: `pip install -r requirements.txt`
- Start command: `python bot.py`
- Runtime: Python 3.13 is supported by the pinned packages in this project.
- Set the four secrets above in Render Environment settings. Do not commit `.env` or expose tokens in logs/screenshots.

After deployment, inspect Render logs for database migration completion, a successful `getMe`, successful `setWebhook`, and `Application started`. Then test `/start`, `/search Interstellar`, `/series Breaking Bad`, `/anime Naruto`, create a group, add items, and open `/library`. This V3 branch is not the live production branch. Do not merge or deploy until the remaining release gates in `docs/V3_DESIGN_TRACKER.md` and `docs/RELEASE_ROLLBACK.md` are cleared and explicitly approved. Episode reminders are postponed and are not an active release requirement.

## Local development

```bash
python -m venv .venv
# Windows PowerShell: .venv\\Scripts\\Activate.ps1
# macOS/Linux: source .venv/bin/activate
python -m pip install -r requirements.txt
```

Copy `.env.example` to `.env`, set valid credentials, and set `RUN_MODE=polling` locally. Do not run local polling and the deployed webhook at the same time with the same bot token.

## Known hosting limitation

Render's Free Web Services can spin down while idle, so the first interaction after inactivity may be delayed. Code changes can reduce avoidable delays during active use, but they cannot eliminate free-tier cold starts.
