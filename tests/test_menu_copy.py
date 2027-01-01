from __future__ import annotations

import unittest
from unittest.mock import AsyncMock

import bot


class MenuCopyTests(unittest.IsolatedAsyncioTestCase):
    async def test_start_menu_is_compact_and_has_four_primary_actions(self):
        message = type("Message", (), {"reply_text": AsyncMock()})()
        update = type("Update", (), {"effective_message": message})()

        await bot.start_command(update, type("Context", (), {})())

        message.reply_text.assert_awaited_once()
        text = message.reply_text.await_args.args[0]
        self.assertIn("Find something. Save it. Keep track.", text)
        markup = message.reply_text.await_args.kwargs["reply_markup"]
        self.assertEqual(len(markup.inline_keyboard), 3)
        self.assertEqual([len(row) for row in markup.inline_keyboard], [2, 1, 1])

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
        message, query, update, context = await self._run_menu("hm:home")
        await bot.callback_router(update, context)

        text = message.edit_text.await_args.args[0]
        self.assertIn("Find something. Save it. Keep track.", text)
        self.assertIn("Choose where to go", text)
        markup = message.edit_text.await_args.kwargs["reply_markup"]
        self.assertEqual(len(markup.inline_keyboard), 3)
        self.assertEqual([len(row) for row in markup.inline_keyboard], [2, 1, 1])

    async def test_my_library_has_separate_movie_series_and_anime_entries(self):
        message, query, update, context = await self._run_menu("hm:mylists")
        await bot.callback_router(update, context)

        text = message.edit_text.await_args.args[0]
        self.assertNotIn("All Titles", text)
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

    async def test_submenus_explain_their_actions(self):
        cases = [
            ("hm:mylists", "Your saved titles, all in one place"),
            ("hm:search", "Find a movie or show by typing its name"),
            ("hm:discover", "Explore curated movie lists:"),
            ("hm:settings", "Manage your bot experience"),
        ]
        for callback, expected in cases:
            with self.subTest(callback=callback):
                message, query, update, context = await self._run_menu(callback)
                await bot.callback_router(update, context)
                self.assertIn(expected, message.edit_text.await_args.args[0])

    async def test_discover_menu_is_short_and_lets_buttons_explain_options(self):
        message, query, update, context = await self._run_menu("hm:discover")
        await bot.callback_router(update, context)

        text = message.edit_text.await_args.args[0]
        self.assertEqual(
            text,
            "🧭 DISCOVER MOVIES\\n"
            "━━━━━━━━━━━━━━━━━━\\n"
            "Explore curated movie lists:",
        )
        self.assertNotIn("Trending with viewers", text)
        markup = message.edit_text.await_args.kwargs["reply_markup"]
        self.assertEqual([len(row) for row in markup.inline_keyboard], [2, 2, 2, 2, 1])


if __name__ == "__main__":
    unittest.main()
