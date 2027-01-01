# Movie Watchlist Bot V3 — Design Tracker

Last updated: 2026-12-31 — Series/Anime group-flow regression checkpoint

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
- My Lists now opens one combined library with All Items, Movies, Series & Anime, Series and Anime filters, plus separate Favourites and Watched History views.
- Discover opens Popular, Top Rated, Upcoming and Now Playing movie collections with five results per page, inline movie details and pagination. Upcoming and Now Playing use India (IN) as the initial region default.
- **Legacy reminder code and database structures remain on the V3 branch, but reminders are postponed:** anime and TV-series reminders are outside the active V3 scope. The current Settings screen no longer offers the old reminder toggle, and its stale callback is non-operative. Do not enable scheduled workflows or treat legacy workers as approved features. Do not remove or alter legacy structures without a separate explicit decision.
- Unified-library episode and status actions now preserve the All Items filter, and movie watched toggles preserve the selected group filter. Series/anime search results, details and group selection now include Back/Home navigation.
- CI verification is recorded in the dated verification checkpoints below.

### Movie Discover and filters

- **Implemented on V3 branch:** TMDb Popular, Top Rated, Upcoming and Now Playing collections, five results per page, inline detail selection and pagination.
- Upcoming and Now Playing use India (IN) as the documented initial region default.
- Browse by Genre, Release Year and Runtime are implemented. Genre options come from TMDb; year options cover the current year and previous five years; runtime ranges are under 90, 91–120 and over 120 minutes.
- Surprise Me selects a random movie from a bounded sample of Popular pages.
- Movie detail cards show runtime and genres when available, with the plot overview capped at 240 characters. IMDb and YouTube trailer URLs are intentionally omitted to keep the Telegram message compact.
- Movie search banners show only the search term and a short selection prompt. Like and Dislike actions use separate full-width inline-button rows.

### Movie preferences

- **Implemented on V3 branch:** Favourites are independent from watchlist and watched state.
- Like/Dislike is a separate, mutually exclusive reaction. Clearing a reaction does not clear a favourite.
- My Lists includes a paginated Favourites screen; movie detail buttons can toggle favourite, like and dislike.

### Unified My Lists

- **Implemented on V3 branch:** one paginated library view combines movies, TV series and anime, with All Items, Movies, Series & Anime, Series and Anime filters.
- Each movie keeps its own watchlist group and watched state; watched status can be toggled directly from the combined list.
- Series/anime retain their episode progress and tracking-status actions.
- Group filters preserve the selected content filter. Favourites and Watched History remain separate views because their meaning differs from active library membership.
- Added offline unit tests and a PostgreSQL integration test for combined results and group IDs.

### Watched-history data foundation

- **Implemented on V3 branch:** separate durable history tables now store watched movies and watched show episodes.
- Existing watched movie/episode rows are copied into those tables by an idempotent startup migration.
- Marking an item unwatched removes it from Watched History.
- Removing a movie or show from the active library does not erase its watched history.
- Re-adding a movie restores its watched state; re-adding a show restores its watched episodes.
- A database helper returns one row per watched movie or show, newest activity first.
- **Implemented on V3 branch:** Telegram `/history` screen with Previous/Next paging, showing watched movies and watched episode counts for series/anime.
- Added a Watched History button to the current home menu.
- PostgreSQL tests cover remove/re-add and old-row migration; screen-level tests now cover content labels, empty history, and Previous/Next pagination.

### Next actions

- [x] Draft the AniList permission request.
- [x] Send the request to contact@anilist.co (user-confirmed; mailbox verification and exact sent timestamp not available in this review).
- [ ] Review the user's received AniList approval message and record its exact scope, conditions, attribution and limits.
- [x] Screen Kitsu's official API documentation and attempt terms/live-endpoint verification (terms and live calls remain inaccessible; adoption blocked).
- [x] Screen MyAnimeList's official API documentation entry points and developer registration requirements (full agreement text still unavailable; legal gate remains open).
- [x] Review Anica's API terms and authentication model; limited supplementary notifications are permitted, but per-user OAuth and live tests remain unresolved.
- [x] Screen Tenrai and Jikan; Tenrai's upstream MAL data rights remain unresolved and Jikan is not selected because it scrapes MAL.
- [ ] Obtain clear written permission or other reliable upstream data-use authorization for any MAL-derived catalogue provider before adoption.
- [ ] Decide whether requiring each user to authorize an Anica account is acceptable, if Anica remains a candidate.
- [ ] Complete authenticated/live provider tests and prove a safe migration path for existing AniList IDs and user progress.
- [x] Record providers explicitly rejected or blocked by their terms (Taizen; Jikan not selected; Tenrai upstream rights unresolved). AniList approval is user-reported; exact scope review remains open.
- [ ] Select a provider only after both legal-use and technical checks pass.

### Research references

- AniList API terms: https://docs.anilist.co/guide/terms-of-use
- AniList API introduction: https://docs.anilist.co/guide/introduction
- AniList API contact: contact@anilist.co
- Jikan API overview and implementation model: https://jikan.moe/
- Taizen API terms (rival tracker prohibition): https://taizen.moe/terms

This document records a design decision only. It is not legal advice or permission to use any provider.


### TV-series episode airing-time source investigation

- **Finding:** TMDb TV endpoints provide episode air dates but not dependable episode start times, so TMDb dates must not be converted into guessed reminder times.
- **TVmaze is a technically promising candidate, not yet adopted.** Its episode policy defines broadcast airtime as the network-announced start time, preserves the original local premiere timezone, and exposes the technically correct timestamp as `airstamp` (important for episodes airing after midnight). It prioritizes on-screen announcements, press releases/press kits, official show sites, then TV listings when sources conflict.
- **Coverage limits:** TVmaze's country schedule covers broadcast and country-specific/local web channels; its web schedule distinguishes local from global streaming channels. Global web-channel shows do not have a stored airtime/release time, so they must not receive exact-time reminders from TVmaze. The full schedule is cached for 24 hours and API responses are generally cached for 60 minutes.
- **Licensing condition:** TVmaze states its public API is CC BY-SA and requires attribution plus compliance with ShareAlike. This needs a project-level compatibility review before integrating its data; link attribution alone does not remove the ShareAlike condition.
- **Trakt is another candidate:** its show metadata exposes a recurring `airs` day/time/timezone, and its episode/calendar dates are UTC. However, a recurring show slot is not proof of a particular episode's confirmed start time, so it is not sufficient by itself for scheduling an episode reminder.
- **Decision:** do not implement TV reminders yet. Keep the existing timezone-aware UTC reminder storage interface. Before adopting a provider, verify licensing/terms, reliable show matching from current TMDb IDs, coverage for the user's tracked shows, and actual episode-level timestamp availability. Missing or date-only times remain unscheduled.

Research references:
- TVmaze API endpoints, schedule coverage, caching, rate limits and CC BY-SA licensing: https://www.tvmaze.com/api
- TVmaze episode airtime policy, source priority, timezone handling and `airstamp`: https://www.tvmaze.com/faq/15/episodes
- Trakt show `airs` metadata: https://docs.trakt.tv/reference/getshowssummary
- Trakt calendar dates are UTC: https://developer.trakt.tv/docs/about-calendars

### TVmaze matching and zero-cost compatibility review

- **Matching result:** TVmaze's public show lookup supports IMDb, TheTVDB and legacy TVRage IDs; it does not document a direct TMDb-ID lookup. The current V3 TV tracking records TMDb IDs only. TMDb's TV external IDs endpoint can provide IMDb and TheTVDB IDs where available, which could bridge some shows to TVmaze without title-only guessing.
- **Safe matching flow if adopted:** first obtain TMDb external IDs; use an exact IMDb/TheTVDB lookup where present; if no shared external ID exists, offer TVmaze search candidates for explicit user confirmation. Never auto-link solely on a fuzzy title match. Store the chosen TVmaze ID as a separate provider mapping rather than replacing the existing TMDb ID.
- **Coverage limitation:** some TMDb shows will have no usable shared external ID or no TVmaze match. Those shows must remain tracked normally but receive no TVmaze-based exact-time reminder unless the mapping is safely confirmed.
- **Zero-cost status:** TVmaze's public API is free, requires no API key for public endpoints, and documents a limit of 20 requests per 10 seconds per IP. It is best-effort with shared servers; this is not an uptime guarantee.
- **License review:** TVmaze's current plan comparison explicitly lists the free public API as CC BY-SA, requiring attribution and ShareAlike. TVmaze staff forum answers also state commercial use is permitted when complying with CC BY-SA. This project must assess how to attribute the data and make any adapted/derived TVmaze data available under compatible ShareAlike terms. Keep the bot's independently written source code and user progress separate from provider data. This is a design assessment, not legal advice; no integration is approved by this note.
- **Decision:** TVmaze remains a technically possible, zero-price candidate but is **not yet selected**. Do not call its API from production, add provider IDs to user records, or schedule TV-series reminders until the project confirms license compatibility and tests representative show mappings.
- **Current implementation check:** tracked_shows stores the TMDb external ID for TV series, and tmdb.py currently fetches TV details without external IDs. An exact mapping would require a separate TMDb external-IDs request or a supported append response, plus a new provider mapping field/table if adopted. No code or database changes were made for this investigation.

Research references:
- TVmaze public API endpoints and supported external-ID lookups: https://www.tvmaze.com/api
- TVmaze free plan, rate limits and licensing: https://www.tvmaze.com/api/plans
- TVmaze episode airtime policy and timestamp semantics: https://www.tvmaze.com/faq/15/episodes
- TVmaze staff clarification on CC BY-SA use: https://www.tvmaze.com/threads/7008/clarification-on-cc-by-sa-40-licensing-and-adapted-datasets

### Follow-up: exact TMDb-to-TVmaze mapping assessment

- **Confirmed bridge:** TMDb's TV-series external-IDs endpoint is `GET /tv/{series_id}/external_ids`; it can return `imdb_id` and `tvdb_id`. TVmaze documents exact lookup by either `/lookup/shows?imdb={imdb_id}` or `/lookup/shows?thetvdb={tvdb_id}`. This is an ID-based match, not a fuzzy title match.
- **Representative documented example:** TVmaze's own API documentation uses IMDb `tt0944947` and TheTVDB ID `81189` as the same lookup example (Game of Thrones). Its changelog confirms that lookup returns a permanent redirect to the matched TVmaze show, or 404 when no match exists.
- **What this proves:** a reliable bridge exists for a TMDb series when TMDb has at least one external ID that TVmaze recognizes. It does **not** prove coverage for every tracked show. Missing external IDs, missing TVmaze records, remakes/reboots, and alternate versions remain possible gaps.
- **Live-test limitation:** the web research environment could read the official endpoint documentation but could not open the raw `api.tvmaze.com` lookup responses. No live API response was independently verified in this pass, and no claim is made that representative live requests passed. A controlled integration test is still required before adoption.
- **Implementation implication:** add a small TMDb helper for `/tv/{id}/external_ids` only if/when the provider is approved. Then attempt exact TVmaze lookup by IMDb first and TheTVDB second. Treat 404 as "unmatched"; treat timeouts, 429, and server errors as temporary provider failures, not as unmatched shows. Persist a TVmaze ID only after an exact lookup response has been validated. Keep existing TMDb IDs as the canonical tracking IDs.
- **License gate remains open:** TVmaze's public API is CC BY-SA. Until attribution and ShareAlike handling are explicitly accepted for this project, do not integrate or persist TVmaze-derived schedule data. No user-facing changes or schema migrations are justified yet.
- **Decision:** exact matching is technically feasible for a subset of shows, but **TVmaze is not approved for integration yet**. Keep TV-series reminders disabled unless a separate approved source supplies a trustworthy episode-level timestamp and timezone. This investigation made no application-code or database changes.

References:
- TMDb TV external IDs endpoint reference: https://developers.themoviedb.org/3/tv/get-tv-external-ids
- TVmaze show lookup documentation: https://www.tvmaze.com/api
- TVmaze lookup example and 404/301 behavior: https://www.tvmaze.com/threads/4/api-changelog


### Follow-up: alternative free TV airing-data providers (2026-12-31)

- **TheTVDB:** its signup page presents a "Free - requires attribution" project option, but its API documentation describes access through negotiated licensing or user-supported subscriptions, and its support guidance says project keys require one of those access models. The public material reviewed does not clearly establish unconditional, no-payment access for this bot. Do not assume it is free or apply/integrate without confirming the exact project terms in writing.
- **EpisoDate:** its API documentation says air dates are returned in GMT and licenses API use under CC BY-SA. This has the same ShareAlike compatibility issue as TVmaze; the reviewed documentation also does not establish a dependable exact episode start timestamp suitable for reminders. Not selected.
- **TV Guide API:** offers a no-card free key with 500 calls/day, but its current pricing page limits the free key to yesterday's schedules. Upcoming/live schedules, next-airing data, and linking a scheduled programme to its show/episode require the paid Live plan. Its terms also say some show/episode data is sourced from TVmaze under CC BY-SA. Not suitable for free upcoming episode reminders.
- **Starlite TV feeds:** free UTC schedule feeds with commercial use allowed under attribution were found, but they cover only Starlite's own 13 channels, not a general catalogue of tracked TV series. Not suitable as the bot's general episode-airing provider.
- **Decision:** no alternative reviewed in this pass meets all three requirements together: ₹0 access to upcoming data, clear compatible data-use permission, and trustworthy episode-level start timestamps/timezones with adequate coverage. Do not integrate a provider or enable TV-series reminders. Continue using TMDb for episode dates only; never invent a time. Revisit only if a provider's terms and free-tier scope clearly qualify or an approved source is found.
- **No application code, database, production settings, or reminder scheduling was changed by this research.

