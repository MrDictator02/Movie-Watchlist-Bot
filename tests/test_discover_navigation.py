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
        self.assertEqual([len(row) for row in markup.inline_keyboard], [1, 1, 2, 2])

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
        self.assertEqual([len(row) for row in markup.inline_keyboard], [1, 1, 2, 2])

    def test_discover_text_uses_movies_and_preserves_context(self):
        popular = bot._discover_text({
            "category": "popular", "page": 1, "total_pages": 4, "total_results": 20,
        })
        self.assertEqual(
            popular,
            "🔥 POPULAR MOVIES\n"
            "━━━━━━━━━━━━━━━━━━\n"
            "Page 1 of 4 • 20 movies\n\n"
            "Tap a movie to see details.",
        )
        self.assertNotIn("results", popular)

        genre_text = bot._discover_text({
            "category": "genre", "genre_name": "Sci-Fi",
            "page": 2, "total_pages": 3, "total_results": 12,
        })
        self.assertIn("SCI-FI MOVIES", genre_text)
        year_text = bot._discover_text({
            "category": "year", "year": 2025,
            "page": 1, "total_pages": 1, "total_results": 1,
        })
        self.assertIn("2025", year_text)
        self.assertIn("1 movie\n", year_text)
        runtime_text = bot._discover_text({
            "category": "runtime", "runtime_label": "91–120 Minutes",
            "page": 1, "total_pages": 2, "total_results": 8,
        })
        self.assertIn("91–120 MINUTES", runtime_text)

    def test_discover_pagination_and_five_movie_limit(self):
        movies = [
            {"id": i, "title": f"Movie {i}", "release_date": "2024-01-01"}
            for i in range(1, 8)
        ]
        # First page of 3
        first = bot._discover_keyboard("tok1", {"page": 1, "total_pages": 3, "results": movies}).inline_keyboard
        self.assertEqual(len(first[:5]), 5)
        self.assertTrue(all(len(row) == 1 for row in first[:5]))
        self.assertEqual([b.callback_data for b in first[5]], ["dp:tok1:n"])
        self.assertEqual([(b.text, b.callback_data) for b in first[6]], [("⬅️ Discover", "hm:discover")])

        # Middle page of 3
        middle = bot._discover_keyboard("tok1", {"page": 2, "total_pages": 3, "results": movies}).inline_keyboard
        self.assertEqual([b.callback_data for b in middle[5]], ["dp:tok1:p", "dp:tok1:n"])

        # Final page of 3
        last = bot._discover_keyboard("tok1", {"page": 3, "total_pages": 3, "results": movies}).inline_keyboard
        self.assertEqual([b.callback_data for b in last[5]], ["dp:tok1:p"])

        # Single page hides pagination
        single = bot._discover_keyboard("tok1", {"page": 1, "total_pages": 1, "results": movies[:2]}).inline_keyboard
        self.assertEqual(len(single), 3)
        self.assertEqual([(b.text, b.callback_data) for b in single[-1]], [("⬅️ Discover", "hm:discover")])

        # Long/Unicode/missing-year labels stay within 60 chars and 64 UTF-8 byte callbacks
        unicode_movies = [
            {"id": 1, "title": "விக்ரம்", "release_date": ""},
            {"id": 2, "title": "कल्कि 2898 एडी", "release_date": "2024-06-27"},
            {"id": 3, "title": "விக்ரம் — ரத்த சரித்திரம் " * 3, "release_date": ""},
        ]
        u_kb = bot._discover_keyboard("tok12345", {"page": 1, "total_pages": 1, "results": unicode_movies})
        self.assertEqual(u_kb.inline_keyboard[0][0].text, "விக்ரம் (Year unknown)")
        self.assertEqual(u_kb.inline_keyboard[1][0].text, "कल्कि 2898 एडी (2024)")
        self.assertEqual(len(u_kb.inline_keyboard[2][0].text), 60)
        self.assertTrue(u_kb.inline_keyboard[2][0].text.endswith("..."))
        for row in u_kb.inline_keyboard:
            for button in row:
                self.assertLessEqual(len(button.callback_data.encode("utf-8")), 64)

    def test_runtime_year_and_genre_keyboards_preserve_boundaries_and_back_label(self):
        runtime_kb = bot._runtime_keyboard().inline_keyboard
        self.assertEqual(
            [(b.text, b.callback_data) for row in runtime_kb for b in row],
            [
                ("90 minutes or less", "drun:0:90"),
                ("91–120 minutes", "drun:91:120"),
                ("More than 120 minutes", "drun:121:0"),
                ("⬅️ Discover", "hm:discover"),
            ],
        )
        year_kb = bot._year_keyboard().inline_keyboard
        self.assertTrue(all(len(row) == 2 for row in year_kb[:-1]))
        self.assertEqual([(b.text, b.callback_data) for b in year_kb[-1]], [("⬅️ Discover", "hm:discover")])

        genre_kb = bot._genre_keyboard([
            {"id": 28, "name": "Action"},
            {"id": 18, "name": "Drama"},
            {"id": 878, "name": "Science Fiction"},
        ]).inline_keyboard
        self.assertEqual([len(row) for row in genre_kb], [2, 1, 1])
        self.assertEqual([(b.text, b.callback_data) for b in genre_kb[-1]], [("⬅️ Discover", "hm:discover")])
        for kb in (runtime_kb, year_kb, genre_kb):
            for row in kb:
                for button in row:
                    self.assertLessEqual(len(button.callback_data.encode("utf-8")), 64)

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

    async def test_discover_callbacks_edit_caption_on_photo_cards(self):
        for callback_data in ("dcat:popular", "druntimes", "dyears", "dgenres"):
            with self.subTest(callback_data=callback_data):
                status_message = type("StatusPhotoMessage", (), {
                    "photo": [object()],
                    "edit_caption": AsyncMock(),
                    "edit_text": AsyncMock(),
                })()
                message = type("PhotoMessage", (), {
                    "photo": [object()],
                    "edit_caption": AsyncMock(return_value=status_message),
                    "edit_text": AsyncMock(),
                })()
                query = type("CallbackQuery", (), {
                    "data": callback_data,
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
                with (
                    patch.object(
                        bot, "discover_movies",
                        new=AsyncMock(return_value={"results": [], "page": 1, "total_pages": 1, "total_results": 0}),
                    ),
                    patch.object(
                        bot, "get_movie_genres",
                        new=AsyncMock(return_value=[{"id": 28, "name": "Action"}]),
                    ),
                ):
                    await bot.callback_router(update, context)

                message.edit_caption.assert_awaited_once()
                message.edit_text.assert_not_awaited()
                if callback_data == "dcat:popular":
                    status_message.edit_caption.assert_awaited_once()
                    status_message.edit_text.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
