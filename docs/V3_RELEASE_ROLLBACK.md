# V3 release configuration and rollback runbook

Last reviewed: 2026-12-31  
Scope: documentation for the `feature/v3-series-anime` candidate only. This document does not authorize a merge, production configuration change, migration, or deployment.

## 1. Current deployment shape (verified from this branch)

- Hosting target documented by the project: Render **Web Service**, Python runtime, Free plan.
- Blueprint currently declares `buildCommand: pip install -r requirements.txt` and `startCommand: python bot.py`.
- `Procfile` also declares `web: python bot.py`.
- `bot.py` defaults `RUN_MODE` to `webhook`. In webhook mode it requires Render's `RENDER_EXTERNAL_HOSTNAME`, accepts Render's `PORT` (default fallback 10000), listens on `0.0.0.0`, serves the Telegram webhook at `/telegram`, and requires `TELEGRAM_WEBHOOK_SECRET`.
- Polling mode is supported for local/test operation. Do not run polling and webhook simultaneously with the same bot token.
- Startup calls `init_db()` before the Telegram application starts. This performs database initialization/migration, so a new deploy may change the schema.
- The current Render blueprint does **not** declare environment variables, a health-check path, a disk, or a database resource. The application code does not define an independent HTTP health route in its startup configuration. Do not invent a Render health-check path or assume that a successful HTTP health check proves Telegram/database readiness.
- The repository does not contain Render account/service settings or Neon project/backup settings. Those must be checked in the respective dashboards; do not infer them from this repository.

## 2. Environment configuration

Configure values in the Render service's Environment settings (or a securely managed environment group). Never commit real values to this repository, paste them into issues/chat, or print them in logs.

| Variable | Required | Use |
|---|---|---|
| `TELEGRAM_BOT_TOKEN` | Yes | BotFather token used by python-telegram-bot. |
| `TMDB_API_KEY` | Yes for movie/series provider calls | TMDb v3 API key. |
| `DATABASE_URL` | Yes | PostgreSQL connection string; for Neon retain `sslmode=require`. |
| `RUN_MODE` | Yes for explicitness | Set `webhook` on the Render Web Service. The code defaults to webhook. Use `polling` only for a separate local/test process. |
| `TELEGRAM_WEBHOOK_SECRET` | Yes in webhook mode | Random 1–256 character value restricted to ASCII letters, digits, underscore and hyphen. Keep it private. |
| `LOG_LEVEL` | Optional | Python logging level; defaults to `INFO`. |

Render supplies `PORT` and `RENDER_EXTERNAL_HOSTNAME` for a Web Service. Do not set either manually unless Render's current service configuration explicitly requires it. `TELEGRAM_TEST_CHAT_ID` is only for the optional one-message private-chat test script; it is not a runtime bot setting.

The committed `.env.example` contains placeholders, not deployable credentials. Do not upload it as a production secret source.

## 3. Pre-release configuration checklist

Complete this checklist in a non-production/staging service first. Record only variable *names* and pass/fail outcomes in the tracker; never record values.

- [ ] Confirm the intended Render service is a Web Service, uses Python, and builds with `pip install -r requirements.txt`.
- [ ] Confirm its start command is `python bot.py` (or the equivalent Procfile command).
- [ ] Confirm Python 3.13 is selected, matching the current CI runtime.
- [ ] Configure the six runtime variables above; use `RUN_MODE=webhook` and a unique webhook secret for the Render service.
- [ ] Confirm `DATABASE_URL` targets the intended **staging** PostgreSQL database and enforces TLS (`sslmode=require` for Neon).
- [ ] Confirm the staging bot token belongs to a separate test bot; do not reuse the production bot token for concurrent polling/webhook tests.
- [ ] Confirm the Render-assigned hostname and port are available to the process. Do not manually publish or log secret-bearing webhook URLs.
- [ ] Check Render's currently supported health-check configuration before adding one. No health path is specified by this repo; verify any proposed endpoint against the actual pinned python-telegram-bot webhook server/runtime before configuring it.
- [ ] Confirm logs show successful database initialization, Telegram `getMe`, webhook registration, and application startup, without exposing tokens or full credential-bearing request URLs.
- [ ] Run the one-message private Telegram delivery test only with explicit authorization, a dedicated test bot, and the operator's own private chat ID. It sends a real Telegram message.
- [ ] Exercise movie, series and library flows on staging. Anime provider permission remains a separate release blocker in the V3 tracker; this runbook does not clear that gate.
- [ ] Confirm a database backup/snapshot exists and the restore procedure is understood before any migration-bearing deployment.
- [ ] Record the exact known-good application commit, database snapshot identifier/time, Render deploy identifier, and test outcome in the release record.

