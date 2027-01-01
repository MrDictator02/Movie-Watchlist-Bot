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

    async def test_page_two_and_last_movie_search_results_open_details(self):
        results = [
            {"id": 100 + i, "title": f"Movie {i}", "release_date": "2024-01-01"}
            for i in range(20)
        ]
        for index in (5, 19):
            with self.subTest(index=index):
                update, context, query, _message = self.make_update(f"sr:tok1:{index}")
                query.edit_message_reply_markup = AsyncMock()
                context.user_data["search_sessions"]["tok1"] = {
                    "query": "Movie",
                    "tmdb_page": 1,
                    "total_pages": 1,
                    "total_results": 20,
                    "results": results,
                    "offset": 5,
                    "selected_movie": None,
                }
                with patch.object(bot, "_send_movie_details", new=AsyncMock()) as send_details:
                    await bot.callback_router(update, context)

                send_details.assert_awaited_once()
                self.assertEqual(send_details.await_args.args[1], results[index])
                self.assertEqual(
                    context.user_data["search_sessions"]["tok1"]["selected_movie"],
                    results[index],
                )

    async def test_out_of_range_and_expired_page_two_movie_search_results_do_not_open_details(self):
        results = [{"id": 100 + i, "title": f"Movie {i}"} for i in range(20)]
        for callback_data in ("sr:tok1:20", "sr:expired:5"):
            with self.subTest(callback_data=callback_data):
                update, context, _query, message = self.make_update(callback_data)
                context.user_data["search_sessions"]["tok1"] = {
                    "query": "Movie",
                    "tmdb_page": 1,
                    "total_pages": 1,
                    "total_results": 20,
                    "results": results,
                    "offset": 15,
                    "selected_movie": None,
                }
                with patch.object(bot, "_send_movie_details", new=AsyncMock()) as send_details:
                    await bot.callback_router(update, context)

                self.assertIn("search expired", message.edit_text.await_args.args[0].lower())
                send_details.assert_not_awaited()

    async def test_malformed_movie_search_index_is_rejected(self):
        update, context, _query, message = self.make_update("sr:tok1:abc")
        with patch.object(bot, "_send_movie_details", new=AsyncMock()) as send_details:
            await bot.callback_router(update, context)

        self.assertIn("invalid or expired", message.edit_text.await_args.args[0].lower())
        send_details.assert_not_awaited()

    async def test_movie_photo_card_callbacks_edit_caption_instead_of_text(self):
        cases = (
            ("mfav:0", bot.get_favourites_page, ([], 0)),
            ("mgd:2", bot.get_group, (2, "Sci-Fi")),
            ("mgc:2", bot.delete_movie_group, (True, 1, "Sci-Fi")),
            ("dg:series:2", bot.delete_group, (True, 1, "Drama")),
            ("dn", None, None),
        )
        for callback_data, target, return_value in cases:
            with self.subTest(callback_data=callback_data):
                message = type("PhotoMessage", (), {
                    "photo": [object()],
                    "edit_caption": AsyncMock(),
                    "edit_text": AsyncMock(),
                })()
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
                if callback_data == "mgd:2":
                    side_effect = [(2, "Sci-Fi"), [(2, "Sci-Fi", 3)]]
                    mock_thread = AsyncMock(side_effect=side_effect)
                elif target is not None:
                    mock_thread = AsyncMock(return_value=return_value)
                else:
                    mock_thread = AsyncMock()
                with patch.object(bot.asyncio, "to_thread", new=mock_thread):
                    await bot.callback_router(update, context)

                message.edit_caption.assert_awaited_once()
                message.edit_text.assert_not_awaited()

    async def test_add_movie_shows_open_group_and_home_buttons(self):
        update, context, _query, message = self.make_update("ag:tok1:2")
        context.user_data["search_sessions"]["tok1"] = {
            "query": "Dune",
            "results": [],
            "selected_movie": {"id": 42, "title": "Dune", "release_date": "2021-09-15"},
        }
        with patch.object(
            bot.asyncio, "to_thread",
            new=AsyncMock(side_effect=[("added", None), (2, "Sci-Fi")]),
        ):
            await bot.callback_router(update, context)

        callbacks = [
            b.callback_data
            for row in message.edit_text.await_args.kwargs["reply_markup"].inline_keyboard
            for b in row
        ]
        self.assertEqual(callbacks, ["wg:2:0", "hm:home"])

    async def test_move_movie_back_returns_to_item_actions(self):
        update, context, _query, message = self.make_update("mv:101:2:1")
        with patch.object(
            bot.asyncio, "to_thread",
            new=AsyncMock(return_value=[(1, "General", 3), (2, "Sci-Fi", 2)]),
        ):
            await bot.callback_router(update, context)

        callbacks = [
            b.callback_data
            for row in message.edit_text.await_args.kwargs["reply_markup"].inline_keyboard
            for b in row
        ]
        self.assertIn("wi:101:2:1", callbacks)
        self.assertNotIn("pg:2:1", callbacks)

    async def test_group_delete_and_item_remove_copy_match_db_behavior(self):
        update, context, _query, message = self.make_update("mgc:2")
        with patch.object(bot.asyncio, "to_thread", new=AsyncMock(return_value=(True, 1, "Sci-Fi"))):
            await bot.callback_router(update, context)
        text = message.edit_text.await_args.args[0]
        self.assertIn("Moved 1 movie to General", text)
        self.assertNotIn("Removed", text)

        update2, context2, _query2, message2 = self.make_update("dg:series:2")
        with patch.object(bot.asyncio, "to_thread", new=AsyncMock(return_value=(True, 2, "Drama"))):
            await bot.callback_router(update2, context2)
        text2 = message2.edit_text.await_args.args[0]
        self.assertIn("Moved 2 Series titles to General", text2)

        update3, context3, _query3, message3 = self.make_update("rc:101:2:0")
        with patch.object(
            bot.asyncio, "to_thread",
            new=AsyncMock(side_effect=["Dune", (2, "Sci-Fi"), True]),
        ):
            await bot.callback_router(update3, context3)
        text3 = message3.edit_text.await_args.args[0]
        self.assertNotIn("Copies in other groups", text3)
        self.assertIn("removed from your watchlist", text3)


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
        self.assertEqual([len(row) for row in rows], [1, 1, 2, 2])
        self.assertEqual([button.text for button in rows[0]], ["📥 Add to Watchlist"])
        self.assertEqual([button.text for button in rows[1]], ["⭐ Favourite"])
        self.assertEqual([button.text for button in rows[2]], ["👍 Like", "👎 Dislike"])
        self.assertEqual([button.text for button in rows[3]], ["⬅️ Back", "🏠 Home"])
        self.assertEqual(
            [[button.callback_data for button in row] for row in rows],
            [
                ["ad:token"],
                ["mf:token"],
                ["mr:like:token", "mr:dislike:token"],
                ["sback:token", "hm:home"],
            ],
        )

    def test_movie_card_preference_combinations_and_surprise_navigation(self):
        cases = (
            ((False, None), "⭐ Favourite", "👍 Like", "👎 Dislike"),
            ((True, None), "⭐ Favourited", "👍 Like", "👎 Dislike"),
            ((False, "like"), "⭐ Favourite", "👍 Liked", "👎 Dislike"),
            ((True, "like"), "⭐ Favourited", "👍 Liked", "👎 Dislike"),
            ((False, "dislike"), "⭐ Favourite", "👍 Like", "👎 Disliked"),
            ((True, "dislike"), "⭐ Favourited", "👍 Like", "👎 Disliked"),
        )
        for pref, fav_label, like_label, dislike_label in cases:
            with self.subTest(preference=pref):
                rows = bot._movie_details_keyboard("tok1", {"id": 1}, pref).inline_keyboard
                self.assertEqual([len(row) for row in rows], [1, 1, 2, 2])
                self.assertEqual(rows[1][0].text, fav_label)
                self.assertEqual([rows[2][0].text, rows[2][1].text], [like_label, dislike_label])
                self.assertEqual(rows[3][0].callback_data, "sback:tok1")
                self.assertEqual(rows[3][1].callback_data, "hm:home")

        surprise_rows = bot._movie_details_keyboard("tok1", {"id": 1}, (True, "like"), surprise=True).inline_keyboard
        self.assertEqual([len(row) for row in surprise_rows], [1, 1, 2, 2])
        self.assertEqual([b.text for b in surprise_rows[3]], ["🎲 Next Surprise", "⬅️ Discover"])
        self.assertEqual([b.callback_data for b in surprise_rows[3]], ["dsurprise:n", "hm:discover"])

    def test_movie_label_handles_long_unicode_indic_and_missing_year_titles(self):
        indic = bot._movie_label({"title": "ఆర్ఆర్ఆర్ — రౌద్రం రణం రుధిరం 🎬", "release_date": "2022-03-25"})
        self.assertIn("(2022)", indic)
        self.assertLessEqual(len(indic), 64)

        missing_year = bot._movie_label({"title": "Untitled Story", "release_date": ""})
        self.assertEqual(missing_year, "Untitled Story (Year unknown)")

        long_title = bot._movie_label({"title": "A" * 90, "release_date": ""})
        self.assertEqual(len(long_title), 60)
        self.assertTrue(long_title.endswith("..."))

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


