"""PostgreSQL persistence for the Movie Watchlist Telegram bot."""

from __future__ import annotations

import os
from datetime import datetime, timezone

import psycopg
from psycopg_pool import ConnectionPool


_connection_pool: ConnectionPool | None = None


def get_connection():
    """Return a connection context manager, reusing a small pool when available."""
    database_url = os.getenv("DATABASE_URL")
    if not database_url:
        raise RuntimeError("Missing DATABASE_URL environment variable.")
    if _connection_pool is not None:
        return _connection_pool.connection()
    return psycopg.connect(database_url, connect_timeout=10)


def close_pool() -> None:
    """Close the shared PostgreSQL pool during application shutdown."""
    global _connection_pool
    if _connection_pool is not None:
        _connection_pool.close()
        _connection_pool = None


def init_db() -> None:
    """Create the group schema and migrate existing movies without deleting them.

    Every pre-existing watchlist row is assigned to that user's General group.
    The migration is idempotent and runs in one PostgreSQL transaction.
    """
    global _connection_pool
    database_url = os.getenv("DATABASE_URL")
    if not database_url:
        raise RuntimeError("Missing DATABASE_URL environment variable.")
    if _connection_pool is None:
        _connection_pool = ConnectionPool(
            conninfo=database_url,
            min_size=1,
            max_size=4,
            timeout=10,
            kwargs={"connect_timeout": 10},
            open=False,
        )
        _connection_pool.open(wait=True, timeout=10)

    with get_connection() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS watchlist (
                id BIGSERIAL PRIMARY KEY,
                user_id BIGINT NOT NULL,
                movie_id INTEGER NOT NULL,
                title TEXT NOT NULL,
                release_year INTEGER,
                poster_path TEXT,
                watched BOOLEAN NOT NULL DEFAULT FALSE,
                added_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
                UNIQUE (user_id, movie_id)
            )
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS watchlist_user_added_at_idx
            ON watchlist (user_id, added_at DESC)
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS watchlist_groups (
                id BIGSERIAL PRIMARY KEY,
                user_id BIGINT NOT NULL,
                name TEXT NOT NULL,
                group_type TEXT NOT NULL DEFAULT 'movie' CHECK (group_type IN ('movie', 'shows', 'series', 'anime')),
                created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
                CONSTRAINT watchlist_groups_name_length
                    CHECK (length(name) BETWEEN 1 AND 40)
            )
            """
        )
        conn.execute("""
            ALTER TABLE watchlist_groups ADD COLUMN IF NOT EXISTS group_type TEXT NOT NULL DEFAULT 'movie'
            CHECK (group_type IN ('movie', 'shows'))
        """)
        conn.execute("ALTER TABLE watchlist_groups DROP CONSTRAINT IF EXISTS watchlist_groups_group_type_check")
        conn.execute("""
            ALTER TABLE watchlist_groups
            ADD CONSTRAINT watchlist_groups_group_type_check
            CHECK (group_type IN ('movie', 'shows', 'series', 'anime'))
        """)
        conn.execute("DROP INDEX IF EXISTS watchlist_groups_user_lower_name_idx")
        conn.execute("""
            CREATE UNIQUE INDEX IF NOT EXISTS watchlist_groups_user_type_lower_name_idx
            ON watchlist_groups (user_id, group_type, LOWER(name))
        """)
        conn.execute(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS watchlist_groups_user_id_id_idx
            ON watchlist_groups (user_id, id)
            """
        )

        # V3 tables: series and anime use their own user-owned group scope.
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS tracked_shows (
                id BIGSERIAL PRIMARY KEY,
                user_id BIGINT NOT NULL,
                group_id BIGINT NOT NULL,
                provider TEXT NOT NULL CHECK (provider IN ('tmdb', 'anilist')),
                content_type TEXT NOT NULL CHECK (content_type IN ('series', 'anime')),
                external_id BIGINT NOT NULL CHECK (external_id > 0),
                title TEXT NOT NULL,
                release_year INTEGER,
                poster_path TEXT,
                status TEXT NOT NULL DEFAULT 'plan_to_watch'
                    CHECK (status IN ('plan_to_watch', 'watching', 'completed', 'on_hold', 'dropped')),
                total_episodes INTEGER CHECK (total_episodes IS NULL OR total_episodes >= 0),
                total_seasons INTEGER CHECK (total_seasons IS NULL OR total_seasons >= 0),
                airing_schedule_checked_at TIMESTAMPTZ,
                created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
                CONSTRAINT tracked_shows_provider_type_check CHECK (
                    (provider = 'tmdb' AND content_type = 'series')
                    OR (provider = 'anilist' AND content_type = 'anime')
                ),
                CONSTRAINT tracked_shows_user_provider_external_key
                    UNIQUE (user_id, provider, content_type, external_id),
                CONSTRAINT tracked_shows_user_id_id_key UNIQUE (user_id, id),
                CONSTRAINT tracked_shows_user_group_fkey
                    FOREIGN KEY (user_id, group_id)
                    REFERENCES watchlist_groups (user_id, id)
                    ON DELETE RESTRICT
            )
            """
        )
        conn.execute("""
            ALTER TABLE tracked_shows
            ADD COLUMN IF NOT EXISTS total_seasons INTEGER
            CHECK (total_seasons IS NULL OR total_seasons >= 0)
        """)
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS tracked_shows_user_group_created_idx
            ON tracked_shows (user_id, group_id, created_at DESC)
            """
        )

        # Copy the pre-split group catalogue exactly once. Existing show rows
        # are then remapped to their matching show-only group IDs. The migration
        # marker prevents future movie groups from leaking into the show section.
        conn.execute("""
            CREATE TABLE IF NOT EXISTS schema_migrations (
                version TEXT PRIMARY KEY,
                applied_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
        """)
        conn.execute("""
            WITH first_split AS (
                INSERT INTO schema_migrations (version)
                VALUES ('20261231_split_movie_show_groups')
                ON CONFLICT DO NOTHING
                RETURNING version
            )
            INSERT INTO watchlist_groups (user_id, name, group_type)
            SELECT old.user_id, old.name, 'shows'
            FROM watchlist_groups AS old
            CROSS JOIN first_split
            WHERE old.group_type = 'movie'
            ON CONFLICT DO NOTHING
        """)
        conn.execute("""
            UPDATE tracked_shows AS s SET group_id = new_group.id
            FROM watchlist_groups AS old_group
            JOIN watchlist_groups AS new_group
              ON new_group.user_id = old_group.user_id
             AND LOWER(new_group.name) = LOWER(old_group.name)
             AND new_group.group_type = 'shows'
            WHERE s.user_id = old_group.user_id
              AND s.group_id = old_group.id
              AND old_group.group_type = 'movie'
        """)
        # Split the legacy shared Series & Anime group catalogue into
        # independent category scopes. Keep the old groups as a migration
        # source until every tracked title has been remapped by content_type.
        conn.execute("""
            INSERT INTO watchlist_groups (user_id, name, group_type)
            SELECT user_id, name, 'series'
            FROM watchlist_groups
            WHERE group_type = 'shows'
            ON CONFLICT DO NOTHING
        """)
        conn.execute("""
            INSERT INTO watchlist_groups (user_id, name, group_type)
            SELECT user_id, name, 'anime'
            FROM watchlist_groups
            WHERE group_type = 'shows'
            ON CONFLICT DO NOTHING
        """)
        conn.execute("""
            UPDATE tracked_shows AS s
            SET group_id = category_group.id
            FROM watchlist_groups AS legacy_group
            JOIN watchlist_groups AS category_group
              ON category_group.user_id = legacy_group.user_id
             AND LOWER(category_group.name) = LOWER(legacy_group.name)
            WHERE s.user_id = legacy_group.user_id
              AND s.group_id = legacy_group.id
              AND legacy_group.group_type = 'shows'
              AND category_group.group_type = s.content_type
        """)
        conn.execute("""
            DELETE FROM watchlist_groups AS legacy_group
            WHERE legacy_group.group_type = 'shows'
              AND NOT EXISTS (
                  SELECT 1 FROM tracked_shows AS s
                  WHERE s.user_id = legacy_group.user_id
                    AND s.group_id = legacy_group.id
              )
        """)

        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS episode_progress (
                user_id BIGINT NOT NULL,
                tracked_show_id BIGINT NOT NULL,
                season_number INTEGER NOT NULL DEFAULT 0 CHECK (season_number >= 0),
                episode_number INTEGER NOT NULL CHECK (episode_number > 0),
                watched BOOLEAN NOT NULL DEFAULT TRUE,
                watched_at TIMESTAMPTZ,
                PRIMARY KEY (user_id, tracked_show_id, season_number, episode_number),
                CONSTRAINT episode_progress_show_owner_fkey
                    FOREIGN KEY (user_id, tracked_show_id)
                    REFERENCES tracked_shows (user_id, id)
                    ON DELETE CASCADE
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS season_progress (
                user_id BIGINT NOT NULL,
                tracked_show_id BIGINT NOT NULL,
                season_number INTEGER NOT NULL CHECK (season_number >= 0),
                watched BOOLEAN NOT NULL DEFAULT TRUE,
                watched_at TIMESTAMPTZ,
                PRIMARY KEY (user_id, tracked_show_id, season_number),
                CONSTRAINT season_progress_show_owner_fkey
                    FOREIGN KEY (user_id, tracked_show_id)
                    REFERENCES tracked_shows (user_id, id)
                    ON DELETE CASCADE
            )
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS season_progress_show_watched_idx
            ON season_progress (user_id, tracked_show_id, watched)
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS season_watch_history (
                user_id BIGINT NOT NULL,
                provider TEXT NOT NULL,
                content_type TEXT NOT NULL CHECK (content_type IN ('series', 'anime')),
                external_id BIGINT NOT NULL CHECK (external_id > 0),
                title TEXT NOT NULL,
                release_year INTEGER,
                poster_path TEXT,
                season_number INTEGER NOT NULL CHECK (season_number >= 0),
                watched_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (user_id, provider, content_type, external_id, season_number)
            )
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS season_watch_history_user_watched_idx
            ON season_watch_history (user_id, watched_at DESC)
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS episode_progress_show_watched_idx
            ON episode_progress (user_id, tracked_show_id, watched)
            """
        )

        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS movie_watch_history (
                user_id BIGINT NOT NULL,
                movie_id INTEGER NOT NULL,
                title TEXT NOT NULL,
                release_year INTEGER,
                poster_path TEXT,
                watched_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (user_id, movie_id)
            )
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS movie_watch_history_user_watched_idx
            ON movie_watch_history (user_id, watched_at DESC)
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS movie_preferences (
                user_id BIGINT NOT NULL,
                movie_id INTEGER NOT NULL,
                title TEXT NOT NULL,
                release_year INTEGER,
                poster_path TEXT,
                is_favorite BOOLEAN NOT NULL DEFAULT FALSE,
                reaction TEXT CHECK (reaction IN ('like', 'dislike') OR reaction IS NULL),
                updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (user_id, movie_id)
            )
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS movie_preferences_favourites_idx
            ON movie_preferences (user_id, updated_at DESC)
            WHERE is_favorite = TRUE
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS episode_watch_history (
                user_id BIGINT NOT NULL,
                provider TEXT NOT NULL,
                content_type TEXT NOT NULL CHECK (content_type IN ('series', 'anime')),
                external_id BIGINT NOT NULL CHECK (external_id > 0),
                title TEXT NOT NULL,
                release_year INTEGER,
                poster_path TEXT,
                season_number INTEGER NOT NULL DEFAULT 0 CHECK (season_number >= 0),
                episode_number INTEGER NOT NULL CHECK (episode_number > 0),
                watched_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (user_id, provider, content_type, external_id, season_number, episode_number)
            )
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS episode_watch_history_user_watched_idx
            ON episode_watch_history (user_id, watched_at DESC)
            """
        )
        conn.execute(
            """
            INSERT INTO movie_watch_history
                (user_id, movie_id, title, release_year, poster_path, watched_at)
            SELECT user_id, movie_id, title, release_year, poster_path, added_at
            FROM watchlist
            WHERE watched = TRUE
            ON CONFLICT (user_id, movie_id) DO NOTHING
            """
        )
        conn.execute(
            """
            INSERT INTO episode_watch_history
                (user_id, provider, content_type, external_id, title, release_year,
                 poster_path, season_number, episode_number, watched_at)
            SELECT s.user_id, s.provider, s.content_type, s.external_id, s.title,
                   s.release_year, s.poster_path, ep.season_number, ep.episode_number,
                   COALESCE(ep.watched_at, CURRENT_TIMESTAMP)
            FROM episode_progress AS ep
            JOIN tracked_shows AS s
              ON s.user_id = ep.user_id AND s.id = ep.tracked_show_id
            WHERE ep.watched = TRUE
            ON CONFLICT (user_id, provider, content_type, external_id, season_number, episode_number)
            DO NOTHING
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS user_settings (
                user_id BIGINT PRIMARY KEY,
                episode_reminders_enabled BOOLEAN NOT NULL DEFAULT TRUE,
                movie_reminders_enabled BOOLEAN NOT NULL DEFAULT TRUE,
                bot_updates_enabled BOOLEAN NOT NULL DEFAULT TRUE,
                updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        conn.execute(
            "ALTER TABLE user_settings ADD COLUMN IF NOT EXISTS movie_reminders_enabled BOOLEAN NOT NULL DEFAULT TRUE"
        )
        conn.execute(
            "ALTER TABLE user_settings ADD COLUMN IF NOT EXISTS bot_updates_enabled BOOLEAN NOT NULL DEFAULT TRUE"
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS episode_reminders (
                id BIGSERIAL PRIMARY KEY,
                user_id BIGINT NOT NULL,
                tracked_show_id BIGINT NOT NULL,
                season_number INTEGER NOT NULL DEFAULT 0 CHECK (season_number >= 0),
                episode_number INTEGER NOT NULL CHECK (episode_number > 0),
                airing_at TIMESTAMPTZ NOT NULL,
                scheduled_at TIMESTAMPTZ NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending'
                    CHECK (status IN ('pending', 'sent', 'failed', 'cancelled')),
                sent_at TIMESTAMPTZ,
                attempt_count INTEGER NOT NULL DEFAULT 0 CHECK (attempt_count >= 0),
                last_error TEXT,
                created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
                CONSTRAINT episode_reminders_unique_airing
                    UNIQUE (user_id, tracked_show_id, season_number, episode_number, airing_at),
                CONSTRAINT episode_reminders_show_owner_fkey
                    FOREIGN KEY (user_id, tracked_show_id)
                    REFERENCES tracked_shows (user_id, id)
                    ON DELETE CASCADE
            )
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS episode_reminders_due_idx
            ON episode_reminders (scheduled_at)
            WHERE status = 'pending'
            """
        )

        # Reminder claims are leased so a second worker cannot send the same
        # reminder concurrently. Expired leases are eligible for recovery.
        conn.execute(
            "ALTER TABLE tracked_shows ADD COLUMN IF NOT EXISTS airing_schedule_checked_at TIMESTAMPTZ"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS tracked_shows_anime_sync_idx "
            "ON tracked_shows (airing_schedule_checked_at NULLS FIRST, id) "
            "WHERE provider = 'anilist' AND status NOT IN ('completed', 'dropped')"
        )

        conn.execute(
            "ALTER TABLE episode_reminders ADD COLUMN IF NOT EXISTS claimed_by TEXT"
        )
        conn.execute(
            "ALTER TABLE episode_reminders ADD COLUMN IF NOT EXISTS claimed_until TIMESTAMPTZ"
        )
        conn.execute(
            """
            ALTER TABLE episode_reminders
            DROP CONSTRAINT IF EXISTS episode_reminders_status_check
            """
        )
        conn.execute(
            """
            ALTER TABLE episode_reminders
            ADD CONSTRAINT episode_reminders_status_check
            CHECK (status IN ('pending', 'processing', 'sent', 'failed', 'cancelled'))
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS episode_reminders_claimable_idx
            ON episode_reminders (scheduled_at, claimed_until)
            WHERE status IN ('pending', 'processing')
            """
        )

        # Safe for the original schema: the new column is initially nullable.
        conn.execute(
            "ALTER TABLE watchlist ADD COLUMN IF NOT EXISTS group_id BIGINT"
        )

        # Create one General group for every user who already has saved movies.
        conn.execute(
            """
            INSERT INTO watchlist_groups (user_id, name)
            SELECT DISTINCT w.user_id, 'General'
            FROM watchlist AS w
            WHERE NOT EXISTS (
                SELECT 1
                FROM watchlist_groups AS g
                WHERE g.user_id = w.user_id
                  AND LOWER(g.name) = 'general'
            )
            ON CONFLICT DO NOTHING
            """
        )

        # Move every legacy row into its owner's General group. Existing non-null
        # group assignments are left untouched when this migration is re-run.
        conn.execute(
            """
            UPDATE watchlist AS w
            SET group_id = g.id
            FROM watchlist_groups AS g
            WHERE g.user_id = w.user_id
              AND LOWER(g.name) = 'general'
              AND w.group_id IS NULL
            """
        )
        conn.execute("ALTER TABLE watchlist ALTER COLUMN group_id SET NOT NULL")

        # A composite foreign key prevents a user's movie from pointing at
        # another user's group, even if a future code path has a bug.
        conn.execute(
            """
            DO $$
            BEGIN
                IF NOT EXISTS (
                    SELECT 1
                    FROM pg_constraint
                    WHERE conname = 'watchlist_user_group_fkey'
                      AND conrelid = 'watchlist'::regclass
                ) THEN
                    ALTER TABLE watchlist
                    ADD CONSTRAINT watchlist_user_group_fkey
                    FOREIGN KEY (user_id, group_id)
                    REFERENCES watchlist_groups (user_id, id)
                    ON DELETE RESTRICT;
                END IF;
            END;
            $$
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS watchlist_user_group_added_at_idx
            ON watchlist (user_id, group_id, added_at DESC)
            """
        )


