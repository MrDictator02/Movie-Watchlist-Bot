from __future__ import annotations

import unittest
from unittest.mock import AsyncMock, patch

import bot
from tmdb import format_movie


class MovieSearchSessionExpiryTests(unittest.IsolatedAsyncioTestCase):

    async def test_movie_search_uses_provider_neutral_messages(self):
        status = type("Status", (), {"edit_text": AsyncMock()})()
        message = type("Message", (), {"reply_text": AsyncMock(return_value=status)})()
        update = type("Update", (), {
            "effective_user": type("User", (), {"id": 7})(),
            "effective_message": message,
        })()
        context = type("Context", (), {
            "args": ["Dune"],
            "user_data": {},
            "application": type("Application", (), {
                "bot_data": {"tmdb_session": None},
            })(),
        })()
        with patch.object(bot, "search_movie", new=AsyncMock(side_effect=RuntimeError("provider unavailable"))):
            await bot._search_command(update, context)

        self.assertEqual(message.reply_text.await_args.args[0], "🔎 Searching…")
        error_text = status.edit_text.await_args.args[0]
        self.assertIn("Search failed", error_text)
        self.assertNotIn("TMDb", error_text)
        self.assertNotIn("API key", error_text)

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



class CompactMovieCardTests(unittest.TestCase):
    def test_search_banner_is_compact_and_omits_redundant_counts(self):
        state = {
            "query": "Dune",
            "offset": 0,
            "results": [{}, {}, {}],
            "total_results": 999,
            "tmdb_page": 1,
        }
        text = bot._search_results_text(state)
        self.assertEqual(text, "🔎 Dune\nSelect a movie:")
        self.assertNotIn("TMDb", text)
        self.assertNotIn("matching movies", text)

    def test_movie_card_actions_use_compact_two_column_rows(self):
        keyboard = bot._movie_details_keyboard("token", {"id": 1}, (False, None))
        rows = keyboard.inline_keyboard
        self.assertEqual(len(rows), 4)
        self.assertEqual([button.text for button in rows[0]], ["📥 Add to Watchlist"])
        self.assertEqual([button.text for button in rows[1]], ["⭐ Favourite", "👍 Like"])
        self.assertEqual([button.text for button in rows[2]], ["👎 Dislike", "🏠 Home"])
        self.assertEqual([button.text for button in rows[3]], ["⬅️ Back to Results"])
        self.assertEqual(rows[3][0].callback_data, "sback:token")

    def test_movie_card_truncates_long_overview_and_omits_external_links(self):
        movie = {
            "title": "Example",
            "release_date": "2020-01-01",
            "vote_average": 7.5,
            "overview": "A detailed plot. " * 40,
            "external_ids": {"imdb_id": "tt1234567"},
            "videos": {"results": [{
                "site": "YouTube", "key": "trailer123",
                "type": "Trailer", "official": True,
            }]},
        }
        text = format_movie(movie)
        overview = text.split("\n\n", 1)[1]
        self.assertLessEqual(len(overview), 240)
        self.assertTrue(overview.endswith("..."))
        self.assertNotIn("imdb.com", text)
        self.assertNotIn("youtube.com", text)
