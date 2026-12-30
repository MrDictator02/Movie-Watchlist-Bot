
import os
import psycopg


def add_movie(user_id, movie_id, title, release_year=None, poster_path=None):
    database_url = os.getenv("DATABASE_URL")

    with psycopg.connect(database_url) as conn:
        conn.execute(
            """
            INSERT INTO watchlist
                (user_id, movie_id, title, release_year, poster_path)
            VALUES (%s, %s, %s, %s, %s)
            ON CONFLICT (user_id, movie_id) DO NOTHING
            """,
            (user_id, movie_id, title, release_year, poster_path)
        )


def get_watchlist(user_id):
    database_url = os.getenv("DATABASE_URL")

    with psycopg.connect(database_url) as conn:
        rows = conn.execute(
            """
            SELECT movie_id, title, release_year, watched
            FROM watchlist
            WHERE user_id = %s
            ORDER BY added_at DESC
            """,
            (user_id,)
        ).fetchall()

    return rows


def mark_watched(user_id, movie_id):
    database_url = os.getenv("DATABASE_URL")

    with psycopg.connect(database_url) as conn:
        result = conn.execute(
            """
            UPDATE watchlist
            SET watched = TRUE
            WHERE user_id = %s AND movie_id = %s
            """,
            (user_id, movie_id)
        )

    return result.rowcount > 0

