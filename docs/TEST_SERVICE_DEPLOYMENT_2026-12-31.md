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

## Database boundary — user-confirmed isolation

The user subsequently confirmed that the test service's `DATABASE_URL` points to a separate non-production database, not the production database. The user also confirmed that the test Telegram bot token and webhook secret are separate from production. The three-setting isolation gate is therefore **cleared for test-environment work**.

The Render connector did not expose the actual values, and this audit did not independently inspect them. Keep credentials private. The startup migration described above was the app's existing idempotent migration path; this deployment did not intentionally run a manual SQL operation or backup/restore. Destructive database operations still require explicit authorization and a recovery plan.

## Production boundary

The separate `Movie-Watchlist-Bot` service remains configured on `main`. No production service settings or deployment were changed. No Telegram test message was sent. Live Telegram command delivery and TMDb API behaviour are not yet confirmed.

## Next safe checks

1. Treat the three-setting isolation gate as user-confirmed and cleared; do not expose any credential values.
2. Before further data-changing tests, complete the disposable-database backup/restore rehearsal and use only the isolated test database.
3. Run a private Telegram delivery smoke test only after GitHub Actions secrets are configured and the user manually triggers the workflow.
4. Keep production untouched; anime and TV-series reminders remain postponed.
