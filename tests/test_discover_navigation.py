from __future__ import annotations

import unittest
from unittest.mock import AsyncMock, patch

import bot


class DiscoverNavigationTests(unittest.IsolatedAsyncioTestCase):
    async def test_empty_collection_has_discover_menu_back_button(self):
        status_message = type("StatusMessage", (), {"edit_text": AsyncMock()})()
        message = type("Message", (), {
            "edit_text": AsyncMock(return_value=status_message),
        })()
        query = type("CallbackQuery", (), {
            "data": "dcat:popular",
            "from_user": type("User", (), {"id": 7})(),
            "answer": AsyncMock(),
            "message": message,
        })()
        context = type("Context", (), {
            "application": type("Application", (), {
                "bot_data": {"tmdb_session": None},
            })(),
        })()
        update = type("Update", (), {"callback_query": query})()

        with patch.object(
            bot, "discover_movies", new=AsyncMock(return_value={"results": []})
        ):
            await bot.callback_router(update, context)

        query.answer.assert_awaited_once()
        status_message.edit_text.assert_awaited_once()
        self.assertEqual(
            status_message.edit_text.await_args.args[0],
            "No movies found in this collection.",
        )
        markup = status_message.edit_text.await_args.kwargs["reply_markup"]
        callbacks = [
            button.callback_data
            for row in markup.inline_keyboard
            for button in row
        ]
        self.assertEqual(callbacks, ["hm:discover"])


    def test_movie_details_keyboard_has_home_navigation(self):
        markup = bot._movie_details_keyboard(
            "token",
            {"id": 101},
            (False, None),
        )
        callbacks = [
            button.callback_data
            for row in markup.inline_keyboard
            for button in row
        ]
        self.assertIn("hm:home", callbacks)


if __name__ == "__main__":
    unittest.main()