def _validate_group_type(group_type: str) -> str:
    value = str(group_type or "movie").strip().lower()
    if value not in {"movie", "shows", "series", "anime"}:
        raise ValueError("group_type must be 'movie', 'series', or 'anime'.")
    return value


def ensure_general_group(user_id: int, group_type: str = "movie") -> int:
    group_type = _validate_group_type(group_type)
    with get_connection() as conn:
        row = conn.execute("""
            INSERT INTO watchlist_groups (user_id, name, group_type)
            VALUES (%s, 'General', %s) ON CONFLICT DO NOTHING RETURNING id
        """, (user_id, group_type)).fetchone()
        if row:
            return int(row[0])
        row = conn.execute("""
            SELECT id FROM watchlist_groups
            WHERE user_id = %s AND group_type = %s AND LOWER(name) = 'general'
        """, (user_id, group_type)).fetchone()
    if not row:
        raise RuntimeError("Could not create or find the General watchlist group.")
    return int(row[0])


def list_groups(user_id: int, group_type: str = "movie") -> list[tuple[int, str, int]]:
    group_type = _validate_group_type(group_type)
    ensure_general_group(user_id, group_type)
    with get_connection() as conn:
        if group_type == "movie":
            rows = conn.execute("""
                SELECT g.id, g.name, COUNT(DISTINCT w.id)::int
                FROM watchlist_groups g LEFT JOIN watchlist w
                  ON w.user_id = g.user_id AND w.group_id = g.id
                WHERE g.user_id = %s AND g.group_type = %s
                GROUP BY g.id, g.name
                ORDER BY CASE WHEN LOWER(g.name) = 'general' THEN 0 ELSE 1 END, LOWER(g.name)
            """, (user_id, group_type)).fetchall()
        else:
            rows = conn.execute("""
                SELECT g.id, g.name, COUNT(DISTINCT s.id)::int
                FROM watchlist_groups g LEFT JOIN tracked_shows s
                  ON s.user_id = g.user_id AND s.group_id = g.id
                 AND s.content_type = %s
                WHERE g.user_id = %s AND g.group_type = %s
                GROUP BY g.id, g.name
                ORDER BY CASE WHEN LOWER(g.name) = 'general' THEN 0 ELSE 1 END, LOWER(g.name)
            """, (group_type, user_id, group_type)).fetchall()
    return [(int(r[0]), str(r[1]), int(r[2])) for r in rows]


def get_group(user_id: int, group_id: int, group_type: str = "movie") -> tuple[int, str] | None:
    group_type = _validate_group_type(group_type)
    with get_connection() as conn:
        row = conn.execute("""
            SELECT id, name FROM watchlist_groups
            WHERE user_id = %s AND id = %s AND group_type = %s
        """, (user_id, group_id, group_type)).fetchone()
    return (int(row[0]), str(row[1])) if row else None