class FavouritesCopyTests(unittest.IsolatedAsyncioTestCase):
    async def test_empty_favourites_shows_clear_guidance_without_pagination(self):
        message = type("Message", (), {"edit_text": AsyncMock()})()
        with patch.object(bot.asyncio, "to_thread", new=AsyncMock(return_value=([], 0))):
            await bot._show_favourites(message, 7, 0, edit=True)

        text = message.edit_text.await_args.args[0]
        self.assertEqual(
            text,
            "⭐ FAVOURITES\n"
            "━━━━━━━━━━━━━━━━━━\n"
            "You haven't added any favourites yet.\n\n"
            "Tap ⭐ Favourite on a movie to save it here.",
        )
        self.assertNotIn("watchlist", text.lower())
        rows = message.edit_text.await_args.kwargs["reply_markup"].inline_keyboard
        self.assertEqual(len(rows), 1)
        self.assertEqual(
            [(b.text, b.callback_data) for b in rows[0]],
            [("⬅️ My Library", "hm:mylists"), ("🏠 Home", "hm:home")],
        )

    async def test_populated_favourites_copy_and_pagination(self):
        message = type("Message", (), {"edit_text": AsyncMock()})()
        sample = [(i, f"Movie {i}", 2020 + i) for i in range(1, 6)]
        with patch.object(bot.asyncio, "to_thread", new=AsyncMock(return_value=(sample, 7))):
            await bot._show_favourites(message, 7, 0, edit=True)

        text = message.edit_text.await_args.args[0]
        self.assertIn("Movies you marked to watch again.", text)
        self.assertIn("7 movies · Page 1/2", text)
        self.assertIn("Tap a movie to see its details.", text)
        rows = message.edit_text.await_args.kwargs["reply_markup"].inline_keyboard
        callbacks = [b.callback_data for row in rows for b in row]
        self.assertIn("mfav:1", callbacks)
        self.assertNotIn("mfav:-1", callbacks)
        self.assertEqual(
            [(b.text, b.callback_data) for b in rows[-1]],
            [("⬅️ My Library", "hm:mylists"), ("🏠 Home", "hm:home")],
        )
