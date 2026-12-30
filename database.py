"""PostgreSQL persistence for the Movie Watchlist Telegram bot."""

from __future__ import annotations

import os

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
                created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
                CONSTRAINT watchlist_groups_name_length
                    CHECK (length(name) BETWEEN 1 AND 40)
            )
            """
        )
        conn.execute(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS watchlist_groups_user_lower_name_idx
            ON watchlist_groups (user_id, LOWER(name))
            """
        )
        conn.execute(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS watchlist_groups_user_id_id_idx
            ON watchlist_groups (user_id, id)
            """
        )

        # V3 tables: series and anime share the existing user-owned groups.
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
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS tracked_shows_user_group_created_idx
            ON tracked_shows (user_id, group_id, created_at DESC)
            """
        )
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
            CREATE INDEX IF NOT EXISTS episode_progress_show_watched_idx
            ON episode_progress (user_id, tracked_show_id, watched)
            """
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


def ensure_general_group(user_id: int) -> int:
    with get_connection() as conn:
        row = conn.execute(
            """
            INSERT INTO watchlist_groups (user_id, name)
            VALUES (%s, 'General')
            ON CONFLICT DO NOTHING
            RETURNING id
            """,
            (user_id,),
        ).fetchone()
        if row:
            return int(row[0])

        row = conn.execute(
            """
            SELECT id
            FROM watchlist_groups
            WHERE user_id = %s AND LOWER(name) = 'general'
            """,
            (user_id,),
        ).fetchone()
        if not row:
            raise RuntimeError("Could not create or find the General watchlist group.")
        return int(row[0])


def list_groups(user_id: int) -> list[tuple[int, str, int]]:
    ensure_general_group(user_id)
    with get_connection() as conn:
        rows = conn.execute(
            """
            SELECT g.id, g.name,
                   (COUNT(DISTINCT w.id) + COUNT(DISTINCT s.id))::int AS item_count
            FROM watchlist_groups AS g
            LEFT JOIN watchlist AS w
              ON w.user_id = g.user_id AND w.group_id = g.id
            LEFT JOIN tracked_shows AS s
              ON s.user_id = g.user_id AND s.group_id = g.id
            WHERE g.user_id = %s
            GROUP BY g.id, g.name
            ORDER BY CASE WHEN LOWER(g.name) = 'general' THEN 0 ELSE 1 END,
                     LOWER(g.name)
            """,
            (user_id,),
        ).fetchall()
    return [(int(row[0]), str(row[1]), int(row[2])) for row in rows]


def get_group(user_id: int, group_id: int) -> tuple[int, str] | None:
    with get_connection() as conn:
        row = conn.execute(
            """
            SELECT id, name
            FROM watchlist_groups
            WHERE user_id = %s AND id = %s
            """,
            (user_id, group_id),
        ).fetchone()
    return (int(row[0]), str(row[1])) if row else None


def find_group(user_id: int, name: str) -> tuple[int, str] | None:
    with get_connection() as conn:
        row = conn.execute(
            """
            SELECT id, name
            FROM watchlist_groups
            WHERE user_id = %s AND LOWER(name) = LOWER(%s)
            """,
            (user_id, name.strip()),
        ).fetchone()
    return (int(row[0]), str(row[1])) if row else None


def create_group(user_id: int, name: str) -> tuple[int, str] | None:
    """Create a group; return None if a case-insensitive duplicate exists."""
    ensure_general_group(user_id)
    with get_connection() as conn:
        row = conn.execute(
            """
            INSERT INTO watchlist_groups (user_id, name)
            VALUES (%s, %s)
            ON CONFLICT DO NOTHING
            RETURNING id, name
            """,
            (user_id, name.strip()),
        ).fetchone()
    return (int(row[0]), str(row[1])) if row else None


def delete_group(user_id: int, group_id: int) -> tuple[bool, int, str | None]:
    """Delete a non-General group and move its movies to General atomically."""
    with get_connection() as conn:
        group = conn.execute(
            """
            SELECT id, name FROM watchlist_groups
            WHERE user_id = %s AND id = %s
            """,
            (user_id, group_id),
        ).fetchone()
        if not group:
            return False, 0, None

        group_name = str(group[1])
        if group_name.casefold() == "general":
            return False, 0, group_name

        general = conn.execute(
            """
            SELECT id FROM watchlist_groups
            WHERE user_id = %s AND LOWER(name) = 'general'
            """,
            (user_id,),
        ).fetchone()
        if not general:
            raise RuntimeError("The General group is missing.")

        moved_rows = conn.execute(
            """
            UPDATE watchlist
            SET group_id = %s
            WHERE user_id = %s AND group_id = %s
            RETURNING movie_id
            """,
            (int(general[0]), user_id, group_id),
        ).fetchall()
        moved_shows = conn.execute(
            """
            UPDATE tracked_shows
            SET group_id = %s, updated_at = CURRENT_TIMESTAMP
            WHERE user_id = %s AND group_id = %s
            RETURNING id
            """,
            (int(general[0]), user_id, group_id),
        ).fetchall()
        conn.execute(
            "DELETE FROM watchlist_groups WHERE user_id = %s AND id = %s",
            (user_id, group_id),
        )
    return True, len(moved_rows) + len(moved_shows), group_name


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
            WHERE user_id = %s AND id = %s
            """,
            (user_id, group_id),
        ).fetchone()
        if not group:
            return "invalid_group", None

        inserted = conn.execute(
            """
            INSERT INTO watchlist
                (user_id, movie_id, title, release_year, poster_path, group_id)
            VALUES (%s, %s, %s, %s, %s, %s)
            ON CONFLICT (user_id, movie_id) DO NOTHING
            RETURNING movie_id
            """,
            (user_id, movie_id, title, release_year, poster_path, group_id),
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
            WHERE user_id = %s AND id = %s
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
    """Toggle watched state; return the new state, or None if not owned/found."""
    with get_connection() as conn:
        row = conn.execute(
            """
            UPDATE watchlist
            SET watched = NOT watched
            WHERE user_id = %s AND movie_id = %s AND group_id = %s
            RETURNING watched
            """,
            (user_id, movie_id, group_id),
        ).fetchone()
    return bool(row[0]) if row else None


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