References:
- TheTVDB API access and licensing: https://www.thetvdb.com/api-information/signup ; https://github.com/thetvdb/v4-api ; https://support.thetvdb.com/kb/faq.php?id=62
- EpisoDate API and CC BY-SA terms: https://www.episodate.com/api
- TV Guide API free-tier scope and pricing: https://tvguideapi.com/pricing
- TV Guide API data-use terms and upstream data licensing: https://tvguideapi.com/terms
- Starlite TV developer feeds and terms: https://starlitetv.com/developers

This is a technical screening, not legal advice or provider authorization.


### Follow-up: TVSchedule.org screening (2026-12-31)

- **Decision: REJECTED for V3's TV-series reminders under the permanent ₹0 budget.** The free key is limited to yesterday's channel listings (200 calls/day, 30 calls/minute). It does not provide today's/upcoming channel schedules or the show-search/show-airings endpoints needed to find the next episode. The upcoming show-airings endpoint returns empty data with an `upgrade_required` note on the free key.
- **Paid requirement:** the Live plan is listed at US$39/month and unlocks schedules seven days back/forward, show search, and show airings. Do not subscribe or build around this paid tier.
- **Timestamp quality:** the paid show-airings endpoint documents UTC start/stop timestamps, first-run/repeat flags, and data freshness up to 15 minutes. This is technically relevant but does not overcome the free-tier restriction.
- **Terms:** the provider's terms allow using returned listings in one's own apps and showing them to one's own users, but prohibit reselling/redistributing the data itself, bulk database reconstruction, and circumventing plan limits. This is contractual permission, not an open-data licence. No licence/terms obstacle was established for ordinary in-app display, but the required upcoming data remains paid.
- **Coverage caution:** the material reviewed describes linear channel schedules and show airings. It does not establish sufficient coverage of streaming-first releases or the specific series in our users' libraries; coverage would need separate validation if a qualifying free source ever becomes available.
- **Final result:** TVSchedule.org fails the ₹0 upcoming-data requirement. Do not request a key, integrate it, store its IDs, or enable reminders. Keep TV-series reminders disabled and continue to reject guessed times.
- **No application code, database, production settings, or reminder scheduling changed.**

References:
- Pricing and endpoint-by-plan matrix: https://tvschedule.org/pricing
- Show-airings endpoint and UTC timestamp fields: https://tvschedule.org/documentation/show-airings
- Terms of use, especially Using the data and Accuracy: https://tvschedule.org/terms


### Follow-up: streaming-platform release source screening (2026-12-31)

- **Watchmode:** technically relevant catalog API with TMDb/IMDb ID search, episode-level availability, and a releases calendar. Its free Developer plan provides 2,500 credits/month, up to three countries, and non-commercial use with attribution; free-plan caching is limited to 30 days. However, the documented **release dates and change tracking endpoint is paid-plan only**. Therefore it does not meet the requirement for free upcoming streaming-release reminders. It may be reconsidered separately for non-commercial streaming-availability/discovery only, after confirming the bot's use qualifies and respecting attribution, caching, and third-party image restrictions. Do not integrate it for reminders.
- **MovieCalendar.com:** publishes platform-specific iCal feeds (including Netflix, Disney+, Apple TV+, Prime Video and general TV feeds) and release pages. Its own pages state that the underlying movie/TV data is provided by TMDb and release dates are subject to change. The public material reviewed does not establish a licence or permission for this bot to ingest/reuse its calendar feed; the feed contains release dates, not verified episode start times. Treat as a research reference only, not an approved API/data source. Do not scrape or ingest it absent explicit permission and a compatible TMDb data-use path.
- **Official platform sources:** Disney+ publishes selected editorial release-date articles; Prime Video's documented Avails API is a partner/content-rights workflow, not an open public consumer schedule API. No general public upcoming-episode feed/API for Netflix, Prime Video, and Disney+ was established in this pass. Public announcements may support manual verification for selected titles, but do not provide adequate automated catalogue coverage.
- **TVSchedule.org streaming endpoint:** confirms episode/service-level streaming releases, but the free key is limited to yesterday; upcoming dates require a paid tier. Not suitable under ₹0.
- **Decision:** no streaming source in this pass qualifies for automated V3 reminders under all required conditions: free upcoming access, clear reuse permission, dependable episode-level date/time and timezone, and adequate regional coverage. Continue keeping TV-series reminders disabled. Do not infer exact times from date-only release calendars.
- **No application code, database, production configuration, or reminder scheduling changed.**

References:
- Watchmode pricing: https://api.watchmode.com/pricing
- Watchmode API reference (release dates marked paid; TMDb ID mapping and episode endpoints): https://api.watchmode.com/docs
- Watchmode API terms (approved use, attribution, 30-day free caching, third-party images): https://api.watchmode.com/tc
- MovieCalendar calendar feeds: https://www.moviecalendar.com/subscribe
- MovieCalendar data source statement: https://www.moviecalendar.com/newsletter
- Prime Video Avails API: https://videocentral.amazon.com/support/prime-video-avails-api
- Disney+ release articles: https://www.disneyplus.com/en-sg/explore/articles/new-to-disney-plus
- TVSchedule.org streaming endpoint: https://tvschedule.org/documentation/streaming


### Follow-up: Kitsu anime provider screening (2026-12-31)

- **Technical catalogue fit:** Kitsu's official JSON:API documents public-facing GET endpoints that do not require authentication, anime search/filtering, pagination, anime metadata (titles, synopsis, poster images, ratings, start/end dates, status, episode count), and a dedicated episode resource. This is enough to justify a deeper technical test for catalogue search and details.
- **Episode/schedule limitation:** the documented episode resource exposes `airDate` as a calendar date (example format `1998-05-20`), with episode/season numbering and titles. The anime resource also has a `nextRelease` field, but the documentation does not establish a dependable timestamp, timezone, or confirmed airing-time semantics for it. No airing-time field was found in the official API reference. Kitsu therefore does **not** currently qualify as an exact-time reminder source; never convert its date-only values into guessed times.
- **Terms/licensing gate: UNRESOLVED.** The official API documentation links to Kitsu's Terms of Service, but the terms page was JavaScript-only in the research environment and its substantive text could not be reviewed. The API documentation page's Apache 2.0 label is not evidence that Kitsu's catalogue data is licensed under Apache 2.0. Do not treat public unauthenticated access as permission for a third-party competing tracker, bulk caching, redistribution, or commercial use. Obtain and review the actual terms or written permission before adoption.
- **Live API verification limitation:** official documentation was reviewed, but direct live API endpoint calls could not be independently verified in this research pass. A controlled, read-only test of representative anime search/detail/episode endpoints remains necessary after the legal gate is resolved.
- **Decision:** keep Kitsu as a **technical candidate only**, not an approved provider. It may be worth testing for catalogue search/details and progress-independent metadata if its terms explicitly permit this bot's use. It does not solve exact airing-time reminders. Do not integrate it, persist Kitsu IDs, or change the current anime provider/database until terms and live endpoint tests pass.
- **No application code, database, production configuration, or reminder scheduling was changed.**

References:
- Kitsu official JSON:API documentation (authentication, search, anime and episode resources): https://hummingbird-me.github.io/api-docs/
- Kitsu official Terms of Service (content could not be reviewed in this pass): https://kitsu.io/terms

This is a preliminary technical screening, not legal advice or provider authorization.


### Follow-up: MyAnimeList official API screening (2026-12-31)

- **Overall decision: CANDIDATE ONLY — NOT APPROVED FOR INTEGRATION.** The official API documentation and registration pages are published at the URLs below, but those pages could not be retrieved in this research environment. The actual API License and Developer Agreement text is presented during application registration and was not independently obtained or reviewed. Do not accept the agreement, register an app, make live requests, or integrate MAL until the exact agreement is reviewed and confirms this bot's third-party tracker use is permitted.
- **Developer registration:** MAL provides an API application-registration flow under the account's API settings. Available setup guidance indicates that an application must be registered to obtain its own Client ID (and, where applicable, Client Secret); the registration form asks for project/app details and acceptance of the API License and Developer Agreement. Some setup guidance reports that applications may be reviewed and access may be terminated for non-compliance, but that detail was not confirmed from a directly accessible official page in this pass.
- **Public catalogue access:** MAL API v2 is documented as supporting anime search, anime details, ranking and seasonal/catalogue endpoints. Public catalogue requests use the registered application's Client ID; OAuth is required for user-specific/private list access and write operations. The official reference URLs are known, but endpoint details were cross-checked using developer-library documentation rather than a successfully opened official reference page.
- **OAuth / user data:** MAL's authorization flow is OAuth 2.0. If V3 only reads public catalogue data, per-user MAL OAuth may not be needed. If V3 wants to read or edit a user's MAL list, each user would need to authorize the bot; tokens must be stored separately per user and never shared across users. Avoid adding account linking unless it is genuinely required.
- **Technical fit:** MAL's API can provide anime metadata and catalogue search. The available field descriptions include episode count, status, start/end dates and broadcast information, but no dependable episode-level release timestamp/timezone has been established. Treat MAL as a possible catalogue source only; do not use date-only or recurring broadcast metadata as a confirmed per-episode airing timestamp.
- **₹0 condition:** No evidence of a required paid subscription was found for basic developer API registration, but this does not establish unrestricted free use. The API agreement may impose use, display, attribution, caching, redistribution, commercial-use or competing-service restrictions. Those conditions remain unknown until the actual agreement is reviewed.
- **No scraping fallback:** Do not substitute Jikan or direct website scraping for the official API. Jikan is an unofficial scraper/parser, not an authorization path from MAL, and its own terms and upstream compatibility would need separate review.
- **Next gate:** obtain the exact current API License and Developer Agreement text (from the registration flow or a written response from MAL), then check explicitly whether a Telegram bot that maintains its own independent per-user anime progress database is permitted; clarify commercial/non-commercial status, attribution, cache/retention, redistribution, and any app review requirement. If the agreement is ambiguous, ask MAL for written confirmation before proceeding.
- **No application code, database, provider IDs, production configuration, or reminder scheduling changed.**

