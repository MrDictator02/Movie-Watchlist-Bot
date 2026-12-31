from __future__ import annotations

import unittest
from unittest.mock import AsyncMock, patch

import bot


class MovieWatchlistScreenTests(unittest.IsolatedAsyncioTestCase):
    async def test_movie_list_uses_selectable_rows_and_one_button_per_title(self):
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
        self.assertIn("New Movie (2025) — 🍿 Unwatched", text)
        self.assertIn("Old Movie (2020) — ✅ Watched", text)
        markup = message.edit_text.await_args.kwargs["reply_markup"]
        rows = markup.inline_keyboard
        movie_buttons = [
            row[0] for row in rows
            if row and row[0].callback_data.startswith("wi:")
        ]
        self.assertEqual(len(movie_buttons), 2)
        self.assertEqual(
            [button.callback_data for button in movie_buttons],
            ["wi:101:12:0", "wi:102:12:0"],
        )
        self.assertIn("New Movie", movie_buttons[0].text)
        self.assertIn("Old Movie", movie_buttons[1].text)
        self.assertFalse(any(
            button.callback_data.startswith(("wt:", "rm:", "mv:"))
            for row in rows for button in row
        ))
        self.assertIn("⬅️ Back to groups", [button.text for row in rows for button in row])

    async def test_selected_movie_has_action_screen_and_returns_to_same_page(self):
        message = type("Message", (), {"edit_text": AsyncMock()})()
        with patch.object(
            bot.asyncio,
            "to_thread",
            new=AsyncMock(return_value=(
                "Tollywood",
                [(101, "New Movie", 2025, False)],
                1,
            )),
        ):
            await bot._show_movie_actions(message, 7, 101, 12, 0)

        text = message.edit_text.await_args.args[0]
        self.assertIn("New Movie (2025)", text)
        self.assertIn("Group: Tollywood", text)
        self.assertIn("Status: 🍿 Unwatched", text)
        markup = message.edit_text.await_args.kwargs["reply_markup"]
        rows = markup.inline_keyboard
        self.assertEqual(
            [button.text for button in rows[0]],
            ["✓ Mark Watched", "✕ Remove"],
        )
        self.assertEqual(rows[0][0].callback_data, "wt:101:12:0")
        self.assertEqual(rows[0][1].callback_data, "rm:101:12:0")
        self.assertEqual(rows[1][0].callback_data, "mv:101:12:0")
        self.assertEqual(rows[2][0].callback_data, "rn:12:0")

    async def test_manage_movie_groups_screen_lists_counts_and_navigation(self):
        message = type("Message", (), {"edit_text": AsyncMock()})()
        with patch.object(
            bot.asyncio, "to_thread",
            new=AsyncMock(return_value=[(1, "General", 2), (2, "Sci-Fi", 4)]),
        ):
            await bot._show_manage_movie_groups(message, 7)
        self.assertIn("MANAGE MOVIE GROUPS", message.edit_text.await_args.args[0])
        rows = message.edit_text.await_args.kwargs["reply_markup"].inline_keyboard
        self.assertEqual(rows[0][0].callback_data, "mgs:1")
        self.assertIn("General · 2 movies", rows[0][0].text)
        self.assertEqual(rows[1][0].callback_data, "mgs:2")
        self.assertEqual(rows[-2][0].callback_data, "hm:moviegroups")
        self.assertEqual(rows[-1][0].callback_data, "hm:home")

    async def test_general_group_is_protected_from_manage_actions(self):
        message = type("Message", (), {"edit_text": AsyncMock()})()
        with patch.object(
            bot.asyncio, "to_thread",
            new=AsyncMock(return_value=[(1, "General", 2)]),
        ):
            await bot._show_movie_group_actions(message, 7, 1)
        rows = message.edit_text.await_args.kwargs["reply_markup"].inline_keyboard
        callbacks = [button.callback_data for row in rows for button in row]
        self.assertNotIn("mgr:1", callbacks)
        self.assertNotIn("mgd:1", callbacks)
        self.assertNotIn("mgs:1", callbacks)
        self.assertEqual(callbacks, ["mg", "hm:home"])

    async def test_empty_group_has_clear_search_instruction(self):
        message = type("Message", (), {"reply_text": AsyncMock()})()
        with patch.object(
            bot.asyncio,
            "to_thread",
            new=AsyncMock(return_value=("General", [], 0)),
        ):
            await bot._show_watchlist(message, 7, 1)

        text = message.reply_text.await_args.args[0]
        self.assertIn("🍿 This Group Is Empty.", text)
        self.assertIn("Use /search", text)
        self.assertIn("🎬 General · 0 movies", text)


if __name__ == "__main__":
    unittest.main()