def find_group(user_id: int, name: str, group_type: str = "movie") -> tuple[int, str] | None:
    group_type = _validate_group_type(group_type)
    with get_connection() as conn:
        row = conn.execute("""
            SELECT id, name FROM watchlist_groups
            WHERE user_id = %s AND group_type = %s AND LOWER(name) = LOWER(%s)
        """, (user_id, group_type, name.strip())).fetchone()
    return (int(row[0]), str(row[1])) if row else None


def create_group(user_id: int, name: str, group_type: str = "movie") -> tuple[int, str] | None:
    group_type = _validate_group_type(group_type)
    ensure_general_group(user_id, group_type)
    with get_connection() as conn:
        row = conn.execute("""
            INSERT INTO watchlist_groups (user_id, name, group_type)
            VALUES (%s, %s, %s) ON CONFLICT DO NOTHING RETURNING id, name
        """, (user_id, name.strip(), group_type)).fetchone()
    return (int(row[0]), str(row[1])) if row else None


def rename_group(user_id: int, group_id: int, name: str, group_type: str = "movie") -> str:
    group_type = _validate_group_type(group_type)
    clean_name = str(name).strip()
    with get_connection() as conn:
        group = conn.execute("""
            SELECT name FROM watchlist_groups
            WHERE user_id = %s AND id = %s AND group_type = %s
        """, (user_id, group_id, group_type)).fetchone()
        if not group:
            return "missing"
        if str(group[0]).casefold() == "general":
            return "protected"
        duplicate = conn.execute("""
            SELECT 1 FROM watchlist_groups
            WHERE user_id = %s AND group_type = %s AND LOWER(name) = LOWER(%s) AND id <> %s
        """, (user_id, group_type, clean_name, group_id)).fetchone()
        if duplicate:
            return "duplicate"
        conn.execute("""
            UPDATE watchlist_groups SET name = %s
            WHERE user_id = %s AND id = %s AND group_type = %s
        """, (clean_name, user_id, group_id, group_type))
    return "renamed"


def delete_group(user_id: int, group_id: int, group_type: str = "movie") -> tuple[bool, int, str | None]:
    """Delete a non-General group, moving its entries to General atomically.

    Moving tracked shows rather than deleting them preserves season progress,
    watched history and favourites. The same transaction keeps movie rows and
    their watched state intact while changing only the group association.
    """
    group_type = _validate_group_type(group_type)
    with get_connection() as conn:
        group = conn.execute("""
            SELECT id, name FROM watchlist_groups
            WHERE user_id = %s AND id = %s AND group_type = %s
            FOR UPDATE
        """, (user_id, group_id, group_type)).fetchone()
        if not group:
            return False, 0, None
        name = str(group[1])
        if name.casefold() == "general":
            return False, 0, name

        general = conn.execute("""
            SELECT id FROM watchlist_groups
            WHERE user_id = %s AND group_type = %s AND LOWER(name) = 'general'
            FOR UPDATE
        """, (user_id, group_type)).fetchone()
        if general:
            general_group_id = int(general[0])
        else:
            general = conn.execute("""
                INSERT INTO watchlist_groups (user_id, name, group_type)
                VALUES (%s, 'General', %s)
                ON CONFLICT DO NOTHING
                RETURNING id
            """, (user_id, group_type)).fetchone()
            if not general:
                # Another request may have created General concurrently. Read
                # the winning row after ON CONFLICT has waited for its commit.
                general = conn.execute("""
                    SELECT id FROM watchlist_groups
                    WHERE user_id = %s AND group_type = %s
                      AND LOWER(name) = 'general'
                    FOR UPDATE
                """, (user_id, group_type)).fetchone()
            if not general:
                raise RuntimeError("Could not create or find the General group.")
            general_group_id = int(general[0])

        if group_type == "movie":
            moved = conn.execute("""
                UPDATE watchlist SET group_id = %s
                WHERE user_id = %s AND group_id = %s
            """, (general_group_id, user_id, group_id))
        else:
            moved = conn.execute("""
                UPDATE tracked_shows SET group_id = %s
                WHERE user_id = %s AND group_id = %s AND content_type = %s
            """, (general_group_id, user_id, group_id, group_type))
        moved_count = moved.rowcount

        conn.execute("""
            DELETE FROM watchlist_groups
            WHERE user_id = %s AND id = %s AND group_type = %s
        """, (user_id, group_id, group_type))
    return True, moved_count, name


def delete_movie_group(user_id: int, group_id: int) -> tuple[bool, int, str | None]:
    """Compatibility wrapper for the dedicated movie-group deletion flow."""
    return delete_group(user_id, group_id, "movie")



def move_movie(user_id: int, movie_id: int, target_group_id: int) -> bool:
    with get_connection() as conn:
        row = conn.execute("""
            UPDATE watchlist AS w SET group_id = g.id
            FROM watchlist_groups AS g
            WHERE w.user_id = %s AND w.movie_id = %s
              AND g.user_id = w.user_id AND g.id = %s AND g.group_type = 'movie'
            RETURNING w.movie_id
        """, (user_id, movie_id, target_group_id)).fetchone()
    return row is not None


def add_movie(
    user_id: int,
    movie_id: int,
    title: str,
    release_year: int | None,
    poster_path: str | None,
    group_id: int,
) -> tuple[str, str | None]:
    """Add a movie to a user-owned group.

    Returns ("added", None), ("exists", existing_group_name), or
    ("invalid_group", None). A movie is unique per user across all groups.
    """
    with get_connection() as conn:
        group = conn.execute(
            """
            SELECT name FROM watchlist_groups
            WHERE user_id = %s AND id = %s AND group_type = 'movie'
            """,
            (user_id, group_id),
        ).fetchone()
        if not group:
            return "invalid_group", None

        inserted = conn.execute(
            """
            INSERT INTO watchlist
                (user_id, movie_id, title, release_year, poster_path, group_id, watched)
            VALUES (
                %s, %s, %s, %s, %s, %s,
                EXISTS (
                    SELECT 1 FROM movie_watch_history
                    WHERE user_id = %s AND movie_id = %s
                )
            )
            ON CONFLICT (user_id, movie_id) DO NOTHING
            RETURNING movie_id
            """,
            (user_id, movie_id, title, release_year, poster_path, group_id, user_id, movie_id),
        ).fetchone()
        if inserted:
            return "added", None

        existing = conn.execute(
            """
            SELECT g.name
            FROM watchlist AS w
            JOIN watchlist_groups AS g
              ON g.user_id = w.user_id AND g.id = w.group_id
            WHERE w.user_id = %s AND w.movie_id = %s
            """,
            (user_id, movie_id),
        ).fetchone()
        return "exists", str(existing[0]) if existing else None


def get_watchlist_page(
    user_id: int,
    group_id: int,
    limit: int,
    offset: int,
) -> tuple[str, list[tuple[int, str, int | None, bool]], int] | None:
    """Return (group name, page rows, total count), or None for invalid group."""
    with get_connection() as conn:
        group = conn.execute(
            """
            SELECT name FROM watchlist_groups
            WHERE user_id = %s AND id = %s AND group_type = 'movie'
            """,
            (user_id, group_id),
        ).fetchone()
        if not group:
            return None

        count_row = conn.execute(
            """
            SELECT COUNT(*) FROM watchlist
            WHERE user_id = %s AND group_id = %s
            """,
            (user_id, group_id),
        ).fetchone()
        rows = conn.execute(
            """
            SELECT movie_id, title, release_year, watched
            FROM watchlist
            WHERE user_id = %s AND group_id = %s
            ORDER BY added_at DESC, movie_id DESC
            LIMIT %s OFFSET %s
            """,
            (user_id, group_id, limit, offset),
        ).fetchall()
    parsed = [
        (int(r[0]), str(r[1]), int(r[2]) if r[2] is not None else None, bool(r[3]))
        for r in rows
    ]
    return str(group[0]), parsed, int(count_row[0])


def get_movie_title(
    user_id: int,
    movie_id: int,
    group_id: int,
) -> str | None:
    with get_connection() as conn:
        row = conn.execute(
            """
            SELECT title FROM watchlist
            WHERE user_id = %s AND movie_id = %s AND group_id = %s
            """,
            (user_id, movie_id, group_id),
        ).fetchone()
    return str(row[0]) if row else None


def toggle_watched(user_id: int, movie_id: int, group_id: int) -> bool | None:
    """Toggle watched state and keep separate history in sync."""
    with get_connection() as conn:
        row = conn.execute(
            """
            UPDATE watchlist
            SET watched = NOT watched
            WHERE user_id = %s AND movie_id = %s AND group_id = %s
            RETURNING watched, title, release_year, poster_path
            """,
            (user_id, movie_id, group_id),
        ).fetchone()
        if not row:
            return None
        if bool(row[0]):
            conn.execute(
                """
                INSERT INTO movie_watch_history
                    (user_id, movie_id, title, release_year, poster_path, watched_at)
                VALUES (%s, %s, %s, %s, %s, CURRENT_TIMESTAMP)
                ON CONFLICT (user_id, movie_id) DO UPDATE SET
                    title = EXCLUDED.title,
                    release_year = EXCLUDED.release_year,
                    poster_path = EXCLUDED.poster_path,
                    watched_at = EXCLUDED.watched_at
                """,
                (user_id, movie_id, row[1], row[2], row[3]),
            )
        else:
            conn.execute(
                "DELETE FROM movie_watch_history WHERE user_id = %s AND movie_id = %s",
                (user_id, movie_id),
            )
    return bool(row[0])


def set_movie_watched(
    user_id: int,
    movie_id: int,
    group_id: int,
    watched: bool,
) -> bool | None:
    """Set a movie's watched state idempotently and synchronize its history."""
    watched = bool(watched)
    with get_connection() as conn:
        row = conn.execute(
            """
            UPDATE watchlist
            SET watched = %s
            WHERE user_id = %s AND movie_id = %s AND group_id = %s
            RETURNING title, release_year, poster_path
            """,
            (watched, user_id, movie_id, group_id),
        ).fetchone()
        if not row:
            return None
        if watched:
            conn.execute(
                """
                INSERT INTO movie_watch_history
                    (user_id, movie_id, title, release_year, poster_path, watched_at)
                VALUES (%s, %s, %s, %s, %s, CURRENT_TIMESTAMP)
                ON CONFLICT (user_id, movie_id) DO UPDATE SET
                    title = EXCLUDED.title,
                    release_year = EXCLUDED.release_year,
                    poster_path = EXCLUDED.poster_path
                """,
                (user_id, movie_id, row[0], row[1], row[2]),
            )
        else:
            conn.execute(
                "DELETE FROM movie_watch_history WHERE user_id = %s AND movie_id = %s",
                (user_id, movie_id),
            )
    return watched


