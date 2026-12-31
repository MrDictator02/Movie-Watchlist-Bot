# V3 test-service isolation gate — 2026-12-31

## Important finding after the approved test deployment

The V3 test service successfully started the webhook-mode application. The startup log confirms database migration execution and webhook server startup.

Code review of `bot.py` confirms:
- `RUN_MODE` defaults to `webhook` when unset.
- In webhook mode, the app constructs `https://{RENDER_EXTERNAL_HOSTNAME}/telegram` and passes it as `webhook_url` to `Application.run_webhook(...)`.
- python-telegram-bot's webhook runner configures the Telegram webhook for the bot token used by this service.

Render's environment-variable-name listing showed both the V3 test service and the production service have `TELEGRAM_BOT_TOKEN`, `TELEGRAM_WEBHOOK_SECRET`, and `DATABASE_URL` keys. The values were not exposed by the Render connector during that audit, so the audit itself could not compare them.

## Isolation status — user-confirmed

**The user has confirmed in chat that all three test-service settings are separate from production:**

1. `TELEGRAM_BOT_TOKEN` — dedicated test Telegram bot token.
2. `TELEGRAM_WEBHOOK_SECRET` — separate secret for the test bot.
3. `DATABASE_URL` — separate non-production database, not the production database.

This confirmation clears the three-setting isolation gate for test-environment work. The assistant did not read or compare secret values; keep them private and do not paste them into chat. The historical Render audit below remains accurate about what the connector could inspect at that time. Re-check the settings only if they are subsequently changed or the test service is reconfigured.

Production remains out of scope. This confirmation does not authorize production deployment, production configuration changes, or destructive database operations.
