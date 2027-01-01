from __future__ import annotations

import asyncio
import time
import unittest
from unittest.mock import AsyncMock, patch

from telegram import ForceReply
from telegram.error import BadRequest

import bot


class MenuCopyTests(unittest.IsolatedAsyncioTestCase):
    async def _run_menu(self, callback_data: str):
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
        await bot.callback_router(update, context)
        text = message.edit_text.await_args.args[0]
        markup = message.edit_text.await_args.kwargs["reply_markup"]
        return text, markup

    def _assert_menu_hygiene(self, markup):
        seen_callbacks = set()
        seen_labels = set()
        for row in markup.inline_keyboard:
            self.assertLessEqual(len(row), 2)
            for button in row:
                self.assertLessEqual(len(button.callback_data.encode("utf-8")), 64)
                self.assertNotIn(button.callback_data, seen_callbacks)
                self.assertNotIn(button.text, seen_labels)
                seen_callbacks.add(button.callback_data)
                seen_labels.add(button.text)

    async def test_start_and_home_menu_are_identical_and_compact(self):
        start_message = type("Message", (), {"reply_text": AsyncMock()})()
        start_update = type("Update", (), {"effective_message": start_message})()
        await bot.start_command(start_update, type("Context", (), {})())

        start_message.reply_text.assert_awaited_once()
        start_text = start_message.reply_text.await_args.args[0]
        start_markup = start_message.reply_text.await_args.kwargs["reply_markup"]

        home_text, home_markup = await self._run_menu("hm:home")

        expected_text = (
            "🎬 MY WATCHLIST\n"
            "━━━━━━━━━━━━━━━━━━\n"
            "Find something to watch, save it, and keep track.\n\n"
            "What would you like to do?"
        )
        self.assertEqual(start_text, expected_text)
        self.assertEqual(home_text, start_text)
        self.assertNotIn("/search", start_text)
        self.assertNotIn("/watchlist", start_text)
        self.assertNotIn("Choose where to go", start_text)

        self.assertEqual([len(row) for row in start_markup.inline_keyboard], [2, 1, 1])
        self.assertEqual(
            [[(b.text, b.callback_data) for b in row] for row in home_markup.inline_keyboard],
            [[(b.text, b.callback_data) for b in row] for row in start_markup.inline_keyboard],
        )
        self.assertEqual(
            [(b.text, b.callback_data) for row in home_markup.inline_keyboard for b in row],
            [
                ("🔍 Search", "hm:search"),
                ("🧭 Discover", "hm:discover"),
                ("📚 My Library", "hm:mylists"),
                ("⚙️ Settings", "hm:settings"),
            ],
        )
        self._assert_menu_hygiene(home_markup)

    async def test_my_library_has_separate_movie_series_and_anime_entries(self):
        text, markup = await self._run_menu("hm:mylists")
        self.assertEqual(
            text,
            "📚 MY LIBRARY\n"
            "━━━━━━━━━━━━━━━━━━\n"
            "Everything you have saved, watched or enjoyed.\n\n"
            "What would you like to open?",
        )
        self.assertEqual([len(row) for row in markup.inline_keyboard], [1, 2, 1, 1, 1])
        self.assertEqual(
            [(b.text, b.callback_data) for row in markup.inline_keyboard for b in row],
            [
                ("🎬 Movies", "hm:moviegroups"),
                ("📺 Series", "lib:series:0:0"),
                ("🍥 Anime", "lib:anime:0:0"),
                ("⭐ Favourites", "mfav:0"),
                ("🕘 Watched History", "hist:0"),
                ("🏠 Home", "hm:home"),
            ],
        )
        self.assertNotIn("All Titles", text)
        callbacks = [b.callback_data for row in markup.inline_keyboard for b in row]
        self.assertNotIn("lib:all:0:0", callbacks)
        self.assertNotIn("lib:shows:0:0", callbacks)
        self._assert_menu_hygiene(markup)

    async def test_submenus_use_natural_copy_and_preserve_existing_callbacks(self):
        search_text, search_markup = await self._run_menu("hm:search")
        self.assertEqual(
            search_text,
            "🔍 FIND SOMETHING TO WATCH\n"
            "━━━━━━━━━━━━━━━━━━\n"
            "Search by title and add it to your watchlist.\n\n"
            "What would you like to find?",
        )
        self.assertNotIn("Choose a category", search_text)
        self.assertNotIn("/search", search_text)
        self.assertEqual([len(row) for row in search_markup.inline_keyboard], [1, 2, 1])
        self.assertEqual(
            [(b.text, b.callback_data) for row in search_markup.inline_keyboard for b in row],
            [
                ("🎬 Movies", "srch:movie"),
                ("📺 Series", "srch:series"),
                ("🍥 Anime", "srch:anime"),
                ("🏠 Home", "hm:home"),
            ],
        )
        self._assert_menu_hygiene(search_markup)

        settings_text, settings_markup = await self._run_menu("hm:settings")
        self.assertEqual(
            settings_text,
            "⚙️ SETTINGS\n"
            "━━━━━━━━━━━━━━━━━━\n"
            "Choose what the bot should remember and notify you about.",
        )
        self.assertEqual([len(row) for row in settings_markup.inline_keyboard], [1, 1, 1, 1])
        self.assertEqual(
            [(b.text, b.callback_data) for row in settings_markup.inline_keyboard for b in row],
            [
                ("🔔 Notifications", "sett:notifications"),
                ("📋 Watchlist Preferences", "sett:watchlist"),
                ("ℹ️ About & Help", "sett:about"),
                ("🏠 Home", "hm:home"),
            ],
        )
        self._assert_menu_hygiene(settings_markup)

    async def test_discover_menu_is_short_and_lets_buttons_explain_options(self):
        text, markup = await self._run_menu("hm:discover")
        self.assertEqual(
            text,
            "🧭 DISCOVER MOVIES\n"
            "━━━━━━━━━━━━━━━━━━\n"
            "Not sure what to watch?\n"
            "Browse a list or narrow it down.",
        )
        self.assertNotIn("Trending with viewers", text)
        self.assertEqual([len(row) for row in markup.inline_keyboard], [2, 2, 2, 2, 1])
        self.assertEqual(
            [(b.text, b.callback_data) for row in markup.inline_keyboard for b in row],
            [
                ("🔥 Popular", "dcat:popular"),
                ("⭐ Top Rated", "dcat:top_rated"),
                ("📅 Upcoming", "dcat:upcoming"),
                ("🎥 Now Playing", "dcat:now_playing"),
                ("🎭 By Genre", "dgenres"),
                ("📆 By Year", "dyears"),
                ("⏱ By Runtime", "druntimes"),
                ("🎲 Surprise Me", "dsurprise"),
                ("🏠 Home", "hm:home"),
            ],
        )
        self._assert_menu_hygiene(markup)


