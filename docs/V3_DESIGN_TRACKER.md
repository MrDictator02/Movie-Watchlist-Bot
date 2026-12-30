# Movie Watchlist Bot V3 — Design Tracker

Last updated: 2026-12-30

## Issue #1 — Anime provider permission and compatibility

- **Status:** BLOCKED
- **Decision:** PARALLEL — request written authorization from AniList while evaluating alternative providers.
- **Product decision:** Keep anime tracking in V3. Do not remove the feature.
- **Release gate:** Do not ship an AniList-powered anime tracker unless AniList provides written authorization for this competing tracker use. A commercial-use fee threshold does not remove the separate competing-service restriction.
- **Deployment:** No deployment, merge to `main`, production configuration change, or database change is authorized by this tracker update.

### Track A — AniList permission

- **Email status:** Sent (user-confirmed in chat on 2026-12-30; not independently verified from the mailbox).
- **To:** contact@anilist.co
- **Subject:** Request for authorization to use the AniList API in Movie Watchlist Bot
- **Reply status:** No written response or conditions recorded yet.

1. The authorization request was reported sent. It describes Movie Watchlist Bot as a cross-media Telegram watchlist with anime search, personal progress tracking, and airing reminders.
2. Await written confirmation whether this specific use is permitted and whether any conditions apply (for example, user-account linking/sync, attribution, rate limits, or commercial licensing).
3. Keep this track blocked until a clear written response is received and reviewed.

Contact listed in AniList's current API terms: contact@anilist.co.

### Track B — Alternative provider evaluation

Initial desk research (not yet legal clearance):

| Provider | Initial finding | Tracker suitability |
|---|---|---|
| AniList | Current terms prohibit use in competing anime/manga list or tracker services. | Blocked pending written permission. |
| Kitsu | Public JSON:API is referenced by current developer tooling; catalogue and episode/schedule coverage need testing. Official tracker-use terms have not yet been verified. | Candidate only; terms review required. |
| MyAnimeList official API | Official API is a possible route; client registration, OAuth requirements, API license and data-use restrictions need direct review. | Candidate only; terms and implementation review required. |
| Jikan | Unofficial API parses/scrapes public MyAnimeList pages; read-only and not a source for editing users' MAL lists. | Do not select until MAL/Jikan terms and scraping compatibility are explicitly cleared. |
| Taizen | Its terms expressly prohibit powering a rival anime/manga tracker. | Rejected. |

### Evaluation checklist

For each candidate, verify before selection:
- Explicit permission for a third-party watchlist/tracker that stores each bot user's progress in its own database.
- Commercial/non-commercial conditions, attribution, and redistribution/caching restrictions.
- API key/OAuth requirements and user-account linking expectations.
- Search/detail metadata quality, stable IDs, cross-provider mappings, posters and age ratings.
- Episode numbering, specials, release status, exact airing timestamps and schedule reliability.
- Rate limits, uptime expectations, pagination, error behavior and provider support.
- Whether data can be retained as user-entered progress without copying/hoarding provider catalogue data.

### Architecture decision (provisional)

Keep a provider-neutral anime interface. Do not couple V3's user progress/history to a provider's list database. Store only the minimum provider identifiers and permitted metadata; keep per-user watch progress in the bot's own database. Make provider switching possible without losing user progress.

### Home menu and navigation

- **Implemented on V3 branch:** replaced the old four-button start screen with the planned six-button layout: Movies, Series & Anime, Search, Discover, My Lists, Settings (two buttons per row).
- Search opens simple command instructions for movies, TV series and anime.
- My Lists opens the current movie lists, Series & Anime lists, and Watched History screens.
- Discover opens Popular, Top Rated, Upcoming and Now Playing movie collections with five results per page, inline movie details and pagination. Upcoming and Now Playing use India (IN) as the initial region default. Settings remains marked as not ready.
- CI is required before treating the menu changes as verified.

