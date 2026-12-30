# V3 Release Configuration and Rollback Runbook

Status: branch-only operational documentation. This runbook is not deployment approval.

## Verified repository configuration

The checked-in configuration on feature/v3-series-anime contains:

- render.yaml: one Render Web Service, Python runtime, Free plan, build command "pip install -r requirements.txt", start command "python bot.py".
- Procfile: "web: python bot.py" (same start command).
- requirements.txt: pinned Python Telegram Bot 21.10, aiohttp 3.14.5, psycopg 3.3.11 and python-dotenv 1.2.5.
- bot.py: RUN_MODE defaults to webhook; webhook mode requires TELEGRAM_BOT_TOKEN, RENDER_EXTERNAL_HOSTNAME, and a valid TELEGRAM_WEBHOOK_SECRET. It binds to 0.0.0.0 and the Render-provided PORT (default 10000).
- .env.example: includes RUN_MODE=polling for local development. Do not copy that value to the Render service; Render must use RUN_MODE=webhook (or omit it to use the code default).
- README.md: requires TELEGRAM_BOT_TOKEN, TMDB_API_KEY, DATABASE_URL (Neon connection string with sslmode=require), and TELEGRAM_WEBHOOK_SECRET in webhook mode. Render supplies PORT and RENDER_EXTERNAL_HOSTNAME.

The checked-in Render manifest does not define secret values, a health-check path, a database, or a deploy hook. The live Render dashboard, actual environment-variable names/values, current deploy commit, health-check setting, webhook state, and Neon backup configuration were not accessible in this repository-only review. Treat these as unverified—not as confirmed correct.

## Render pre-deployment checklist

Before any separately approved release:

1. Confirm the target is the intended Render Web Service and the exact Git branch/commit is the reviewed V3 release candidate. Do not deploy this work branch or a draft PR.
2. Confirm Build Command is "pip install -r requirements.txt" and Start Command is "python bot.py".
3. Confirm Runtime is Python and compatible with the repository's Python 3.13 CI environment.
4. Confirm RUN_MODE=webhook (or unset so the code default applies). Do not use polling on the Render Web Service.
5. Confirm these variables exist in Render's secret environment settings, without printing or sharing their values:
   - TELEGRAM_BOT_TOKEN
   - TMDB_API_KEY
   - DATABASE_URL (PostgreSQL URL; Neon should use sslmode=require)
   - TELEGRAM_WEBHOOK_SECRET (1–256 characters, only letters, digits, underscore or hyphen)
6. Do not manually set PORT or RENDER_EXTERNAL_HOSTNAME; Render supplies them for a Web Service.
7. Confirm no second polling process is using the same Telegram bot token. Do not run local polling alongside the deployed webhook.
8. Confirm the Neon project/database and the intended restore point. Take a provider-supported pre-migration backup/snapshot and verify that the snapshot is available before releasing schema changes.
9. Verify that the current candidate has passing CI, including disposable PostgreSQL migration tests. A running PostgreSQL service container alone is not proof that integration tests ran.
10. Keep episode reminders disabled/postponed. Do not add reminder secrets, activate scheduled workflows, or test reminder delivery.

## Release verification

After a separately approved deployment, inspect Render logs without copying secrets or full Telegram request URLs. Verify:

- Database initialization/migration completed without an exception.
- Telegram bot initialization (getMe) succeeded.
- Telegram webhook registration succeeded.
- The application reports that it started and the web service is listening on the configured port.
- A private test chat can use /start, movie search, series search, and library navigation.
- Database writes and reads behave as expected.

The repository includes telegram_delivery_test.py, which sends exactly one fixed message only after confirming the destination is a private Telegram chat. It does not access the database. It was not run in this review because it requires the user's securely stored bot token and private test chat ID. Never paste the token into chat or commit it.

Render Free Web Services may spin down while idle; the first request after inactivity can be delayed. This is a free-tier platform limitation, not something application retries can eliminate.

## Rollback decision tree

### A. Failed startup or failed migration before release is considered live

1. Stop further rollout and record the Render deploy/commit identifier and sanitized error.
2. The current startup migration is designed to run transactionally. If it fails before commit, PostgreSQL should roll back that migration transaction. Verify the previous schema/data remain intact using a disposable/test environment first.
3. Do not manually drop tables, columns, or constraints as an improvised rollback.
4. If the service code is faulty and the database schema remains backward-compatible, redeploy the last known-good application commit using Render's supported deploy rollback/redeploy mechanism.
5. Confirm webhook registration and basic private-chat behaviour after rollback.

### B. A migration committed successfully, but the previous application version is incompatible

A code rollback alone is not a database rollback. Do not assume redeploying old code reverses schema changes.

1. Stop writes/traffic using the provider-supported service controls, if necessary and separately approved.
2. Preserve the current database state and identify the exact pre-release Neon snapshot/backup.
3. Assess writes made after the snapshot; restoring an earlier snapshot may discard those writes.
4. Restore only through Neon/provider-supported recovery procedures, with explicit user authorization for the production database operation.
5. Verify schema, row counts, ownership constraints, and representative user data before reconnecting the bot.
6. Redeploy the compatible application version and verify Telegram webhook and core user flows.

### C. Rollback is not safe or backup state is uncertain

Keep the service stopped or the rollout paused. Preserve logs and database state, document the blocker, and obtain a reviewed recovery plan. Do not improvise destructive SQL or restore an unverified snapshot.

## Explicit non-actions and release gates

- No Render dashboard was accessed or changed.
- No production environment variable or secret was read, changed, or printed.
- No Telegram message was sent.
- No Neon production backup, migration, restore, or data change was performed.
- No deployment or merge to main was performed.
- Anime and TV-series reminders remain postponed.

A live dashboard review, backup/restore rehearsal against a disposable database, and private Telegram smoke test remain release gates. They require secure account access and, for a real Telegram message or production database operation, explicit approval.
