from __future__ import annotations

import unittest
from unittest.mock import AsyncMock, patch

import v3_handlers


class WatchedHistoryScreenTests(unittest.IsolatedAsyncioTestCase):
    async def test_first_page_shows_content_types_and_next_button(self):
        message = type("Message", (), {"edit_text": AsyncMock()})()
        rows = [
            ("movie", "tmdb", 101, "Example Movie", 2024, 1, None),
            ("anime", "anilist", 202, "Example Anime", 2023, 8, None),
            ("series", "tmdb", 303, "Example Series", 2022, 3, None),
        ]

        with patch.object(
            v3_handlers.asyncio, "to_thread", new=AsyncMock(return_value=(rows, 7))
        ):
            await v3_handlers._show_history(message, 7, 0)

        message.edit_text.assert_awaited_once()
        text = message.edit_text.await_args.args[0]
        self.assertIn("Watched History", text)
        self.assertIn("🎬 Example Movie (2024) · Watched", text)
        self.assertIn("🎌 Example Anime (2023) · 8 seasons", text)
        self.assertIn("📺 Example Series (2022) · 3 seasons", text)
        self.assertIn("7 titles · Page 1/2", text)
        self.assertIn("Example Movie (2024) · Watched", text)
        buttons = message.edit_text.await_args.kwargs["reply_markup"].inline_keyboard
        callbacks = [button.callback_data for row in buttons for button in row]
        self.assertIn("hist:5", callbacks)
        self.assertIn("hm:home", callbacks)
        self.assertNotIn("hist:home", callbacks)
        self.assertNotIn("hist:0", callbacks)

    async def test_later_page_shows_previous_without_next_when_at_end(self):
        message = type("Message", (), {"edit_text": AsyncMock()})()

        with patch.object(
            v3_handlers.asyncio, "to_thread", new=AsyncMock(return_value=([], 7))
        ):
            await v3_handlers._show_history(message, 7, 5)

        text = message.edit_text.await_args.args[0]
        self.assertIn("You haven't watched anything yet.", text)
        buttons = message.edit_text.await_args.kwargs["reply_markup"].inline_keyboard
        callbacks = [button.callback_data for row in buttons for button in row]
        self.assertIn("hist:0", callbacks)
        self.assertIn("hm:home", callbacks)
        self.assertNotIn("hist:10", callbacks)

    async def test_middle_page_pairs_previous_and_next_on_one_row(self):
        message = type("Message", (), {"edit_text": AsyncMock()})()
        with patch.object(
            v3_handlers.asyncio, "to_thread", new=AsyncMock(return_value=([], 15))
        ):
            await v3_handlers._show_history(message, 7, 5)

        rows = message.edit_text.await_args.kwargs["reply_markup"].inline_keyboard
        self.assertEqual([b.callback_data for b in rows[0]], ["hist:0", "hist:10"])
        self.assertEqual([b.callback_data for b in rows[1]], ["hm:home"])

    async def test_empty_history_has_no_pagination_buttons(self):
        message = type("Message", (), {"edit_text": AsyncMock()})()

        with patch.object(
            v3_handlers.asyncio, "to_thread", new=AsyncMock(return_value=([], 0))
        ):
            await v3_handlers._show_history(message, 7, 0)

        text = message.edit_text.await_args.args[0]
        self.assertIn("0 titles · Page 1/1", text)
        self.assertIn("You haven't watched anything yet.", text)
        buttons = message.edit_text.await_args.kwargs["reply_markup"].inline_keyboard
        callbacks = [button.callback_data for row in buttons for button in row]
        self.assertEqual(callbacks, ["hm:home"])


    async def test_back_to_results_uses_a_real_line_break(self):
        query = type("CallbackQuery", (), {
            "data": "v3results:token1",
            "from_user": type("User", (), {"id": 7})(),
            "answer": AsyncMock(),
            "edit_message_text": AsyncMock(),
        })()
        context = type("Context", (), {
            "user_data": {
                "v3_search_sessions": {
                    "token1": {
                        "user_id": 7,
                        "content_type": "series",
                        "query": "Example",
                        "results": [{"id": 1, "name": "Example Series"}],
                    }
                }
            }
        })()
        update = type("Update", (), {"callback_query": query})()

        await v3_handlers.v3_callback_router(update, context)

        query.answer.assert_awaited_once()
        rendered = query.edit_message_text.await_args.args[0]
        self.assertIn("results for: Example\nChoose", rendered)
        self.assertNotIn(r"\nChoose", rendered)


    async def test_history_home_button_returns_to_main_menu(self):
        query = type("CallbackQuery", (), {
            "data": "hist:home",
            "from_user": type("User", (), {"id": 7})(),
            "answer": AsyncMock(),
            "edit_message_text": AsyncMock(),
        })()
        update = type("Update", (), {"callback_query": query})()
        context = type("Context", (), {})()

        await v3_handlers.v3_callback_router(update, context)

        query.answer.assert_awaited_once()
        query.edit_message_text.assert_awaited_once()
        self.assertEqual(query.edit_message_text.await_args.args[0], "📜 Watched History")
        kwargs = query.edit_message_text.await_args.kwargs
        self.assertEqual(kwargs["parse_mode"], "HTML")
        self.assertTrue(kwargs["link_preview_options"].is_disabled)
        markup = kwargs["reply_markup"]
        callbacks = [
            button.callback_data
            for row in markup.inline_keyboard
            for button in row
        ]
        self.assertEqual(callbacks, ["hm:home"])


    async def test_stale_history_page_clamps_to_last_available_page(self):
        message = type("Message", (), {"edit_text": AsyncMock()})()
        last_page_rows = [
            ("movie", "tmdb", 101, "Remaining Movie", 2024, 1, None),
        ]

        with patch.object(
            v3_handlers.asyncio,
            "to_thread",
            new=AsyncMock(side_effect=[([], 6), (last_page_rows, 6)]),
        ) as run_in_thread:
            await v3_handlers._show_history(message, 7, 10)

        self.assertEqual(run_in_thread.await_count, 2)
        self.assertEqual(run_in_thread.await_args.args, (
            v3_handlers.get_watched_history_page, 7, 5, 5
        ))
        self.assertIn("Remaining Movie", message.edit_text.await_args.args[0])
        callbacks = [
            button.callback_data
            for row in message.edit_text.await_args.kwargs["reply_markup"].inline_keyboard
            for button in row
        ]
        self.assertEqual(callbacks, ["hist:0", "hm:home"])


if __name__ == "__main__":
    unittest.main()
