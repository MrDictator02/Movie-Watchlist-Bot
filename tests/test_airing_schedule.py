from __future__ import annotations

import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import database
from reminder_worker import _message


class FakeCursor:
    def __init__(self, one=None, many=None):
        self._one = one
        self._many = many or []

    def fetchone(self):
        return self._one

    def fetchall(self):
        return self._many


class FakeConnection:
    def __init__(self, existing_reminders):
        self.existing_reminders = existing_reminders
        self.executed = []

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, traceback):
        return False

    def execute(self, sql, params=()):
        normalized = " ".join(sql.split())
        self.executed.append((normalized, params))
        self_test = unittest.TestCase()
        self_test.assertEqual(
            normalized.count("%s"),
            len(params),
            f"SQL placeholder mismatch: {normalized}",
        )

        if normalized.startswith("WITH due AS"):
            return FakeCursor(many=[(1001, 42, 12345)])
        if normalized.startswith("SELECT id FROM tracked_shows"):
            return FakeCursor(one=(42,))
        if normalized.startswith("SELECT episode_number, airing_at"):
            return FakeCursor(many=self.existing_reminders)
        if normalized.startswith("UPDATE episode_reminders"):
            return FakeCursor(one=(7,))
        if normalized.startswith("INSERT INTO episode_reminders"):
            return FakeCursor(one=(8,))
        return FakeCursor()


class AiringScheduleTests(unittest.TestCase):
    def test_reminder_message_formats_airing_time_in_ist(self):
        airing_at = datetime(2026, 12, 30, 14, 30, tzinfo=timezone.utc)

        message = _message("Example Anime", "anime", 0, 12, airing_at)

        self.assertIn("30 Dec 2026, 08:00 PM IST", message)
        self.assertNotIn("UTC", message)

    def test_schedule_sync_cancels_stale_and_adds_current_reminder(self):
        now = datetime.now(timezone.utc)
        stale_airing = now + timedelta(hours=3)
        current_airing = now + timedelta(hours=4)
        fake_connection = FakeConnection(
            existing_reminders=[(3, stale_airing)]
        )

        with patch.object(database, "get_connection", return_value=fake_connection):
            added, cancelled = database.sync_anime_airing_schedule(
                user_id=1001,
                tracked_show_id=42,
                airing_events=[(4, current_airing)],
            )

        self.assertEqual((added, cancelled), (1, 1))
        self.assertTrue(
            any(sql.startswith("UPDATE episode_reminders") for sql, _ in fake_connection.executed)
        )
        self.assertTrue(
            any(sql.startswith("INSERT INTO episode_reminders") for sql, _ in fake_connection.executed)
        )
    def test_due_anime_are_claimed_before_provider_requests(self):
        fake_connection = FakeConnection(existing_reminders=[])

        with patch.object(database, "get_connection", return_value=fake_connection):
            rows = database.list_anime_for_schedule_sync(limit=5, stale_after_minutes=30)

        self.assertEqual(rows, [(1001, 42, 12345)])
        self.assertTrue(
            any(
                "SET airing_schedule_checked_at = CURRENT_TIMESTAMP" in sql
                for sql, _ in fake_connection.executed
            )
        )

    def test_schedule_sync_rejects_naive_datetime(self):
        with patch.object(database, "get_connection") as get_connection:
            with self.assertRaises(ValueError):
                database.sync_anime_airing_schedule(
                    user_id=1001,
                    tracked_show_id=42,
                    airing_events=[(1, datetime(2026, 12, 30, 20, 0))],
                )
            get_connection.assert_not_called()


if __name__ == "__main__":
    unittest.main()
