from __future__ import annotations

import unittest
from unittest.mock import AsyncMock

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
            "🎬 /search Interstellar\n"
            "📺 /series Breaking Bad\n"
            "🍥 /anime Naruto",
        )
        self.assertNotIn("Choose a category", search_text)
        self.assertEqual(
            [(b.text, b.callback_data) for row in search_markup.inline_keyboard for b in row],
            [("🏠 Home", "hm:home")],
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


if __name__ == "__main__":
    unittest.main()
