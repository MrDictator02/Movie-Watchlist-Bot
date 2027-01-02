# AGENTS.md — Movie Watchlist Bot V3

## Autonomy & Self-Improvement Loop
Work end-to-end without asking for routine confirmation:
1. Read `.github/workflows/ci.yml` and relevant source/test files before editing.
2. Create a short-lived branch from `feature/v3-series-anime` (e.g., `fix/<topic>`). Never push directly to `feature/v3-series-anime` or `main`.
3. Draft a brief internal plan (target files + edge cases), implement surgical changes, and run all sandbox-safe checks from `.github/workflows/ci.yml`.
4. Run ONE mandatory self-review pass on `git diff` to check for runtime bugs, missed edge cases, callback limits, or broken UI ratios.
5. If tests fail or self-review finds a defect, fix and re-test automatically (maximum 3 retry cycles).

## Do NOT Ask Permission For
- Reading repository files, planning, or inspecting `git diff`.
- Editing code/tests on your working `fix/` branch.
- Running unit/UI tests, linters, or syntax checks inside the sandbox.
- Fixing test failures you introduced during the current task.

## STOP and Ask My Permission ONLY When
- Pushing to a remote branch, opening a PR, or merging anything.
- Modifying database schemas, migrations (`database.py`), or Render/deployment configs.
- Adding or upgrading packages in `requirements.txt`.
- Deleting existing files, user-facing features, or documentation.
- Product or UX behavior is genuinely ambiguous with multiple valid interpretations.
- Tests still fail after 3 self-fix attempts, or a fix requires touching files outside the task scope.

## Hard Guardrails
- Think before coding; keep changes minimal and simplicity first.
- Preserve existing architecture and approved UX; do not refactor untouched files to "improve" them.
- Verify behaviour with tests rather than assuming it works.
- Do not create new audit, tracker, or summary `.md` files in `docs/` unless explicitly requested.
- Never claim a fix is verified without reporting exact passed, failed, and skipped test counts.
- Never request, print, or store production secrets (`DATABASE_URL`, `TELEGRAM_BOT_TOKEN`, `TMDB_API_KEY`).
- Use the test environment only; do not touch production.