class SearchMenuInteractionTests(unittest.IsolatedAsyncioTestCase):
    def _make_context(self, user_data: dict | None = None, **attrs):
        data = {
            "user_data": {} if user_data is None else user_data,
            "application": type("Application", (), {"bot_data": {"tmdb_session": object()}})(),
        }
        data.update(attrs)
        return type("Context", (), data)()

    def _make_callback_update(self, callback_data: str, *, message_id: int = 10, prompt_id: int = 20, user_id: int = 17):
        prompt = type("PromptMessage", (), {"message_id": prompt_id})()
        message = type("Message", (), {
            "message_id": message_id,
            "edit_text": AsyncMock(),
            "reply_text": AsyncMock(return_value=prompt),
        })()
        query = type("CallbackQuery", (), {
            "data": callback_data,
            "from_user": type("User", (), {"id": user_id})(),
            "answer": AsyncMock(),
            "message": message,
        })()
        update = type("Update", (), {"callback_query": query})()
        return update, message

    def _make_reply_update(self, text: str, reply_to_message_id: int | None, *, user_id: int = 17):
        status = type("StatusMessage", (), {"edit_text": AsyncMock(), "delete": AsyncMock()})()
        reply_to = None if reply_to_message_id is None else type("ReplyTo", (), {"message_id": reply_to_message_id})()
        message = type("Message", (), {
            "text": text,
            "reply_to_message": reply_to,
            "reply_text": AsyncMock(return_value=status),
        })()
        update = type("Update", (), {
            "effective_message": message,
            "effective_user": type("User", (), {"id": user_id})(),
        })()
        return update, message, status

    async def test_category_buttons_send_force_reply_and_route_to_existing_search_flows(self):
        cases = (
            (
                "srch:movie",
                "Interstellar",
                "bot.search_movie",
                {
                    "page": 1,
                    "total_pages": 1,
                    "total_results": 2,
                    "results": [
                        {"id": 157336, "title": "Interstellar", "release_date": "2014-11-05"},
                        {"id": 1, "title": "Interstellar Wars", "release_date": "2016-06-09"},
                    ],
                },
                "movie",
            ),
            (
                "srch:series",
                "Breaking Bad",
                "v3_handlers.search_series",
                {
                    "page": 1,
                    "total_pages": 1,
                    "results": [
                        {"id": 1396, "name": "Breaking Bad", "first_air_date": "2008-01-20"},
                    ],
                },
                "series",
            ),
            (
                "srch:anime",
                "Naruto",
                "v3_handlers.search_anime",
                {
                    "page": 1,
                    "has_next_page": False,
                    "results": [
                        {"id": 20, "title": {"english": "Naruto", "romaji": "Naruto"}, "seasonYear": 2002},
                    ],
                },
                "anime",
            ),
        )
        for index, (callback_data, query_text, target, payload, expected_type) in enumerate(cases, start=1):
            with self.subTest(category=expected_type):
                context = self._make_context()
                cb_update, cb_message = self._make_callback_update(
                    callback_data, message_id=10 + index, prompt_id=20 + index
                )
                await bot.callback_router(cb_update, context)

                cb_message.reply_text.assert_awaited_once()
                prompt_markup = cb_message.reply_text.await_args.kwargs["reply_markup"]
                self.assertIsInstance(prompt_markup, ForceReply)
                self.assertTrue(prompt_markup.selective)

                pending = context.user_data["pending_search_prompt"]
                self.assertEqual(pending["content_type"], expected_type)
                self.assertEqual(pending["prompt_message_id"], 20 + index)

                edit_markup = cb_message.edit_text.await_args.kwargs["reply_markup"]
                buttons = [b for row in edit_markup.inline_keyboard for b in row]
                self.assertEqual([b.callback_data for b in buttons], [f"srch:cancel:{pending['token']}", "hm:home"])
                for button in buttons:
                    self.assertLessEqual(len(button.callback_data.encode("utf-8")), 64)

                reply_update, reply_message, status = self._make_reply_update(query_text, 20 + index)
                with patch(target, new=AsyncMock(return_value=payload)) as mock_search:
                    await bot.movie_group_rename_text(reply_update, context)

                mock_search.assert_awaited_once()
                self.assertEqual(mock_search.await_args.args[0], query_text)
                reply_message.reply_text.assert_awaited_once_with("🔎 Searching…") if expected_type == "movie" else reply_message.reply_text.assert_awaited_once_with("🔎 Searching...")
                status.edit_text.assert_awaited_once()
                self.assertNotIn("pending_search_prompt", context.user_data)
                self.assertFalse(hasattr(context, "args"))

    async def test_preserves_existing_context_args_when_routing_search(self):
        context = self._make_context(args=["kept", "value"])
        cb_update, _ = self._make_callback_update("srch:movie", message_id=10, prompt_id=21)
        await bot.callback_router(cb_update, context)

        reply_update, _, _ = self._make_reply_update("The Matrix", 21)
        with patch("bot.search_command", new=AsyncMock()) as mock_search:
            async def check_args(update, ctx):
                self.assertEqual(ctx.args, ["The", "Matrix"])

            mock_search.side_effect = check_args
            await bot.movie_group_rename_text(reply_update, context)

        mock_search.assert_awaited_once()
        self.assertEqual(context.args, ["kept", "value"])

    async def test_empty_input_and_expired_prompt_recover_safely(self):
        context = self._make_context()
        cb_update, _ = self._make_callback_update("srch:movie", message_id=10, prompt_id=30)
        await bot.callback_router(cb_update, context)

        empty_update, empty_message, _ = self._make_reply_update("   \n\t ", 30)
        with patch("bot.search_command", new=AsyncMock()) as mock_search:
            await bot.movie_group_rename_text(empty_update, context)
        mock_search.assert_not_awaited()
        self.assertIn("Please enter a title", empty_message.reply_text.await_args.args[0])
        markup = empty_message.reply_text.await_args.kwargs["reply_markup"]
        self.assertEqual(
            [(b.text, b.callback_data) for row in markup.inline_keyboard for b in row],
            [("🔍 Search", "hm:search"), ("🏠 Home", "hm:home")],
        )

        # Replying to the already-consumed prompt shows the expired recovery message.
        reused_update, reused_message, _ = self._make_reply_update("Dune", 30)
        await bot.movie_group_rename_text(reused_update, context)
        self.assertIn("expired", reused_message.reply_text.await_args.args[0])

        # TTL-expired active prompt does not invoke search.
        cb_update2, _ = self._make_callback_update("srch:series", message_id=11, prompt_id=31)
        await bot.callback_router(cb_update2, context)
        context.user_data["pending_search_prompt"]["created_at"] = time.monotonic() - bot.SEARCH_PROMPT_TTL_SECONDS - 1
        expired_update, expired_message, _ = self._make_reply_update("Severance", 31)
        with patch("bot.series_command", new=AsyncMock()) as mock_series:
            await bot.movie_group_rename_text(expired_update, context)
        mock_series.assert_not_awaited()
        self.assertIn("expired", expired_message.reply_text.await_args.args[0])

    async def test_cancel_stale_cancel_hm_search_and_category_switch(self):
        context = self._make_context()
        first_update, first_msg = self._make_callback_update("srch:movie", message_id=10, prompt_id=40)
        await bot.callback_router(first_update, context)
        old_token = context.user_data["pending_search_prompt"]["token"]

        # Switching category supersedes the first prompt.
        second_update, _ = self._make_callback_update("srch:anime", message_id=10, prompt_id=41)
        await bot.callback_router(second_update, context)
        new_token = context.user_data["pending_search_prompt"]["token"]
        self.assertNotEqual(old_token, new_token)

        old_reply_update, old_reply_msg, _ = self._make_reply_update("Inception", 40)
        await bot.movie_group_rename_text(old_reply_update, context)
        self.assertIn("expired", old_reply_msg.reply_text.await_args.args[0])
        self.assertEqual(context.user_data["pending_search_prompt"]["token"], new_token)

        # Stale cancel button must not cancel the newer active prompt.
        stale_cancel, stale_msg = self._make_callback_update(f"srch:cancel:{old_token}", message_id=10)
        stale_msg.edit_text.side_effect = BadRequest("Message is not modified")
        await bot.callback_router(stale_cancel, context)
        self.assertEqual(context.user_data["pending_search_prompt"]["token"], new_token)

        # Active cancel clears the prompt and returns to the Search menu.
        active_cancel, cancel_msg = self._make_callback_update(f"srch:cancel:{new_token}", message_id=10)
        await bot.callback_router(active_cancel, context)
        self.assertNotIn("pending_search_prompt", context.user_data)
        self.assertEqual(cancel_msg.edit_text.await_args.args[0], bot._search_menu_text())

        cancelled_reply, cancelled_msg, _ = self._make_reply_update("Bleach", 41)
        await bot.movie_group_rename_text(cancelled_reply, context)
        self.assertIn("expired", cancelled_msg.reply_text.await_args.args[0])

        # Reopening hm:search also closes any active prompt.
        third_update, _ = self._make_callback_update("srch:series", message_id=12, prompt_id=42)
        await bot.callback_router(third_update, context)
        reopen_update, _ = self._make_callback_update("hm:search", message_id=12)
        await bot.callback_router(reopen_update, context)
        self.assertNotIn("pending_search_prompt", context.user_data)
        late_reply, late_msg, _ = self._make_reply_update("Dark", 42)
        await bot.movie_group_rename_text(late_reply, context)
        self.assertIn("expired", late_msg.reply_text.await_args.args[0])

    async def test_repeated_and_concurrent_category_taps_send_single_prompt(self):
        context = self._make_context()
        gate = asyncio.Event()
        prompt = type("PromptMessage", (), {"message_id": 50})()

        async def delayed_reply(*args, **kwargs):
            await gate.wait()
            return prompt

        first_update, first_msg = self._make_callback_update("srch:movie", message_id=15, prompt_id=50)
        first_msg.reply_text.side_effect = delayed_reply
        second_update, second_msg = self._make_callback_update("srch:movie", message_id=15, prompt_id=51)

        task1 = asyncio.create_task(bot.callback_router(first_update, context))
        await asyncio.sleep(0)
        await bot.callback_router(second_update, context)
        gate.set()
        await task1

        first_msg.reply_text.assert_awaited_once()
        second_msg.reply_text.assert_not_awaited()

        # Immediate repeat after completion is also ignored.
        third_update, third_msg = self._make_callback_update("srch:movie", message_id=15, prompt_id=52)
        await bot.callback_router(third_update, context)
        third_msg.reply_text.assert_not_awaited()

    async def test_unrelated_reply_and_group_create_prompt_are_unaffected(self):
        context = self._make_context()
        cb_update, _ = self._make_callback_update("srch:movie", message_id=16, prompt_id=60)
        await bot.callback_router(cb_update, context)

        # Unrelated reply stays silent.
        unrelated_update, unrelated_msg, _ = self._make_reply_update("hello", 999)
        await bot.movie_group_rename_text(unrelated_update, context)
        unrelated_msg.reply_text.assert_not_awaited()
        self.assertEqual(context.user_data["pending_search_prompt"]["prompt_message_id"], 60)

        # Group create prompt takes priority even when a search prompt is pending.
        context.user_data["pending_movie_group_create"] = {"prompt_message_id": 61, "token": ""}
        group_update, group_msg, _ = self._make_reply_update("Sci-Fi", 61)
        with patch("bot.create_group", return_value=(7, "Sci-Fi")) as mock_create, patch(
            "bot.search_command", new=AsyncMock()
        ) as mock_search:
            await bot.movie_group_rename_text(group_update, context)

        mock_create.assert_called_once_with(17, "Sci-Fi", "movie")
        mock_search.assert_not_awaited()
        self.assertIn("Created Movie group 'Sci-Fi'", group_msg.reply_text.await_args.args[0])
        self.assertEqual(context.user_data["pending_search_prompt"]["prompt_message_id"], 60)


if __name__ == "__main__":
    unittest.main()
