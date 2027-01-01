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
        self.assertEqual([len(row) for row in markup.inline_keyboard], [1, 3, 2])

    def test_surprise_movie_card_has_next_surprise_and_discover_buttons(self):
        markup = bot._movie_details_keyboard(
            "token",
            {"id": 101},
            (False, None),
            surprise=True,
        )
        callbacks = [
            button.callback_data
            for row in markup.inline_keyboard
            for button in row
        ]
        self.assertIn("dsurprise:n", callbacks)
        self.assertIn("hm:discover", callbacks)
        self.assertNotIn("sback:token", callbacks)
        self.assertEqual([len(row) for row in markup.inline_keyboard], [1, 3, 2])


    async def test_expired_discover_page_button_shows_recovery_message(self):
        message = type("Message", (), {"edit_text": AsyncMock()})()
        query = type("CallbackQuery", (), {
            "data": "dp:expired:n",
            "from_user": type("User", (), {"id": 7})(),
            "answer": AsyncMock(),
            "message": message,
        })()
        context = type("Context", (), {"user_data": {"discover_sessions": {}}})()
        update = type("Update", (), {"callback_query": query})()

        await bot.callback_router(update, context)

        query.answer.assert_awaited_once()
        message.edit_text.assert_awaited_once()
        self.assertEqual(
            message.edit_text.await_args.args[0],
            "⌛ This Discover page expired. Open Discover again.",
        )

    async def test_expired_discover_selection_does_not_fetch_movie_details(self):
        message = type("Message", (), {
            "edit_text": AsyncMock(),
            "reply_text": AsyncMock(),
            "reply_photo": AsyncMock(),
        })()
        query = type("CallbackQuery", (), {
            "data": "dr:expired:0",
            "from_user": type("User", (), {"id": 7})(),
            "answer": AsyncMock(),
            "message": message,
        })()
        context = type("Context", (), {
            "user_data": {"discover_sessions": {}},
            "application": type("Application", (), {
                "bot_data": {"tmdb_session": None},
            })(),
        })()
        update = type("Update", (), {"callback_query": query})()

        with patch.object(bot, "_send_movie_details", new=AsyncMock()) as send_details:
            await bot.callback_router(update, context)

        query.answer.assert_awaited_once()
        message.edit_text.assert_awaited_once()
        self.assertEqual(
            message.edit_text.await_args.args[0],
            "⌛ This Discover selection expired. Open Discover again.",
        )
        send_details.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
