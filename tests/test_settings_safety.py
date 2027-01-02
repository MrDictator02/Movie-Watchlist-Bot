from __future__ import annotations

import unittest
from unittest.mock import AsyncMock, patch

import bot


def callback(data: str, message: object | None = None):
    query = type("CallbackQuery", (), {
        "data": data,
        "from_user": type("User", (), {"id": 17})(),
        "answer": AsyncMock(),
        "message": message or type("Message", (), {"edit_text": AsyncMock()})(),
    })()
    update = type("Update", (), {"callback_query": query})()
    return query, update


class SettingsSafetyTests(unittest.IsolatedAsyncioTestCase):
    async def test_settings_shows_only_approved_sections(self):
        query, update = callback("hm:settings")
        await bot.callback_router(update, type("Context", (), {})())
        query.answer.assert_awaited_once()
        text = query.message.edit_text.await_args.args[0]
        self.assertIn("SETTINGS", text)
        markup = query.message.edit_text.await_args.kwargs["reply_markup"]
        callbacks = [button.callback_data for row in markup.inline_keyboard for button in row]
        self.assertEqual(callbacks, [
            "sett:notifications", "sett:watchlist", "sett:about", "hm:home"
        ])
        self.assertNotIn("sett:reminders:0", callbacks)
        self.assertNotIn("sett:reminders:1", callbacks)

    async def test_notifications_show_independent_preferences_and_postponed_reminders(self):
        query, update = callback("sett:notifications")
        preferences = {
            "movie_reminders_enabled": True,
            "bot_updates_enabled": False,
            "episode_reminders_enabled": True,
        }
        with patch.object(
            bot.asyncio, "to_thread", new=AsyncMock(return_value=preferences)
        ) as run_in_thread:
            await bot.callback_router(update, type("Context", (), {})())
        run_in_thread.assert_awaited_once_with(bot.get_user_settings, 17)
        text = query.message.edit_text.await_args.args[0]
        self.assertIn("Movie Reminders: ON", text)
        self.assertIn("General Bot Updates: OFF", text)
        self.assertIn("TV-series and Anime reminders are postponed", text)
        callbacks = [
            button.callback_data
            for row in query.message.edit_text.await_args.kwargs["reply_markup"].inline_keyboard
            for button in row
        ]
        self.assertIn("sett:movie:0", callbacks)
        self.assertIn("sett:updates:1", callbacks)

    async def test_movie_toggle_does_not_change_general_updates(self):
        query, update = callback("sett:movie:0")
        with patch.object(
            bot.asyncio,
            "to_thread",
            new=AsyncMock(side_effect=[
                False,
                {
                    "movie_reminders_enabled": False,
                    "bot_updates_enabled": True,
                    "episode_reminders_enabled": True,
                },
            ]),
        ) as run_in_thread:
            await bot.callback_router(update, type("Context", (), {})())
        self.assertEqual(
            run_in_thread.await_args_list[0].args,
            (bot.set_notification_preference, 17, "movie", False),
        )
        self.assertIn("Movie Reminders: OFF", query.message.edit_text.await_args.args[0])
        self.assertIn("General Bot Updates: ON", query.message.edit_text.await_args.args[0])

    async def test_updates_toggle_does_not_change_movie_reminders(self):
        query, update = callback("sett:updates:0")
        with patch.object(
            bot.asyncio,
            "to_thread",
            new=AsyncMock(side_effect=[
                False,
                {
                    "movie_reminders_enabled": True,
                    "bot_updates_enabled": False,
                    "episode_reminders_enabled": True,
                },
            ]),
        ) as run_in_thread:
            await bot.callback_router(update, type("Context", (), {})())
        self.assertEqual(
            run_in_thread.await_args_list[0].args,
            (bot.set_notification_preference, 17, "updates", False),
        )
        self.assertIn("Movie Reminders: ON", query.message.edit_text.await_args.args[0])
        self.assertIn("General Bot Updates: OFF", query.message.edit_text.await_args.args[0])

    async def test_watchlist_preferences_and_about_screens(self):
        for data, expected in (
            ("sett:watchlist", "5 titles per page"),
            ("sett:about", "MOVIE WATCHLIST BOT V3"),
        ):
            with self.subTest(data=data):
                query, update = callback(data)
                await bot.callback_router(update, type("Context", (), {})())
                self.assertIn(expected, query.message.edit_text.await_args.args[0])
                if data == "sett:about":
                    self.assertIn(
                        "This product uses the TMDB API but is not endorsed or certified by TMDB.",
                        query.message.edit_text.await_args.args[0],
                    )
                    about_text = query.message.edit_text.await_args.args[0]
                    self.assertIn("Settings.\n\nMovie and TV metadata", about_text)
                    self.assertNotIn("\\\\n", about_text)
                    self.assertIn(
                        "Anime metadata is provided by AniList.",
                        about_text,
                    )
                    buttons = [
                        button for row in query.message.edit_text.await_args.kwargs["reply_markup"].inline_keyboard
                        for button in row
                    ]
                    self.assertTrue(any(
                        button.text == "TMDB Logo & Attribution"
                        and button.url == "https://www.themoviedb.org/about/logos-attribution"
                        for button in buttons
                    ))
                    self.assertTrue(any(
                        button.text == "AniList"
                        and button.url == "https://anilist.co"
                        for button in buttons
                    ))
                callbacks = [
                    button.callback_data
                    for row in query.message.edit_text.await_args.kwargs["reply_markup"].inline_keyboard
                    for button in row
                ]
                self.assertIn("hm:settings", callbacks)
                self.assertIn("hm:home", callbacks)

    async def test_stale_series_anime_reminder_callback_cannot_change_preference(self):
        query, update = callback("sett:reminders:1")
        await bot.callback_router(update, type("Context", (), {})())
        query.message.edit_text.assert_awaited_once()
        self.assertIn("reminders are postponed", query.message.edit_text.await_args.args[0])

    async def test_settings_edits_photo_caption_instead_of_missing_text(self):
        message = type("PhotoMessage", (), {
            "photo": [object()],
            "edit_caption": AsyncMock(),
            "edit_text": AsyncMock(),
        })()
        query, update = callback("hm:settings", message)
        await bot.callback_router(update, type("Context", (), {})())
        message.edit_caption.assert_awaited_once()
        message.edit_text.assert_not_awaited()
        self.assertIn("SETTINGS", message.edit_caption.await_args.kwargs["caption"])


if __name__ == "__main__":
    unittest.main()
