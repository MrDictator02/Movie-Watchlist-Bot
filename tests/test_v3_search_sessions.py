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

        with patch.object(
            v3_handlers, "search_series",
            new=AsyncMock(return_value={"results": results}),
        ):
            await v3_handlers.series_command(update, context)

        sessions = context.user_data["v3_search_sessions"]
        self.assertEqual(len(sessions), 8)
        self.assertNotIn("old0", sessions)
        self.assertTrue(any(
            state.get("query") == "Example"
            for state in sessions.values()
        ))


if __name__ == "__main__":
    unittest.main()
