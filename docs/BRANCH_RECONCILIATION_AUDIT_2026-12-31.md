# V3 Branch Reconciliation Audit — 2026-12-31

## Current Git state

- Repository: `MrDictator02/Movie-Watchlist-Bot`
- Feature branch: `feature/v3-series-anime`
- Latest comparison: feature is **344 commits ahead** of `main`; `main` is **1 commit ahead**. Git reports the branches as diverged.
- Main-only commit: `501377841efecb720bebf2ff535080f111ad8c0e` — “Add manual Telegram delivery test workflow”.
- No merge, rebase, cherry-pick, PR, force-push, deployment, or production action was performed.

## Same-path workflow review

Both branches add `.github/workflows/telegram-delivery-test.yml`.

### Feature branch implementation

- Manual `workflow_dispatch` only; read-only repository permissions.
- Checks out the repository and sets up Python 3.13.
- Installs the pinned project requirements.
- Calls the checked-in `telegram_delivery_test.py`.
- That script is covered by the project's automated tests and centralizes the Telegram private-chat validation and one-message send behavior.

### Main branch implementation

- Manual `workflow_dispatch` only; read-only repository permissions.
- Embeds a separate urllib-based Telegram sender directly in the workflow.
- Performs the same broad private-chat check and sends one fixed message.
- Duplicates behavior already implemented and tested in the feature branch script.

### Reconciliation recommendation

Keep the feature-branch workflow as the canonical implementation if/when the user authorizes a future PR or branch synchronization. It reuses the checked-in, tested script rather than maintaining a second inline implementation. The main-only commit's intent is already represented by the feature branch workflow; its implementation does not need to be copied separately.

Because both branches independently add the same path, an eventual merge/reconciliation must deliberately resolve the add/add conflict in favor of the selected canonical workflow. Do not attempt that resolution by merging or syncing branches without explicit user approval.

## Latest callback fix CI

- Commit `08f0ab6fb47e387ff54067d034bf90836fe2dbdb` — callback photo-caption fix. Run [52892748198](https://github.com/MrDictator02/Movie-Watchlist-Bot/actions/runs/52892748198) completed **failure** because an existing Settings test still expected `edit_message_text` after the callback had correctly switched to the text-or-caption helper.
- Commit `ecb38f3ee6f4e3fd57943a6d0aeecf843256cf7a` — updated regression test. Run [52892752205](https://github.com/MrDictator02/Movie-Watchlist-Bot/actions/runs/52892752205) completed **success**. Python compilation and the unit/PostgreSQL integration test step passed; the test log reports **111 tests, OK**.
- The first failure was a stale test assertion, not a runtime application failure. The follow-up test commit corrected the assertion and passed the complete CI job.

## Remaining gates

- AniList written authorization or an approved alternative provider remains a release blocker.
- Configure dedicated Telegram test credentials as GitHub Actions secrets and manually run the delivery workflow; do not paste secrets into chat. The workflow has not been triggered and no test message has been sent.
- Before any future Render test deployment, privately re-verify the test bot token, webhook secret and database are isolated. The current test service still needs a deliberate, separately approved deployment of the latest branch.
- Rehearse database backup/restore and migrations against disposable PostgreSQL only.
- No production merge, deployment, credential change, database operation, or reminder scheduling is authorized. Anime and TV-series reminders remain postponed.
