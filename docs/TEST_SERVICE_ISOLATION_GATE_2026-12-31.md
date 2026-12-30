# V3 test-service isolation gate — 2026-12-31

## Important finding after the approved test deployment

The V3 test service successfully started the webhook-mode application. The startup log confirms database migration execution and webhook server startup.

Code review of `bot.py` confirms:
- `RUN_MODE` defaults to `webhook` when unset.
- In webhook mode, the app constructs `https://{RENDER_EXTERNAL_HOSTNAME}/telegram` and passes it as `webhook_url` to `Application.run_webhook(...)`.
- python-telegram-bot's webhook runner configures the Telegram webhook for the bot token used by this service.

Render's environment-variable-name listing shows both the V3 test service and the production service have `TELEGRAM_BOT_TOKEN`, `TELEGRAM_WEBHOOK_SECRET`, and `DATABASE_URL` keys. The values are intentionally not exposed by the Render connector, so it is not yet known whether the test and production services use distinct bot tokens, distinct webhook secrets, and distinct databases.

## Required isolation confirmation

Before any further testing, confirm in the Render Dashboard that:

1. The test service's `TELEGRAM_BOT_TOKEN` is a separate test bot token, not the production bot token.
2. The test service's `TELEGRAM_WEBHOOK_SECRET` is unique to that test bot.
3. The test service's `DATABASE_URL` points to a separate disposable/test database, not the production database.

Do not paste any secret values into chat. Compare them privately in Render Dashboard. If the bot token is shared, the test service's webhook startup may have replaced the production bot's webhook URL. If the database is shared, its startup migration may have run against the same database used by production.

No additional test messages, database writes, migrations, webhook changes, deploys, service suspensions, or production actions should be performed until these three isolation checks are confirmed. This note is a safety gate, not a claim that any of the values are shared.
