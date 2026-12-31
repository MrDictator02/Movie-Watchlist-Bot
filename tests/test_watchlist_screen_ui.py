from __future__ import annotations

import unittest
from unittest.mock import AsyncMock, patch

import bot


class MovieWatchlistScreenTests(unittest.IsolatedAsyncioTestCase):
    async def test_movie_rows_use_compact_status_and_short_action_labels(self):
        message = type("Message", (), {"edit_text": AsyncMock()})()
        with patch.object(
            bot.asyncio,
            "to_thread",
            new=AsyncMock(return_value=(
                "Tollywood",
                [
                    (101, "New Movie", 2025, False),
                    (102, "Old Movie", 2020, True),
                ],
                2,
            )),
        ):
            await bot._show_watchlist(message, 7, 12, edit=True)

        text = message.edit_text.await_args.args[0]
        self.assertIn("🎬 Tollywood · 2 movies", text)
        self.assertIn("🍿 New Movie (2025)", text)
        self.assertIn("✅ Old Movie (2020)", text)
        self.assertNotIn("Not watched", text)
        self.assertNotIn("— Watched", text)

        markup = message.edit_text.await_args.kwargs["reply_markup"]
        buttons = [
            button
            for row in markup.inline_keyboard
            for button in row
        ]
        labels = [button.text for button in buttons]
        callbacks = [button.callback_data for button in buttons]
        self.assertIn("✓ Watched", labels)
        self.assertIn("↶ Unwatch", labels)
        self.assertIn("✕ Remove", labels)
        self.assertIn("↔ Move", labels)
        self.assertIn("wt:101:12:0", callbacks)
        self.assertIn("rm:101:12:0", callbacks)
        self.assertIn("mv:101:12:0", callbacks)
        self.assertIn("⬅️ Back to groups", labels)

    async def test_empty_group_has_clear_search_instruction(self):
        message = type("Message", (), {"reply_text": AsyncMock()})()
        with patch.object(
            bot.asyncio,
            "to_thread",
            new=AsyncMock(return_value=("General", [], 0)),
        ):
            await bot._show_watchlist(message, 7, 1)

        text = message.reply_text.await_args.args[0]
        self.assertIn("🍿 No movies in this group yet.", text)
        self.assertIn("Use /search", text)
        self.assertIn("🎬 General · 0 movies", text)


if __name__ == "__main__":
    unittest.main()
