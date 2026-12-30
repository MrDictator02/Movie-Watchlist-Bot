import os

import psycopg


def get_connection():
    database_url = os.getenv("DATABASE_URL")
    if not database_url:
        raise RuntimeError("Missing DATABASE_URL environment variable.")

    # Use the Neon connection string from its dashboard.
    # It normally includes sslmode=require.
    return psycopg.connect(database_url, connect_timeout=10)


def init_db() -> None:
    with get_connection() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS watchlist (
                id SERIAL PRIMARY KEY,
                user_id BIGINT NOT NULL,
                movie_id INTEGER NOT NULL,
                title TEXT NOT NULL,
                release_year INTEGER,
                poster_path TEXT,
                watched BOOLEAN NOT NULL DEFAULT FALSE,
                added_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                UNIQUE (user_id, movie_id)
            );
            """
        )


def add_movie(
    user_id,
    movie_id,
    title,
    release_year=None,
    poster_path=None,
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


def get_watchlist(user_id):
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


def mark_watched(user_id, movie_id) -> bool:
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


def remove_movie(user_id, movie_id) -> bool:
    with get_connection() as conn:
        result = conn.execute(
            """
            DELETE FROM watchlist
            WHERE user_id = %s AND movie_id = %s
            """,
            (user_id, movie_id),
        )

    return result.rowcount > 0