def remove_movie(user_id: int, movie_id: int, group_id: int) -> bool:
    with get_connection() as conn:
        row = conn.execute(
            """
            DELETE FROM watchlist
            WHERE user_id = %s AND movie_id = %s AND group_id = %s
            RETURNING movie_id
            """,
            (user_id, movie_id, group_id),
        ).fetchone()
    return row is not None

def set_movie_favourite(
    user_id: int,
    movie_id: int,
    title: str,
    release_year: int | None,
    poster_path: str | None,
    is_favorite: bool,
) -> bool:
    """Set favourite state without changing watchlist or like/dislike state."""
    movie_id = int(movie_id)
    if movie_id <= 0:
        raise ValueError("Movie ID must be positive.")
    clean_title = str(title).strip()
    if not clean_title:
        raise ValueError("Movie title cannot be empty.")
    is_favorite = bool(is_favorite)
    with get_connection() as conn:
        if not is_favorite:
            conn.execute(
                """
                UPDATE movie_preferences
                SET is_favorite = FALSE,
                    updated_at = CURRENT_TIMESTAMP
                WHERE user_id = %s AND movie_id = %s
                """,
                (user_id, movie_id),
            )
            conn.execute(
                """
                DELETE FROM movie_preferences
                WHERE user_id = %s AND movie_id = %s
                  AND reaction IS NULL AND is_favorite = FALSE
                """,
                (user_id, movie_id),
            )
        else:
            conn.execute(
                """
                INSERT INTO movie_preferences
                    (user_id, movie_id, title, release_year, poster_path, is_favorite)
                VALUES (%s, %s, %s, %s, %s, TRUE)
                ON CONFLICT (user_id, movie_id) DO UPDATE SET
                    title = EXCLUDED.title,
                    release_year = EXCLUDED.release_year,
                    poster_path = EXCLUDED.poster_path,
                    is_favorite = TRUE,
                    updated_at = CURRENT_TIMESTAMP
                """,
                (user_id, movie_id, clean_title, release_year, poster_path),
            )
    return is_favorite


def set_movie_reaction(
    user_id: int,
    movie_id: int,
    title: str,
    release_year: int | None,
    poster_path: str | None,
    reaction: str | None,
) -> str | None:
    """Set one mutually-exclusive like/dislike reaction, independent of favourite."""
    movie_id = int(movie_id)
    if movie_id <= 0:
        raise ValueError("Movie ID must be positive.")
    if reaction not in {None, "like", "dislike"}:
        raise ValueError("Reaction must be 'like', 'dislike', or None.")
    clean_title = str(title).strip()
    if not clean_title:
        raise ValueError("Movie title cannot be empty.")
    with get_connection() as conn:
        if reaction is None:
            conn.execute(
                """
                UPDATE movie_preferences
                SET reaction = NULL, updated_at = CURRENT_TIMESTAMP
                WHERE user_id = %s AND movie_id = %s
                """,
                (user_id, movie_id),
            )
            conn.execute(
                """
                DELETE FROM movie_preferences
                WHERE user_id = %s AND movie_id = %s
                  AND reaction IS NULL AND is_favorite = FALSE
                """,
                (user_id, movie_id),
            )
        else:
            conn.execute(
                """
                INSERT INTO movie_preferences
                    (user_id, movie_id, title, release_year, poster_path, reaction)
                VALUES (%s, %s, %s, %s, %s, %s)
                ON CONFLICT (user_id, movie_id) DO UPDATE SET
                    title = EXCLUDED.title,
                    release_year = EXCLUDED.release_year,
                    poster_path = EXCLUDED.poster_path,
                    reaction = EXCLUDED.reaction,
                    updated_at = CURRENT_TIMESTAMP
                """,
                (user_id, movie_id, clean_title, release_year, poster_path, reaction),
            )
    return reaction


def get_movie_preference(user_id: int, movie_id: int) -> tuple[bool, str | None]:
    """Return (is_favorite, reaction) for one movie owned by the requesting user."""
    with get_connection() as conn:
        row = conn.execute(
            """
            SELECT is_favorite, reaction
            FROM movie_preferences
            WHERE user_id = %s AND movie_id = %s
            """,
            (user_id, int(movie_id)),
        ).fetchone()
    return (bool(row[0]), str(row[1]) if row[1] is not None else None) if row else (False, None)


def get_favourites_page(
    user_id: int,
    limit: int,
    offset: int,
) -> tuple[list[tuple[int, str, int | None]], int]:
    """Return one page of a user's favourites and the total count."""
    with get_connection() as conn:
        count_row = conn.execute(
            """
            SELECT COUNT(*) FROM movie_preferences
            WHERE user_id = %s AND is_favorite = TRUE
            """,
            (user_id,),
        ).fetchone()
        rows = conn.execute(
            """
            SELECT movie_id, title, release_year
            FROM movie_preferences
            WHERE user_id = %s AND is_favorite = TRUE
            ORDER BY updated_at DESC, movie_id DESC
            LIMIT %s OFFSET %s
            """,
            (user_id, limit, offset),
        ).fetchall()
    parsed = [
        (int(row[0]), str(row[1]), int(row[2]) if row[2] is not None else None)
        for row in rows
    ]
    return parsed, int(count_row[0])


# ---------------------------------------------------------------------------
# V3: tracked series/anime and episode progress
# ---------------------------------------------------------------------------

SHOW_STATUSES = frozenset(
    {"plan_to_watch", "watching", "completed", "on_hold", "dropped"}
)
SHOW_PROVIDER_TYPES = {
    "tmdb": "series",
    "anilist": "anime",
}


def add_tracked_show(
    user_id: int,
    group_id: int,
    provider: str,
    content_type: str,
    external_id: int,
    title: str,
    release_year: int | None = None,
    poster_path: str | None = None,
    total_episodes: int | None = None,
    total_seasons: int | None = None,
) -> tuple[str, str | None]:
    """Add a series/anime to a user-owned group.

    Returns ("added", None), ("exists", existing_group_name),
    ("invalid_group", None), or ("invalid_type", None).
    A provider item is unique per user, even across different groups.
    """
    provider = str(provider).strip().lower()
    content_type = str(content_type).strip().lower()
    clean_title = str(title).strip()
    if (
        SHOW_PROVIDER_TYPES.get(provider) != content_type
        or int(external_id) <= 0
        or not clean_title
        or (total_episodes is not None and int(total_episodes) < 0)
        or (total_seasons is not None and int(total_seasons) < 0)
    ):
        return "invalid_type", None

    with get_connection() as conn:
        group = conn.execute(
            """
            SELECT name FROM watchlist_groups
            WHERE user_id = %s AND id = %s AND group_type = %s
            """,
            (user_id, group_id, content_type),
        ).fetchone()
        if not group:
            return "invalid_group", None

        inserted = conn.execute(
            """
            INSERT INTO tracked_shows
                (user_id, group_id, provider, content_type, external_id,
                 title, release_year, poster_path, total_episodes, total_seasons)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (user_id, provider, content_type, external_id)
            DO NOTHING
            RETURNING id
            """,
            (
                user_id,
                group_id,
                provider,
                content_type,
                int(external_id),
                clean_title,
                release_year,
                poster_path,
                total_episodes,
                total_seasons,
            ),
        ).fetchone()
        if inserted:
            new_show_id = int(inserted[0])
            conn.execute(
                """
                INSERT INTO season_progress
                    (user_id, tracked_show_id, season_number, watched, watched_at)
                SELECT user_id, %s, season_number, TRUE, watched_at
                FROM season_watch_history
                WHERE user_id = %s
                  AND provider = %s
                  AND content_type = %s
                  AND external_id = %s
                ON CONFLICT (user_id, tracked_show_id, season_number) DO NOTHING
                """,
                (new_show_id, user_id, provider, content_type, int(external_id)),
            )
            return "added", None

        existing = conn.execute(
            """
            SELECT g.name
            FROM tracked_shows AS s
            JOIN watchlist_groups AS g
              ON g.user_id = s.user_id AND g.id = s.group_id
            WHERE s.user_id = %s
              AND s.provider = %s
              AND s.content_type = %s
              AND s.external_id = %s
            """,
            (user_id, provider, content_type, int(external_id)),
        ).fetchone()
        return "exists", str(existing[0]) if existing else None


def list_anime_for_schedule_sync(
    limit: int = 20,
    stale_after_minutes: int = 30,
) -> list[tuple[int, int, int]]:
    """Return active AniList anime whose airing schedule needs refreshing.

    Rows are (user_id, tracked_show_id, AniList media_id). Selected rows are
    marked as attempted before returning, so failed provider calls also receive
    a 30-minute retry delay and cannot starve other saved titles.
    """
    limit = max(1, min(int(limit), 100))
    stale_after_minutes = max(5, min(int(stale_after_minutes), 1440))
    with get_connection() as conn:
        rows = conn.execute(
            """
            WITH due AS (
                SELECT user_id, id
                FROM tracked_shows
                WHERE provider = 'anilist'
                  AND content_type = 'anime'
                  AND status NOT IN ('completed', 'dropped')
                  AND (
                        airing_schedule_checked_at IS NULL
                        OR airing_schedule_checked_at
                           <= CURRENT_TIMESTAMP - make_interval(mins => %s)
                  )
                ORDER BY airing_schedule_checked_at NULLS FIRST, id
                LIMIT %s
                FOR UPDATE SKIP LOCKED
            )
            UPDATE tracked_shows AS s
            SET airing_schedule_checked_at = CURRENT_TIMESTAMP
            FROM due
            WHERE s.user_id = due.user_id
              AND s.id = due.id
            RETURNING s.user_id, s.id, s.external_id
            """,
            (stale_after_minutes, limit),
        ).fetchall()
    return [(int(row[0]), int(row[1]), int(row[2])) for row in rows]