## 4. Deployment sequence (operator checklist; not executed here)

1. Obtain explicit release approval. Verify all product/legal and technical release gates in `docs/V3_DESIGN_TRACKER.md`.
2. Confirm the target is the intended staging service/database. Verify the bot token is dedicated to staging.
3. Take a provider-managed PostgreSQL backup/snapshot and record its identifier/time. Confirm the provider's restore semantics and expected recovery point before proceeding.
4. Deploy the reviewed feature-branch commit to staging; do not point staging at production data.
5. Observe startup logs and run the approved smoke tests. Stop if migration, Telegram registration, or data checks fail.
6. Only after staging sign-off and separate explicit production approval should an operator plan production configuration, backup, migration and deploy steps. This document itself grants no such approval.

## 5. Application rollback

Use this when a new application deploy is unhealthy but the database has not been damaged:

1. Stop further deploys and record the failing Render deploy ID, commit SHA, first failure time, and relevant redacted logs.
2. In the Render service dashboard, use the platform's rollback/redeploy-previous-deploy capability to restore the last known-good application build. Verify the selected deploy's commit SHA before confirming.
3. Do not change environment variables as a speculative fix. Restore only a previously recorded, known-good configuration; rotate a credential only if compromise is suspected and the operator is authorized.
4. Verify process startup, Telegram webhook registration, and a minimal authorized test interaction. Check logs for repeated database/provider errors.
5. Record the rollback result and keep the failed release disabled pending diagnosis.

**Database compatibility warning:** an application rollback is safe only if the previous application version is compatible with the schema left by the newer version. The current startup migration may add schema objects; this repository does not establish that every earlier application revision can safely run against every later schema. Do not assume that rolling back the Render deploy also rolls back PostgreSQL.

## 6. Database recovery / restore

Use only if there is evidence of database corruption, destructive data loss, or a migration that cannot be repaired safely. This is a high-impact operation and is **not authorized by this task**.

1. Stop the bot/application from writing to the affected database. Coordinate an outage; do not allow the old or new process to continue writing during recovery.
2. Preserve diagnostic evidence and take an additional snapshot of the current damaged state if the provider permits it.
3. Obtain explicit approval for the specific database, snapshot, restore target, outage, and recovery point. Never experiment on production.
4. Use the database provider's documented restore procedure to restore to a separate recovery database/branch first where supported. Verify tables, row counts, ownership constraints, and representative user data before considering a cutover.
5. Agree on the acceptable data-loss window: restoring a snapshot discards writes after that snapshot unless separately recovered.
6. Point only the authorized application service at the verified recovery database, then perform controlled smoke tests.
7. Keep the original database/snapshot intact until the owner confirms recovery. Record the restore operation and actual recovery point.

Do not try to reverse a migration by dropping columns/tables or running ad-hoc SQL. Do not restore a backup merely because an application deploy failed; prefer application rollback when schema compatibility is known.

## 7. Stop / escalation conditions

Stop and escalate instead of proceeding if any of these apply:

- No explicit approval for production merge/deploy/configuration/migration/restore.
- No verified backup or no understood restore path before a schema-changing deployment.
- Render service mode/hostname/port or required environment variable names do not match this branch's startup contract.
- Telegram webhook registration fails, the bot token is uncertain, or another process may be polling with the same token.
- Database migration fails, data integrity checks fail, or the previous application version's schema compatibility is unknown.
- A provider/legal permission gate in the V3 tracker remains unresolved (including the AniList authorization gate).
- A secret may have been committed or exposed; stop, restrict access and rotate it through the provider's secure controls without reproducing it in logs/chat.

## 8. What this runbook does not claim

- It does not verify the live Render service, its environment settings, the Neon project, backup retention, or restore capability.
- It does not perform a backup/restore rehearsal or prove migration rollback safety.
- It does not establish a health-check endpoint.
- It does not approve or perform a production deployment.
- It does not reopen anime or TV-series reminders; both remain postponed.