### Movie Discover\n\n- **Implemented on V3 branch:** TMDb movie collections for Popular, Top Rated, Upcoming and Now Playing.\n- Five results per page, Previous/Next navigation, inline movie selection and the existing Add to Watchlist detail flow. Browse by Genre uses TMDb's live movie genre catalogue and popularity-sorted genre discovery.\n- Upcoming and Now Playing currently default to India (IN); this is a documented initial default and can be made configurable later.\n\n### Movie filters\n\n- **Implemented on V3 branch:** Browse by Genre inside Discover, using TMDb's genre catalogue and genre-filtered movie results.\n- Genre results use five-item pagination and the same movie details/Add to Watchlist flow. Release-year browsing for the current year and previous five years is also implemented. Runtime browsing is also implemented with under 90, 91–120 and over 120 minute ranges. Surprise Me picks a random title from a bounded sample of popular TMDb pages and opens its normal details/Add to Watchlist flow. Movie details now include runtime, genres, IMDb link and an available YouTube trailer when TMDb provides them.\n\n### Movie filters\n\n- **Implemented on V3 branch:** Browse by Genre and Browse by Release Year in Discover. Genre options come from TMDb's live genre catalogue; release-year choices cover the current year and previous five years. Both use popularity-sorted results, five-item pagination and the existing movie details/Add to Watchlist flow. Runtime filters remain future work.\n\n### Movie filters\n\n- **Implemented on V3 branch:** Browse by Genre, Release Year and Runtime in Discover. Genre options come from TMDb's live genre catalogue; release-year choices cover the current year and previous five years; runtime ranges are under 90, 91–120 and over 120 minutes. All use popularity-sorted results, five-item pagination and the existing movie details/Add to Watchlist flow.\n\n### Surprise Me\n\n- **Implemented on V3 branch:** Surprise Me selects a random movie from a sample of up to 20 Popular TMDb pages and opens the existing movie details/Add to Watchlist flow.\n\n### Movie preferences\n\n- **Implemented on V3 branch:** Favourites are stored independently from the active watchlist and watched history. Like/Dislike is a separate, mutually exclusive reaction. Clearing a reaction does not clear a favourite, and neither changes watched state. My Lists includes a paginated Favourites screen; movie detail buttons can toggle favourite, like and dislike.\n\n### Movie details\n\n- **Implemented on V3 branch:** Extended TMDb movie details load runtime, genres, IMDb external ID and video metadata. The detail screen shows runtime, genres, IMDb link and a YouTube trailer link when available; it falls back to search-result details if the extended request fails.\n\n### Watched-history data foundation

- **Implemented on V3 branch:** separate durable history tables now store watched movies and watched show episodes.
- Existing watched movie/episode rows are copied into those tables by an idempotent startup migration.
- Marking an item unwatched removes it from Watched History.
- Removing a movie or show from the active library does not erase its watched history.
- Re-adding a movie restores its watched state; re-adding a show restores its watched episodes.
- A database helper returns one row per watched movie or show, newest activity first.
- **Implemented on V3 branch:** Telegram `/history` screen with Previous/Next paging, showing watched movies and watched episode counts for series/anime.
- Added a Watched History button to the current home menu.
- PostgreSQL tests cover remove/re-add and old-row migration; the new UI changes are awaiting CI verification.

### Next actions

- [x] Draft the AniList permission request.
- [x] Send the request to contact@anilist.co (user-confirmed; mailbox verification and exact sent timestamp not available in this review).
- [ ] Record AniList's written response and any conditions.
- [ ] Review Kitsu's official API terms and test catalogue/episode/airing coverage.
- [ ] Review MyAnimeList's official API agreement and developer registration requirements.
- [ ] Exclude providers whose terms prohibit competing trackers.
- [ ] Select a provider only after both legal-use and technical checks pass.

### Research references

- AniList API terms: https://docs.anilist.co/guide/terms-of-use
- AniList API introduction: https://docs.anilist.co/guide/introduction
- AniList API contact: contact@anilist.co
- Jikan API overview and implementation model: https://jikan.moe/
- Taizen API terms (rival tracker prohibition): https://taizen.moe/terms

This document records a design decision only. It is not legal advice or permission to use any provider.