def sync_anime_airing_schedule(
    user_id: int,
    tracked_show_id: int,
    airing_events: list[tuple[int, datetime]],
) -> tuple[int, int]:
    """Replace stale pending anime reminders and upsert current future airings.

    Each event is (episode_number, timezone-aware airing datetime). Database
    timestamps are stored as UTC instants. The reminder is scheduled 30
    minutes before airing; events whose reminder time has already passed are
    not inserted. Returns (created_or_updated, cancelled_stale).
    """
    normalized: list[tuple[int, datetime]] = []
    for episode_number, airing_at in airing_events:
        episode_number = int(episode_number)
        if episode_number < 1:
            continue
        if (
            not isinstance(airing_at, datetime)
            or airing_at.tzinfo is None
            or airing_at.utcoffset() is None
        ):
            raise ValueError("Every airing timestamp must be timezone-aware.")
        normalized.append((episode_number, airing_at.astimezone(timezone.utc)))

    current_keys = {(episode, airing_at) for episode, airing_at in normalized}
    created_or_updated = 0
    cancelled_stale = 0

    with get_connection() as conn:
        preferences = conn.execute(
            "SELECT episode_reminders_enabled FROM user_settings WHERE user_id = %s",
            (user_id,),
        ).fetchone()
        if preferences and not preferences[0]:
            conn.execute(
                """
                UPDATE episode_reminders
                SET status = 'cancelled', claimed_by = NULL, claimed_until = NULL,
                    updated_at = CURRENT_TIMESTAMP
                WHERE user_id = %s AND status IN ('pending', 'processing')
                """,
                (user_id,),
            )
            return 0, 0
        show = conn.execute(
            """
            SELECT id
            FROM tracked_shows
            WHERE user_id = %s
              AND id = %s
              AND provider = 'anilist'
              AND content_type = 'anime'
              AND status NOT IN ('completed', 'dropped')
            FOR UPDATE
            """,
            (user_id, tracked_show_id),
        ).fetchone()
        if not show:
            return 0, 0

        existing = conn.execute(
            """
            SELECT episode_number, airing_at
            FROM episode_reminders
            WHERE user_id = %s
              AND tracked_show_id = %s
              AND season_number = 0
              AND status = 'pending'
              AND airing_at > CURRENT_TIMESTAMP
            """,
            (user_id, tracked_show_id),
        ).fetchall()

        for row in existing:
            old_key = (int(row[0]), row[1].astimezone(timezone.utc))
            if old_key not in current_keys:
                changed = conn.execute(
                    """
                    UPDATE episode_reminders
                    SET status = 'cancelled',
                        claimed_by = NULL,
                        claimed_until = NULL,
                        updated_at = CURRENT_TIMESTAMP
                    WHERE user_id = %s
                      AND tracked_show_id = %s
                      AND season_number = 0
                      AND episode_number = %s
                      AND airing_at = %s
                      AND status = 'pending'
                    RETURNING id
                    """,
                    (user_id, tracked_show_id, old_key[0], old_key[1]),
                ).fetchone()
                if changed:
                    cancelled_stale += 1

        for episode_number, airing_at in sorted(normalized, key=lambda item: item[1]):
            row = conn.execute(
                """
                INSERT INTO episode_reminders
                    (user_id, tracked_show_id, season_number, episode_number,
                     airing_at, scheduled_at)
                SELECT %s, %s, 0, %s, %s, %s - INTERVAL '30 minutes'
                WHERE %s - INTERVAL '30 minutes' > CURRENT_TIMESTAMP
                  AND NOT EXISTS (
                      SELECT 1
                      FROM episode_progress AS ep
                      WHERE ep.user_id = %s
                        AND ep.tracked_show_id = %s
                        AND ep.season_number = 0
                        AND ep.episode_number = %s
                        AND ep.watched = TRUE
                  )
                ON CONFLICT
                    (user_id, tracked_show_id, season_number, episode_number, airing_at)
                DO UPDATE SET
                    scheduled_at = CASE
                        WHEN episode_reminders.status IN ('failed', 'cancelled')
                        THEN EXCLUDED.scheduled_at
                        ELSE episode_reminders.scheduled_at
                    END,
                    status = 'pending',
                    claimed_by = NULL,
                    claimed_until = NULL,
                    attempt_count = CASE
                        WHEN episode_reminders.status IN ('failed', 'cancelled')
                        THEN 0
                        ELSE episode_reminders.attempt_count
                    END,
                    last_error = CASE
                        WHEN episode_reminders.status IN ('failed', 'cancelled')
                        THEN NULL
                        ELSE episode_reminders.last_error
                    END,
                    updated_at = CURRENT_TIMESTAMP
                WHERE episode_reminders.status IN ('pending', 'failed', 'cancelled')
                RETURNING id
                """,
                (user_id, tracked_show_id, episode_number, airing_at, airing_at, airing_at,
                 user_id, tracked_show_id, episode_number),
            ).fetchone()
            if row:
                created_or_updated += 1

    return created_or_updated, cancelled_stale


def get_tracked_show(
    user_id: int,
    tracked_show_id: int,
) -> tuple[int, int, str, str, int, str, int | None, str | None, str, int | None] | None:
    """Return one show only when it belongs to the requesting user."""
    with get_connection() as conn:
        row = conn.execute(
            """
            SELECT id, group_id, provider, content_type, external_id, title,
                   release_year, poster_path, status, total_episodes
            FROM tracked_shows
            WHERE user_id = %s AND id = %s
            """,
            (user_id, tracked_show_id),
        ).fetchone()
    if not row:
        return None
    return (
        int(row[0]),
        int(row[1]),
        str(row[2]),
        str(row[3]),
        int(row[4]),
        str(row[5]),
        int(row[6]) if row[6] is not None else None,
        str(row[7]) if row[7] is not None else None,
        str(row[8]),
        int(row[9]) if row[9] is not None else None,
    )


def list_tracked_shows_page(
    user_id: int,
    group_id: int | None = None,
    content_type: str | None = None,
    limit: int = 10,
    offset: int = 0,
) -> tuple[list[tuple[int, str, str, int | None, str, int | None, int]], int]:
    """Return a page of a user's shows and (watched episodes, total episodes).

    Pass group_id=None for all groups and content_type=None for all show types.
    """
    if content_type not in {None, "series", "anime"}:
        raise ValueError("content_type must be None, 'series', or 'anime'.")
    limit = max(1, min(int(limit), 100))
    offset = max(0, int(offset))
    count_filters = """
        user_id = %s
        AND (%s::BIGINT IS NULL OR group_id = %s)
        AND (%s::TEXT IS NULL OR content_type = %s)
    """
    page_filters = """
        s.user_id = %s
        AND (%s::BIGINT IS NULL OR s.group_id = %s)
        AND (%s::TEXT IS NULL OR s.content_type = %s)
    """
    params = (user_id, group_id, group_id, content_type, content_type)

    with get_connection() as conn:
        count_row = conn.execute(
            f"SELECT COUNT(*) FROM tracked_shows WHERE {count_filters}",
            params,
        ).fetchone()
        rows = conn.execute(
            f"""
            SELECT s.id, s.content_type, s.title, s.release_year, s.status,
                   s.total_episodes,
                   (
                       SELECT COUNT(*)::int
                       FROM episode_progress AS ep
                       WHERE ep.user_id = s.user_id
                         AND ep.tracked_show_id = s.id
                         AND ep.watched = TRUE
                   ) AS watched_episodes
            FROM tracked_shows AS s
            WHERE {page_filters}
            ORDER BY s.updated_at DESC, s.id DESC
            LIMIT %s OFFSET %s
            """,
            (*params, limit, offset),
        ).fetchall()

    parsed = [
        (
            int(row[0]),
            str(row[1]),
            str(row[2]),
            int(row[3]) if row[3] is not None else None,
            str(row[4]),
            int(row[5]) if row[5] is not None else None,
            int(row[6]),
        )
        for row in rows
    ]
    return parsed, int(count_row[0])


def set_show_status(
    user_id: int,
    tracked_show_id: int,
    status: str,
) -> bool:
    """Set a user's tracking status; never update another user's show."""
    status = str(status).strip().lower()
    if status not in SHOW_STATUSES:
        raise ValueError("Unsupported show status.")
    with get_connection() as conn:
        row = conn.execute(
            """
            UPDATE tracked_shows
            SET status = %s, updated_at = CURRENT_TIMESTAMP
            WHERE user_id = %s AND id = %s
            RETURNING id
            """,
            (status, user_id, tracked_show_id),
        ).fetchone()
        if row and status in {"completed", "dropped"}:
            # Do not deliver reminders for a show the user has finished or
            # abandoned. Revoke pending and leased reminders; a Telegram send
            # already in flight cannot be recalled.
            conn.execute(
                """
                UPDATE episode_reminders
                SET status = 'cancelled',
                    claimed_by = NULL,
                    claimed_until = NULL,
                    updated_at = CURRENT_TIMESTAMP
                WHERE user_id = %s
                  AND tracked_show_id = %s
                  AND status IN ('pending', 'processing')
                """,
                (user_id, tracked_show_id),
            )
    return row is not None


def move_tracked_show(
    user_id: int,
    tracked_show_id: int,
    target_group_id: int,
) -> bool:
    """Move a show only into a group owned by the same user."""
    with get_connection() as conn:
        row = conn.execute(
            """
            UPDATE tracked_shows AS s
            SET group_id = g.id, updated_at = CURRENT_TIMESTAMP
            FROM watchlist_groups AS g
            WHERE s.user_id = %s
              AND s.id = %s
              AND g.user_id = s.user_id
              AND g.id = %s
              AND g.group_type = s.content_type
            RETURNING s.id
            """,
            (user_id, tracked_show_id, target_group_id),
        ).fetchone()
    return row is not None


def remove_tracked_show(user_id: int, tracked_show_id: int) -> bool:
    """Remove a user's show; episode progress and reminders cascade with it."""
    with get_connection() as conn:
        row = conn.execute(
            """
            DELETE FROM tracked_shows
            WHERE user_id = %s AND id = %s
            RETURNING id
            """,
            (user_id, tracked_show_id),
        ).fetchone()
    return row is not None


def _sync_episode_watch_history(
    conn,
    user_id: int,
    tracked_show_id: int,
    season_number: int,
    episode_number: int,
    watched: bool,
) -> None:
    """Save watched episodes separately so deleting a show keeps its history."""
    if watched:
        conn.execute(
            """
            INSERT INTO episode_watch_history
                (user_id, provider, content_type, external_id, title,
                 release_year, poster_path, season_number, episode_number, watched_at)
            SELECT s.user_id, s.provider, s.content_type, s.external_id, s.title,
                   s.release_year, s.poster_path, ep.season_number, ep.episode_number,
                   COALESCE(ep.watched_at, CURRENT_TIMESTAMP)
            FROM tracked_shows AS s
            JOIN episode_progress AS ep
              ON ep.user_id = s.user_id AND ep.tracked_show_id = s.id
            WHERE s.user_id = %s AND s.id = %s
              AND ep.season_number = %s AND ep.episode_number = %s
              AND ep.watched = TRUE
            ON CONFLICT (
                user_id, provider, content_type, external_id, season_number, episode_number
            ) DO UPDATE SET
                title = EXCLUDED.title,
                release_year = EXCLUDED.release_year,
                poster_path = EXCLUDED.poster_path,
                watched_at = EXCLUDED.watched_at
            """,
            (user_id, tracked_show_id, season_number, episode_number),
        )
    else:
        conn.execute(
            """
            DELETE FROM episode_watch_history AS h
            USING tracked_shows AS s
            WHERE s.user_id = %s AND s.id = %s
              AND h.user_id = s.user_id
              AND h.provider = s.provider
              AND h.content_type = s.content_type
              AND h.external_id = s.external_id
              AND h.season_number = %s
              AND h.episode_number = %s
            """,
            (user_id, tracked_show_id, season_number, episode_number),
        )


