# V3 implementation reconciliation — 2026-12-31

Branch: `feature/v3-series-anime`

This note records verified implementation status on the feature branch. It does not authorize a production merge or deployment.

## Implemented and verified on the feature branch

### Movies watchlist
- The Movie Watchlist uses one message containing a selectable list of movies. Selecting a movie opens its own action screen; it does not stack all movie action buttons beneath the complete list.
- Each selectable row shows the movie title, release year when available, and Watched/Unwatched state.
- The selected movie's action screen has Watched/Unwatch and Remove side by side, with Move below, plus Back to Movie List.
- Five movies per page and pagination are preserved.
- Remove confirmation and move confirmation remain separate; successful actions return to the relevant list/action screen.

### Movie groups
- The Movie Groups screen visibly exposes Create New Movie Group and Manage Movie Groups.
- Manage lists groups and movie counts. Selecting a group opens Rename Group and Delete Group.
- Rename uses a Force Reply prompt tied to its exact message ID and rejects duplicate names.
- General is protected.
- Delete requires confirmation and deletes only that group's movie entries. It does not move them to General; other groups, Favourites and History remain unchanged.
- Add to Watchlist offers existing groups, Create New Group and Home. Creating a group from this flow also adds the selected movie.

### Separate Series and Anime groups
- Database group types now include independent `series` and `anime` scopes.
- The migration clones each legacy `shows` group into a Series group and an Anime group with the same name, then remaps each tracked title according to its stored `content_type`. Movie groups remain separate. Legacy shared groups are removed only after their entries have been remapped.
- Series and Anime group pickers, Create New Group, Manage Groups, rename, delete and Add to Watchlist flows use their own category scope.
- Deleting a Series or Anime group requires confirmation and removes only that category's entries from that group. General remains protected.

### Season-only Series and Anime progress
- The user-facing episode list and per-episode toggle callbacks have been replaced with a season list.
- Five seasons per page; each row shows its total episode count and a one-tap Mark Season Watched / Mark Unwatched action. The same page is refreshed after a toggle; no confirmation or success screen is shown.
- Series and Anime progress are stored independently in `season_progress`.
- Series/Anime library rows show total seasons, total episodes and watched-season progress when available. Provider totals are refreshed when the season screen is opened.
- Continue Watching is category-specific and uses season progress.
- Watched History uses watched-season records, not episode counts. Season history survives removal and restores progress if the same title is added again.
- The old `/episode` command is unregistered. Legacy episode tables/data remain in the database for compatibility but are no longer exposed as the progress system and are not silently converted into watched seasons.
- **AniList limitation:** AniList provides an overall episode count but not reliable season boundaries. Anime is therefore represented as one provider-defined season with the total episode count, and the UI explains this limitation rather than inventing season splits.

## Verification

- The latest observed CI run on this branch: commit `fe9db25a`, 137 tests, successful.
- Earlier failures during this work were corrected by updating the library row schema fixtures, season-history tests and callback assertions.
- No production database, production bot, or deployed service was changed.
- No Render test deployment was performed. A test deployment still requires checking database and Telegram credential isolation, and explicit user approval.

## Remaining work

1. Finish the remaining approved My Library navigation, favourites/history category screens and Settings notification preferences.
2. Add focused regression tests for all new Series/Anime group-create and Add to Watchlist reply flows, and for the Movie Create New Group button.
3. Reconcile old episode reminder scheduling code with the approved decision to keep TV-series and Anime reminders postponed; do not expose or enable those reminders.
4. Run the full CI suite again after the next batch of changes.
5. Verify test-service isolation before requesting approval for a test deployment. Never merge or deploy to production without explicit approval.
