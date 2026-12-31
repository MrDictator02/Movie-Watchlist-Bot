from __future__ import annotations

import unittest
from unittest.mock import AsyncMock, patch

import v3_handlers


class V3SearchSessionTests(unittest.IsolatedAsyncioTestCase):
    async def test_search_keeps_only_eight_recent_sessions(self):
        status = type("Status", (), {"edit_text": AsyncMock()})()
        message = type("Message", (), {
            "reply_text": AsyncMock(return_value=status),
        })()
        update = type("Update", (), {
            "effective_user": type("User", (), {"id": 7})(),
            "effective_message": message,
        })()
        context = type("Context", (), {
            "args": ["Example"],
            "user_data": {
                "v3_search_sessions": {
                    f"old{i}": {"user_id": 7, "content_type": "series"}
                    for i in range(8)
                }
            },
            "application": type("Application", (), {
                "bot_data": {"tmdb_session": None},
            })(),
        })()
        results = [{"id": i, "name": f"Series {i}"} for i in range(9)]

        with (
            patch.object(
                v3_handlers, "search_series",
                new=AsyncMock(return_value={"results": results}),
            ),
            patch.object(
                v3_handlers, "get_series_details",
                new=AsyncMock(side_effect=lambda item_id, session=None: {
                    "number_of_seasons": 3, "number_of_episodes": 24,
                }),
            ),
        ):
            await v3_handlers.series_command(update, context)

        rendered_markup = status.edit_text.await_args.kwargs["reply_markup"]
        search_labels = [
            button.text for row in rendered_markup.inline_keyboard for button in row
        ]
        self.assertTrue(any("3S" in label and "24E" in label for label in search_labels))

        sessions = context.user_data["v3_search_sessions"]
        self.assertEqual(len(sessions), 8)
        self.assertNotIn("old0", sessions)
        self.assertTrue(any(
            state.get("query") == "Example"
            for state in sessions.values()
        ))


    async def test_another_user_cannot_open_or_select_private_search_results(self):
        for callback_data in ("v3results:private1", "v3pick:private1:0"):
            with self.subTest(callback_data=callback_data):
                query = type("CallbackQuery", (), {
                    "data": callback_data,
                    "from_user": type("User", (), {"id": 8})(),
                    "answer": AsyncMock(),
                    "edit_message_text": AsyncMock(),
                })()
                context = type("Context", (), {
                    "user_data": {
                        "v3_search_sessions": {
                            "private1": {
                                "user_id": 7,
                                "content_type": "series",
                                "query": "Private Series",
                                "results": [{"id": 101, "name": "Private Title"}],
                            }
                        }
                    }
                })()
                update = type("Update", (), {"callback_query": query})()

                with patch.object(
                    v3_handlers, "get_series_details", new=AsyncMock()
                ) as get_details:
                    await v3_handlers.v3_callback_router(update, context)

                query.answer.assert_awaited_once()
                rendered = query.edit_message_text.await_args.args[0]
                self.assertIn("expired", rendered.lower())
                self.assertNotIn("Private Title", rendered)
                get_details.assert_not_awaited()


    def test_session_token_retries_when_token_is_already_active(self):
        sessions = {"collisio": {"user_id": 7}}
        with patch.object(
            v3_handlers.secrets,
            "token_urlsafe",
            side_effect=["collision", "unique"],
        ) as token_factory:
            token = v3_handlers._session_token(sessions)

        self.assertEqual(token, "unique")
        self.assertEqual(token_factory.call_count, 2)


    async def test_anime_search_uses_tenrai_fallback_and_keeps_tracking_season_marker(self):
        status = type("Status", (), {"edit_text": AsyncMock()})()
        message = type("Message", (), {"reply_text": AsyncMock(return_value=status)})()
        update = type("Update", (), {
            "effective_user": type("User", (), {"id": 7})(),
            "effective_message": message,
        })()
        context = type("Context", (), {
            "args": ["Example"],
            "user_data": {},
            "application": type("Application", (), {
                "bot_data": {"tmdb_session": None},
            })(),
        })()
        anime = {
            "id": 1, "idMal": 21, "episodes": 24,
            "title": {"english": "Example Anime"}, "startDate": {"year": 2024},
        }
        with (
            patch.object(v3_handlers, "search_anime", new=AsyncMock(return_value={"results": [anime]})),
            patch.object(v3_handlers, "enrich_anime_results", new=AsyncMock(return_value=[anime])) as enrich,
        ):
            await v3_handlers.anime_command(update, context)
        enrich.assert_awaited_once()
        labels = [
            button.text for row in status.edit_text.await_args.kwargs["reply_markup"].inline_keyboard
            for button in row
        ]
        self.assertTrue(any("1S*/24E" in label for label in labels))
        self.assertIn("Tenrai (MyAnimeList) fills missing episode totals", status.edit_text.await_args.args[0])


if __name__ == "__main__":
    unittest.main()
