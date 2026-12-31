# V3 implementation reconciliation — 2026-12-31

Branch: `feature/v3-series-anime`

This note records verified implementation gaps before changing user data or deployed services.

## Verified current behaviour

- The legacy movie watchlist renderer `bot.py::_show_watchlist` puts all movie titles/statuses in one message and all inline keyboard rows below that message. Watched/Unwatch and Remove are side-by-side per movie, but their rows are not visually attached to each title.
- Telegram inline keyboards belong to a message, not to individual paragraphs. The approved title/action layout therefore requires one Telegram message per movie, each with its own inline keyboard. A separate list header/footer message can hold group name, count, pagination and navigation.
- The movie group picker currently exposes group selection and command hints only. It has no visible Manage Groups button or interactive group action screen.
- Movie group rename/delete commands exist. Delete moves entries to the section's General group; General is protected.
- `v3_handlers.py::_show_library_group_picker` scopes Series and Anime together as `shows`.
- `database.py` validates group types as movie/shows and stores Series and Anime entries in the shared shows group namespace. This does not meet the approved separate Series and Anime group requirement.
- Series and Anime progress is stored in `episode_progress` with episode-level toggle/set/read helpers. `v3_handlers.py` exposes episode list pages and per-episode callbacks. This conflicts with the approved season-only progress model.
- The test branch's last observed CI run compiled successfully but failed five tests out of 124. The test service's most recent observed live deploy was behind the feature branch.

## Required implementation sequence

1. **Movie watchlist message layout**
   - Render each movie as its own message with title/year and watched status.
   - Attach that movie's Watched/Unwatch and Remove buttons directly beneath its own title.
   - Keep Move available as an action for that same movie.
   - Preserve five movies per page, remove confirmation, move behaviour and group isolation.
   - Keep a compact header/footer message with group name/count, page navigation, Back to Movie Groups, and a visible Manage Groups button.
   - Handle stale pages and message cleanup without deleting unrelated chat messages.

2. **Movie group management UI**
   - Add Manage Groups to the Movie Groups screen.
   - List each movie group and its item count.
   - Selecting a group opens Rename Group and Delete Group.
   - Rename uses a safe user text-input flow, rejects duplicates, and protects General.
   - Delete shows confirmation before moving that group's entries to General; success appears only after the database operation succeeds.

3. **Separate Series and Anime group namespaces**
   - Introduce explicit `series` and `anime` group types with a database migration.
   - Preserve existing movie groups and all tracked-show rows.
   - Migrate legacy `shows` groups without cross-category leakage. Because the old namespace does not identify which legacy group was intended for Series versus Anime, migration must preserve old groups and deterministically place existing rows into category-specific groups without overwriting or merging user data; document the mapping.
   - Update create/list/find/get/rename/delete/move/add operations, callback validation and tests.
   - Keep Movie groups fully separate.

4. **Season-only progress**
   - Replace user-facing per-episode tracking with season-level watched state.
   - Show all available seasons and each season's total episode count.
   - Toggle a whole season watched/unwatched in one tap, with no confirmation or success message.
   - Show total episode count in the Series/Anime overview when available.
   - Keep Series and Anime progress independent.
   - Preserve old episode data for a deliberate, tested migration decision; do not silently reinterpret partial episode progress as a fully watched season.

5. **Regression and release gates**
   - Update unit and PostgreSQL migration tests for all three independent group types.
   - Test message-per-movie rendering, callbacks, removal, pagination, stale-page handling and visible Manage Groups.
   - Test season toggle idempotency, counts, ownership and category isolation.
   - Require a green CI run before considering a test deployment.
   - Verify the Render test service has isolated database and Telegram credentials before any deployment. Do not deploy or alter production without explicit approval.

## Safety note

No production database, production bot, or deployed service was changed as part of this audit.
