from __future__ import annotations

import unittest
from unittest.mock import AsyncMock, patch

import bot


class MovieSearchSessionExpiryTests(unittest.IsolatedAsyncioTestCase):
    def make_update(self, callback_data):
        message = type("Message", (), {"edit_text": AsyncMock()})()
        query = type("CallbackQuery", (), {
            "data": callback_data,
            "from_user": type("User", (), {"id": 7})(),
            "answer": AsyncMock(),
            "message": message,
        })()
        context = type("Context", (), {
            "user_data": {"search_sessions": {}},
            "application": type("Application", (), {
                "bot_data": {"tmdb_session": None},
            })(),
        })()
        update = type("Update", (), {"callback_query": query})()
        return update, context, query, message

    async def test_expired_movie_result_does_not_open_details(self):
        update, context, query, message = self.make_update("sr:expired:0")

        with patch.object(bot, "_send_movie_details", new=AsyncMock()) as send_details:
            await bot.callback_router(update, context)

        query.answer.assert_awaited_once()
        self.assertIn("search expired", message.edit_text.await_args.args[0].lower())
        send_details.assert_not_awaited()

    async def test_expired_add_to_watchlist_button_does_not_show_groups(self):
        update, context, query, message = self.make_update("ad:expired")

        with patch.object(bot, "list_groups", new=AsyncMock()) as list_groups:
            await bot.callback_router(update, context)

        query.answer.assert_awaited_once()
        self.assertIn("selection expired", message.edit_text.await_args.args[0].lower())
        list_groups.assert_not_awaited()

    async def test_expired_group_selection_does_not_write_to_library(self):
        update, context, query, message = self.make_update("ag:expired:123")

        with patch.object(bot, "add_movie", new=AsyncMock()) as add_movie:
            await bot.callback_router(update, context)

        query.answer.assert_awaited_once()
        self.assertIn("selection expired", message.edit_text.await_args.args[0].lower())
        add_movie.assert_not_awaited()


    async def test_expired_favourite_button_does_not_read_or_write_preferences(self):
        update, context, query, message = self.make_update("mf:expired")

        with (
            patch.object(bot, "get_movie_preference", new=AsyncMock()) as get_preference,
            patch.object(bot, "set_movie_favourite", new=AsyncMock()) as set_favourite,
        ):
            await bot.callback_router(update, context)

        self.assertIn("movie selection expired", message.edit_text.await_args.args[0].lower())
        get_preference.assert_not_awaited()
        set_favourite.assert_not_awaited()

    async def test_expired_reaction_button_does_not_read_or_write_preferences(self):
        update, context, query, message = self.make_update("mr:like:expired")

        with (
            patch.object(bot, "get_movie_preference", new=AsyncMock()) as get_preference,
            patch.object(bot, "set_movie_reaction", new=AsyncMock()) as set_reaction,
        ):
            await bot.callback_router(update, context)

        self.assertIn("movie selection expired", message.edit_text.await_args.args[0].lower())
        get_preference.assert_not_awaited()
        set_reaction.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
