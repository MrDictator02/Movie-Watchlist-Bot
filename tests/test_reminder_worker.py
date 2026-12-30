from __future__ import annotations

import os
import unittest
from datetime import datetime, timezone
from unittest.mock import AsyncMock, patch

from telegram.error import TelegramError

import reminder_worker


class FakeBot:
    instances = []

    def __init__(self, token):
        self.token = token
        self.messages = []
        self.initialized = False
        self.shutdown_called = False
        self.fail_send = getattr(self.__class__, "fail_next_send", False)
        self.__class__.fail_next_send = False
        self.__class__.instances.append(self)

    async def initialize(self):
        self.initialized = True

    async def send_message(self, **kwargs):
        if self.fail_send:
            raise TelegramError("simulated delivery failure")
        self.messages.append(kwargs)

    async def shutdown(self):
        self.shutdown_called = True


class ReminderWorkerTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        FakeBot.instances.clear()
        self.env = patch.dict(os.environ, {"TELEGRAM_BOT_TOKEN": "test-token"}, clear=False)
        self.env.start()
        self.addCleanup(self.env.stop)

    async def test_worker_sends_due_reminder_and_marks_it_sent(self):
        airing_at = datetime(2026, 12, 30, 14, 30, tzinfo=timezone.utc)
        reminder = (71, 123456, 9, 0, 12, "Example Anime", "anime", airing_at)

        with (
            patch.object(reminder_worker, "sync_upcoming_anime_schedules", new=AsyncMock(return_value=(0, 0))),
            patch.object(reminder_worker, "claim_due_episode_reminders", return_value=[reminder]),
            patch.object(reminder_worker, "mark_episode_reminder_sent", return_value=True) as mark_sent,
            patch.object(reminder_worker, "mark_episode_reminder_failed") as mark_failed,
            patch.object(reminder_worker, "Bot", FakeBot),
        ):
            result = await reminder_worker.run_worker()

        self.assertEqual(result, 0)
        bot = FakeBot.instances[0]
        self.assertTrue(bot.initialized)
        self.assertTrue(bot.shutdown_called)
        self.assertEqual(len(bot.messages), 1)
        self.assertEqual(bot.messages[0]["chat_id"], 123456)
        self.assertIn("30 Dec 2026, 08:00 PM IST", bot.messages[0]["text"])
        mark_sent.assert_called_once_with(71, reminder_worker._worker_id())
        mark_failed.assert_not_called()

    async def test_worker_marks_telegram_delivery_failure_for_retry(self):
        reminder = (
            72,
            123456,
            9,
            0,
            13,
            "Example Anime",
            "anime",
            datetime(2026, 12, 30, 14, 30, tzinfo=timezone.utc),
        )

        with (
            patch.object(reminder_worker, "sync_upcoming_anime_schedules", new=AsyncMock(return_value=(0, 0))),
            patch.object(reminder_worker, "claim_due_episode_reminders", return_value=[reminder]),
            patch.object(reminder_worker, "mark_episode_reminder_sent") as mark_sent,
            patch.object(reminder_worker, "mark_episode_reminder_failed", return_value=True) as mark_failed,
            patch.object(reminder_worker, "Bot", FakeBot),
        ):
            FakeBot.fail_next_send = True
            result = await reminder_worker.run_worker()

        self.assertEqual(result, 1)
        mark_sent.assert_not_called()
        mark_failed.assert_called_once()
        self.assertEqual(mark_failed.call_args.args[0], 72)
        self.assertEqual(mark_failed.call_args.args[1], reminder_worker._worker_id())
        self.assertIn("TelegramError", mark_failed.call_args.args[2])
        # max_attempts is the fourth positional argument in the database API.
        self.assertEqual(mark_failed.call_args.args[3], 5)
        self.assertTrue(FakeBot.instances[0].shutdown_called)

    async def test_worker_delivers_existing_reminders_if_schedule_sync_fails(self):
        reminder = (
            73,
            123456,
            10,
            0,
            2,
            "Another Anime",
            "anime",
            datetime(2026, 12, 30, 14, 30, tzinfo=timezone.utc),
        )

        with (
            patch.object(
                reminder_worker,
                "sync_upcoming_anime_schedules",
                new=AsyncMock(side_effect=RuntimeError("simulated AniList outage")),
            ),
            patch.object(reminder_worker, "claim_due_episode_reminders", return_value=[reminder]) as claim,
            patch.object(reminder_worker, "mark_episode_reminder_sent", return_value=True),
            patch.object(reminder_worker, "mark_episode_reminder_failed"),
            patch.object(reminder_worker, "Bot", FakeBot),
        ):
            result = await reminder_worker.run_worker()

        self.assertEqual(result, 0)
        claim.assert_called_once_with(reminder_worker._worker_id(), 25, 240)
        self.assertEqual(len(FakeBot.instances), 1)
        self.assertEqual(len(FakeBot.instances[0].messages), 1)
        self.assertTrue(FakeBot.instances[0].shutdown_called)


    async def test_worker_skips_telegram_when_no_reminders_are_due(self):
        with (
            patch.object(reminder_worker, "sync_upcoming_anime_schedules", new=AsyncMock(return_value=(0, 0))),
            patch.object(reminder_worker, "claim_due_episode_reminders", return_value=[]) as claim,
            patch.object(reminder_worker, "Bot", FakeBot) as bot_class,
        ):
            result = await reminder_worker.run_worker()

        self.assertEqual(result, 0)
        claim.assert_called_once_with(reminder_worker._worker_id(), 25, 240)
        bot_class.assert_not_called()
        self.assertEqual(FakeBot.instances, [])


if __name__ == "__main__":
    unittest.main()
