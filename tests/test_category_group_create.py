from __future__ import annotations

import unittest
from unittest.mock import AsyncMock, patch

import bot
import v3_handlers


class CategoryGroupCreateTests(unittest.IsolatedAsyncioTestCase):
    def _message_update(self, category: str, item: dict):
        message = type("Message", (), {
            "reply_to_message": type("Reply", (), {"message_id": 99})(),
            "message_id": 100,
            "text": "My Custom Group",
            "reply_text": AsyncMock(),
        })()
        update = type("Update", (), {
            "effective_user": type("User", (), {"id": 7})(),
            "effective_message": message,
        })()
        context = type("Context", (), {
            "user_data": {
                "pending_category_group_create": {
                    "content_type": category,
                    "token": "session-token",
                    "prompt_message_id": 99,
                },
                "v3_search_sessions": {
                    "session-token": {
                        "user_id": 7,
                        "content_type": category,
                        "selected": item,
                    }
                },
            }
        })()
        return update, context, message

    async def test_create_group_and_add_selected_series_or_anime(self):
        cases = (
            (
                "series",
                {
                    "id": 101,
                    "name": "Example Series",
                    "first_air_date": "2024-03-02",
                    "number_of_episodes": 24,
                    "number_of_seasons": 2,
                    "poster_path": "/series.jpg",
                },
                ("tmdb", "series", 101, "Example Series", 2024, "/series.jpg", 24, 2),
            ),
            (
                "anime",
                {
                    "id": 202,
                    "title": {"english": "Example Anime", "romaji": "Rei"},
                    "startDate": {"year": 2023},
                    "episodes": 12,
                    "coverImage": {"large": "https://img.example/anime.jpg"},
                },
                ("anilist", "anime", 202, "Example Anime", 2023, "https://img.example/anime.jpg", 12, 1),
            ),
        )
        for category, item, expected in cases:
            with self.subTest(category=category):
                update, context, message = self._message_update(category, item)
                with patch.object(
                    bot.asyncio,
                    "to_thread",
                    new=AsyncMock(side_effect=[
                        (31, "My Custom Group"),
                        ("added", None),
                    ]),
                ) as run_in_thread:
                    await bot.movie_group_rename_text(update, context)

                self.assertNotIn("pending_category_group_create", context.user_data)
                calls = run_in_thread.await_args_list
                self.assertEqual(calls[0].args, (bot.create_group, 7, "My Custom Group", category))
                self.assertEqual(calls[1].args[0:3], (bot.add_tracked_show, 7, 31))
                self.assertEqual(calls[1].args[3:], expected)
                rendered = message.reply_text.await_args.args[0]
                self.assertIn(f"{expected[3]} added to {category.title()}", rendered)
                buttons = [
                    button for row in message.reply_text.await_args.kwargs["reply_markup"].inline_keyboard
                    for button in row
                ]
                self.assertIn(
                    f"lib:{category}:31:0",
                    [button.callback_data for button in buttons],
                )

    async def test_failed_add_removes_only_the_new_category_group(self):
        update, context, message = self._message_update(
            "anime",
            {
                "id": 202,
                "title": {"english": "Example Anime"},
                "episodes": 12,
                "coverImage": {"large": "https://img.example/anime.jpg"},
            },
        )
        with patch.object(
            bot.asyncio,
            "to_thread",
            new=AsyncMock(side_effect=[
                (31, "My Custom Group"),
                ("exists", "General"),
                (True, 0, "My Custom Group"),
            ]),
        ) as run_in_thread:
            await bot.movie_group_rename_text(update, context)

        calls = run_in_thread.await_args_list
        self.assertEqual(calls[2].args, (bot.delete_group, 7, 31, "anime"))
        self.assertIn("could not be added", message.reply_text.await_args.args[0])
        self.assertNotIn("lib:anime:31:0", str(message.reply_text.await_args.kwargs))

    async def test_create_category_group_without_selected_title(self):
        message = type("Message", (), {
            "reply_to_message": type("Reply", (), {"message_id": 99})(),
            "message_id": 100,
            "text": "Drama",
            "reply_text": AsyncMock(),
        })()
        update = type("Update", (), {
            "effective_user": type("User", (), {"id": 7})(),
            "effective_message": message,
        })()
        context = type("Context", (), {
            "user_data": {
                "pending_category_group_create": {
                    "content_type": "series",
                    "prompt_message_id": 99,
                }
            }
        })()
        with patch.object(
            bot.asyncio,
            "to_thread",
            new=AsyncMock(return_value=(42, "Drama")),
        ) as run_in_thread:
            await bot.movie_group_rename_text(update, context)

        run_in_thread.assert_awaited_once_with(bot.create_group, 7, "Drama", "series")
        self.assertIn("Created Series group 'Drama'", message.reply_text.await_args.args[0])
        callbacks = [
            button.callback_data
            for row in message.reply_text.await_args.kwargs["reply_markup"].inline_keyboard
            for button in row
        ]
        self.assertIn("v3groups:series", callbacks)


class AddToWatchlistCallbackTests(unittest.IsolatedAsyncioTestCase):
    async def test_existing_group_add_uses_category_provider_and_success_navigation(self):
        cases = (
            (
                "series",
                {
                    "id": 101,
                    "name": "Example Series",
                    "first_air_date": "2024-03-02",
                    "number_of_episodes": 24,
                    "number_of_seasons": 2,
                    "poster_path": "/series.jpg",
                },
                ("tmdb", "series", 101, "Example Series", 2024, "/series.jpg", 24, 2),
            ),
            (
                "anime",
                {
                    "id": 202,
                    "title": {"english": "Example Anime"},
                    "startDate": {"year": 2023},
                    "episodes": 12,
                    "coverImage": {"large": "https://img.example/anime.jpg"},
                },
                ("anilist", "anime", 202, "Example Anime", 2023, "https://img.example/anime.jpg", 12, 1),
            ),
        )
        for category, item, expected in cases:
            with self.subTest(category=category):
                query = type("CallbackQuery", (), {
                    "data": "v3grp:session-token:31",
                    "from_user": type("User", (), {"id": 7})(),
                    "answer": AsyncMock(),
                    "edit_message_text": AsyncMock(),
                })()
                update = type("Update", (), {"callback_query": query})()
                context = type("Context", (), {
                    "user_data": {
                        "v3_search_sessions": {
                            "session-token": {
                                "user_id": 7,
                                "content_type": category,
                                "selected": item,
                            }
                        }
                    }
                })()
                with patch.object(
                    v3_handlers.asyncio,
                    "to_thread",
                    new=AsyncMock(side_effect=[
                        ("added", None),
                        (31, "Existing Group"),
                    ]),
                ) as run_in_thread:
                    await v3_handlers.v3_callback_router(update, context)

                self.assertEqual(run_in_thread.await_args_list[0].args[0:3], (
                    v3_handlers.add_tracked_show, 7, 31
                ))
                self.assertEqual(run_in_thread.await_args_list[0].args[3:], expected)
                rendered = query.edit_message_text.await_args.args[0]
                self.assertIn(f"{expected[3]} added to {category.title()} Watchlist", rendered)
                buttons = [
                    button for row in query.edit_message_text.await_args.kwargs["reply_markup"].inline_keyboard
                    for button in row
                ]
                self.assertIn(
                    f"lib:{category}:31:0",
                    [button.callback_data for button in buttons],
                )
