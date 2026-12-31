from __future__ import annotations

import os
import unittest
import uuid

import psycopg
from psycopg import errors, sql
from psycopg.conninfo import make_conninfo

import database


@unittest.skipUnless(
    os.getenv("TEST_DATABASE_URL"),
    "PostgreSQL migration tests run only when TEST_DATABASE_URL is configured.",
)
class PostgresMigrationSafetyTests(unittest.TestCase):
    """Exercise init_db against a disposable, per-test PostgreSQL schema."""

    @classmethod
    def setUpClass(cls):
        cls.test_database_url = os.environ["TEST_DATABASE_URL"]
        cls.previous_database_url = os.environ.get("DATABASE_URL")
        database.close_pool()

    @classmethod
    def tearDownClass(cls):
        database.close_pool()
        if cls.previous_database_url is None:
            os.environ.pop("DATABASE_URL", None)
        else:
            os.environ["DATABASE_URL"] = cls.previous_database_url

    def setUp(self):
        database.close_pool()
        self.schema = "migration_test_" + uuid.uuid4().hex
        with psycopg.connect(self.test_database_url, autocommit=True) as admin:
            admin.execute(
                sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(self.schema))
            )
        # Each connection used by this test is confined to its own disposable
        # schema. No test can see or mutate tables used by the bot's other tests.
        self.schema_database_url = make_conninfo(
            self.test_database_url,
            options=f"-c search_path={self.schema}",
        )
        os.environ["DATABASE_URL"] = self.schema_database_url

    def tearDown(self):
        database.close_pool()
        with psycopg.connect(self.test_database_url, autocommit=True) as admin:
            admin.execute(
                sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(self.schema))
            )

    def create_legacy_v2_watchlist(self):
        """Create the V2 movie table shape, before V3 group_id existed."""
        with database.get_connection() as conn:
            conn.execute(
                """
                CREATE TABLE watchlist (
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
                INSERT INTO watchlist
                    (user_id, movie_id, title, release_year, poster_path, watched)
                VALUES
                    (101, 9001, 'Watched legacy movie', 2020, '/watched.jpg', TRUE),
                    (101, 9002, 'Unwatched legacy movie', 2021, '/unwatched.jpg', FALSE),
                    (202, 9001, 'Other user movie', 2022, NULL, TRUE)
                """
            )

    def test_fresh_install_creates_schema(self):
        database.init_db()
        with database.get_connection() as conn:
            tables = {
                row[0]
                for row in conn.execute(
                    """
                    SELECT table_name
                    FROM information_schema.tables
                    WHERE table_schema = current_schema()
                    """
                ).fetchall()
            }
            self.assertTrue(
                {
                    "watchlist",
                    "watchlist_groups",
                    "tracked_shows",
                    "episode_progress",
                    "movie_watch_history",
                    "episode_watch_history",
                }.issubset(tables)
            )
            self.assertEqual(
                conn.execute("SELECT COUNT(*) FROM watchlist").fetchone()[0],
                0,
            )

    def test_v2_upgrade_preserves_movies_and_backfills_watched_history(self):
        self.create_legacy_v2_watchlist()

        database.init_db()

        with database.get_connection() as conn:
            movies = conn.execute(
                """
                SELECT user_id, movie_id, title, release_year, poster_path,
                       watched, group_id
                FROM watchlist
                ORDER BY user_id, movie_id
                """
            ).fetchall()
            self.assertEqual(len(movies), 3)
            self.assertEqual(
                [(row[0], row[1], row[2], row[3], row[4], row[5]) for row in movies],
                [
                    (101, 9001, "Watched legacy movie", 2020, "/watched.jpg", True),
                    (101, 9002, "Unwatched legacy movie", 2021, "/unwatched.jpg", False),
                    (202, 9001, "Other user movie", 2022, None, True),
                ],
            )
            self.assertTrue(all(row[6] is not None for row in movies))
            groups = conn.execute(
                """
                SELECT user_id, COUNT(*)
                FROM watchlist_groups
                WHERE LOWER(name) = 'general'
                GROUP BY user_id
                ORDER BY user_id
                """
            ).fetchall()
            self.assertEqual(groups, [(101, 1), (202, 1)])
            history = conn.execute(
                """
                SELECT user_id, movie_id, title
                FROM movie_watch_history
                ORDER BY user_id, movie_id
                """
            ).fetchall()
            self.assertEqual(
                history,
                [
                    (101, 9001, "Watched legacy movie"),
                    (202, 9001, "Other user movie"),
                ],
            )

    def test_second_migration_run_is_idempotent_and_preserves_custom_group(self):
        self.create_legacy_v2_watchlist()
        database.init_db()

        with database.get_connection() as conn:
            group_id = conn.execute(
                """
                INSERT INTO watchlist_groups (user_id, name)
                VALUES (101, 'Custom')
                RETURNING id
                """
            ).fetchone()[0]
            conn.execute(
                "UPDATE watchlist SET group_id = %s WHERE user_id = 101 AND movie_id = 9002",
                (group_id,),
            )

        database.init_db()

        with database.get_connection() as conn:
            self.assertEqual(
                conn.execute(
                    "SELECT group_id FROM watchlist WHERE user_id = 101 AND movie_id = 9002"
                ).fetchone()[0],
                group_id,
            )
            self.assertEqual(
                conn.execute(
                    """
                    SELECT COUNT(*) FROM watchlist_groups
                    WHERE user_id = 101 AND LOWER(name) = 'general'
                    """
                ).fetchone()[0],
                1,
            )
            self.assertEqual(
                conn.execute("SELECT COUNT(*) FROM watchlist").fetchone()[0],
                3,
            )
            self.assertEqual(
                conn.execute("SELECT COUNT(*) FROM movie_watch_history").fetchone()[0],
                2,
            )

    def test_composite_foreign_keys_reject_cross_user_group_and_progress_links(self):
        database.init_db()
        with database.get_connection() as conn:
            conn.execute(
                "INSERT INTO watchlist_groups (user_id, name) VALUES (101, 'General'), (202, 'General')"
            )
            group_202 = conn.execute(
                "SELECT id FROM watchlist_groups WHERE user_id = 202"
            ).fetchone()[0]

        with self.assertRaises(errors.ForeignKeyViolation):
            with database.get_connection() as conn:
                conn.execute(
                    """
                    INSERT INTO watchlist (user_id, movie_id, title, group_id)
                    VALUES (101, 9001, 'Cross-user movie', %s)
                    """,
                    (group_202,),
                )

        with self.assertRaises(errors.ForeignKeyViolation):
            with database.get_connection() as conn:
                conn.execute(
                    """
                    INSERT INTO tracked_shows
                        (user_id, group_id, provider, content_type, external_id, title)
                    VALUES (101, %s, 'tmdb', 'series', 7001, 'Cross-user show')
                    """,
                    (group_202,),
                )

        with database.get_connection() as conn:
            group_101 = conn.execute(
                "SELECT id FROM watchlist_groups WHERE user_id = 101"
            ).fetchone()[0]
            show_id = conn.execute(
                """
                INSERT INTO tracked_shows
                    (user_id, group_id, provider, content_type, external_id, title)
                VALUES (101, %s, 'tmdb', 'series', 7002, 'Owned show')
                RETURNING id
                """,
                (group_101,),
            ).fetchone()[0]

        with self.assertRaises(errors.ForeignKeyViolation):
            with database.get_connection() as conn:
                conn.execute(
                    """
                    INSERT INTO episode_progress
                        (user_id, tracked_show_id, episode_number)
                    VALUES (202, %s, 1)
                    """,
                    (show_id,),
                )

    def test_failed_upgrade_rolls_back_schema_and_data_changes(self):
        self.create_legacy_v2_watchlist()
        with database.get_connection() as conn:
            conn.execute(
                """
                CREATE FUNCTION reject_legacy_backfill() RETURNS trigger
                LANGUAGE plpgsql AS $$
                BEGIN
                    RAISE EXCEPTION 'intentional migration rollback test';
                END;
                $$
                """
            )
            conn.execute(
                """
                CREATE TRIGGER reject_legacy_backfill_trigger
                BEFORE UPDATE ON watchlist
                FOR EACH ROW EXECUTE FUNCTION reject_legacy_backfill()
                """
            )

        with self.assertRaises(psycopg.Error):
            database.init_db()

        database.close_pool()
        with psycopg.connect(self.schema_database_url) as conn:
            self.assertFalse(
                conn.execute(
                    """
                    SELECT EXISTS (
                        SELECT 1 FROM information_schema.tables
                        WHERE table_schema = current_schema()
                          AND table_name = 'watchlist_groups'
                    )
                    """
                ).fetchone()[0]
            )
            self.assertFalse(
                conn.execute(
                    """
                    SELECT EXISTS (
                        SELECT 1 FROM information_schema.columns
                        WHERE table_schema = current_schema()
                          AND table_name = 'watchlist'
                          AND column_name = 'group_id'
                    )
                    """
                ).fetchone()[0]
            )
            self.assertEqual(
                conn.execute(
                    "SELECT COUNT(*) FROM watchlist WHERE user_id IN (101, 202)"
                ).fetchone()[0],
                3,
            )


    def test_first_group_scope_split_copies_groups_and_remaps_existing_shows(self):
        database.init_db()
        movie_group = database.create_group(101, "Sci-Fi", "movie")
        self.assertIsNotNone(movie_group)
        movie_group_id = movie_group[0]

        with database.get_connection() as conn:
            show_id = conn.execute(
                """
                INSERT INTO tracked_shows
                    (user_id, group_id, provider, content_type, external_id, title)
                VALUES (101, %s, 'tmdb', 'series', 7001, 'Legacy grouped show')
                RETURNING id
                """,
                (movie_group_id,),
            ).fetchone()[0]
            # Simulate a pre-split database: old groups are all movie-scoped,
            # and the one-time migration marker has not yet been written.
            conn.execute(
                "DELETE FROM schema_migrations "
                "WHERE version = '20261231_split_movie_show_groups'"
            )

        database.init_db()

        with database.get_connection() as conn:
            movie_group_after = conn.execute(
                """
                SELECT id FROM watchlist_groups
                WHERE user_id = 101 AND group_type = 'movie'
                  AND LOWER(name) = 'sci-fi'
                """
            ).fetchone()
            series_group_after = conn.execute(
                """
                SELECT id FROM watchlist_groups
                WHERE user_id = 101 AND group_type = 'series'
                  AND LOWER(name) = 'sci-fi'
                """
            ).fetchone()
            anime_group_after = conn.execute(
                """
                SELECT id FROM watchlist_groups
                WHERE user_id = 101 AND group_type = 'anime'
                  AND LOWER(name) = 'sci-fi'
                """
            ).fetchone()
            legacy_groups = conn.execute(
                "SELECT COUNT(*) FROM watchlist_groups WHERE user_id = 101 AND group_type = 'shows'"
            ).fetchone()[0]
            remapped_group = conn.execute(
                "SELECT group_id FROM tracked_shows WHERE user_id = 101 AND id = %s",
                (show_id,),
            ).fetchone()

        self.assertIsNotNone(movie_group_after)
        self.assertIsNotNone(series_group_after)
        self.assertIsNotNone(anime_group_after)
        self.assertNotEqual(movie_group_after[0], series_group_after[0])
        self.assertNotEqual(series_group_after[0], anime_group_after[0])
        self.assertEqual(movie_group_after[0], movie_group_id)
        self.assertEqual(remapped_group[0], series_group_after[0])
        self.assertEqual(legacy_groups, 0)


    def test_delete_movie_group_moves_entries_and_preserves_favourites(self):
        database.init_db()
        user_id = 7331
        custom = database.create_group(user_id, "Temporary", "movie")
        self.assertIsNotNone(custom)
        groups = database.list_groups(user_id, "movie")
        general = next((item[:2] for item in groups if item[1].casefold() == "general"), None)
        self.assertIsNotNone(general)
        group_id = custom[0]
        self.assertEqual(
            database.add_movie(user_id, 8001, "Test Movie", 2024, None, group_id)[0],
            "added",
        )
        self.assertTrue(
            database.set_movie_favourite(user_id, 8001, "Test Movie", 2024, None, True)
        )

        success, removed_count, name = database.delete_movie_group(user_id, group_id)

        self.assertTrue(success)
        self.assertEqual(removed_count, 1)
        self.assertEqual(name, "Temporary")
        self.assertIsNone(database.get_group(user_id, group_id, "movie"))
        self.assertIsNotNone(database.get_group(user_id, general[0], "movie"))
        self.assertEqual(database.get_movie_preference(user_id, 8001)[0], True)
        self.assertEqual(database.get_watchlist_page(user_id, general[0], 5, 0)[2], 1)

    def test_delete_movie_group_cannot_delete_general(self):
        database.init_db()
        user_id = 7332
        groups = database.list_groups(user_id, "movie")
        general = next((item[:2] for item in groups if item[1].casefold() == "general"), None)
        self.assertIsNotNone(general)
        success, removed_count, name = database.delete_movie_group(user_id, general[0])
        self.assertFalse(success)
        self.assertEqual(removed_count, 0)
        self.assertEqual(name, "General")
        self.assertIsNotNone(database.get_group(user_id, general[0], "movie"))


    def test_delete_groups_moves_entries_to_general_and_preserves_progress(self):
        database.init_db()
        user_id = 7441
        movie_group = database.create_group(user_id, "Movie Temp", "movie")
        series_group = database.create_group(user_id, "Series Temp", "series")
        self.assertIsNotNone(movie_group)
        self.assertIsNotNone(series_group)
        movie_general = database.ensure_general_group(user_id, "movie")
        series_general = database.ensure_general_group(user_id, "series")

        with database.get_connection() as conn:
            conn.execute(
                """
                INSERT INTO watchlist
                    (user_id, movie_id, title, release_year, watched, group_id)
                VALUES (%s, 8101, 'Preserved Movie', 2022, TRUE, %s)
                """,
                (user_id, movie_group[0]),
            )
            conn.execute(
                """
                INSERT INTO movie_preferences
                    (user_id, movie_id, title, is_favorite)
                VALUES (%s, 8101, 'Preserved Movie', TRUE)
                """,
                (user_id,),
            )
            tracked_show_id = conn.execute(
                """
                INSERT INTO tracked_shows
                    (user_id, group_id, provider, content_type, external_id, title)
                VALUES (%s, %s, 'tmdb', 'series', 8102, 'Preserved Series')
                RETURNING id
                """,
                (user_id, series_group[0]),
            ).fetchone()[0]
            conn.execute(
                """
                INSERT INTO season_progress
                    (user_id, tracked_show_id, season_number, watched, watched_at)
                VALUES (%s, %s, 1, TRUE, CURRENT_TIMESTAMP)
                """,
                (user_id, tracked_show_id),
            )
            conn.execute(
                """
                INSERT INTO season_watch_history
                    (user_id, provider, content_type, external_id, title,
                     season_number, watched_at)
                VALUES (%s, 'tmdb', 'series', 8102, 'Preserved Series', 1, CURRENT_TIMESTAMP)
                """,
                (user_id,),
            )

        movie_result = database.delete_group(user_id, movie_group[0], "movie")
        series_result = database.delete_group(user_id, series_group[0], "series")

        self.assertEqual(movie_result, (True, 1, "Movie Temp"))
        self.assertEqual(series_result, (True, 1, "Series Temp"))
        self.assertIsNone(database.get_group(user_id, movie_group[0], "movie"))
        self.assertIsNone(database.get_group(user_id, series_group[0], "series"))
        with database.get_connection() as conn:
            movie = conn.execute(
                """
                SELECT group_id, watched FROM watchlist
                WHERE user_id = %s AND movie_id = 8101
                """,
                (user_id,),
            ).fetchone()
            favourite = conn.execute(
                "SELECT is_favorite FROM movie_preferences WHERE user_id = %s AND movie_id = 8101",
                (user_id,),
            ).fetchone()
            show = conn.execute(
                "SELECT group_id FROM tracked_shows WHERE user_id = %s AND id = %s",
                (user_id, tracked_show_id),
            ).fetchone()
            progress = conn.execute(
                """
                SELECT watched FROM season_progress
                WHERE user_id = %s AND tracked_show_id = %s AND season_number = 1
                """,
                (user_id, tracked_show_id),
            ).fetchone()
            history = conn.execute(
                """
                SELECT COUNT(*) FROM season_watch_history
                WHERE user_id = %s AND external_id = 8102 AND season_number = 1
                """,
                (user_id,),
            ).fetchone()[0]

        self.assertEqual(movie, (movie_general, True))
        self.assertEqual(favourite, (True,))
        self.assertEqual(show, (series_general,))
        self.assertEqual(progress, (True,))
        self.assertEqual(history, 1)


    def test_explicit_watched_state_updates_are_idempotent(self):
        database.init_db()
        user_id = 7551
        movie_group = database.create_group(user_id, "Watched Movie", "movie")
        series_group = database.create_group(user_id, "Watched Series", "series")
        self.assertIsNotNone(movie_group)
        self.assertIsNotNone(series_group)
        self.assertEqual(
            database.add_movie(user_id, 8201, "Idempotent Movie", 2024, None, movie_group[0])[0],
            "added",
        )
        self.assertTrue(database.set_movie_watched(user_id, 8201, movie_group[0], True))
        with database.get_connection() as conn:
            first_movie_time = conn.execute(
                "SELECT watched_at FROM movie_watch_history WHERE user_id = %s AND movie_id = 8201",
                (user_id,),
            ).fetchone()[0]
        self.assertTrue(database.set_movie_watched(user_id, 8201, movie_group[0], True))
        with database.get_connection() as conn:
            second_movie_time = conn.execute(
                "SELECT watched_at FROM movie_watch_history WHERE user_id = %s AND movie_id = 8201",
                (user_id,),
            ).fetchone()[0]
        self.assertEqual(first_movie_time, second_movie_time)
        self.assertFalse(database.set_movie_watched(user_id, 8201, movie_group[0], False))
        self.assertFalse(database.set_movie_watched(user_id, 8201, movie_group[0], False))
        with database.get_connection() as conn:
            movie_state = conn.execute(
                "SELECT watched FROM watchlist WHERE user_id = %s AND movie_id = 8201",
                (user_id,),
            ).fetchone()[0]
            movie_history = conn.execute(
                "SELECT COUNT(*) FROM movie_watch_history WHERE user_id = %s AND movie_id = 8201",
                (user_id,),
            ).fetchone()[0]
        self.assertFalse(movie_state)
        self.assertEqual(movie_history, 0)

        result, _ = database.add_tracked_show(
            user_id, series_group[0], "tmdb", "series", 8202,
            "Idempotent Series", 2024, None, 20, 2,
        )
        self.assertEqual(result, "added")
        with database.get_connection() as conn:
            tracked_show_id = conn.execute(
                """
                SELECT id FROM tracked_shows
                WHERE user_id = %s AND provider = 'tmdb'
                  AND content_type = 'series' AND external_id = 8202
                """,
                (user_id,),
            ).fetchone()[0]
        self.assertTrue(database.set_season_watched(user_id, tracked_show_id, 1, True))
        with database.get_connection() as conn:
            first_season_time = conn.execute(
                """
                SELECT watched_at FROM season_progress
                WHERE user_id = %s AND tracked_show_id = %s AND season_number = 1
                """,
                (user_id, tracked_show_id),
            ).fetchone()[0]
        self.assertTrue(database.set_season_watched(user_id, tracked_show_id, 1, True))
        with database.get_connection() as conn:
            second_season_time = conn.execute(
                """
                SELECT watched_at FROM season_progress
                WHERE user_id = %s AND tracked_show_id = %s AND season_number = 1
                """,
                (user_id, tracked_show_id),
            ).fetchone()[0]
        self.assertEqual(first_season_time, second_season_time)
        self.assertFalse(database.set_season_watched(user_id, tracked_show_id, 1, False))
        self.assertFalse(database.set_season_watched(user_id, tracked_show_id, 1, False))
        with database.get_connection() as conn:
            season_state = conn.execute(
                """
                SELECT watched FROM season_progress
                WHERE user_id = %s AND tracked_show_id = %s AND season_number = 1
                """,
                (user_id, tracked_show_id),
            ).fetchone()[0]
            season_history = conn.execute(
                """
                SELECT COUNT(*) FROM season_watch_history
                WHERE user_id = %s AND external_id = 8202 AND season_number = 1
                """,
                (user_id,),
            ).fetchone()[0]
        self.assertFalse(season_state)
        self.assertEqual(season_history, 0)
        self.assertIsNone(database.set_season_watched(999999, tracked_show_id, 1, True))


    def test_delete_group_recreates_missing_general_group_safely(self):
        database.init_db()
        user_id = 7551
        custom_group = database.create_group(user_id, "Temporary", "movie")
        self.assertIsNotNone(custom_group)
        general_id = database.ensure_general_group(user_id, "movie")
        with database.get_connection() as conn:
            conn.execute(
                "DELETE FROM watchlist_groups WHERE user_id = %s AND id = %s",
                (user_id, general_id),
            )
        self.assertEqual(
            database.add_movie(
                user_id, 8301, "Recoverable Movie", 2023, None, custom_group[0]
            )[0],
            "added",
        )

        result = database.delete_group(user_id, custom_group[0], "movie")

        self.assertEqual(result, (True, 1, "Temporary"))
        groups = database.list_groups(user_id, "movie")
        recreated_general = next(
            (item for item in groups if item[1].casefold() == "general"), None
        )
        self.assertIsNotNone(recreated_general)
        page = database.get_watchlist_page(user_id, recreated_general[0], 5, 0)
        self.assertEqual(page[1][0][0], 8301)


if __name__ == "__main__":
    unittest.main()