References:
- MAL official API v2 reference: https://myanimelist.net/apiconfig/references/api/v2
- MAL official OAuth authorization reference: https://myanimelist.net/apiconfig/references/authorization
- MAL official API application registration: https://myanimelist.net/apiconfig/create
- Developer-library cross-check for public Client ID access and OAuth per-user flow (secondary, not a substitute for MAL's terms): https://pkg.go.dev/github.com/dmji/go-myanimelist
- Developer setup notes describing registration and agreement acceptance (secondary): https://github.com/nurkholiqansori/Get-API-MyAnimeList

This is a preliminary screening, not legal advice or provider authorization.


### Follow-up: Kitsu terms and public API verification attempt (2026-12-31)

- **Terms result: STILL UNRESOLVED.** The official Kitsu terms URL (https://kitsu.io/terms) is accessible only as a JavaScript-required placeholder in the research environment. The API documentation links to those terms, but does not reproduce their legal text. No reliable public copy of the current terms was found. This means we still cannot establish permission for a third-party Telegram tracker, data retention/caching, redistribution, attribution, or commercial use. Do not integrate Kitsu or persist Kitsu IDs until the actual terms are reviewed or Kitsu gives written permission.
- **Important documentation clarification:** the official Kitsu API docs say most public-facing GET endpoints do not require authentication. They also say OAuth app registration has **not yet been implemented** in the documented API flow, despite describing client credentials. Do not rely on the sample client credentials in the docs as production credentials. Keep requests read-only and unauthenticated if/when a permitted test is performed; do not ask users for Kitsu passwords or link their Kitsu accounts.
- **Search implementation caution:** Kitsu documents text filtering on the anime endpoint and pagination (default 10, maximum 20 for standard routes). It also points to Algolia for more advanced search. The docs warn that Algolia keys are dynamic and, when obtained for an authenticated user, can expose private account information and must not be shared. Do not copy/share user-specific Algolia keys or assume the documented search integration is suitable for a shared bot.
- **Catalogue capability:** official docs expose anime metadata including titles, descriptions, poster images, average rating, start/end dates, status, episode count, subtype and an episodes relationship. This supports a possible catalogue/details use case, subject to permission.
- **Live endpoint check:** attempted read-only public anime search and episode-list GET requests through the research environment, but both endpoints were inaccessible there. No live API response, uptime, rate-limit behaviour, or representative catalogue/episode data was verified. Do not mark live testing as passed.
- **Reminder limitation remains:** documented episode air dates are date-only; no confirmed episode-level timestamp/timezone was established. Kitsu is not approved as an exact-time reminder provider.
- **Decision unchanged:** Kitsu remains a technical candidate only. The API documentation's Apache 2.0 label applies to the documentation/specification and does not establish a licence for Kitsu's catalogue data. Legal permission is the blocking gate; live read-only testing is a later gate.
- **No application code, database, provider IDs, production configuration, or reminder scheduling changed.

References:
- Kitsu official API documentation, public GET access, OAuth/app-registration notes, search/pagination, Algolia key warnings and anime fields: https://hummingbird-me.github.io/api-docs/
- Kitsu official Terms of Service (JavaScript placeholder; substantive terms not retrievable): https://kitsu.io/terms
- Read-only endpoint attempts could not be verified by the research environment; no live-test result is claimed.

This is a preliminary technical screening, not legal advice or provider authorization.

### Follow-up: Anica API candidate screening (2026-12-31)

- **Status: PROMISING CANDIDATE FOR A LIMITED READ-ONLY INTEGRATION — NOT APPROVED YET.** Anica's current API terms (last updated 2026-11-25) generally permit third-party apps, websites, bots and integrations using its data, with visible attribution. They explicitly prohibit using its API data to build or maintain a competing anime calendar/release-schedule service, but permit limited schedule displays and episode notifications that supplement another service and do not substantially reproduce Anica's core scheduling functionality. V3 is primarily an independent multi-content watchlist/tracker, not an anime calendar; however, because it includes anime progress and reminders, obtain written confirmation that this exact bot use is permitted before integration.
- **Potential technical fit:** the API documents anime search/details, episodes, provider-ID lookup (currently MAL IDs), and schedule endpoints. Its response examples include ISO timestamps such as `first_episode_aired_at`, `latest_episode.aired_at`, and `next_episode.aired_at`; schedule examples include an explicit timezone. This is materially better than date-only sources for episode-time reminders, but the documented episode list only promises air dates for already-aired episodes and the next episode; later episodes can have null timestamps. Do not assume complete forward schedules.
- **Authentication and user friction:** every API endpoint requires a credential. The docs offer personal tokens for the account owner's own scripts/tools and OAuth 2.0 authorization for applications acting for a person. Terms say personal tokens must not be shared and that services for other people must use an application they can authorize. This may require each bot user to have an Anica account and approve the bot; confirm whether public catalogue/schedule access can be served to all bot users without individual Anica accounts. Do not share a personal token or use a single private token for all users.
- **Rate and stability limits:** documented limits are 2 requests/second, 60/minute and 1,000/hour per token/application. API v1 is described as early and subject to changes; terms provide no uptime or compatibility guarantee. Any future integration would need conservative caching, backoff on 429, and graceful fallback.
- **Attribution and data rights:** publicly available services using API data must visibly credit Anica and link to anica.jp. API access does not grant ownership or additional rights to anime artwork, trademarks or third-party data; those rights remain with their owners. Poster/artwork reuse therefore needs its own rights review and must not be assumed licensed by the API terms.
- **Budget:** no paid API tier or fee is stated in the reviewed documentation, but this is not a promise of unlimited/free service. The stated request caps apply.
- **Decision / next gate:** do not integrate yet. Ask Anica in writing whether a Telegram bot whose primary purpose is a personal watchlist across movies, series and anime, with its own independent user progress database and optional episode notifications, is a permitted supplementary integration under clauses 51–78; whether each end user must authorize an Anica account for public catalogue/schedule lookups; and what attribution and artwork rules apply. If written confirmation is positive, run read-only live tests for representative anime search, provider-ID matching, episode timestamps, schedule coverage and rate-limit handling before selecting it.
- **No application code, database, provider IDs, production configuration, or reminder scheduling changed.**

References:
- Anica official API v1 documentation (authentication, scopes, rate limits, search/details, provider lookup, episode and schedule endpoints): https://anica.jp/docs/api
- Anica API & MCP Terms (permitted integrations, attribution, competing calendar restrictions, application requirements, third-party rights and service availability): https://anica.jp/api-terms
- Anica Terms of Service (service status and third-party content rights): https://anica.jp/terms
- Anica API overview and schedule example: https://anica.jp/index.php/mcp-api

This is a preliminary provider screening, not legal advice or provider authorization.

### Follow-up: Anica terms re-check and V3 integration impact (2026-12-31)

- **Terms clarified from the full current text:** clauses 51–56 generally permit third-party apps, websites, bots and tools to use Anica data, and explicitly say that displaying schedules/upcoming episodes/release changes/airing alerts in another service is allowed; building a competing anime release calendar is not. Clauses 73–78 prohibit catalog harvesting, competing anime calendar/release-schedule services and substantial redistribution, while explicitly permitting limited schedule displays, episode notifications and integrations that supplement other services and do not substantially reproduce Anica's core scheduling functionality. Therefore, the previously proposed written clarification is **not a mandatory gate for the described limited supplementary reminder use** under the published terms. Written clarification is still prudent if V3's feature scope expands toward a full anime calendar or release-schedule product.
- **Authentication is a hard product constraint:** every API endpoint requires a credential. Clauses 24–31 distinguish personal tokens (only for the account holder's own scripts/tools; must not be shared) from authorized applications that users approve through Anica's consent screen. To offer Anica-backed data to other people, V3 must be registered as an application and each participating user must authorize it. A single developer's personal token cannot be placed in the bot backend and reused for all Telegram users. If users must not be required to create/authorize Anica accounts, Anica is not a viable shared-bot provider under the published access model unless Anica confirms another supported service credential model.
- **Public bot attribution:** any publicly available service displaying Anica API data must provide reasonably visible credit and a link to anica.jp; hiding it in an obscure menu is insufficient. Add a visible Anica attribution in anime details/schedule screens if adopted. Attribution does not grant rights to posters, artwork, trademarks or other third-party material; artwork rights remain a separate issue.
- **Rate limits and reliability:** the current API docs specify 2 requests/second, 60/minute and 1,000/hour per token/application, with 429 and Retry-After behaviour. Terms allow limits to change and provide the API as-is with no uptime, accuracy or compatibility guarantee. A future adapter must use bounded concurrency, cache permitted metadata conservatively, back off on 429, and degrade gracefully.
- **Live-test status:** the published API reference includes a test request that returns 401 when unauthenticated. No authorized credential is available in this repository review, so authenticated search, details, provider-ID lookup, schedule coverage and real rate-limit behaviour remain untested. Do not mark live API testing as passed.
- **Important existing-code finding:** the current V3 branch is directly coupled to AniList: `v3_handlers.py` imports its search/title formatting; `reminder_worker.py` calls its airing-schedule endpoint; `database.py` restricts anime provider rows to `anilist` and has an AniList-specific schedule-sync index. Existing anime rows store AniList media IDs. The user now reports receiving AniList approval; review the actual written scope and conditions before treating the provider-permission gate as fully cleared. Preserve the existing IDs and progress; do not switch providers or migrate IDs without a separate verified mapping.
- **Migration implications if Anica is selected:** Anica's documented provider-ID lookup currently supports MyAnimeList IDs, not AniList IDs. Existing AniList IDs cannot safely be assumed interchangeable. A provider switch must preserve each user's episode progress and history, add a separate provider mapping/canonical identity rather than overwrite IDs blindly, and safely resolve old anime records (exact crosswalk if independently permitted, otherwise user-confirmed title matching). Database provider constraints/indexes, search/detail handlers, and reminder sync must be updated together. No migration or code change is authorized by this research note.
- **Decision:** Anica is the strongest currently documented technical candidate for limited supplementary anime catalogue/schedule integration, but its mandatory per-user OAuth/account authorization may be unacceptable friction. Keep it **not selected** until product fit is decided, terms are rechecked at implementation time, authenticated read-only tests pass, and a safe AniList-ID migration plan is proven. Keep anime provider integration blocked and do not change code or data yet.
- **No application code, database, provider IDs, production configuration, or reminder scheduling changed.**

References:
- Anica API & MCP Terms, clauses 24–31 (accounts/tokens/apps), 49–59 (permitted integrations/attribution), 69–85 (prohibited uses, limited notifications and enforcement), 103–118 (availability and third-party rights): https://anica.jp/api-terms
- Anica API documentation (OAuth PKCE, scopes, rate limits, endpoints, provider-ID lookup and schedule): https://anica.jp/docs/api

This is a technical and product-compatibility assessment, not legal advice or provider authorization.

### Follow-up: CI failure diagnosis and library status-filter fix (2026-12-31)

- **Failure found:** the Python CI run for the status-filter change (`a6b4bfc`) failed 2 PostgreSQL integration tests. The combined and movie-only count queries referenced `status` on `watchlist`, but movie rows store a boolean `watched` column; the failing SQL raised `psycopg.errors.UndefinedColumn`.
- **Fix:** the count queries now derive the same `watched`/`unwatched` status from `watchlist.watched` as the library page query already did. Series/anime status continues to use `tracked_shows.status`.
- **Regression test:** added `test_library_status_filters_use_movie_watched_flag_and_show_status`, covering watched movies, unwatched movies, and the show `watching` status in the combined library.
- **Verification:** the follow-up Python CI run for commit `7af7bae46ea5bdef23847300b5ff5fad7d45310b` completed successfully. Python compilation passed and all **49 tests passed** (`Ran 49 tests ... OK`). The preceding database-fix commit also passed its CI run.
- **Commits:** database fix `5973e5f089f69f391b960a01dbe9b0587aa06691`; regression test `7af7bae46ea5bdef23847300b5ff5fad7d45310b`; successful CI run https://github.com/MrDictator02/Movie-Watchlist-Bot/actions/runs/52827441860.
- **Scope:** branch-only Python/database/test changes. No production database, configuration, deployment, merge, or reminder service was touched.

This verifies the current status-filter query fix; it does not mean the wider V3 branch is release-ready. The anime provider/legal gate recorded above remains blocking.

### Follow-up: Tenrai and Jikan anime API screening (2026-12-31)

- **Tenrai technical fit:** Tenrai documents a free public read-only API with no sign-up or credential for standard requests; public limits are 4 requests/second and 120/minute per IP. It provides anime search/details, episodes, seasons and weekly schedules. It uses MyAnimeList IDs and is therefore a potential metadata source without per-user OAuth. A higher-limit Server Key is optional and must not be assumed free or permanent; a temporary key is offered through its community channel, so the project must remain within the public no-key quota under the ₹0 rule.
- **Tenrai schedule limitation:** its anime `broadcast` field is a weekly day/time/timezone, and its `/schedules` endpoint is a weekly broadcast schedule with timezone conversion. Episode records expose `aired` as a date/string, not a guaranteed episode-specific UTC start timestamp. This does not replace AniList's exact episode timestamp capability and must not be used to create exact-time episode reminders. A recurring weekly slot is not proof of a specific episode's confirmed airing time.
- **Tenrai use terms:** its Terms of Service (last updated 2026-12-17) grant limited revocable permission for personal or commercial projects and expressly permit collecting, storing, caching, indexing, aggregating, transforming and displaying API responses in applications, subject to the terms. From 2027-01-01 it prohibits use of the service/data for AI or ML model training; V3 must not use this data for training. There is no SLA or uptime guarantee.
- **Tenrai source-data rights remain unresolved:** Tenrai explicitly says it does not own the underlying MyAnimeList catalogue data and does not grant rights to third-party artwork, images, descriptions, trademarks or other material. It puts responsibility for third-party rights on the API user. Its permission to use Tenrai's API service therefore does not itself prove that downstream reuse of MAL catalogue content is authorized by MAL or other rights holders. Obtain written confirmation of upstream data authorization/redistribution rights before using Tenrai in V3.
- **Live test limitation:** the public API reference was readable, but direct read-only calls to representative anime search and timezone-specific schedule endpoints were inaccessible from the research environment. No live API response, catalogue accuracy, freshness, or actual schedule coverage is verified. Do not mark live tests passed.
- **Jikan:** its own official project materials state that it scrapes public MyAnimeList pages and is unofficial, and instruct API users to respect MAL's Terms of Service. Its MIT licence covers Jikan's software, not the underlying MAL catalogue data. Because the project needs a clear upstream data-use basis, Jikan is not approved; do not treat the software licence or free API as permission to reuse MAL's data in this competing watchlist/tracker.
- **Decision:** Tenrai is a possible no-login, zero-price catalogue/search candidate but not approved because upstream data rights are not established; it is not a reliable exact-time reminder source. Jikan is not selected because it scrapes MAL and does not grant rights to the underlying data. Do not integrate either provider or persist their IDs until the source-data rights gate is resolved. Existing AniList integration remains blocked pending written permission.
- **No application code, database, provider IDs, production configuration, or reminder scheduling changed.**

References:
- Tenrai API documentation (no-key public quota, endpoints, weekly schedule, broadcast timezone, episode air-date fields and cache freshness): https://api.tenrai.org/documentation/llms-full.txt
- Tenrai Terms of Service, sections 2–6 (API permission, storage/cache, credentials, AI-training restriction and third-party data rights): https://tenrai.org/terms
- Jikan official project README (scraping model and MAL Terms disclaimer): https://github.com/jikan-me/jikan-rest
- Jikan official API overview (unofficial parser/scraper): https://jikan.moe/

This is a preliminary technical screening, not legal advice or provider authorization.

### Product decision: postpone anime reminders (2026-12-31)

- User explicitly decided to postpone **anime reminders** as well as the previously postponed TV-series reminders. Do not continue anime reminder provider research, implement scheduling, audit reminder delivery, or ask the user to choose an anime reminder provider unless the user explicitly reopens this feature.
- Keep anime reminder scheduling out of the active V3 scope for now. Provider research above is retained as historical context only; it is not an instruction to continue that work.
- This decision does not automatically remove or change existing reminder-related code, settings, database structures, or production behaviour. Any later code cleanup or behaviour change must be separately scoped and must preserve production V2.
- Continue other safe V3 work independently, on `feature/v3-series-anime`; do not merge, deploy, or change production without explicit approval.

### Documentation consistency follow-up (2026-12-31)

- Updated `README.md` to remove the misleading claim that anime reminders are an active V3 feature and replaced the old worker setup instructions with a clear postponed-status notice covering both anime and TV-series reminders.
- Updated the Home menu/Settings tracker note to distinguish legacy reminder code and controls from active, approved V3 scope.
- No reminder code, workflows, settings, database structures, production secrets, or production behaviour were changed. No tests were run because this was a documentation-only change.


### Follow-up: series search Back-to-Results navigation fix (2026-12-31)

- **Bug found:** returning from series details to search results rendered the literal characters `\\n` before 'Choose the correct title' instead of a line break.
- **Fix:** corrected the search-results message formatting in v3_handlers.py.
- **Regression coverage:** added an async callback-router test that checks the message contains a real line break and not the literal escape sequence.
- **Commits:** code fix `afa4074b69266bc391cbadb058d2c87d5c1f0689`; regression test `e77c4bbd6864e13f8a6950a66c823f23af25725a`.
- **Verification:** pending GitHub Actions run for the test commit; do not treat the test as passed until CI reports success.
- **Scope:** branch-only code/test changes. No merge, deployment, production changes, or reminder work.


### Verification: series search navigation fix (2026-12-31)

- GitHub Actions Python CI run `52828834479` completed successfully, including Python compilation and offline unit tests. The run covered the series-search line-break fix and its regression test.

### Follow-up: empty Discover collection navigation (2026-12-31)

- **Bug found:** an empty Popular, Top Rated, Upcoming, or Now Playing response showed a plain message with no way back to Discover.
- **Fix:** added a Discover menu button to the empty-collection message in `bot.py`.
- **Regression coverage:** added `tests/test_discover_navigation.py` to verify the empty collection response includes the correct back button.
- **Commits:** implementation `e8ad8784129e53989dca1b6b02b2074d601cb9e4`; test `5a5cf9a2cff0268f68b65f966f22e38c0a11029b`.
- **Verification:** new CI run pending; do not treat this second fix as tested until CI completes.
- **Scope:** feature branch only. No merge, deployment, production changes, or reminder work.


### Follow-up: V3 search-session retention fix (2026-12-31)

- **Bug found:** V3 search sessions could grow to nine entries even though the intended cap is eight, causing older buttons to remain active longer than intended.
- **Fix:** prune the oldest V3 search session immediately after adding a new one, preserving the eight-session limit.
- **Regression coverage:** added `tests/test_v3_search_sessions.py` to check the cap and oldest-session eviction.
- **Commits:** implementation `f5f8fa45bc418f7102a64bcdc9bea8a36a5ae664`; test `ad6b3e4a2fc6e8f6940b5616775f312249de178e`.
- **Verification:** pending CI for the latest branch changes. The earlier series-search navigation fix passed Python CI run `52828834479`; the empty-Discover and session-retention changes still need CI confirmation.
- **Scope:** feature branch only; production remains untouched. Reminder work remains postponed.


### Verification: Discover and V3 search-session fixes (2026-12-31)

- GitHub Actions Python CI run `52829440013` completed successfully. Python compilation and offline unit tests passed for the empty Discover back-navigation fix and V3 search-session cap fix.

### Follow-up: Watched History home navigation (2026-12-31)

- **Improvement:** replaced the text-only `Use /start` history exit with a working Home button that returns to the main menu.
- **Regression coverage:** added a callback-router test asserting the history screen offers `hm:home`.
- **Commits:** implementation `ddaa85c6d2d3d9f10eaaeb257609ef08be4a9fae`; test `7c814fc11f945d11dad1a6594c47c6c9f2134b08`.
- **Verification:** Python CI run `52829583026` pending.
- **Scope:** feature branch only. No merge, deployment, production changes, or reminder work.


### Verification: Watched History navigation (2026-12-31)

- GitHub Actions Python CI run `52829583026` completed successfully. Python compilation and offline unit tests passed, including the Watched History Home-button regression test.
- Static callback review: the active movie, Discover, unified-library, episode, history, and home-menu callback prefixes were checked against their registered routers; no additional unmatched active callback prefix was found in this pass.
- All changes remain on `feature/v3-series-anime`. No merge, deployment, production changes, or reminder work.


### Follow-up: movie-details navigation (2026-12-31)

- **Improvement:** added a Home button to movie details so users can return to the main menu after opening a movie from Search, Discover, Favourites, or Surprise Me.
- **Regression coverage:** added a test that checks the movie-details keyboard includes the `hm:home` callback.
- **Commits:** implementation `b09ace98c5979b1cc84a5728335188e9f8dc0f48`; test `bae33428077518d395848f8ee77376e92f803f9a`.
- **Verification:** previous Watched History navigation CI run `52829583026` passed. CI for this additional movie-details change is pending.


### Verification: movie-details navigation (2026-12-31)

- GitHub Actions Python CI run `52829875973` completed successfully. Python compilation and offline unit tests passed, including the movie-details Home-button test.
- The browsing/navigation review in this batch covered movie details, Discover empty states, V3 search-session expiry limits, watched-history exit navigation, and active callback routing.


### Follow-up: stale Watched History page recovery (2026-12-31)

- **Bug found:** if watched-history entries were removed while a user was viewing an older page, an old Telegram pagination button could point beyond the new last page and show an empty result page.
- **Fix:** clamp requested history offsets to the last available page and build Previous/Next buttons from the corrected page.
- **Regression coverage:** added tests that simulate a stale page request, verify the last available page and correct navigation, and protect real line breaks in history entries.
- **Commits:** implementation `7769e1e7e9c03dda783db7010334219bcc43623b`; tests `78e209083e0b0b63dff9451607fa420bc071d0d6` and `a99496a52d8fdd963a2219a6eece40c6eb7b33fa`.
- **Verification:** GitHub Actions Python CI run `52830789751` passed (Python compilation and all offline unit tests). The corrected history rendering and pagination regression tests are verified.
- **Scope:** feature branch only. No merge, deployment, production changes, or reminder work.


- **CI correction:** the first run exposed a rendering regression in the changed line: the release-year suffix had been dropped. Restored the year display; the existing screen assertions cover the title/year text and the new real-line-break assertion. Corrective code commit: `185418e46af6983f852577bad5928f7d4de49eda`. Re-run CI before marking verified.


### Verification: Watched History and V3 library pagination (2026-12-31)

- Watched History stale-page recovery, year display, and line-break regression coverage passed Python CI run `52830789751` (compilation and offline unit tests successful).
- Added a further V3 library UI regression test for stale group-page recovery and preservation of the selected group when switching content filters. Test commit: `275781a191ce971659edcef6e0ba9e215f0debc0`.
- CI run `52831391623` passed (Python compilation and offline unit tests succeeded), including the new V3 stale group-page and group-filter preservation regression test.
- No production changes, merge, or deployment. Anime and TV-series reminders remain postponed.


### Follow-up: V3 session privacy and AniList search test coverage (2026-12-31)

- Added regression coverage proving that another Telegram user cannot open or select a V3 series search session created by someone else. The test checks both Back-to-Results and title-selection callbacks and confirms provider details are not fetched for the other user.
- Added offline tests for the active AniList anime search client: trimmed query and pagination variables, input validation before network access, GraphQL error handling, title fallback, and safe synopsis formatting. This does not test or reopen anime reminder scheduling.
- Test commits: session privacy `cab4aa35bb6d7fea46354f602b0425aaa598e236`; AniList search `5119ca4f4eb8a57526c212bb1635c2312c1f6997`.
- **Verification:** GitHub Actions status pending for the latest branch changes. Do not mark these tests as passed until the latest commit's CI completes successfully.
- **Scope:** tests only, on `feature/v3-series-anime`. No production code, reminder behaviour, merge, or deployment changes.

- Added TMDb TV-series client tests for search endpoint/pagination, series details, season episodes, invalid IDs/pages, and defensive rating/date formatting. This covers series search and episode browsing only; reminder scheduling remains out of scope.
- Additional test commit: `303d64ec9f36a074e423dfc83ebd846d50a45735`. Latest-commit CI verification is pending.


### Follow-up: V3 episode and status callback ownership checks (2026-12-31)

- Added UI regression tests confirming that an episode screen does not fetch provider data for a show not owned by the requesting Telegram user.
- Added callback tests confirming another user cannot open a saved show's episode browser or status menu.
- Test commit: `f01a89c9a82d893a3b02c14463a8c337067167b6`.
- **Verification:** GitHub Actions run `52832750958` passed for test commit `f01a89c9a82d893a3b02c14463a8c337067167b6` (Python compilation and offline unit tests succeeded).
- **Scope:** test-only change on `feature/v3-series-anime`; no production changes, merge, deployment, or reminder scheduling work.


### Follow-up: Discover expired-button recovery (2026-12-31)

- Added regression tests for expired Discover pagination and expired movie-selection buttons.
- The tests confirm stale callbacks show a clear recovery message and do not attempt to fetch movie details.
- Test commit: `5e0891d5a9d19f37c72b7483ef4134fe10948ba0`.
- **Verification:** GitHub Actions run `52833176177` passed on the latest tracker commit, including this test and the corrected Discover tests (73 offline unit tests passed; Python compilation succeeded).
- **Scope:** test-only, feature branch. No production, merge, deployment, or reminder changes.


### Follow-up: Movie search expired-action recovery (2026-12-31)

- Added regression tests for expired movie-result selection, expired Add to Watchlist actions, and expired group-selection actions.
- Tests verify stale buttons show a recovery message and do not fetch details, load groups, or write to the user's library.
- Test commit: `9d3abc6b2718a0e38554be39c2c206ae9447bdcf`.
- **Verification:** CI pending for this test commit.
- **Scope:** test-only, feature branch; production remains untouched.

- **CI correction:** run `52832963142` exposed two test assertions that expected no optional keyword arguments, while the existing message helper correctly passes Telegram's `reply_markup=None` and `disable_web_page_preview=True`. Updated the tests to assert the rendered recovery message independently of those helper options. Corrective test commit: `9cf325a8828fb446e0b88c2a3880b3290876489c`; rerun CI before marking verified.

- **CI correction verified:** run `52833176177` passed after the assertion fix in `9cf325a8828fb446e0b88c2a3880b3290876489c`; the previous failures were test expectation mismatches only, not application-code failures.


### Follow-up: unified-library database efficiency (2026-12-31)

- Simplified `get_library_page` so each page request uses one database connection for both page rows and the matching count query.
- Removed the previous duplicate combined-count query and second connection for filtered views; content-specific counts remain filtered by the same user, group, content type and status.
- Added a regression test asserting a Series-filter request uses one connection and the correct count query.
- Code commit: `941b091b03c4028d11473a4ecf1e5a4bbbb850a7`; test commit: `83e0ad06f710479f91b87da769082b2f32a1292d`.
- **Verification:** GitHub Actions run `52833804511` passed on test commit `b22480ce78492f3e943753f43c60dfe2a2a3e314` (Python compilation and offline unit tests succeeded).
- **Scope:** feature branch only; no production, merge, deployment, or reminder changes.
- **Test-fixture review:** updated the library fake connection to return a Series row for the Series filter, rather than reusing an unfiltered mixed result. Corrective test commit: `edf03ffd53ea884cb022aa1d2582346bf7782f56`; latest CI will verify the optimized query and corrected fixture together.
- README now documents the six Home destinations, Discover collections/filters and India region default, separate Favourites/reactions, and combined My Lists filters (documentation-only update; commit `9f1933c7f31de721f9c4e8010e84e2402a2a9678`).
- **Second CI correction:** run `52833616549` caught two assertions that were swapped between the mixed All Items fixture and the filtered Series fixture. Corrected both expectations in test commit `b22480ce78492f3e943753f43c60dfe2a2a3e314`; the implementation diff itself compiled, but do not mark the optimization verified until the corrected full suite passes.

- **CI correction verified:** run `52833804511` passed after the Series-filter fake fixture and assertions were corrected. The one-connection query optimization is now CI-verified.


### Follow-up: episode and status callback ownership coverage (2026-12-31)

- Reviewed the V3 episode and tracking-status callback paths. The database operations are scoped to the Telegram user ID; stale or unowned show IDs return a no-longer-in-library response.
- Added regression tests for an episode-toggle callback and the legacy tracking-status callback, confirming that callbacks use the requesting user's ID and do not report a successful change when the show is not owned by that user.
- Test commit: `922c25bf735cded2df6c4610ab48f74d5b98c623`.
- **Verification:** CI for this commit is pending; do not mark these two new tests as passed until the workflow succeeds.
- Also confirmed TMDb series client tests passed in CI run `52832158479` (Python compilation and offline unit tests succeeded).
- **Scope:** test-only, feature branch. No production changes, merge, deployment, or reminder scheduling work.


### Follow-up: Discover country-code validation (2026-12-31)

- Review found that Discover accepted any two Unicode alphabetic characters as a country code, although TMDb expects an ASCII ISO-style two-letter code.
- Tightened validation to require exactly two ASCII letters and added a regression test proving a non-ASCII value is rejected before any network request.
- Code commit: `f292ea3751fefe58bd9b14fdaba29223874f67ac`; test commit: `bad1fc0c3a5f6f20248723405c996fef94d32754`.
- **Verification:** callback-ownership CI run `52834271599` passed (compilation and offline tests), including the new episode-toggle and legacy status ownership tests. CI for the newer Discover validation test commit is queued/pending.
- **Scope:** one small validation fix plus tests on the feature branch. No merge, deployment, production change, or reminder work.


- **CI verification complete:** run `52834419774` passed on test commit `bad1fc0c3a5f6f20248723405c996fef94d32754`. Python compilation and the full offline unit-test step succeeded, covering both the new callback-ownership tests and the ASCII country-code validation regression.


### Follow-up: expired movie preference buttons (2026-12-31)

- Added regression tests for expired Favourite and Like callbacks.
- The tests confirm stale buttons show the expired-selection message and do not read or write the user's movie preferences.
- Test commit: `4a22072dc347a36917ed44db55fe8a162561c33f`.
- **Verification:** CI is pending for this test commit.
- **Scope:** test-only, feature branch; no production, merge, deployment, or reminder changes.


## Engineering handover checkpoint (2026-12-31)

### Verified current state
- Branch: `feature/v3-series-anime`.
- Latest code commit at this checkpoint: `b6d012e18950beb751fe1c04edf092e4d5ca9942` (removed the scheduled episode-reminder workflow from this feature branch).
- Latest successful CI before that workflow-only deletion: run `52834638684`, commit `4709984b5e9387e9d0b58c422fbce9d7f6690607`.
- CI executed Python 3.13 compilation and `python -m unittest discover -s tests -v`: **78 tests ran, all passed, zero failures**.
- CI configures both `DATABASE_URL` and `TEST_DATABASE_URL` to the ephemeral PostgreSQL 16 service container and runs `python -m unittest discover -s tests -v`. The latest verified run 52995119907 executed all 171 tests successfully, including 10 real PostgreSQL migration/integrity tests in `tests/test_postgres_migrations.py` (fresh install, V2 upgrade/data preservation, idempotency, foreign-key isolation, rollback, group-scope split and group deletion). This is CI-container coverage, not a backup/restore rehearsal against the separate V3 test database.
- The latest CI run on `b6d012e...` has not appeared in the workflow-run lookup at the time of this note. Recheck it before release.

### Security / release caveats
- V2 production and the default branch have not been modified by this work. No merge or deployment was performed.
- Callback ownership regression tests cover cross-user show access and stale movie preference actions. These are automated unit tests, not a complete independent security audit.
- `database.py` contains an idempotent startup schema migration and composite owner/group constraints. `tests/test_postgres_migrations.py` now runs in the feature-branch CI against a per-test disposable schema in the ephemeral PostgreSQL service; the latest 171-test CI run passed. A separate backup/restore rehearsal remains outstanding and must use a disposable database/snapshot, never production without explicit approval.
- External TMDb/AniList calls are covered by offline mocks/unit tests; live API behaviour, credentials, rate limits, and provider availability have not been verified in this CI run.
- The scheduled episode-reminder workflow `.github/workflows/reminders.yml` was removed from this feature branch in commit `b6d012e...` because both anime and TV-series reminders are postponed. Historical reminder-worker code/tests and reminder-related database fields remain; do not invoke or reintroduce them without an explicit product decision. The workflow file was absent on `main` when checked.
- No secret values were printed or committed during this work; a full repository secret-scanning audit has not been performed.

### Deferred / Needs My Approval
- **P0 — Release approval:** do not merge, deploy, run production migrations, or change production secrets until the user explicitly approves.
- **P1 — Database migration verification:** add isolated PostgreSQL integration tests for fresh install, existing V2 database upgrade, idempotent second run, preservation of watched movie rows, and rollback/restore rehearsal. Run only against disposable/test DB until release approval.
- **P1 — Production migration/backup:** before any eventual deployment, take a Neon backup/snapshot and rehearse restoration; requires user approval for production access/change.
- **P1 — Telegram live smoke test:** requires user-provided private test chat ID and approval to send exactly one test message using a securely configured token. Do not ask for or expose token in chat.
- **P1 — External integration smoke tests:** verify TMDb and AniList with approved test credentials, rate limits, error handling and representative records; no paid services.
- **P2 — Release configuration / rollback:** confirm Render service settings, environment variable names, webhook/polling mode, health checks, and write an actionable rollback procedure before approval.
- **Deferred by product decision:** anime reminders and TV-series reminders. Do not research or implement until explicitly reopened.

### Next exact engineering action
1. Recheck CI for deletion commit `b6d012e...`.
2. Chat 1 added `tests/test_postgres_migrations.py` with isolated-schema coverage for fresh install, V2 upgrade/data preservation, idempotent rerun, cross-user composite foreign keys, and transaction rollback. Recheck the dedicated work-branch CI result before integration.
3. Review all migrations and database write paths, then add/verify rollback documentation without running against production.
4. Run full test suite and compile on the latest branch head; record exact counts and run URL.
5. Recheck release configuration and secret exposure without printing secret values.
6. Produce the final release handover. No merge/deployment/production action is authorized.


### Chat 1 — Database migration and safety (2026-12-31)

- **Branch:** `work/chat1-db-migration-safety`, created from starting commit `8926fc00057bcf6db94e580af2f8f34b790d700b`.
- **Audit:** reviewed the actual `database.py` startup migration, existing PostgreSQL integration-test setup, CI workflow, README migration notes, and this tracker. Existing migration logic already runs through a PostgreSQL connection transaction and uses composite owner/group foreign keys; no production database code rewrite was justified by inspection.
- **Added:** `tests/test_postgres_migrations.py`. Each test creates a unique disposable PostgreSQL schema and drops it afterward. Coverage includes fresh schema creation, V2 watchlist upgrade with movie/watched-state preservation and history backfill, idempotent second migration preserving custom group assignment, cross-user group/show/progress foreign-key rejection, and transaction rollback when a controlled backfill trigger fails.
- **CI:** the workflow now runs on the Chat 1 work branch. GitHub Actions run [52837035657](https://github.com/MrDictator02/Movie-Watchlist-Bot/actions/runs/52837035657) completed with conclusion `success` on commit `3ff6c8cd705851e130a750c1041ce2cfd55c5605`. Python compilation and the combined unit/PostgreSQL integration test step both completed successfully against the PostgreSQL 16 service using `TEST_DATABASE_URL`. The Actions metadata endpoint did not expose the unittest summary/count, so no numeric test count is claimed here.
- **Safety:** no production database, credentials, secrets, deployment, merge, or reminder behaviour was touched. The test database URL is supplied only by the existing CI environment.
- **Still deferred:** a real backup/restore rehearsal and production snapshot/restore procedure. These require a separately approved disposable snapshot workflow; no production connection should be used for tests.
- **Integration:** review and cherry-pick the Chat 1 branch commit(s) into the feature branch only after its CI run passes. Do not merge to `main` or deploy.

### Chat 3 — Telegram and callback security review (2026-12-31)

- Reviewed the active V3 callback router in v3_handlers.py and the registered router prefix in bot.py.
- Search-result, detail, selection, save and group-selection callbacks bind session state to the Telegram user ID; callback handlers reject a session whose owner does not match the pressing user.
- Episode, status and watched-state paths scope reads/writes to the pressing Telegram user. The episode screen checks show ownership before provider lookups; database update helpers include user_id in their predicates.
- set_show_status validates status values against SHOW_STATUSES before issuing a user-scoped update. Composite database foreign keys constrain group/show/progress ownership.
- Added a regression test proving a different Telegram user cannot reuse another user's V3 search token to execute the group-selection/add-to-library callback.
- Existing tests cover cross-user search-result access, unowned episode screens, episode toggles, status menus and legacy status callbacks. This is an offline automated review, not a live Telegram penetration test.
- No credentials were read, no Telegram messages were sent, and no production code or reminder behaviour was changed. Anime and TV-series reminders remain postponed.
- **Verification:** GitHub Actions run [52839289770](https://github.com/MrDictator02/Movie-Watchlist-Bot/actions/runs/52839289770) passed on commit ff2f6f66cadd162a82c6f497d47119fb4ca3be72. Python compilation succeeded and all 84 offline unit tests passed.


### Integration update — callback regression and rollback runbook (2026-12-31)

- Integrated Chat 3 callback-ownership regression coverage from PR #4 into `feature/v3-series-anime` (squash commit `b316ac887cb7d39ae6b7c479e06207b7e6656236`).
- Added Chat 4's `docs/RELEASE_ROLLBACK.md` runbook directly to the feature branch because PR #3 became non-mergeable after the feature branch advanced. The runbook remains documentation only; live Render settings, private Telegram smoke test, and disposable backup/restore rehearsal are still unverified.
- No merge to `main`, deployment, production database operation, production secret change, or reminder work was performed. Anime and TV-series reminders remain postponed.


### Callback payload hardening integration (2026-12-31)

- Integrated the reviewed Chat 3 callback-size validation into the current V3 feature branch without merging its stale/conflicted source branch.
- Added `telegram_security.py` to reject empty, non-string, or greater-than-64-byte UTF-8 callback data before parsing in both the legacy and V3 callback routers.
- Added `tests/test_telegram_callback_security.py` covering the 64/65-byte boundary, multibyte UTF-8, empty/non-string values, and early rejection by both routers.
- The source branch's isolated CI passed, but combined feature-branch CI is required to verify this integration. No live Telegram message or production operation was performed.


### Parallel work integration checkpoint (2026-12-31)

- **Chat 1 — Database safety:** PR #1 merged into the V3 feature branch. Dedicated disposable-PostgreSQL migration tests passed on the integrated feature branch (run `52838319937` at the earlier integration checkpoint); latest combined CI also includes them.
- **Chat 2 — External API reliability:** integrated the shared `api_http.py` helper, routed all seven TMDb request paths and AniList GraphQL through bounded per-request timeouts/retries, sanitized terminal errors, defensive response parsing, and offline regression tests. The old stale/conflicted PR #2 was closed after this manual port. Latest combined CI run `52842250406` passed compilation and the unit/PostgreSQL test step on commit `005d833c74d57ae1cf70981196b03cb2a1c0f720`.
- **Chat 3 — Callback security:** PR #4's cross-user callback regression test was merged (merge commit `b316ac887cb7d39ae6b7c479e06207b7e6656236`). The 64-byte UTF-8 callback validator and tests from the separate security branch were ported onto the current feature branch; stale PR #5 was closed as superseded. Combined CI passed on the resulting feature checkpoint (run `52841810593`), and the latest combined run includes these changes.
- **Chat 4 — Release/rollback:** added `docs/RELEASE_ROLLBACK.md` to the feature branch and recorded the unverified live Render, Telegram, and backup/restore gates. Stale PR #3 was closed after its documentation was ported.
- **Chat 5 — Quality review:** review notes remain in this tracker; this package did not make application-code changes.
- **Latest verified feature head:** `005d833c74d57ae1cf70981196b03cb2a1c0f720`; GitHub Actions run `52842250406` completed successfully, including Python compilation and the unit/PostgreSQL integration test step.
- **Still not release-ready:** no live TMDb/AniList or Telegram smoke test, no live Render dashboard verification, no disposable backup/restore rehearsal, and no full secret scan are claimed. AniList provider authorization remains a separate blocker. No merge to `main`, deployment, production database/secret operation, or reminder work was performed. Anime and TV-series reminders remain postponed.


### Follow-up verification and source audit (2026-12-31)

- A deeper review found a TMDb series-search fallback count referencing the filtered list before it was assigned. The new regression test caught this in CI; fixed the normalization order and verified the final code commit.
- **Verified code head:** `884a760680e35769e00fa5c16ba00c44ff9da6ce`; GitHub Actions run [52843309669](https://github.com/MrDictator02/Movie-Watchlist-Bot/actions/runs/52843309669) passed Python compilation and the full unit/PostgreSQL integration step. The test log reports **98 tests, OK**.
- **Source snapshot secret-pattern review:** inspected all 33 tracked text/source/config/test/documentation files on this branch using high-confidence patterns for GitHub tokens, AWS access keys, Telegram bot tokens, Slack tokens, Stripe live keys, private-key headers, Google API keys and Discord tokens. No matches found. This is a current-snapshot pattern check only; it does not scan full Git history and does not replace GitHub secret scanning/Gitleaks. GitHub's secret-scanning alert API is not available through the connected repository interface, so platform alert status remains unverified.
- CI emits non-blocking Node.js 20 deprecation warnings for the pinned GitHub Actions majors; no workflow upgrade was made without separately verifying supported action versions.
- No live service calls, private Telegram message, Render dashboard access, production database operation, deployment, or merge to `main` were performed. Anime and TV-series reminders remain postponed.


### Manual Telegram smoke-test workflow prepared (2026-12-31)

- Ported the manually triggered Telegram delivery-check workflow from the newer `main` commit onto `feature/v3-series-anime` as `.github/workflows/telegram-delivery-test.yml`.
- It runs only on `workflow_dispatch`, has read-only repository permissions, and calls the already tested `telegram_delivery_test.py` using the `TELEGRAM_BOT_TOKEN` and `TELEGRAM_TEST_CHAT_ID` Actions secrets. The script validates that the destination is a private chat and sends exactly one fixed test message.
- The workflow was **not triggered**. Configure both secrets in GitHub Actions settings before manually running it; no token should be pasted into chat or committed.
- This is branch-only. No Telegram message, deployment, production change, or merge to `main` was made.

### Follow-up performance and callback-input hardening (2026-12-31)

- Reused the application's shared TMDb HTTP session when loading series episode pages, including pagination and watched-state refreshes. Added a regression test that asserts the shared session is passed through to the season request.
- Removed the unused `videos,external_ids` append-to-response request from movie details. The compact movie card only needs the base movie details; the response still supplies runtime and genres. Updated the request test to assert no unused append payload is requested.
- Hardened V3 callback parsing for numeric navigation and mutation fields: values must be ASCII decimal numbers within explicit bounds; show/movie IDs and episode numbers must be positive; page offsets and season/episode values are bounded; return filters and list filters are validated before work is performed. Search-result indices and group IDs are also parsed through the bounded validator.
- Added regression cases for negative page offsets, invalid season numbers, zero episode numbers, negative indexes and negative group IDs. Invalid callback values are rejected before provider or database mutation helpers run.
- **Verified feature head:** `1703c3fb5a576d744520d3a8d5123a9e66b5ef31`; GitHub Actions run [52848850420](https://github.com/MrDictator02/Movie-Watchlist-Bot/actions/runs/52848850420) completed successfully. Python compilation passed and the combined unit/PostgreSQL suite reports **103 tests, OK**. PostgreSQL error log entries are the expected cross-user foreign-key rejection and intentional migration-rollback test cases.
- No live service calls, Telegram messages, Render changes, production database operations, deployment, or merge to `main` were performed. The V3 test-service isolation gate remains unresolved; do not perform further live testing until the bot token, webhook secret and database are privately confirmed isolated. Anime and TV-series reminders remain postponed.

### Main-branch divergence review (2026-12-31)

- Compared `main` with `feature/v3-series-anime`: GitHub reports the branches as **diverged**, with the feature branch 300 commits ahead and 1 commit behind at this checkpoint. The current `main` head is `501377841efecb720bebf2ff535080f111ad8c0e`; the feature branch contains the V3 work and remains separate.
- The one main-only commit adds `.github/workflows/telegram-delivery-test.yml`. The feature branch also adds a workflow at that path, but its implementation differs: feature checks out the repository and runs the tested `telegram_delivery_test.py`; main embeds a separate inline urllib implementation. This same-path divergence needs deliberate reconciliation before any future PR or branch synchronization.
- No merge, rebase, cherry-pick from main, force push, PR creation, deployment, or production action was performed. The feature branch remains isolated until the user explicitly authorizes a merge/release step.


### Follow-up: movie navigation and menu layout (2026-12-31)

- Reworked the Discover Movies menu into four rows of two buttons (Popular, Top Rated, Upcoming, Now Playing, Genre, Release Year, Runtime, Surprise Me), with Home kept as a separate navigation row.
- Reworked My Lists into a four-by-two grid. Movies now opens the movie-specific group picker; Series & Anime opens the V3 series/anime group picker, keeping the two content paths separate. Series, Anime, Favourites and Watched History remain directly accessible.
- Added an explicit Back button to the movie group picker and a Back to groups button on each movie watchlist page.
- Code commit: `dd14d9df358bcf91ab670d05b56e4735b4c63864`.
- **Verification:** GitHub Actions run [52849813033](https://github.com/MrDictator02/Movie-Watchlist-Bot/actions/runs/52849813033) completed its compile and unit/PostgreSQL integration test steps successfully. The log reports **103 tests, OK**.
- **Scope:** feature branch only. No merge, deployment, production change, database operation, Telegram message, or reminder scheduling work was performed. The Render test-service isolation gate remains unresolved.

### Follow-up: separate group scopes and watchlist UX (2026-12-31)

- **Implemented on the V3 feature branch.** CI run 52854275798 passed compile plus all 104 unit/PostgreSQL integration tests after the database, handler and regression-test changes. Subsequent command-hint text changes are under a fresh CI run.
- Added a group_type scope (movie or shows) to user groups and a one-time migration marker. On first migration, legacy group names are copied into the Series & Anime scope and existing tracked shows are remapped to those show-group IDs. Movie rows keep their original group IDs. Future groups are created only in the selected section.
- Group listing, lookup, creation, rename, deletion, movie add, show add and show move now validate the matching group scope. Deleting a movie group moves only movies to Movies → General; deleting a Series & Anime group moves only tracked shows to Series & Anime → General. General cannot be renamed or deleted.
- New command syntax:
  - /newgroup Tollywood or /newgroup shows K-Drama
  - /renamegroup movies Old Name | New Name or /renamegroup shows Old Name | New Name
  - /deletegroup Tollywood or /deletegroup shows K-Drama
- Added inline move actions for movies and Series & Anime titles. Each move validates that the destination belongs to the same section and user.
- Added Continue Watching for series/anime marked watching, with episode progress and a Continue action.
- Movie duplicate detection already existed at the database uniqueness layer; the add flow now gives a clearer duplicate warning and an Open Existing Group shortcut.
- Failed movie, series and anime searches now retain the query and offer a Retry button. Retry remains user-triggered and does not schedule background work.
- Settings notification preferences remain pending a precise notification scope. Existing reminder code/settings are legacy; anime and TV-series reminder scheduling remains postponed and was not activated or expanded here.
- No merge, production deployment, production database operation, or Telegram message was performed for these changes.

### Final-scope safety review — 2026-12-31

- **Verified current branch head before review:** `b47300a7423ae4f502137e1cd1d627f7cf7fbd0c` on `feature/v3-series-anime`.
- **Group separation:** movie groups and Series & Anime groups use distinct `group_type` scopes. The one-time split migration copies legacy group names to the show scope and remaps tracked shows; group CRUD, item moves and delete-to-General operations are scope-checked. The current CI run after the All Items picker change passed 104 tests.
- **Continue Watching, duplicate handling and search retries:** present on the active branch. CI covers the current combined code; this review did not independently exercise live Telegram interactions or external providers.
- **Safety issue found:** Settings still exposed an Anime episode reminder ON/OFF control even though anime and TV-series reminders are postponed. A stale Telegram button could also invoke the old callback. The Settings screen is being made informational-only, and the legacy callback is being made non-operative. Legacy database/worker structures are retained without being activated or deleted.
- **Notification preferences:** deferred. The only existing notification preference is the postponed episode-reminder toggle; no separate approved notification types or desired behaviour have been specified. Do not invent a new notification system or activate reminders. Reopen only after the user defines which non-reminder notifications are wanted.
- **Provider permission:** the user reports receiving AniList approval and Simkl approval; exact written scope/conditions still need review. Live end-to-end Telegram tests and production-like database migration rehearsal remain release gates. Render test-service isolation must be re-verified from private configuration before any future test deployment; do not expose credentials in chat.
- **Production boundary:** no merge, PR creation, deployment, production settings/secret/database change, or Telegram message is authorized by this review.


## V3 full-scope review and handover — 2026-12-31

### Verified code state

- **Branch:** `feature/v3-series-anime`
- **Reviewed code commit:** `f590b55f9a1388f595c8664da3944250aec76222`
- **CI:** [GitHub Actions run 52856836424](https://github.com/MrDictator02/Movie-Watchlist-Bot/actions/runs/52856836424) completed successfully. It compiled all Python modules and ran **111 unit and PostgreSQL integration tests**; log result: `Ran 111 tests`, `OK`.
- No merge, pull request, deployment, production setting/secret/database change, or Telegram message was performed.

### Additional bugs and gaps found and fixed

1. **Postponed reminders were still exposed in Settings.** Removed the old Anime reminder ON/OFF control. A stale callback from an old Telegram message now displays that reminders are postponed and cannot change the stored preference. Legacy reminder tables/worker code remain untouched and are not started by the bot's main application.
2. **Group-specific My Lists filters could cross group scopes.** A movie group page previously offered Series/Anime filters with the movie group's ID (and vice versa). Group pages now validate the group against its actual scope and show only compatible filters. Added regression tests for movie groups, show groups, and stale group IDs.
3. **Series group not-found help pointed to the movie-only `/groups` command.** It now directs users to My Lists → Series & Anime.
4. **README command documentation overstated `/library`.** It is a backward-compatible alias for `/shows`, not the combined Movies + Series + Anime library. The README now describes that accurately and lists `/shows`.
5. **Movie callback numeric parsing used unbounded direct integer conversion in several actions.** Replaced those conversions with ASCII-decimal and range-checked parsing for movie IDs, group IDs, page offsets, result indexes, year, genre and runtime values. Added regression tests.

### Active feature status

- Movie and Series & Anime group scopes: implemented and migration-tested.
- Group create, rename, delete-to-section-General, and move operations: implemented and scope-checked.
- My Lists group filter navigation: fixed and regression-tested.
- Continue Watching: implemented for shows marked Watching.
- Duplicate movie detection: implemented with an Open Existing Group shortcut.
- Movie/series/anime search retry: implemented as user-triggered retries.
- Compact movie search/detail UI and 4×2 Discover/My Lists navigation: implemented.
- Notification preferences: **deferred**. The only existing notification toggle was the postponed episode-reminder control. A separate notification scope has not been defined; do not invent or activate notifications.

### Remaining release blockers / exact next actions

1. **AniList authorization — external blocker.** Obtain and review written authorization for this bot's anime tracker use, or choose a provider whose terms clearly allow the intended use. Do not represent the current AniList integration as release-cleared until this is resolved.
2. **Live Telegram smoke test — user-controlled credential/action.** Configure the dedicated test bot token and private chat ID as GitHub Actions secrets, then manually run the existing Telegram delivery workflow. Never paste tokens into chat. The workflow sends one fixed test message only.
3. **Render test-service isolation — private operational verification.** The user previously confirmed that the test bot token, webhook secret and PostgreSQL database are separate. Their values were not read or exposed in this review. Before any further test deployment, privately re-check those three values and confirm the test service's deployed commit; do not modify production.
4. **Database backup/restore rehearsal — external operational blocker.** Rehearse the documented migration and restore procedure against a disposable PostgreSQL database. No production migration, backup, or restore is authorized.
5. **Merge readiness — approval required.** The feature branch is still diverged from `main` (364 commits ahead, 1 behind at the 2026-12-31 latest comparison), with no open PR. The two branches contain different implementations of `.github/workflows/telegram-delivery-test.yml`. Reconcile that same-path workflow difference and review the one main-only commit before proposing a PR. Do not merge or update main without explicit approval.
6. **Notification preferences — product decision required.** If reopened, specify which non-reminder notifications should exist and their default state. Anime and TV-series reminders remain postponed.
7. **Render monitoring workspace — completed.** User confirmed `MrDictator's Workspace`. Read-only inspection of `movie-watchlist-v3-test` completed; production service was not touched. The test service is live on older commit `41f1a177`, auto-deploy is off, and the latest log window had no new errors.

### Release-readiness decision

**Not ready for production release.** The branch is substantially implemented and its latest CI is green, but provider authorization, live Telegram validation, private Render isolation confirmation, and a disposable backup/restore rehearsal remain open. Production must remain on `main`; no deployment or merge is implied by this tracker.


### Render log follow-up — callback message editing (2026-12-31)

- Read-only Render log review surfaced Telegram's "there is no text in the message to edit" failure on the older deployed build.
- The current feature branch already had a shared `_edit_text_or_caption` helper, but the top-level Home/Settings callback branches still used Telegram's text-only `query.edit_message_text` shortcut.
- Routed those callback edits through the helper so photo-backed messages update their caption and text-backed messages update their text.
- Added a regression test exercising Settings from a photo message, alongside the existing settings safety coverage.
- Branch-only change; no deployment, Telegram message, production change, merge, or reminder scheduling was performed.


### Render workspace audit — 2026-12-31

- User confirmed the Render workspace `MrDictator's Workspace`; read-only access was used.
- Inspected the V3 test service `movie-watchlist-v3-test`, recent deployment metadata, logs and available metrics. Service was live, auto-deploy was off, and the currently deployed build was older than the latest feature branch.
- Historical logs included Telegram's "there is no text in the message to edit" failure. The feature branch's Home/Settings callback edits have now been routed through the existing text-or-caption helper, with a photo-message regression test.
- No Render setting, environment variable, deployment, Telegram credential, production service, or production resource was changed. The new branch commit is not deployed.
- The user had previously confirmed privately that the test bot token, webhook secret and PostgreSQL database are separate; no secret values were read. Reconfirm isolation before any future test deployment.


### Branch divergence refresh — 2026-12-31

- Latest GitHub comparison at the 2026-12-31 reconciliation audit: `main` is 1 commit ahead of the feature branch and `feature/v3-series-anime` is 344 commits ahead; status remains diverged.
- The same-path workflow difference is confirmed: `main` embeds an inline urllib Telegram sender, while the feature branch checks out the repository and runs the separately tested `telegram_delivery_test.py`. Keep the feature implementation unless a future deliberate reconciliation chooses otherwise; do not merge or synchronize branches without approval.
- The callback photo/text fix and regression test are committed on the feature branch. CI run 52892752205 passed all 111 tests. The later workflow-permissions commit `06ca692e3247a8d464ed00395df14d3994fcc5a0` also passed GitHub Actions run [52895076690](https://github.com/MrDictator02/Movie-Watchlist-Bot/actions/runs/52895076690), including compilation and the unit/PostgreSQL integration test step. No status checks were separately published, but the workflow run and job both concluded successfully.


### CI permission hardening and database/callback audit — 2026-12-31

- Added explicit `permissions: contents: read` to `.github/workflows/ci.yml` so the CI job's GitHub token is not granted unnecessary write access. Commit: `06ca692e3247a8d464ed00395df14d3994fcc5a0`.
- **Verified CI:** GitHub Actions run [52895076690](https://github.com/MrDictator02/Movie-Watchlist-Bot/actions/runs/52895076690) completed with conclusion `success`. Its compile job and all listed steps, including the unit and PostgreSQL integration test step, completed successfully.
- **Database migration review:** `database.py` performs schema creation, group-scope splitting, legacy data backfills, constraints and indexes through the same psycopg connection context. The migration safety suite creates a unique disposable schema per test and covers fresh install, V2 data preservation, idempotency, cross-user foreign-key isolation and rollback after a forced failure. No production database was accessed.
- **Callback review:** both callback routers reject oversized callback payloads before dispatch. V3 search callbacks check session ownership; selected actions use the callback sender's Telegram user ID for database operations. Numeric callback values are bounded and validated. Existing tests cover the UTF-8 byte limit, malformed numeric values, and stale Settings callback behavior.
- **No new code defect was established by this read-only pass.** The review did not execute a live Telegram interaction or a Render deployment. Continue with deeper race-condition and database-operation checks in the next pass.
- No merge, PR, deployment, production setting/secret/database change, or Telegram message was performed.


### Legacy group-scope migration regression test — 2026-12-31

- Added a PostgreSQL regression test to `tests/test_postgres_migrations.py` that simulates a pre-split database containing a tracked show in a movie-scoped group, reruns initialization without the one-time split marker, and verifies the migration retains the movie group, creates a separate show group, and remaps the existing show.
- Commit: `a88523c4ab768f22eb5b008dcf48ac6e8f4b397f`.
- **Verified CI:** GitHub Actions run [52896230135](https://github.com/MrDictator02/Movie-Watchlist-Bot/actions/runs/52896230135) completed successfully. Compilation passed and all 113 unit/PostgreSQL integration tests passed.
- No production database or deployment was accessed.


### V3 search-session token collision guard — 2026-12-31

- Code review found that V3 search-session tokens were generated randomly but not checked against currently active tokens before storing. A collision, however unlikely, could overwrite another active search session.
- Updated token generation to retry when the generated token is empty or already active, and added a regression test that forces a collision before returning a unique token.
- Code commit: `7fe62264113424e6b7396a5337e15328f5c1b585`.
- Test commit: `5be385f1c72e16add1d19f981f510018a1c20822`.
- CI run [52897214054](https://github.com/MrDictator02/Movie-Watchlist-Bot/actions/runs/52897214054) exposed a test-fixture mistake: the generated token is truncated to eight characters, while the fixture used the untruncated string as the occupied key. The implementation behaved correctly; the fixture was corrected to use the actual eight-character token in commit `549fad1f4c4da111ed6e63381f691d5dbcf91960`. **Verified:** CI run [52897341432](https://github.com/MrDictator02/Movie-Watchlist-Bot/actions/runs/52897341432) passed compilation and all 114 unit/PostgreSQL integration tests.
- No production or live Telegram changes were made.


### Latest branch divergence check — 2026-12-31

- GitHub comparison reports `feature/v3-series-anime` is **357 commits ahead and 1 commit behind** `main`; status remains `diverged`.
- The one main-only commit remains `501377841efecb720bebf2ff535080f111ad8c0e`. No merge base or branch history was changed.
- This is a read-only comparison. No PR, merge, rebase, cherry-pick, force-push or production change was performed.


### Search-session collision guard verification — 2026-12-31

- Corrected collision-test fixture commit: `549fad1f4c4da111ed6e63381f691d5dbcf91960`.
- GitHub Actions run [52897341432](https://github.com/MrDictator02/Movie-Watchlist-Bot/actions/runs/52897341432) completed successfully. Compilation passed and all **114 tests passed**, including the forced active-token collision regression test.
- Updated README release guidance to point to the active release gates and explicitly state that postponed episode reminders are not an active release requirement (commit `25a6c57c2c20a5d199007faccc76db16a752b586`).
- Updated the tracker with the latest read-only branch comparison: 357 commits ahead, 1 behind (commit `eb58d373b09c7607d9a2e6d6374967c4000be9a4`).
- Both GitHub Actions workflows now use Node 24-compatible action releases; the CI runs for both workflow commits completed successfully without the prior Node 20 deprecation warning.


### GitHub Actions immutable dependency pins — 2026-12-31

- Replaced movable release tags in both workflows with verified full commit SHAs:
  - `actions/checkout`: `3d3c42e5aac5ba805825da76410c181273ba90b1` (release `v7.0.1`).
  - `actions/setup-python`: `6d4fd22b20465ccc0f7354476588e8df7c9ca0e0` (release `v7.1.0`).
- Updated `.github/workflows/ci.yml` in commit `d6637d90bf198bd30503ff95571da99a8de563f2` and `.github/workflows/telegram-delivery-test.yml` in commit `78e3be6c9b198fc76a40721b78a77d2c851b07f1`.
- **Verified CI:** GitHub Actions run [52897479033](https://github.com/MrDictator02/Movie-Watchlist-Bot/actions/runs/52897479033) completed successfully after the CI workflow was pinned. Compilation and all 114 unit/PostgreSQL integration tests passed, with no Node 20 deprecation warning. The separate manual Telegram delivery workflow remains untriggered because it sends a real message; its pinned file contents were verified, but no Telegram message was sent.
- The Telegram delivery workflow remains manual-only; no test message was sent.


### Branch status refresh after CI hardening — 2026-12-31

- Latest GitHub compare: feature branch **362 ahead, 1 behind** main; status `diverged`.
- Main head remains `501377841efecb720bebf2ff535080f111ad8c0e`; merge base remains `0589f52ed6a542eaba30c4e48bf49bb164fa27b3`.
- GitHub currently reports no open pull requests.
- No branch history or production state was changed.


### Immutable action pin verification — 2026-12-31

- GitHub Actions run [52897479033](https://github.com/MrDictator02/Movie-Watchlist-Bot/actions/runs/52897479033) passed with the immutable `actions/checkout` and `actions/setup-python` pins in the CI workflow.
- Compile step passed; all **114 tests** passed. No Node 20 deprecation warning appeared.
- The separate Telegram delivery workflow's immutable pins were checked in the repository, but that workflow was not triggered because it sends a real Telegram message to the configured private chat. Live delivery remains user-controlled.


### Final branch comparison for this work session — 2026-12-31

- Latest comparison: feature branch is **364 commits ahead and 1 commit behind** `main`; branches remain diverged.
- No open pull requests were found.
- No PR, merge, rebase, cherry-pick, force-push, deployment, production setting change or production database operation was performed.


### Telegram library UI polish — 2026-12-31

- **Implemented on V3 branch:** Movie watchlist rows now use compact watched-status icons and shorter action labels; empty groups provide a direct /search instruction. Existing tap-target layout, pagination and callbacks are preserved.
- **Implemented on V3 branch:** Series & Anime library rows no longer expose internal database IDs; episode progress is shortened to compact watched/total eps text (or watched eps when the total is unknown), and the move action uses a shorter label. Existing ownership checks, group routing, filters and callbacks are unchanged.
- Added screen regression coverage for the movie watchlist and Series & Anime library row presentation and actions.
- **Verification:** GitHub Actions Python CI run [52905702246](https://github.com/MrDictator02/Movie-Watchlist-Bot/actions/runs/52905702246) completed successfully; compilation passed and all 119 tests passed.
- No merge, deployment, production configuration change, or reminder scheduling change was made.


### Private Telegram delivery test hardening — 2026-12-31

- Reviewed the feature-branch manual-only delivery workflow and its one-message script. It uses read-only repository permissions, immutable action pins, a three-minute job timeout, and does not connect to the database.
- Hardened the script to reject zero, negative, and boolean chat IDs before creating a Telegram client; the configured destination must be a positive private-chat ID.
- Added offline regression tests confirming invalid IDs cause no Telegram network calls. Existing tests verify that group destinations are rejected before sending and that a valid private destination receives exactly one fixed test message.
- **Verification:** GitHub Actions Python CI run [52905915548](https://github.com/MrDictator02/Movie-Watchlist-Bot/actions/runs/52905915548) completed successfully; compilation passed and all 120 tests passed.
- No live Telegram message was sent from the feature branch. The previously verified one-message delivery remains the separate main-branch test. No production action was taken.


### Clean movie-card action layout — 2026-12-31

- Applied the approved clean UI direction to the V3 movie card: Add to Watchlist remains the primary full-width action; Favourite and Like share a row; Dislike and Home share a row. This reduces the action keyboard from five stacked rows to three without changing callback payloads or behavior.
- Updated the movie-card UI regression test to assert the compact three-row layout and button order.
- Branch-only implementation on `feature/v3-series-anime`; CI verification is pending. No deployment, merge, production change, or reminder scheduling change was made.


### Descriptive Telegram menu copy — 2026-12-31

- Expanded the /start and Home screens with a clear title, short product description, and one-line explanations for each of the six main sections.
- Added concise guidance to My Lists, Search, Discover, and Settings so users understand what each option does before tapping. Preserved existing callback data, button arrangement, and postponed reminder behavior.
- Added regression tests for the home keyboard's existing 3×2 layout and the new menu descriptions.
- **Verification:** GitHub Actions Python CI is running for the menu changes; final result to be checked before the test service is redeployed.
- No merge, production deployment, or production configuration change was made.

## 2026-12-31 — My Library categories refined
- Removed the All Titles shortcut from the My Library landing menu.
- Added distinct Movies, Series and Anime entries; movie group browsing remains scoped to movie groups.
- Kept Favourites and History as secondary shortcuts.
### V3 implementation reconciliation — 2026-12-31

- Movie watchlists now use one editable, paginated message with up to five selectable movie titles; selecting a title opens its action screen. Movie group creation, Manage Movie Groups, rename and confirmed delete are exposed in the UI. Deletion removes entries from the selected group only; other groups, Favourites and History remain unchanged.
- Series and Anime have separate group pickers, create/manage/rename/delete flows, with protected General groups. Legacy shared groups are split by content type in the idempotent database migration.
- Series and Anime progress is season-level only. The UI no longer exposes individual episode controls or the /episode command. Seasons are paginated five at a time and toggled as a whole. TMDb season/episode totals are refreshed without changing watched progress. AniList currently provides no dependable season boundaries; Anime is shown as one provider-defined season rather than inventing splits.
- Settings now contains Notifications, Watchlist Preferences, About & Help and Home. Movie Reminders and General Bot Updates are stored as independent preferences. Their delivery services are not active yet. TV-series and Anime reminders remain postponed; legacy reminder-worker code is not approved for activation.
- README and About & Help now point to the current V3 usage guide and describe the season-only model and category-specific group behavior.
- **Verification:** GitHub Actions run [52937675100](https://github.com/MrDictator02/Movie-Watchlist-Bot/actions/runs/52937675100) completed successfully. Python compilation passed and all **142 unit and PostgreSQL integration tests** passed.
- No merge, PR, deployment, Render setting/secret change, production database change, or Telegram message was performed. The feature branch remains separate from main.


### Series and Anime removal completion — 2026-12-31

- Added a Remove action to Series and Anime library entries alongside View Seasons, with Status and Move retained as separate actions.
- Added separate Series and Anime confirmation and success screens. Confirmation names the title and group and requires an explicit Yes, Remove action; Cancel returns to the same category/group list without changing data.
- The confirmation re-checks item ownership, category, and group membership before deleting, so a stale confirmation cannot remove a title after it has moved.
- Successful removal displays the matching Back to Series Watchlist or Back to Anime Watchlist action and Home. Watched-season history is stored separately and remains available after the active library entry is removed.


### Autonomous maintenance continuation — 2026-12-31

- Fixed a PostgreSQL fallback-path defect in `delete_group()`: when the category's General group is missing, recreate it with `ON CONFLICT DO NOTHING`, then lock/read the concurrently-created row. The previous targetless `ON CONFLICT DO UPDATE` statement was invalid PostgreSQL syntax.
- Added a PostgreSQL integration regression test that removes an empty General group, deletes a populated custom group, and verifies the item is preserved in a recreated General group.
- Updated Series/Anime library refreshes to reuse the application's shared aiohttp session for AniList and TMDb detail lookups. All command and callback navigation paths now pass the shared session; existing callers/tests may omit it.
- **Verification:** GitHub Actions Python CI run [52990757614](https://github.com/MrDictator02/Movie-Watchlist-Bot/actions/runs/52990757614) passed. Python compilation and the unit/PostgreSQL integration test step both succeeded.
- **Test isolation:** the user confirmed the test Telegram bot token, webhook secret and database URL are each separate from production. The three-setting isolation gate is cleared for test-environment work. See the latest Render audit, `docs/RENDER_READ_ONLY_AUDIT_2026-12-31.md`, for the confirmation and remaining safeguards. No production action is authorized.
- Provider permission status remains unchanged: AniList approval is not established; Tenrai's upstream catalogue rights remain unresolved. No provider-policy blocker was marked complete.
- No production deployment, production setting/secret change, destructive database action, live Telegram message, merge or rebase was performed.

### Provider approval and search reliability update — 2026-12-31

- The user reports that approval has now been received from **AniList and Simkl**. This records the user's confirmation; the actual approval wording, scope and any conditions have not yet been reviewed, so no broader permission scope is inferred.
- AniList remains the anime search and identity provider through `anilist.py`.
- Simkl episode-history fallback is already implemented in `anime_episode_sources.py`; it is used only when `SIMKL_CLIENT_ID` is configured, and only explicitly aired regular episodes are counted. AniList's own episode totals remain preferred. Tenrai remains the no-key fallback when Simkl is unavailable.
- Series/Anime provider pagination now fetches additional AniList/TMDb pages when local results are exhausted. Regression tests cover both providers and assert the initial and subsequent page calls.
- TMDb's required non-endorsement notice is now shown in About & Help. The official TMDb FAQ also requires an approved TMDb logo in the About/Credits section; the logo portion remains open and must use an official approved asset. Source: https://developer.themoviedb.org/docs/faq
- **Verified CI:** latest feature-branch run [52993877835](https://github.com/MrDictator02/Movie-Watchlist-Bot/actions/runs/52993877835) completed successfully for commit `fca708b6e82623728bd733393c7084cc812c53e9`.
- The next safe work is to review the provider approval conditions when supplied, finish official TMDb logo attribution, and continue the non-destructive provider reliability audit. No production deployment or database operation was performed.

### Autonomous follow-up — 2026-12-31

- Bounded the process-local Simkl/Tenrai episode metadata cache to 2,048 entries using least-recently-used eviction. The six-hour TTL and negative-result caching remain unchanged. This prevents a long-running bot process from accumulating an unbounded number of title IDs.
- Added regression coverage for cache capacity and LRU eviction. **CI passed:** [run 52994993815](https://github.com/MrDictator02/Movie-Watchlist-Bot/actions/runs/52994993815) (test commit `be73c98`); implementation compile also passed in [run 52994978075](https://github.com/MrDictator02/Movie-Watchlist-Bot/actions/runs/52994978075).
- Fixed literal backslash-n sequences in the About screen so Help and TMDb attribution paragraphs render with actual line breaks. Added a direct link to TMDb's official logo/attribution guidance. **CI passed:** [run 52995119907](https://github.com/MrDictator02/Movie-Watchlist-Bot/actions/runs/52995119907) (test commit `617a00c`); implementation compile passed in [run 52995110238](https://github.com/MrDictator02/Movie-Watchlist-Bot/actions/runs/52995110238).
- TMDb's current official FAQ requires both the exact non-endorsement notice and an approved TMDb logo in the application's About/Credits section. The notice is present and the official logo-guidance link is now exposed, but the logo itself is **not yet embedded**. The official logo page/asset could not be retrieved through the available read/download path; no logo was redrawn or substituted. Source: https://developer.themoviedb.org/docs/faq
- The user reports receiving AniList and Simkl approval. Exact approval messages/conditions have not yet been reviewed; the project records the user's report without inferring additional rights.
- No production deployment, test deployment, database mutation or Telegram delivery test was performed.


### Series and Anime group creation regression coverage — 2026-12-31

- Added `tests/test_category_group_create.py` to cover the Series and Anime create-group-and-add-selected-title flows, including the correct TMDb/AniList provider IDs and metadata, success navigation, and the separate group-only creation path.
- Added failure-path coverage confirming a newly created category group is cleaned up when adding its selected title fails. Existing groups are not deleted by this rollback path.
- Added coverage for adding Series/Anime titles to an existing selected group and checking the success destination.
- **Verified CI:** GitHub Actions run [52995795962](https://github.com/MrDictator02/Movie-Watchlist-Bot/actions/runs/52995795962) completed successfully for commit `f22031ccd6ee23a864ebbcae5d73a31c3d23577b`. Python compilation passed and all **175 tests** passed, including the new category group-flow cases and PostgreSQL integration tests.
- No application behavior was changed in this task. No deployment, merge, production configuration change, database mutation, or Telegram message was performed.


### Series and Anime group-management pagination — 2026-12-31

- Added five-group pages to Manage Series Groups and Manage Anime Groups. Each page retains the title count for every group, shows its page number, and provides Previous/Next navigation as applicable.
- Existing group action callbacks, category scoping, protected General behavior, and Back/Home navigation are preserved.
- Added regression tests for first-page next navigation, second-page previous navigation, displayed group counts, and page boundaries.
- **Verified CI:** GitHub Actions run [52998534407](https://github.com/MrDictator02/Movie-Watchlist-Bot/actions/runs/52998534407) completed successfully. Python compilation passed and all **177 unit and PostgreSQL integration tests** passed.
- Backup/restore rehearsal remains blocked pending a disposable third database. The connected Render workspace contains no Render-managed Postgres instances; the two bot services' database URLs may point to an external provider. No database URL values were read and no database or service was changed.
- No deployment, merge, production configuration change, database mutation, or Telegram message was performed.


### Series and Anime search input validation — 2026-12-31

- The Telegram Series/Anime command handler now rejects search strings longer than the providers' shared 100-character limit before allocating a search session or making provider calls. The user receives a clear validation message and Home navigation instead of a misleading temporary-provider-outage message.
- Added regression coverage for both Series and Anime, asserting overlong input is rejected before either provider is called and no session is created.
- **Verified CI:** GitHub Actions run [53000166322](https://github.com/MrDictator02/Movie-Watchlist-Bot/actions/runs/53000166322) completed successfully. Python compilation passed and all **178 unit and PostgreSQL integration tests** passed.
- No deployment, merge, database mutation, production configuration change, or Telegram message was performed.


## 2027-01-01 — Anime search result presentation cleanup
- Simplified Anime search results to show only title, year (when available), and a readable episode count.
- Removed provider implementation explanations, tracking-bucket notation, and raw episode-source URLs from the user-facing search screen. Provider/source details remain internal.
- Ongoing aired counts retain the `~` prefix; unknown counts are shown as `episode count unavailable`.
- Added a regression test for exact/approximate/unknown labels and absence of provider jargon/URLs.
- Corrected season-page regression assertions to inspect the season button labels (where episode counts are rendered), rather than message body text.
- Commits: `93370635` (UI), `a6509828` (tests).
- Test service deployment remains pending CI verification; production was not touched.


## 2027-01-01 — Anime results cleanup and test deployment verification
- Fixed three CI test failures caused by two season-button assertions omitting the checkbox prefix and one legacy search test expecting the removed technical label. The assertions now validate the readable title/year/episode-count output and absence of provider jargon.
- **Verified CI:** [run 53109790875](https://github.com/MrDictator02/Movie-Watchlist-Bot/actions/runs/53109790875) passed Python compilation and all **181 tests**, including PostgreSQL integration tests.
- Deployed commit `24fd4f0972f45785d904dff263da3f7b66adf52f` to Render service `movie-watchlist-v3-test` (deploy `dep-dcrlok0m7kps739qcdng`); Render reports status **live**.
- Startup logs confirm the idempotent DB migration ran, the webhook server started, the TMDb session initialized, and the Telegram application started.
- Runtime interactive verification of the updated Telegram Anime search/One Piece Season screen remains pending a real Telegram interaction; no Telegram message was sent as part of deployment verification.
- Production service was not modified or deployed.


## 2027-01-01 — Anime episode-source fallback regression coverage
- Added direct regression tests proving that missing ongoing AniList totals use Simkl's verified aired-episode count first, and fall back to Tenrai episode history when Simkl has no result.
- The tests assert that the approximate aired count is kept separate from a final episode total and that Simkl's source link remains metadata rather than search-result UI.
- **Verified CI:** [run 53110040328](https://github.com/MrDictator02/Movie-Watchlist-Bot/actions/runs/53110040328) passed Python compilation and all **183 tests**, including PostgreSQL integration tests.
- The deployed test-service code is unchanged by this test-only commit; the live deployment remains commit `24fd4f0972f45785d904dff263da3f7b66adf52f`.


## 2027-01-01 — Series search result presentation cleanup
- Simplified Series search results to show only title, year (when available), and a readable episode count, matching the compact Anime search style.
- Removed technical season/episode abbreviations and the S/E legend from the search message; season metadata remains available on the selected title's details and season screens.
- Added regression assertions for the concise label and absence of the technical legend.
- Production was not modified. Test deployment will follow CI verification.


## 2027-01-01 — Library and Continue Watching message cleanup
- Replaced the technical AniList season-boundary explanation in the Anime library with a short user-facing explanation of combined season progress; retained a concise S/E legend for the existing compact count labels.
- Simplified Continue Watching to one selectable title/progress button per item. Removed repeated episode totals, group names, and duplicate “View Seasons” labels; selecting the title still opens its season page.
- Added regression coverage for the concise selectable rows and updated the Anime library copy assertions.
- Test deployment and production deployment are pending CI; production remains untouched.


## 2027-01-01 — Cross-screen message and layout consistency pass
- Movie watchlist entries now show watched status inside each selectable title button, removing duplicate title/status text while preserving the approved one-message, paginated selection flow and the existing management screen.
- Movie, Series and Anime searches now use provider-neutral loading and failure messages; user-facing errors no longer mention API keys or provider internals.
- Series and Anime search labels remain concise: title, year when known, and episode count/status.
- Continue Watching now uses one selectable title/progress row per show; title selection still opens the season progress screen.
- Series/Anime group pickers show group title counts and no longer repeat command-line management hints when inline actions are available.
- Anime library and season screens explain the single-season progress model in plain language.
- Movie and Series detail cards use a consistent generic rating label; Series synopsis is capped at 360 characters. Anime detail cards hide episode-source names/raw URLs and cap synopsis at 360 characters while retaining approximate aired counts.
- Watched History uses the readable “N seasons watched” phrasing.
- Regression tests cover selectable status labels, neutral search errors, compact detail cards, provider-detail suppression, concise group picker copy, and Continue Watching navigation.
- **Verified CI:** [run 53116529057](https://github.com/MrDictator02/Movie-Watchlist-Bot/actions/runs/53116529057) passed Python compilation and all **187 tests**, including PostgreSQL integration tests.
- Test-service deployment is pending final tracker commit and deployment verification. Production remains untouched.


## 2027-01-01 — Unified watchlist layout pass
- Movies, Series, Anime and Favourites now use consistent concise list headers with item counts and page position.
- Movie watchlist rows put the title/year first and watched status last; removed the repeated instruction line while preserving the selectable one-message list and existing movie management actions.
- Series rows now show readable status, watched-season progress, and episode totals rather than compact provider-style season/episode notation.
- Anime rows now show readable status and exact/approximate episode totals without the confusing single-tracking-season marker or separate technical legend.
- Continue Watching uses a consistent count/page header and explicit seasons-watched wording.
- Favourites no longer repeat each title in both message text and its selectable button.
- Existing callbacks, group selection, pagination, season-level tracking, and category separation remain intact.
- **Verified CI:** [run 53117697093](https://github.com/MrDictator02/Movie-Watchlist-Bot/actions/runs/53117697093) passed Python compilation and all **188 tests**, including PostgreSQL integration tests.
- Test-service deployment pending; production remains untouched.


## 2027-01-01 — Test bot identity and watchlist interaction correction
- Render startup now logs the verified Telegram bot username and numeric bot ID after getMe; no token or secret is logged.
- Verified test service movie-watchlist-v3-test runs as @Movie_Watchlist1_Bot. Use https://t.me/Movie_Watchlist1_Bot for test interactions; the previously shared test-bot link was incorrect.
- V3 Movie library rows now open the existing Movie management screen via the established wi callback, preserving Watched/Unwatch, Remove, Move, and Back actions rather than using a legacy direct toggle.
- Added regression coverage for the V3 Movie row callback.
- Verified CI: run 53118793349 passed compilation and all tests on commit a6cc2953667420872387769391281f5ad2f3d6ab.
- Verified test deployment: Render deploy dep-dcrn238m7kps739uroq0 is live on commit a6cc2953667420872387769391281f5ad2f3d6ab. Startup logs confirm getMe returned @Movie_Watchlist1_Bot (ID 9139060641), the webhook server started, and the application started.
- Actual private-chat interactions remain unverified; user-visible screenshots/messages are needed to verify the final Telegram UI. Production remains suspended and untouched.
