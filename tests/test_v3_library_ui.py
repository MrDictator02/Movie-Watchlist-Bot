from __future__ import annotations

import unittest
from unittest.mock import AsyncMock, patch

import v3_handlers


class V3LibraryScreenTests(unittest.IsolatedAsyncioTestCase):
    async def test_stale_group_page_clamps_and_keeps_group_filters(self):
        message = type("Message", (), {"edit_text": AsyncMock()})()
        remaining_row = (
            "series", 42, "Example Series", 2024, "watching", 3, 12,
            "Drama", 3,
        )

        with patch.object(
            v3_handlers.asyncio,
            "to_thread",
            new=AsyncMock(side_effect=[
                ([], 6),
                [(3, "Drama", 6)],
                ([remaining_row], 6),
            ]),
        ) as run_in_thread:
            await v3_handlers._show_library(message, 7, "shows", 3, 100)

        calls = run_in_thread.await_args_list
        self.assertEqual(calls[0].args[1:], (7, 3, "shows", 5, 100))
        self.assertEqual(calls[2].args[1:], (7, 3, "shows", 5, 5))

        text = message.edit_text.await_args.args[0]
        self.assertIn("Example Series (2024)", text)
        self.assertIn("Drama", text)

        markup = message.edit_text.await_args.kwargs["reply_markup"]
        callbacks = [
            button.callback_data
            for row in markup.inline_keyboard
            for button in row
        ]
        self.assertIn("lib:all:3:0", callbacks)
        self.assertIn("lib:movie:3:0", callbacks)
        self.assertIn("lib:shows:3:0", callbacks)
        self.assertIn("lib:series:3:0", callbacks)
        self.assertIn("lib:anime:3:0", callbacks)
        self.assertIn("lib:shows:3:0", callbacks)
        self.assertNotIn("lib:shows:3:10", callbacks)


if __name__ == "__main__":
    unittest.main()
