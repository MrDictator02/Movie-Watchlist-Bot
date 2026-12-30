import os

import psycopg


def get_connection() -> psycopg.Connection:
    database_url = os.getenv("DATABASE_URL")
    if not database_url:
        raise RuntimeError("Missing DATABASE_URL environment variable.")

    # Use the connection string from Neon. It should include sslmode=require.
    return psycopg.connect(database_url, connect_timeout=10)


def init_db() -> None:
    """Create the watchlist table and its lookup index if they do not exist."""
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
            );
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS watchlist_user_added_at_idx
            ON watchlist (user_id, added_at DESC);
            """
        )


def add_movie(
    user_id: int,
    movie_id: int,
    title: str,
    release_year: int | None = None,
    poster_path: str | None = None,
) -> bool:
    with get_connection() as conn:
        row = conn.execute(
            """
            INSERT INTO watchlist
                (user_id, movie_id, title, release_year, poster_path)
            VALUES (%s, %s, %s, %s, %s)
            ON CONFLICT (user_id, movie_id) DO NOTHING
            RETURNING movie_id
            """,
            (user_id, movie_id, title, release_year, poster_path),
        ).fetchone()

    return row is not None


def get_watchlist(user_id: int) -> list[tuple]:
    with get_connection() as conn:
        rows = conn.execute(
            """
            SELECT movie_id, title, release_year, watched
            FROM watchlist
            WHERE user_id = %s
            ORDER BY added_at DESC
            """,
            (user_id,),
        ).fetchall()

    return rows


def mark_watched(user_id: int, movie_id: int) -> bool:
    with get_connection() as conn:
        result = conn.execute(
            """
            UPDATE watchlist
            SET watched = TRUE
            WHERE user_id = %s AND movie_id = %s
            """,
            (user_id, movie_id),
        )

    return result.rowcount > 0


def remove_movie(user_id: int, movie_id: int) -> bool:
    with get_connection() as conn:
        result = conn.execute(
            """
            DELETE FROM watchlist
            WHERE user_id = %s AND movie_id = %s
            """,
            (user_id, movie_id),
        )

    return result.rowcount > 0
