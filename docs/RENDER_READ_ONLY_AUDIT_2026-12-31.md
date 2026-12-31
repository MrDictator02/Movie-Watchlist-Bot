# Render read-only audit — 2026-12-31

Repository: https://github.com/MrDictator02/Movie-Watchlist-Bot
Feature branch: `feature/v3-series-anime`

## Scope and safety

This audit used read-only Render workspace, service, environment-variable-name, deployment, and event inspection. No environment-variable values were retrieved. No service settings, database, deployment, webhook, or production state were changed. No Telegram message was sent.

## Workspace inventory

- Workspace: MrDictator's Workspace (`tea-cspq4f56l47c73fe7gog`)
- No Render-managed Postgres instances found.
- No Render Key Value instances found.

## V3 test service

- Service: `movie-watchlist-v3-test` (`srv-dcqil6flot8c738fu7q0`)
- Repository: `MrDictator02/Movie-Watchlist-Bot`
- Configured branch: `feature/v3-series-anime`
- Auto-deploy: off
- State: not suspended
- Plan/region: Free / Singapore
- Latest deployment: `dep-dcqj00g8v5cc739d8i10`, status `live`
- Deployed commit: `4b34f7d865dd746fa1a8acf5b27e7eec8697c345`
- GitHub comparison: the latest previously CI-verified feature commit `7bd1d34c5df32f5534fa5162aa8250f6555d1bd8` is 192 commits ahead of the deployed test commit.
- Latest build and deploy events in the inspected history both reported success.

## Existing production service

- Service: `Movie-Watchlist-Bot` (`srv-dcqf0lnlk1mc73b2c010`)
- Repository: `MrDictator02/Movie-Watchlist-Bot`
- Configured branch: `main`
- Auto-deploy: on commit
- State: not suspended
- Plan/region: Free / Singapore
- Latest deployment: `dep-dcqi13u1egvs73c7mthg`, status `live`
- Deployed commit: `501377841efecb720bebf2ff535080f111ad8c0e`
- Latest inspected build and deploy events both reported success.

## Environment-variable names

Both services report these configured variable names:

- `DATABASE_URL`
- `TELEGRAM_BOT_TOKEN`
- `TELEGRAM_WEBHOOK_SECRET`
- `TMDB_API_KEY`

Only names were listed. Values were not read. Render's service-level listing does not include variables inherited from linked environment groups, so this does not establish the presence or value of inherited variables.

## Verification limits and next actions

1. The V3 test service is configured for the feature branch but has auto-deploy disabled and is running code 192 commits behind the latest previously CI-verified feature checkpoint. Updating it would require a deliberate deploy; no deploy was triggered.
2. The existing production service remains on `main` with auto-deploy enabled. It was not changed.
3. No Render-managed database was found. `DATABASE_URL` may point to an external provider; its destination was not inspected.
4. The configured environment-variable names do not prove that values are valid or that Telegram/TMDb live calls work.
5. A private Telegram delivery smoke test remains a manual user-triggered action after GitHub Actions secrets are configured. It was not run.
6. A disposable-database backup/restore rehearsal remains outstanding.

## Related CI checkpoints

- Code checkpoint [run 52843712050](https://github.com/MrDictator02/Movie-Watchlist-Bot/actions/runs/52843712050) completed successfully on feature commit `7bd1d34c5df32f5534fa5162aa8250f6555d1bd8`: 98 tests, OK.
- The initial Render audit documentation commit [run 52844411618](https://github.com/MrDictator02/Movie-Watchlist-Bot/actions/runs/52844411618) also completed successfully: Python compilation and all 98 tests passed.

## Release boundary

No merge to `main`, deployment, production configuration change, production database operation, or reminder scheduling change was performed. Anime and TV-series reminders remain postponed.


## Follow-up — test-service isolation confirmation (2026-12-31)

The user explicitly confirmed that all three test-service settings are separate from production:

- `TELEGRAM_BOT_TOKEN`: dedicated test bot token.
- `TELEGRAM_WEBHOOK_SECRET`: unique test webhook secret.
- `DATABASE_URL`: separate non-production database.

**Status: the three-setting test isolation gate is cleared for test-environment work.** This status is based on the user's confirmation; the Render connector did not expose secret values and no values were read or recorded. Do not paste credentials into chat. This does not authorize production deployment/configuration changes or destructive database operations. Complete the disposable-database backup/restore rehearsal before destructive or data-changing test scenarios.