def set_episode_watched(
    user_id: int,
    tracked_show_id: int,
    season_number: int,
    episode_number: int,
    watched: bool = True,
) -> bool | None:
    """Set one episode's state; return None when the show is not user-owned.

    AniList episodes use season_number=0. TMDb episodes use their real season.
    """
    season_number = int(season_number)
    episode_number = int(episode_number)
    if season_number < 0 or episode_number < 1:
        raise ValueError("Season must be >= 0 and episode number must be >= 1.")
    watched = bool(watched)
    with get_connection() as conn:
        row = conn.execute(
            """
            INSERT INTO episode_progress
                (user_id, tracked_show_id, season_number, episode_number,
                 watched, watched_at)
            SELECT s.user_id, s.id, %s, %s, %s,
                   CASE WHEN %s THEN CURRENT_TIMESTAMP ELSE NULL END
            FROM tracked_shows AS s
            WHERE s.user_id = %s AND s.id = %s
            ON CONFLICT (user_id, tracked_show_id, season_number, episode_number)
            DO UPDATE SET
                watched = EXCLUDED.watched,
                watched_at = EXCLUDED.watched_at
            RETURNING watched
            """,
            (
                season_number,
                episode_number,
                watched,
                watched,
                user_id,
                tracked_show_id,
            ),
        ).fetchone()
        if row:
            _sync_episode_watch_history(
                conn, user_id, tracked_show_id, season_number, episode_number, bool(row[0])
            )
        if row and watched:
            conn.execute(
                """
                UPDATE episode_reminders
                SET status = 'cancelled',
                    claimed_by = NULL,
                    claimed_until = NULL,
                    updated_at = CURRENT_TIMESTAMP
                WHERE user_id = %s
                  AND tracked_show_id = %s
                  AND season_number = %s
                  AND episode_number = %s
                  AND status IN ('pending', 'processing')
                """,
                (user_id, tracked_show_id, season_number, episode_number),
            )
    return bool(row[0]) if row else None


def toggle_episode_watched(
    user_id: int,
    tracked_show_id: int,
    season_number: int,
    episode_number: int,
) -> bool | None:
    """Toggle one episode atomically; return None when the show is not owned."""
    season_number = int(season_number)
    episode_number = int(episode_number)
    if season_number < 0 or episode_number < 1:
        raise ValueError("Season must be >= 0 and episode number must be >= 1.")
    with get_connection() as conn:
        row = conn.execute(
            """
            INSERT INTO episode_progress
                (user_id, tracked_show_id, season_number, episode_number,
                 watched, watched_at)
            SELECT s.user_id, s.id, %s, %s, TRUE, CURRENT_TIMESTAMP
            FROM tracked_shows AS s
            WHERE s.user_id = %s AND s.id = %s
            ON CONFLICT (user_id, tracked_show_id, season_number, episode_number)
            DO UPDATE SET
                watched = NOT episode_progress.watched,
                watched_at = CASE
                    WHEN NOT episode_progress.watched THEN CURRENT_TIMESTAMP
                    ELSE NULL
                END
            RETURNING watched
            """,
            (season_number, episode_number, user_id, tracked_show_id),
        ).fetchone()
        if row:
            _sync_episode_watch_history(
                conn, user_id, tracked_show_id, season_number, episode_number, bool(row[0])
            )
        if row and bool(row[0]):
            conn.execute(
                """
                UPDATE episode_reminders
                SET status = 'cancelled',
                    claimed_by = NULL,
                    claimed_until = NULL,
                    updated_at = CURRENT_TIMESTAMP
                WHERE user_id = %s
                  AND tracked_show_id = %s
                  AND season_number = %s
                  AND episode_number = %s
                  AND status IN ('pending', 'processing')
                """,
                (user_id, tracked_show_id, season_number, episode_number),
            )
    return bool(row[0]) if row else None


def get_episode_progress(
    user_id: int,
    tracked_show_id: int,
) -> tuple[int, int | None] | None:
    """Return (watched_episode_count, known_total) for a user's show."""
    with get_connection() as conn:
        row = conn.execute(
            """
            SELECT
                (
                    SELECT COUNT(*)::int
                    FROM episode_progress AS ep
                    WHERE ep.user_id = s.user_id
                      AND ep.tracked_show_id = s.id
                      AND ep.watched = TRUE
                ),
                s.total_episodes
            FROM tracked_shows AS s
            WHERE s.user_id = %s AND s.id = %s
            """,
            (user_id, tracked_show_id),
        ).fetchone()
    if not row:
        return None
    return int(row[0]), int(row[1]) if row[1] is not None else None



def list_watched_seasons(
    user_id: int,
    tracked_show_id: int,
) -> list[int] | None:
    """Return watched season numbers; None means the show is not owned."""
    with get_connection() as conn:
        owner = conn.execute(
            "SELECT id FROM tracked_shows WHERE user_id = %s AND id = %s",
            (user_id, tracked_show_id),
        ).fetchone()
        if not owner:
            return None
        rows = conn.execute(
            """
            SELECT season_number FROM season_progress
            WHERE user_id = %s AND tracked_show_id = %s AND watched = TRUE
            ORDER BY season_number
            """,
            (user_id, tracked_show_id),
        ).fetchall()
    return [int(row[0]) for row in rows]


def toggle_season_watched(
    user_id: int,
    tracked_show_id: int,
    season_number: int,
) -> bool | None:
    """Toggle an entire season; return None when the show is not user-owned."""
    season_number = int(season_number)
    if season_number < 0:
        raise ValueError("Season number must be >= 0.")
    with get_connection() as conn:
        row = conn.execute(
            """
            INSERT INTO season_progress
                (user_id, tracked_show_id, season_number, watched, watched_at)
            SELECT s.user_id, s.id, %s, TRUE, CURRENT_TIMESTAMP
            FROM tracked_shows AS s
            WHERE s.user_id = %s AND s.id = %s
            ON CONFLICT (user_id, tracked_show_id, season_number)
            DO UPDATE SET
                watched = NOT season_progress.watched,
                watched_at = CASE
                    WHEN NOT season_progress.watched THEN CURRENT_TIMESTAMP
                    ELSE NULL
                END
            RETURNING watched
            """,
            (season_number, user_id, tracked_show_id),
        ).fetchone()
        if not row:
            return None
        watched = bool(row[0])
        if watched:
            conn.execute(
                """
                INSERT INTO season_watch_history
                    (user_id, provider, content_type, external_id, title,
                     release_year, poster_path, season_number, watched_at)
                SELECT s.user_id, s.provider, s.content_type, s.external_id,
                       s.title, s.release_year, s.poster_path, %s, CURRENT_TIMESTAMP
                FROM tracked_shows AS s
                WHERE s.user_id = %s AND s.id = %s
                ON CONFLICT (user_id, provider, content_type, external_id, season_number)
                DO UPDATE SET watched_at = EXCLUDED.watched_at,
                              title = EXCLUDED.title,
                              release_year = EXCLUDED.release_year,
                              poster_path = EXCLUDED.poster_path
                """,
                (season_number, user_id, tracked_show_id),
            )
        else:
            conn.execute(
                """
                DELETE FROM season_watch_history AS h
                USING tracked_shows AS s
                WHERE s.user_id = %s AND s.id = %s
                  AND h.user_id = s.user_id
                  AND h.provider = s.provider
                  AND h.content_type = s.content_type
                  AND h.external_id = s.external_id
                  AND h.season_number = %s
                """,
                (user_id, tracked_show_id, season_number),
            )
    return watched


def set_season_watched(
    user_id: int,
    tracked_show_id: int,
    season_number: int,
    watched: bool,
) -> bool | None:
    """Set whole-season progress idempotently and keep season history in sync."""
    season_number = int(season_number)
    if season_number < 0:
        raise ValueError("Season number must be >= 0.")
    watched = bool(watched)
    with get_connection() as conn:
        row = conn.execute(
            """
            INSERT INTO season_progress
                (user_id, tracked_show_id, season_number, watched, watched_at)
            SELECT s.user_id, s.id, %s, %s,
                   CASE WHEN %s THEN CURRENT_TIMESTAMP ELSE NULL END
            FROM tracked_shows AS s
            WHERE s.user_id = %s AND s.id = %s
            ON CONFLICT (user_id, tracked_show_id, season_number)
            DO UPDATE SET
                watched = EXCLUDED.watched,
                watched_at = CASE
                    WHEN EXCLUDED.watched
                        THEN COALESCE(season_progress.watched_at, CURRENT_TIMESTAMP)
                    ELSE NULL
                END
            RETURNING watched
            """,
            (season_number, watched, watched, user_id, tracked_show_id),
        ).fetchone()
        if not row:
            return None
        if watched:
            conn.execute(
                """
                INSERT INTO season_watch_history
                    (user_id, provider, content_type, external_id, title,
                     release_year, poster_path, season_number, watched_at)
                SELECT s.user_id, s.provider, s.content_type, s.external_id,
                       s.title, s.release_year, s.poster_path, %s, CURRENT_TIMESTAMP
                FROM tracked_shows AS s
                WHERE s.user_id = %s AND s.id = %s
                ON CONFLICT (user_id, provider, content_type, external_id, season_number)
                DO UPDATE SET title = EXCLUDED.title,
                              release_year = EXCLUDED.release_year,
                              poster_path = EXCLUDED.poster_path
                """,
                (season_number, user_id, tracked_show_id),
            )
        else:
            conn.execute(
                """
                DELETE FROM season_watch_history AS h
                USING tracked_shows AS s
                WHERE s.user_id = %s AND s.id = %s
                  AND h.user_id = s.user_id
                  AND h.provider = s.provider
                  AND h.content_type = s.content_type
                  AND h.external_id = s.external_id
                  AND h.season_number = %s
                """,
                (user_id, tracked_show_id, season_number),
            )
    return bool(row[0])


