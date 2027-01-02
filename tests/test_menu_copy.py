from __future__ import annotations

import unittest
from unittest.mock import AsyncMock, patch

from telegram import LinkPreviewOptions
from telegram.constants import ParseMode

import bot


class MenuCopyTests(unittest.IsolatedAsyncioTestCase):
    async def test_start_menu_is_three_layer_and_has_four_primary_actions(self):
        message = type("Message", (), {"reply_text": AsyncMock()})()
        update = type("Update", (), {
            "effective_message": message,
            "effective_user": type("User", (), {"id": 17})(),
        })()
        snapshot = {
            "movies": 2,
            "series": 1,
            "anime": 1,
            "favourites": 1,
            "history": 3,
            "up_next": ["• 📺 Severance (1/2 seasons)"],
        }
        with patch.object(bot, "_load_library_snapshot", return_value=snapshot):
            await bot.start_command(update, type("Context", (), {})())

        message.reply_text.assert_awaited_once()
        text = message.reply_text.await_args.args[0]
        self.assertIn("<blockquote><b>🎬 WATCHLIST</b>\nFind something. Save it. Keep track.</blockquote>", text)
        self.assertIn("Up Next", text)
        self.assertIn("Severance (1/2 seasons)", text)
        self.assertEqual(text.count("<blockquote>"), 2)
        self.assertEqual(text.count("</blockquote>"), 2)
        self.assertEqual(message.reply_text.await_args.kwargs["parse_mode"], ParseMode.HTML)
        markup = message.reply_text.await_args.kwargs["reply_markup"]
        self.assertEqual(len(markup.inline_keyboard), 3)
        self.assertEqual([len(row) for row in markup.inline_keyboard], [2, 1, 1])

    async def test_home_zero_state_and_db_failure_degrade_gracefully(self):
        for snapshot, expected in (
            (
                {"movies": 0, "series": 0, "anime": 0, "favourites": 0, "history": 0, "up_next": []},
                "Your watchlist is empty.",
            ),
            (None, "temporarily unavailable"),
        ):
            with self.subTest(snapshot=snapshot):
                message, _query, update, context = await self._run_menu("hm:home")
                with patch.object(bot, "_load_library_snapshot", return_value=snapshot):
                    await bot.callback_router(update, context)
                text = message.edit_text.await_args.args[0]
                self.assertIn(expected, text)
                self.assertEqual(text.count("<blockquote>"), 2)

    async def _run_menu(self, callback_data):
        message = type("Message", (), {"edit_text": AsyncMock()})()
        query = type("CallbackQuery", (), {
            "data": callback_data,
            "from_user": type("User", (), {"id": 17})(),
            "answer": AsyncMock(),
            "message": message,
        })()
        update = type("Update", (), {"callback_query": query})()
        context = type("Context", (), {
            "user_data": {},
            "application": type("Application", (), {"bot_data": {}})(),
        })()
        return message, query, update, context

    async def test_home_menu_copy_is_consistent_with_start(self):
        snapshot = {
            "movies": 2,
            "series": 1,
            "anime": 0,
            "favourites": 1,
            "history": 2,
            "up_next": ["• 🎬 Dune (2021)"],
        }
        start_msg = type("Message", (), {"reply_text": AsyncMock()})()
        start_update = type("Update", (), {
            "effective_message": start_msg,
            "effective_user": type("User", (), {"id": 17})(),
        })()
        message, _query, update, context = await self._run_menu("hm:home")
        with patch.object(bot, "_load_library_snapshot", return_value=snapshot):
            await bot.start_command(start_update, context)
            await bot.callback_router(update, context)

        self.assertEqual(
            message.edit_text.await_args.args[0],
            start_msg.reply_text.await_args.args[0],
        )
        markup = message.edit_text.await_args.kwargs["reply_markup"]
        self.assertEqual(len(markup.inline_keyboard), 3)
        self.assertEqual([len(row) for row in markup.inline_keyboard], [2, 1, 1])

    async def test_my_library_has_separate_movie_series_and_anime_entries(self):
        message, _query, update, context = await self._run_menu("hm:mylists")
        snapshot = {"movies": 3, "series": 2, "anime": 1, "favourites": 1, "history": 4, "up_next": []}
        with patch.object(bot, "_load_library_snapshot", return_value=snapshot):
            await bot.callback_router(update, context)

        text = message.edit_text.await_args.args[0]
        self.assertIn("<blockquote><b>📚 MY LIBRARY</b>", text)
        self.assertIn("Movies: <b>3</b>", text)
        self.assertEqual(text.count("<blockquote>"), 2)
        self.assertNotIn("All Titles", text)
        self.assertEqual(
            message.edit_text.await_args.kwargs["link_preview_options"],
            LinkPreviewOptions(is_disabled=True),
        )
        markup = message.edit_text.await_args.kwargs["reply_markup"]
        callbacks = [
            button.callback_data
            for row in markup.inline_keyboard
            for button in row
        ]
        self.assertIn("hm:moviegroups", callbacks)
        self.assertIn("lib:series:0:0", callbacks)
        self.assertIn("lib:anime:0:0", callbacks)
        self.assertNotIn("lib:all:0:0", callbacks)

    async def test_submenus_explain_their_actions_and_disable_previews(self):
        cases = [
            ("hm:mylists", "Your saved titles, all in one place."),
            ("hm:search", "Find a movie or show by typing its name."),
            ("hm:discover", "Explore curated movie lists."),
            ("hm:settings", "Manage your bot experience."),
        ]
        for callback, expected in cases:
            with self.subTest(callback=callback):
                message, _query, update, context = await self._run_menu(callback)
                if callback == "hm:search":
                    context.user_data["search_sessions"] = {
                        "tok": {"query": "Dune <2>", "results": [{}, {}], "total_results": 2}
                    }
                with patch.object(bot, "_load_library_snapshot", return_value=None):
                    await bot.callback_router(update, context)
                text = message.edit_text.await_args.args[0]
                self.assertIn(expected, text)
                self.assertEqual(
                    message.edit_text.await_args.kwargs["link_preview_options"],
                    LinkPreviewOptions(is_disabled=True),
                )
                if callback == "hm:search":
                    self.assertIn("Dune &lt;2&gt;", text)
                    self.assertIn("2 results", text)
                if callback != "hm:settings":
                    self.assertEqual(text.count("<blockquote>"), 2)

    async def test_discover_menu_is_three_layer_and_preserves_grid(self):
        message, _query, update, context = await self._run_menu("hm:discover")
        await bot.callback_router(update, context)

        text = message.edit_text.await_args.args[0]
        self.assertIn("<blockquote><b>🧭 DISCOVER MOVIES</b>\nExplore curated movie lists.</blockquote>", text)
        self.assertEqual(text.count("<blockquote>"), 2)
        self.assertNotIn("Trending with viewers", text)
        markup = message.edit_text.await_args.kwargs["reply_markup"]
        self.assertEqual([len(row) for row in markup.inline_keyboard], [2, 2, 2, 2, 1])


if __name__ == "__main__":
    unittest.main()
