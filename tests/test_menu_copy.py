from __future__ import annotations

import unittest
from unittest.mock import AsyncMock

import bot


class MenuCopyTests(unittest.IsolatedAsyncioTestCase):
    async def test_start_menu_has_clear_overview_and_preserves_six_actions(self):
        message = type("Message", (), {"reply_text": AsyncMock()})()
        update = type("Update", (), {"effective_message": message})()

        await bot.start_command(update, type("Context", (), {})())

        message.reply_text.assert_awaited_once()
        text = message.reply_text.await_args.args[0]
        self.assertIn("Your personal space for movies, series and anime", text)
        self.assertIn("Build your movie watchlists", text)
        self.assertIn("Track shows and episodes", text)
        markup = message.reply_text.await_args.kwargs["reply_markup"]
        self.assertEqual(len(markup.inline_keyboard), 3)
        self.assertTrue(all(len(row) == 2 for row in markup.inline_keyboard))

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
        self.assertIn("Your personal space for movies, series and anime", text)
        self.assertIn("Choose a section below to get started", text)
        markup = message.edit_text.await_args.kwargs["reply_markup"]
        self.assertEqual(len(markup.inline_keyboard), 3)

    async def test_submenus_explain_their_actions(self):
        cases = [
            ("hm:mylists", "Everything you save, organised in one place"),
            ("hm:search", "Find a movie or show by typing its name"),
            ("hm:discover", "Need something to watch? Explore curated movie lists"),
            ("hm:settings", "Manage your bot experience"),
        ]
        for callback, expected in cases:
            with self.subTest(callback=callback):
                message, query, update, context = await self._run_menu(callback)
                await bot.callback_router(update, context)
                self.assertIn(expected, message.edit_text.await_args.args[0])


if __name__ == "__main__":
    unittest.main()