def list_watched_episodes(
    user_id: int,
    tracked_show_id: int,
    season_number: int,
) -> list[int] | None:
    """Return watched episode numbers for one season; None means not owned."""
    season_number = int(season_number)
    if season_number < 0:
        raise ValueError("Season number must be >= 0.")
    with get_connection() as conn:
        owner = conn.execute(
            """
            SELECT id FROM tracked_shows
            WHERE user_id = %s AND id = %s
            """,
            (user_id, tracked_show_id),
        ).fetchone()
        if not owner:
            return None
        rows = conn.execute(
            """
            SELECT episode_number
            FROM episode_progress
            WHERE user_id = %s
              AND tracked_show_id = %s
              AND season_number = %s
              AND watched = TRUE
            ORDER BY episode_number
            """,
            (user_id, tracked_show_id, season_number),
        ).fetchall()
    return [int(row[0]) for row in rows]

# ---------------------------------------------------------------------------
# V3: episode reminder scheduling and leased delivery
# ---------------------------------------------------------------------------

def schedule_episode_reminder(
    user_id: int,
    tracked_show_id: int,
    season_number: int,
    episode_number: int,
    airing_at,
) -> int | None:
    """Schedule a reminder 30 minutes before an episode airs.

    Returns the reminder ID, or None when the show is not owned by the user
    or the reminder time has already passed. UTC-aware datetimes are expected.
    """
    season_number = int(season_number)
    episode_number = int(episode_number)
    if season_number < 0 or episode_number < 1:
        raise ValueError("Season must be >= 0 and episode number must be >= 1.")
    if getattr(airing_at, "tzinfo", None) is None:
        raise ValueError("airing_at must be timezone-aware.")

    with get_connection() as conn:
        row = conn.execute(
            """
            INSERT INTO episode_reminders
                (user_id, tracked_show_id, season_number, episode_number,
                 airing_at, scheduled_at)
            SELECT s.user_id, s.id, %s, %s, %s, %s - INTERVAL '30 minutes'
            FROM tracked_shows AS s
            WHERE s.user_id = %s
              AND s.id = %s
              AND %s - INTERVAL '30 minutes' > CURRENT_TIMESTAMP
            ON CONFLICT
                (user_id, tracked_show_id, season_number, episode_number, airing_at)
            DO UPDATE SET
                scheduled_at = CASE
                    WHEN episode_reminders.status IN ('failed', 'cancelled')
                    THEN EXCLUDED.scheduled_at
                    ELSE episode_reminders.scheduled_at
                END,
                status = 'pending',
                claimed_by = NULL,
                claimed_until = NULL,
                attempt_count = CASE
                    WHEN episode_reminders.status IN ('failed', 'cancelled')
                    THEN 0
                    ELSE episode_reminders.attempt_count
                END,
                last_error = CASE
                    WHEN episode_reminders.status IN ('failed', 'cancelled')
                    THEN NULL
                    ELSE episode_reminders.last_error
                END,
                updated_at = CURRENT_TIMESTAMP
            WHERE episode_reminders.status IN ('pending', 'failed', 'cancelled')
            RETURNING id
            """,
            (
                season_number,
                episode_number,
                airing_at,
                airing_at,
                user_id,
                tracked_show_id,
                airing_at,
            ),
        ).fetchone()
    return int(row[0]) if row else None


def cancel_episode_reminders(
    user_id: int,
    tracked_show_id: int,
    season_number: int | None = None,
    episode_number: int | None = None,
) -> int:
    """Cancel pending/processing reminders for a user's show or one episode."""
    if season_number is not None and int(season_number) < 0:
        raise ValueError("Season number must be >= 0.")
    if episode_number is not None and int(episode_number) < 1:
        raise ValueError("Episode number must be >= 1.")
    if (season_number is None) != (episode_number is None):
        raise ValueError("Provide both season_number and episode_number, or neither.")

    with get_connection() as conn:
        rows = conn.execute(
            """
            UPDATE episode_reminders
            SET status = 'cancelled',
                claimed_by = NULL,
                claimed_until = NULL,
                updated_at = CURRENT_TIMESTAMP
            WHERE user_id = %s
              AND tracked_show_id = %s
              AND status IN ('pending', 'processing')
              AND (%s::INTEGER IS NULL OR season_number = %s)
              AND (%s::INTEGER IS NULL OR episode_number = %s)
            RETURNING id
            """,
            (
                user_id,
                tracked_show_id,
                season_number,
                season_number,
                episode_number,
                episode_number,
            ),
        ).fetchall()
    return len(rows)


def claim_due_episode_reminders(
    worker_id: str,
    batch_size: int = 25,
    lease_seconds: int = 120,
) -> list[tuple[int, int, int, int, int, str, str, object]]:
    """Atomically lease due reminders; expired leases can be reclaimed.

    Returned rows are (reminder_id, user_id, show_id, season, episode,
    title, content_type, airing_at). Callers must mark success/failure using
    the same worker_id. A lease prevents simultaneous duplicate sends by
    multiple workers; Telegram delivery itself cannot be made exactly-once.
    """
    worker_id = str(worker_id).strip()
    if not worker_id or len(worker_id) > 120:
        raise ValueError("worker_id must contain 1–120 characters.")
    batch_size = max(1, min(int(batch_size), 100))
    lease_seconds = max(30, min(int(lease_seconds), 900))

    with get_connection() as conn:
        # Never leave reminders pending after the scheduled airing has passed.
        # This can happen when retries are delayed until after the episode airs.
        conn.execute(
            """
            UPDATE episode_reminders
            SET status = 'cancelled',
                claimed_by = NULL,
                claimed_until = NULL,
                updated_at = CURRENT_TIMESTAMP
            WHERE status IN ('pending', 'processing')
              AND airing_at <= CURRENT_TIMESTAMP
            """
        )
        # A worker may crash after its final lease. Close that abandoned
        # reminder instead of leaving it in processing forever.
        conn.execute(
            """
            UPDATE episode_reminders
            SET status = 'failed',
                claimed_by = NULL,
                claimed_until = NULL,
                last_error = COALESCE(last_error, 'Delivery lease expired after maximum attempts'),
                updated_at = CURRENT_TIMESTAMP
            WHERE status = 'processing'
              AND claimed_until <= CURRENT_TIMESTAMP
              AND attempt_count >= 5
            """
        )
        rows = conn.execute(
            """
            WITH due AS (
                SELECT r.id, s.title, s.content_type
                FROM episode_reminders AS r
                JOIN tracked_shows AS s
                  ON s.id = r.tracked_show_id
                 AND s.user_id = r.user_id
                WHERE (
                    (r.status = 'pending' AND r.scheduled_at <= CURRENT_TIMESTAMP)
                    OR
                    (r.status = 'processing' AND r.claimed_until <= CURRENT_TIMESTAMP)
                )
                  AND r.airing_at > CURRENT_TIMESTAMP
                  AND r.attempt_count < 5
                  AND COALESCE((
                      SELECT us.episode_reminders_enabled
                      FROM user_settings AS us WHERE us.user_id = r.user_id
                  ), TRUE) = TRUE
                ORDER BY r.scheduled_at, r.id
                LIMIT %s
                FOR UPDATE OF r SKIP LOCKED
            )
            UPDATE episode_reminders AS r
            SET status = 'processing',
                claimed_by = %s,
                claimed_until = CURRENT_TIMESTAMP + make_interval(secs => %s),
                attempt_count = r.attempt_count + 1,
                updated_at = CURRENT_TIMESTAMP
            FROM due
            WHERE r.id = due.id
            RETURNING r.id, r.user_id, r.tracked_show_id,
                      r.season_number, r.episode_number,
                      due.title, due.content_type, r.airing_at
            """,
            (batch_size, worker_id, lease_seconds),
        ).fetchall()
    return [
        (
            int(row[0]),
            int(row[1]),
            int(row[2]),
            int(row[3]),
            int(row[4]),
            str(row[5]),
            str(row[6]),
            row[7],
        )
        for row in rows
    ]


def mark_episode_reminder_sent(reminder_id: int, worker_id: str) -> bool:
    """Mark a reminder sent only if the caller still owns its active lease."""
    with get_connection() as conn:
        row = conn.execute(
            """
            UPDATE episode_reminders
            SET status = 'sent',
                sent_at = CURRENT_TIMESTAMP,
                claimed_by = NULL,
                claimed_until = NULL,
                last_error = NULL,
                updated_at = CURRENT_TIMESTAMP
            WHERE id = %s
              AND status = 'processing'
              AND claimed_by = %s
            RETURNING id
            """,
            (reminder_id, worker_id),
        ).fetchone()
    return row is not None


def mark_episode_reminder_failed(
    reminder_id: int,
    worker_id: str,
    error: str,
    max_attempts: int = 5,
) -> bool:
    """Release a failed reminder with exponential retry, or mark it failed."""
    max_attempts = max(1, min(int(max_attempts), 20))
    safe_error = str(error)[:1000]
    with get_connection() as conn:
        row = conn.execute(
            """
            UPDATE episode_reminders
            SET status = CASE
                    WHEN attempt_count >= %s THEN 'failed'
                    ELSE 'pending'
                END,
                scheduled_at = CASE
                    WHEN attempt_count >= %s THEN scheduled_at
                    ELSE CURRENT_TIMESTAMP
                         + make_interval(
                             secs => LEAST(
                                 3600,
                                 (60 * power(2, LEAST(attempt_count, 6)))::INTEGER
                             )
                         )
                END,
                claimed_by = NULL,
                claimed_until = NULL,
                last_error = %s,
                updated_at = CURRENT_TIMESTAMP
            WHERE id = %s
              AND status = 'processing'
              AND claimed_by = %s
            RETURNING id
            """,
            (max_attempts, max_attempts, safe_error, reminder_id, worker_id),
        ).fetchone()
    return row is not None

