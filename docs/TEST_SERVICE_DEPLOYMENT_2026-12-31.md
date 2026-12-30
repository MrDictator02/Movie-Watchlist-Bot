# Render test-service deployment — 2026-12-31

Repository: https://github.com/MrDictator02/Movie-Watchlist-Bot
Branch: `feature/v3-series-anime`

## Deployment result

- Service: `movie-watchlist-v3-test`
- Service ID: `srv-dcqil6flot8c738fu7q0`
- Deployment ID: `dep-dcqnipvb9u1s73daoheg`
- Deployed commit: `1370ed3734038d85cbb2df54483c5d1298b1ffe5`
- Deployment status: `live`
- Build: succeeded.
- Runtime logs: the app ran its idempotent startup database migration, started the Telegram webhook server on port 10000, initialized the reusable TMDb HTTP session, and logged `Application started`.
- Render logged `Your service is live` and supplied the service URL: https://movie-watchlist-v3-test.onrender.com
- The deployment was explicitly approved by the user in chat.
- Auto-deploy remains off.

The deployed commit is a documentation-only descendant of the feature code checkpoint; no application-code changes were introduced by the audit document commit.

## Important database boundary to verify

The application log confirms that startup migration code ran using the test service's configured `DATABASE_URL`. The Render connector exposes the variable name but not its value, and no Render-managed Postgres instance exists in the workspace. Therefore the actual database host and whether the test service points to an isolated test database or a database shared with production are **not verified**.

Do not run any further migration, destructive SQL, backup/restore, or data-changing tests until the test service's database target is confirmed to be isolated. The startup migration was the app's existing idempotent migration path; this deployment did not intentionally run a manual SQL operation or backup/restore.

## Production boundary

The separate `Movie-Watchlist-Bot` service remains configured on `main`. No production service settings or deployment were changed. No Telegram test message was sent. Live Telegram command delivery and TMDb API behaviour are not yet confirmed.

## Next safe checks

1. Confirm in Render Dashboard that the test service's `DATABASE_URL` points to a dedicated disposable/test database and is not shared with production. Do not paste its secret value into chat.
2. After isolation is confirmed, perform read-only application/endpoint checks and a controlled test flow.
3. Run a private Telegram delivery smoke test only after GitHub Actions secrets are configured and the user manually triggers the workflow.
4. Keep production untouched; anime and TV-series reminders remain postponed.
