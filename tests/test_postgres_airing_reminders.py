from __future__ import annotations

import os
import time
import unittest
from datetime import datetime, timedelta, timezone

import database


@unittest.skipUnless(
    os.getenv("TEST_DATABASE_URL"),
    "PostgreSQL integration tests run only when TEST_DATABASE_URL is configured.",
)
class PostgresAiringReminderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.previous_database_url = os.environ.get("DATABASE_URL")
        os.environ["DATABASE_URL"] = os.environ["TEST_DATABASE_URL"]
        database.close_pool()
        database.init_db()

    @classmethod
    def tearDownClass(cls):
        database.close_pool()
        if cls.previous_database_url is None:
            os.environ.pop("DATABASE_URL", None)
        else:
            os.environ["DATABASE_URL"] = cls.previous_database_url

    def setUp(self):
        self.user_id = 9_000_000_000_000 + (time.time_ns() % 1_000_000_000)
        self.external_id = int(time.time_ns() % 2_000_000_000) + 1
        self.group_id = database.ensure_general_group(self.user_id, "movie")
        self.show_group_id = database.ensure_general_group(self.user_id, "anime")
        result, _ = database.add_tracked_show(
            self.user_id,
            self.show_group_id,
            "anilist",
            "anime",
            self.external_id,
            "CI Test Anime",
            2026,
            None,
            12,
        )
        self.assertEqual(result, "added")

        with database.get_connection() as conn:
            row = conn.execute(
                """
                SELECT id FROM tracked_shows
                WHERE user_id = %s AND provider = 'anilist' AND external_id = %s
                """,
                (self.user_id, self.external_id),
            ).fetchone()
        self.show_id = int(row[0])

    def tearDown(self):
        with database.get_connection() as conn:
            conn.execute("DELETE FROM watchlist WHERE user_id = %s", (self.user_id,))
            conn.execute("DELETE FROM tracked_shows WHERE user_id = %s", (self.user_id,))
            conn.execute("DELETE FROM movie_watch_history WHERE user_id = %s", (self.user_id,))
            conn.execute("DELETE FROM episode_watch_history WHERE user_id = %s", (self.user_id,))
            conn.execute("DELETE FROM user_settings WHERE user_id = %s", (self.user_id,))
            conn.execute("DELETE FROM watchlist_groups WHERE user_id = %s", (self.user_id,))

    def test_movie_series_and_anime_groups_are_isolated_and_delete_is_scoped(self):
        movie_group = database.create_group(self.user_id, "Tollywood", "movie")
        series_group = database.create_group(self.user_id, "Tollywood", "series")
        anime_group = database.create_group(self.user_id, "Tollywood", "anime")
        self.assertIsNotNone(movie_group)
        self.assertIsNotNone(series_group)
        self.assertIsNotNone(anime_group)
        self.assertEqual(len({movie_group[0], series_group[0], anime_group[0]}), 3)
        self.assertEqual(database.find_group(self.user_id, "Tollywood", "movie"), movie_group)
        self.assertEqual(database.find_group(self.user_id, "Tollywood", "series"), series_group)
        self.assertEqual(database.find_group(self.user_id, "Tollywood", "anime"), anime_group)

        movie_id = int(time.time_ns() % 2_000_000_000) + 1
        movie_result, _ = database.add_movie(
            self.user_id, movie_id, "Scoped Movie", 2026, None, movie_group[0]
        )
        self.assertEqual(movie_result, "added")

        show_external_id = self.external_id + 10
        show_result, _ = database.add_tracked_show(
            self.user_id, anime_group[0], "anilist", "anime",
            show_external_id, "Scoped Anime", 2026, None, 12,
        )
        self.assertEqual(show_result, "added")
        series_result, _ = database.add_tracked_show(
            self.user_id, series_group[0], "tmdb", "series",
            show_external_id + 1, "Scoped Series", 2026, None, 8,
        )
        self.assertEqual(series_result, "added")
        with database.get_connection() as conn:
            scoped_show_row = conn.execute(
                "SELECT id FROM tracked_shows WHERE user_id = %s AND provider = 'anilist' AND external_id = %s",
                (self.user_id, show_external_id),
            ).fetchone()
        scoped_show_id = int(scoped_show_row[0])

        movie_groups = {row[0]: row for row in database.list_groups(self.user_id, "movie")}
        series_groups = {row[0]: row for row in database.list_groups(self.user_id, "series")}
        anime_groups = {row[0]: row for row in database.list_groups(self.user_id, "anime")}
        self.assertIn(movie_group[0], movie_groups)
        self.assertNotIn(movie_group[0], series_groups)
        self.assertNotIn(movie_group[0], anime_groups)
        self.assertIn(series_group[0], series_groups)
        self.assertNotIn(series_group[0], anime_groups)
        self.assertIn(anime_group[0], anime_groups)
        self.assertNotIn(anime_group[0], series_groups)

        deleted, removed, _ = database.delete_group(self.user_id, movie_group[0], "movie")
        self.assertTrue(deleted)
        self.assertEqual(removed, 1)
        with database.get_connection() as conn:
            movie_count = conn.execute(
                "SELECT COUNT(*) FROM watchlist WHERE user_id = %s AND movie_id = %s",
                (self.user_id, movie_id),
            ).fetchone()[0]
        movie_general_id = database.ensure_general_group(self.user_id, "movie")
        self.assertEqual(movie_count, 1)
        with database.get_connection() as conn:
            moved_movie_group = conn.execute(
                "SELECT group_id FROM watchlist WHERE user_id = %s AND movie_id = %s",
                (self.user_id, movie_id),
            ).fetchone()[0]
        self.assertEqual(moved_movie_group, movie_general_id)
        self.assertEqual(database.get_tracked_show(self.user_id, self.show_id)[1], self.show_group_id)

        deleted, removed, _ = database.delete_group(self.user_id, anime_group[0], "anime")
        self.assertTrue(deleted)
        self.assertEqual(removed, 1)
        self.assertIsNotNone(database.get_tracked_show(self.user_id, scoped_show_id))
        anime_general_id = database.ensure_general_group(self.user_id, "anime")
        self.assertEqual(
            database.get_tracked_show(self.user_id, scoped_show_id)[1],
            anime_general_id,
        )
        self.assertIsNotNone(database.get_tracked_show(self.user_id, int(
            database.get_library_page(self.user_id, series_group[0], "series", 5, 0)[0][0][1]
        )))

    def test_shows_library_filter_excludes_movies(self):
        movie_id = int(time.time_ns() % 2_000_000_000) + 1
        result, _ = database.add_movie(
            self.user_id,
            movie_id,
            "CI Test Movie",
            2026,
            None,
            self.group_id,
        )
        self.assertEqual(result, "added")

        rows, total = database.get_library_page(
            self.user_id, None, "anime", 20, 0
        )
        self.assertEqual(total, 1)
        self.assertEqual([row[0] for row in rows], ["anime"])

        movie_rows, movie_total = database.get_library_page(
            self.user_id, None, "movie", 20, 0
        )
        self.assertEqual(movie_total, 1)
        self.assertEqual([row[0] for row in movie_rows], ["movie"])

    def test_library_status_filters_use_movie_watched_flag_and_show_status(self):
        movie_id = int(time.time_ns() % 2_000_000_000) + 1
        result, _ = database.add_movie(
            self.user_id, movie_id, "Status Filter Movie", 2026, None, self.group_id
        )
        self.assertEqual(result, "added")
        self.assertTrue(database.toggle_watched(self.user_id, movie_id, self.group_id))

        watched_rows, watched_total = database.get_library_page(
            self.user_id, None, "all", 20, 0, "watched"
        )
        self.assertEqual(watched_total, 1)
        self.assertEqual([(row[0], row[1]) for row in watched_rows], [("movie", movie_id)])

        unwatched_rows, unwatched_total = database.get_library_page(
            self.user_id, None, "all", 20, 0, "unwatched"
        )
        self.assertEqual(unwatched_total, 0)
        self.assertEqual(unwatched_rows, [])

        self.assertTrue(database.set_show_status(self.user_id, self.show_id, "watching"))
        watching_rows, watching_total = database.get_library_page(
            self.user_id, None, "all", 20, 0, "watching"
        )
        self.assertEqual(watching_total, 1)
        self.assertEqual([(row[0], row[1]) for row in watching_rows], [("anime", self.show_id)])

    def test_unified_library_combines_movies_and_anime_with_group_ids(self):
        movie_id = int(time.time_ns() % 2_000_000_000) + 1
        result, _ = database.add_movie(
            self.user_id,
            movie_id,
            "Unified Library Movie",
            2026,
            None,
            self.group_id,
        )
        self.assertEqual(result, "added")

        rows, total = database.get_library_page(
            self.user_id, None, "all", 20, 0
        )
        by_type = {row[0]: row for row in rows}
        self.assertEqual(total, 2)
        self.assertEqual(set(by_type), {"movie", "anime"})
        self.assertEqual(by_type["movie"][1], movie_id)
        self.assertEqual(by_type["movie"][9], self.group_id)
        self.assertEqual(by_type["anime"][9], self.show_group_id)

        movie_rows, movie_total = database.get_library_page(
            self.user_id, None, "movie", 20, 0
        )
        self.assertEqual(movie_total, 1)
        self.assertEqual([row[0] for row in movie_rows], ["movie"])

    def test_movie_history_survives_removal_and_restores_on_readd(self):
        movie_id = int(time.time_ns() % 2_000_000_000) + 1
        result, _ = database.add_movie(
            self.user_id, movie_id, "History Test Movie", 2025, None, self.group_id
        )
        self.assertEqual(result, "added")
        self.assertTrue(database.toggle_watched(self.user_id, movie_id, self.group_id))
        self.assertTrue(database.remove_movie(self.user_id, movie_id, self.group_id))

        history, total = database.get_watched_history_page(self.user_id, 20, 0)
        movie = next(row for row in history if row[0] == "movie" and row[2] == movie_id)
        self.assertEqual(total, 1)
        self.assertEqual(movie[3], "History Test Movie")
        self.assertEqual(movie[5], 1)

        result, _ = database.add_movie(
            self.user_id, movie_id, "History Test Movie", 2025, None, self.group_id
        )
        self.assertEqual(result, "added")
        _group_name, page_rows, _count = database.get_watchlist_page(
            self.user_id, self.group_id, 20, 0
        )
        restored = next(row for row in page_rows if row[0] == movie_id)
        self.assertTrue(restored[3])

        self.assertFalse(database.toggle_watched(self.user_id, movie_id, self.group_id))
        history, _ = database.get_watched_history_page(self.user_id, 20, 0)
        self.assertFalse(any(row[0] == "movie" and row[2] == movie_id for row in history))

    def test_season_history_survives_removal_and_restores_on_readd(self):
        self.assertTrue(database.toggle_season_watched(self.user_id, self.show_id, 1))
        self.assertTrue(database.toggle_season_watched(self.user_id, self.show_id, 2))
        self.assertTrue(database.remove_tracked_show(self.user_id, self.show_id))

        history, total = database.get_watched_history_page(self.user_id, 20, 0)
        show = next(
            row for row in history
            if row[0] == "anime" and row[2] == self.external_id
        )
        self.assertEqual(total, 1)
        self.assertEqual(show[5], 2)

        result, _ = database.add_tracked_show(
            self.user_id, self.show_group_id, "anilist", "anime",
            self.external_id, "CI Test Anime", 2026, None, 12, 1,
        )
        self.assertEqual(result, "added")
        with database.get_connection() as conn:
            row = conn.execute(
                """
                SELECT id FROM tracked_shows
                WHERE user_id = %s AND provider = 'anilist' AND external_id = %s
                """,
                (self.user_id, self.external_id),
            ).fetchone()
        restored_show_id = int(row[0])
        self.assertEqual(
            database.list_watched_seasons(self.user_id, restored_show_id),
            [1, 2],
        )
        self.assertFalse(database.toggle_season_watched(self.user_id, restored_show_id, 1))
        history, _ = database.get_watched_history_page(self.user_id, 20, 0)
        show = next(
            row for row in history
            if row[0] == "anime" and row[2] == self.external_id
        )
        self.assertEqual(show[5], 1)

    def test_migration_backfills_watched_movies_and_retains_season_history(self):
        movie_id = int(time.time_ns() % 2_000_000_000) + 1
        result, _ = database.add_movie(
            self.user_id, movie_id, "Legacy Watched Movie", 2024, None, self.group_id
        )
        self.assertEqual(result, "added")
        with database.get_connection() as conn:
            conn.execute(
                "UPDATE watchlist SET watched = TRUE WHERE user_id = %s AND movie_id = %s",
                (self.user_id, movie_id),
            )
            conn.execute(
                "DELETE FROM movie_watch_history WHERE user_id = %s AND movie_id = %s",
                (self.user_id, movie_id),
            )
        self.assertTrue(database.toggle_season_watched(self.user_id, self.show_id, 1))

        database.init_db()
        history, total = database.get_watched_history_page(self.user_id, 20, 0)
        self.assertEqual(total, 2)
        self.assertTrue(any(row[0] == "movie" and row[2] == movie_id for row in history))
        anime = next(row for row in history if row[0] == "anime" and row[2] == self.external_id)
        self.assertEqual(anime[5], 1)

    def test_movie_and_bot_update_preferences_are_independent(self):
        defaults = database.get_user_settings(self.user_id)
        self.assertTrue(defaults["movie_reminders_enabled"])
        self.assertTrue(defaults["bot_updates_enabled"])
        self.assertFalse(database.set_notification_preference(
            self.user_id, "movie", False
        ))
        settings = database.get_user_settings(self.user_id)
        self.assertFalse(settings["movie_reminders_enabled"])
        self.assertTrue(settings["bot_updates_enabled"])
        self.assertFalse(database.set_notification_preference(
            self.user_id, "updates", False
        ))
        settings = database.get_user_settings(self.user_id)
        self.assertFalse(settings["movie_reminders_enabled"])
        self.assertFalse(settings["bot_updates_enabled"])
        self.assertTrue(database.set_notification_preference(
            self.user_id, "movie", True
        ))
        settings = database.get_user_settings(self.user_id)
        self.assertTrue(settings["movie_reminders_enabled"])
        self.assertFalse(settings["bot_updates_enabled"])
        with self.assertRaises(ValueError):
            database.set_notification_preference(self.user_id, "anime", False)

    def test_reminder_preferences_toggle_and_prevent_scheduling(self):
        self.assertTrue(database.get_user_settings(self.user_id)["episode_reminders_enabled"])
        airing_at = datetime.now(timezone.utc) + timedelta(hours=2)
        self.assertEqual(
            database.sync_anime_airing_schedule(self.user_id, self.show_id, [(77, airing_at)]),
            (1, 0),
        )
        self.assertFalse(database.set_episode_reminders_enabled(self.user_id, False))
        self.assertFalse(database.get_user_settings(self.user_id)["episode_reminders_enabled"])
        with database.get_connection() as conn:
            status = conn.execute(
                "SELECT status FROM episode_reminders WHERE user_id = %s AND tracked_show_id = %s AND episode_number = 77",
                (self.user_id, self.show_id),
            ).fetchone()
        self.assertEqual(status[0], "cancelled")
        self.assertEqual(
            database.sync_anime_airing_schedule(self.user_id, self.show_id, [(78, airing_at)]),
            (0, 0),
        )
        self.assertTrue(database.set_episode_reminders_enabled(self.user_id, True))
        self.assertTrue(database.get_user_settings(self.user_id)["episode_reminders_enabled"])
        self.assertEqual(
            database.sync_anime_airing_schedule(self.user_id, self.show_id, [(78, airing_at)]),
            (1, 0),
        )

    def test_migration_sync_cancel_claim_and_mark_sent(self):
        # Running the migration again must be safe and preserve the saved show.
        database.init_db()
        due_shows = database.list_anime_for_schedule_sync(limit=5, stale_after_minutes=30)
        self.assertIn(
            (self.user_id, self.show_id, self.external_id),
            due_shows,
        )
        # The selected row has already been marked as attempted, preventing
        # repeated provider failures from monopolizing every worker batch.
        due_shows_again = database.list_anime_for_schedule_sync(limit=5, stale_after_minutes=30)
        self.assertNotIn(
            (self.user_id, self.show_id, self.external_id),
            due_shows_again,
        )

        first_airing = datetime.now(timezone.utc) + timedelta(hours=2)
        added, cancelled = database.sync_anime_airing_schedule(
            self.user_id,
            self.show_id,
            [(3, first_airing)],
        )
        self.assertEqual((added, cancelled), (1, 0))

        with database.get_connection() as conn:
            first_row = conn.execute(
                """
                SELECT airing_at, scheduled_at, status
                FROM episode_reminders
                WHERE user_id = %s AND tracked_show_id = %s
                  AND season_number = 0 AND episode_number = 3
                """,
                (self.user_id, self.show_id),
            ).fetchone()
        self.assertIsNotNone(first_row)
        self.assertAlmostEqual(
            (first_row[0] - first_row[1]).total_seconds(),
            1800,
            delta=1,
        )
        self.assertEqual(first_row[2], "pending")

        # A changed AniList airing record cancels the old pending reminder.
        second_airing = datetime.now(timezone.utc) + timedelta(days=1)
        added, cancelled = database.sync_anime_airing_schedule(
            self.user_id,
            self.show_id,
            [(4, second_airing)],
        )
        self.assertEqual((added, cancelled), (1, 1))

        with database.get_connection() as conn:
            conn.execute(
                """
                UPDATE episode_reminders
                SET scheduled_at = CURRENT_TIMESTAMP - INTERVAL '1 minute'
                WHERE user_id = %s AND tracked_show_id = %s
                  AND season_number = 0 AND episode_number = 4
                """,
                (self.user_id, self.show_id),
            )

        claimed = database.claim_due_episode_reminders(
            "ci-integration-worker",
            batch_size=10,
            lease_seconds=120,
        )
        self.assertEqual(len(claimed), 1)
        reminder_id = claimed[0][0]
        self.assertEqual(claimed[0][1], self.user_id)
        self.assertEqual(claimed[0][4], 4)
        self.assertTrue(
            database.mark_episode_reminder_sent(
                reminder_id,
                "ci-integration-worker",
            )
        )

        with database.get_connection() as conn:
            statuses = conn.execute(
                """
                SELECT episode_number, status
                FROM episode_reminders
                WHERE user_id = %s AND tracked_show_id = %s
                ORDER BY episode_number
                """,
                (self.user_id, self.show_id),
            ).fetchall()
        self.assertEqual(
            [(int(row[0]), str(row[1])) for row in statuses],
            [(3, "cancelled"), (4, "sent")],
        )

        # Completed/dropped shows must not retain future pending reminders.
        third_airing = datetime.now(timezone.utc) + timedelta(days=3)
        added, cancelled = database.sync_anime_airing_schedule(
            self.user_id,
            self.show_id,
            [(5, third_airing)],
        )
        self.assertEqual((added, cancelled), (1, 0))
        self.assertTrue(
            database.set_show_status(self.user_id, self.show_id, "dropped")
        )
        with database.get_connection() as conn:
            dropped_status = conn.execute(
                """
                SELECT status
                FROM episode_reminders
                WHERE user_id = %s AND tracked_show_id = %s
                  AND season_number = 0 AND episode_number = 5
                """,
                (self.user_id, self.show_id),
            ).fetchone()
        self.assertEqual(dropped_status[0], "cancelled")

        # Marking an episode as watched (directly or by toggle) cancels its
        # pending reminder as well.
        self.assertTrue(
            database.set_show_status(self.user_id, self.show_id, "watching")
        )
        later_airings = [
            (6, datetime.now(timezone.utc) + timedelta(days=4)),
            (7, datetime.now(timezone.utc) + timedelta(days=5)),
        ]
        added, cancelled = database.sync_anime_airing_schedule(
            self.user_id,
            self.show_id,
            later_airings,
        )
        self.assertEqual((added, cancelled), (2, 0))
        self.assertTrue(
            database.set_episode_watched(
                self.user_id,
                self.show_id,
                0,
                6,
                True,
            )
        )
        self.assertTrue(
            database.toggle_episode_watched(
                self.user_id,
                self.show_id,
                0,
                7,
            )
        )
        # A later schedule refresh must not reopen reminders for watched eps.
        added, cancelled = database.sync_anime_airing_schedule(
            self.user_id,
            self.show_id,
            later_airings,
        )
        self.assertEqual((added, cancelled), (0, 0))

        with database.get_connection() as conn:
            watched_statuses = conn.execute(
                """
                SELECT episode_number, status
                FROM episode_reminders
                WHERE user_id = %s AND tracked_show_id = %s
                  AND episode_number IN (6, 7)
                ORDER BY episode_number
                """,
                (self.user_id, self.show_id),
            ).fetchall()
        self.assertEqual(
            [(int(row[0]), str(row[1])) for row in watched_statuses],
            [(6, "cancelled"), (7, "cancelled")],
        )

        # If a reminder has already been leased but not sent, marking its
        # episode watched must revoke the lease so the worker cannot mark it sent.
        eighth_airing = datetime.now(timezone.utc) + timedelta(days=6)
        added, cancelled = database.sync_anime_airing_schedule(
            self.user_id,
            self.show_id,
            [(8, eighth_airing)],
        )
        self.assertEqual((added, cancelled), (1, 0))
        with database.get_connection() as conn:
            conn.execute(
                """
                UPDATE episode_reminders
                SET scheduled_at = CURRENT_TIMESTAMP - INTERVAL '1 minute'
                WHERE user_id = %s AND tracked_show_id = %s
                  AND season_number = 0 AND episode_number = 8
                """,
                (self.user_id, self.show_id),
            )
        leased = database.claim_due_episode_reminders("ci-processing-worker")
        self.assertEqual(len(leased), 1)
        leased_id = leased[0][0]
        self.assertTrue(
            database.set_episode_watched(self.user_id, self.show_id, 0, 8, True)
        )
        self.assertFalse(
            database.mark_episode_reminder_sent(leased_id, "ci-processing-worker")
        )

        # A retry that outlives its airing time is cancelled, not left pending forever.
        ninth_airing = datetime.now(timezone.utc) + timedelta(days=7)
        added, cancelled = database.sync_anime_airing_schedule(
            self.user_id,
            self.show_id,
            [(9, ninth_airing)],
        )
        self.assertEqual((added, cancelled), (1, 0))
        with database.get_connection() as conn:
            conn.execute(
                """
                UPDATE episode_reminders
                SET airing_at = CURRENT_TIMESTAMP - INTERVAL '1 minute'
                WHERE user_id = %s AND tracked_show_id = %s
                  AND season_number = 0 AND episode_number = 9
                """,
                (self.user_id, self.show_id),
            )
        self.assertEqual(
            database.claim_due_episode_reminders("ci-expiry-worker"),
            [],
        )
        with database.get_connection() as conn:
            expired_status = conn.execute(
                """
                SELECT status FROM episode_reminders
                WHERE user_id = %s AND tracked_show_id = %s
                  AND season_number = 0 AND episode_number = 9
                """,
                (self.user_id, self.show_id),
            ).fetchone()
        self.assertEqual(expired_status[0], "cancelled")

        # A provider refresh can reactivate a failed reminder. Its exhausted
        # retry counter must reset, otherwise the claim query would skip it.
        tenth_airing = datetime.now(timezone.utc) + timedelta(days=8)
        added, cancelled = database.sync_anime_airing_schedule(
            self.user_id,
            self.show_id,
            [(10, tenth_airing)],
        )
        self.assertEqual((added, cancelled), (1, 0))
        with database.get_connection() as conn:
            conn.execute(
                """
                UPDATE episode_reminders
                SET status = 'failed', attempt_count = 5
                WHERE user_id = %s AND tracked_show_id = %s
                  AND season_number = 0 AND episode_number = 10
                """,
                (self.user_id, self.show_id),
            )
        added, cancelled = database.sync_anime_airing_schedule(
            self.user_id,
            self.show_id,
            [(10, tenth_airing)],
        )
        self.assertEqual((added, cancelled), (1, 0))
        with database.get_connection() as conn:
            retry_row = conn.execute(
                """
                SELECT status, attempt_count FROM episode_reminders
                WHERE user_id = %s AND tracked_show_id = %s
                  AND season_number = 0 AND episode_number = 10
                """,
                (self.user_id, self.show_id),
            ).fetchone()
        self.assertEqual((retry_row[0], int(retry_row[1])), ("pending", 0))

        # Routine refreshes must not erase exponential retry backoff on a
        # reminder that is already pending after a delivery failure.
        with database.get_connection() as conn:
            conn.execute(
                """
                UPDATE episode_reminders
                SET attempt_count = 2,
                    scheduled_at = CURRENT_TIMESTAMP + INTERVAL '20 minutes'
                WHERE user_id = %s AND tracked_show_id = %s
                  AND season_number = 0 AND episode_number = 10
                """,
                (self.user_id, self.show_id),
            )
        added, cancelled = database.sync_anime_airing_schedule(
            self.user_id,
            self.show_id,
            [(10, tenth_airing)],
        )
        self.assertEqual((added, cancelled), (1, 0))
        with database.get_connection() as conn:
            retry_row = conn.execute(
                """
                SELECT status, attempt_count,
                       EXTRACT(EPOCH FROM (scheduled_at - CURRENT_TIMESTAMP))
                FROM episode_reminders
                WHERE user_id = %s AND tracked_show_id = %s
                  AND season_number = 0 AND episode_number = 10
                """,
                (self.user_id, self.show_id),
            ).fetchone()
        self.assertEqual((retry_row[0], int(retry_row[1])), ("pending", 2))
        self.assertAlmostEqual(float(retry_row[2]), 1200, delta=5)


if __name__ == "__main__":
    unittest.main()