def get_watched_history_page(
    user_id: int,
    limit: int = 10,
    offset: int = 0,
) -> tuple[list[tuple[str, str, int, str, int | None, int, datetime]], int]:
    """Return watched movies and shows, newest watch activity first.

    Each row is (content_type, provider, external_id, title, release_year,
    watched_count, latest_watched_at). Series and Anime appear once with their
    watched-season count. History remains after removal from the active library.
    """
    limit = max(1, min(int(limit), 100))
    offset = max(0, int(offset))
    with get_connection() as conn:
        rows = conn.execute(
            """
            WITH history_items AS (
                SELECT 'movie'::TEXT AS content_type, 'tmdb'::TEXT AS provider,
                       movie_id::BIGINT AS external_id, title, release_year,
                       1::INTEGER AS watched_count, watched_at AS latest_watched_at
                FROM movie_watch_history
                WHERE user_id = %s

                UNION ALL

                SELECT content_type, provider, external_id, MAX(title), MAX(release_year),
                       COUNT(*)::INTEGER, MAX(watched_at)
                FROM season_watch_history
                WHERE user_id = %s
                GROUP BY content_type, provider, external_id
            )
            SELECT content_type, provider, external_id, title, release_year,
                   watched_count, latest_watched_at
            FROM history_items
            ORDER BY latest_watched_at DESC, content_type, external_id DESC
            LIMIT %s OFFSET %s
            """,
            (user_id, user_id, limit, offset),
        ).fetchall()
        count_row = conn.execute(
            """
            SELECT
                (SELECT COUNT(*) FROM movie_watch_history WHERE user_id = %s)
                +
                (SELECT COUNT(*) FROM (
                    SELECT provider, content_type, external_id
                    FROM season_watch_history
                    WHERE user_id = %s
                    GROUP BY provider, content_type, external_id
                ) AS watched_shows)
            """,
            (user_id, user_id),
        ).fetchone()

    parsed = [
        (
            str(row[0]), str(row[1]), int(row[2]), str(row[3]),
            int(row[4]) if row[4] is not None else None,
            int(row[5]), row[6],
        )
        for row in rows
    ]
    return parsed, int(count_row[0])


def get_library_page(
    user_id: int,
    group_id: int | None = None,
    content_type: str | None = None,
    limit: int = 10,
    offset: int = 0,
    status_filter: str = "all",
) -> tuple[list[tuple[str, int, str, int | None, str, int, int | None, int | None, str, int]], int]:
    """Return a combined, newest-first page of movies, series and anime.

    content_type accepts None/'all', 'movie', 'series', 'anime', or 'shows'.
    Each row is (type, item_id, title, year, status, watched_seasons,
    total_seasons, total_episodes, group_name, group_id). For movies, watched_count is 0 or 1.
    """
    if content_type == "all":
        content_type = None
    if content_type not in {None, "movie", "series", "anime", "shows"}:
        raise ValueError("Unsupported library content type.")
    allowed_statuses = {
        "all", "watched", "unwatched", "plan_to_watch", "watching",
        "completed", "on_hold", "dropped",
    }
    status_filter = str(status_filter or "all").strip().lower()
    if status_filter not in allowed_statuses:
        raise ValueError("Unsupported library status filter.")
    limit = max(1, min(int(limit), 100))
    offset = max(0, int(offset))

    with get_connection() as conn:
        rows = conn.execute(
            """
            WITH library_items AS (
                SELECT
                    'movie'::TEXT AS content_type,
                    w.movie_id::BIGINT AS item_id,
                    w.title,
                    w.release_year,
                    CASE WHEN w.watched THEN 'watched' ELSE 'unwatched' END::TEXT AS status,
                    CASE WHEN w.watched THEN 1 ELSE 0 END::INTEGER AS watched_count,
                    NULL::INTEGER AS total_seasons,
                    NULL::INTEGER AS total_episodes,
                    g.name AS group_name,
                    w.group_id AS group_id,
                    w.added_at AS sort_at
                FROM watchlist AS w
                JOIN watchlist_groups AS g
                  ON g.user_id = w.user_id AND g.id = w.group_id
                WHERE w.user_id = %s
                  AND (%s::BIGINT IS NULL OR w.group_id = %s)

                UNION ALL

                SELECT
                    s.content_type,
                    s.id AS item_id,
                    s.title,
                    s.release_year,
                    s.status,
                    (
                        SELECT COUNT(*)::INTEGER
                        FROM season_progress AS sp
                        WHERE sp.user_id = s.user_id
                          AND sp.tracked_show_id = s.id
                          AND sp.watched = TRUE
                    ) AS watched_count,
                    s.total_seasons,
                    s.total_episodes,
                    g.name AS group_name,
                    s.group_id AS group_id,
                    s.created_at AS sort_at
                FROM tracked_shows AS s
                JOIN watchlist_groups AS g
                  ON g.user_id = s.user_id AND g.id = s.group_id
                WHERE s.user_id = %s
                  AND (%s::BIGINT IS NULL OR s.group_id = %s)
            )
            SELECT content_type, item_id, title, release_year, status,
                   watched_count, total_seasons, total_episodes, group_name, group_id
            FROM library_items
            WHERE (
                %s::TEXT IS NULL
                OR content_type = %s
                OR (%s::TEXT = 'shows' AND content_type IN ('series', 'anime'))
            )
              AND (%s::TEXT = 'all' OR status = %s)
            ORDER BY sort_at DESC, content_type, item_id DESC
            LIMIT %s OFFSET %s
            """,
            (
                user_id, group_id, group_id,
                user_id, group_id, group_id,
                content_type, content_type, content_type,
                status_filter, status_filter,
                limit, offset,
            ),
        ).fetchall()

        if content_type is None:
            count_row = conn.execute(
                """
                SELECT
                    (SELECT COUNT(*) FROM watchlist AS w
                     WHERE w.user_id = %s
                       AND (%s::BIGINT IS NULL OR w.group_id = %s)
                       AND (%s::TEXT = 'all' OR (CASE WHEN w.watched THEN 'watched' ELSE 'unwatched' END) = %s))
                    +
                    (SELECT COUNT(*) FROM tracked_shows AS s
                     WHERE s.user_id = %s
                       AND (%s::BIGINT IS NULL OR s.group_id = %s)
                       AND (%s::TEXT = 'all' OR s.status = %s))
                """,
                (
                    user_id, group_id, group_id, status_filter, status_filter,
                    user_id, group_id, group_id, status_filter, status_filter,
                ),
            ).fetchone()
        elif content_type == "movie":
            count_row = conn.execute(
                """
                SELECT COUNT(*) FROM watchlist
                WHERE user_id = %s
                  AND (%s::BIGINT IS NULL OR group_id = %s)
                  AND (%s::TEXT = 'all' OR (CASE WHEN watched THEN 'watched' ELSE 'unwatched' END) = %s)
                """,
                (user_id, group_id, group_id, status_filter, status_filter),
            ).fetchone()
        elif content_type == "shows":
            count_row = conn.execute(
                """
                SELECT COUNT(*) FROM tracked_shows
                WHERE user_id = %s
                  AND (%s::BIGINT IS NULL OR group_id = %s)
                  AND (%s::TEXT = 'all' OR status = %s)
                """,
                (user_id, group_id, group_id, status_filter, status_filter),
            ).fetchone()
        else:
            count_row = conn.execute(
                """
                SELECT COUNT(*) FROM tracked_shows
                WHERE user_id = %s
                  AND (%s::BIGINT IS NULL OR group_id = %s)
                  AND content_type = %s
                  AND (%s::TEXT = 'all' OR status = %s)
                """,
                (user_id, group_id, group_id, content_type, status_filter, status_filter),
            ).fetchone()

    parsed = [
        (
            str(row[0]),
            int(row[1]),
            str(row[2]),
            int(row[3]) if row[3] is not None else None,
            str(row[4]),
            int(row[5]),
            int(row[6]) if row[6] is not None else None,
            int(row[7]) if row[7] is not None else None,
            str(row[8]),
            int(row[9]),
        )
        for row in rows
    ]
    return parsed, int(count_row[0])


def update_tracked_show_totals(
    user_id: int,
    tracked_show_id: int,
    total_seasons: int | None,
    total_episodes: int | None,
) -> bool:
    """Refresh provider totals without changing season-watch progress."""
    if total_seasons is not None and int(total_seasons) < 0:
        raise ValueError("total_seasons must be >= 0.")
    if total_episodes is not None and int(total_episodes) < 0:
        raise ValueError("total_episodes must be >= 0.")
    with get_connection() as conn:
        row = conn.execute(
            """
            UPDATE tracked_shows
            SET total_seasons = COALESCE(%s, total_seasons),
                total_episodes = COALESCE(%s, total_episodes),
                updated_at = CURRENT_TIMESTAMP
            WHERE user_id = %s AND id = %s
            RETURNING id
            """,
            (total_seasons, total_episodes, user_id, tracked_show_id),
        ).fetchone()
    return bool(row)


def get_user_settings(user_id: int) -> dict[str, bool]:
    """Return independent notification preferences."""
    with get_connection() as conn:
        row = conn.execute(
            """
            SELECT episode_reminders_enabled, movie_reminders_enabled,
                   bot_updates_enabled
            FROM user_settings WHERE user_id = %s
            """,
            (user_id,),
        ).fetchone()
    if not row:
        return {
            "episode_reminders_enabled": True,
            "movie_reminders_enabled": True,
            "bot_updates_enabled": True,
        }
    return {
        "episode_reminders_enabled": bool(row[0]),
        "movie_reminders_enabled": bool(row[1]),
        "bot_updates_enabled": bool(row[2]),
    }


def set_notification_preference(
    user_id: int, preference: str, enabled: bool
) -> bool:
    """Persist one supported notification preference without changing the others."""
    columns = {
        "movie": "movie_reminders_enabled",
        "updates": "bot_updates_enabled",
    }
    column = columns.get(str(preference))
    if column is None:
        raise ValueError("Unsupported notification preference.")
    with get_connection() as conn:
        conn.execute(
            f"""
            INSERT INTO user_settings (user_id, {column})
            VALUES (%s, %s)
            ON CONFLICT (user_id) DO UPDATE SET
                {column} = EXCLUDED.{column},
                updated_at = CURRENT_TIMESTAMP
            """,
            (user_id, bool(enabled)),
        )
    return bool(enabled)


def set_episode_reminders_enabled(user_id: int, enabled: bool) -> bool:
    """Persist the user's reminder choice and cancel unsent reminders when disabled."""
    with get_connection() as conn:
        conn.execute(
            """
            INSERT INTO user_settings (user_id, episode_reminders_enabled)
            VALUES (%s, %s)
            ON CONFLICT (user_id) DO UPDATE SET
                episode_reminders_enabled = EXCLUDED.episode_reminders_enabled,
                updated_at = CURRENT_TIMESTAMP
            """,
            (user_id, bool(enabled)),
        )
        if not enabled:
            conn.execute(
                """
                UPDATE episode_reminders
                SET status = 'cancelled', claimed_by = NULL, claimed_until = NULL,
                    updated_at = CURRENT_TIMESTAMP
                WHERE user_id = %s AND status IN ('pending', 'processing')
                """,
                (user_id,),
            )
    return bool(enabled)
