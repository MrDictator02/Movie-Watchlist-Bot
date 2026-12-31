from __future__ import annotations

import unittest
from unittest.mock import AsyncMock

import bot


class SettingsSafetyTests(unittest.IsolatedAsyncioTestCase):
    async def test_settings_does_not_offer_postponed_reminder_toggle(self):
        query = type("CallbackQuery", (), {
            "data": "hm:settings",
            "from_user": type("User", (), {"id": 17})(),
            "answer": AsyncMock(),
            "message": type("Message", (), {"edit_text": AsyncMock()})(),
        })()
        update = type("Update", (), {"callback_query": query})()

        await bot.callback_router(update, type("Context", (), {})())

        query.answer.assert_awaited_once()
        text = query.message.edit_text.await_args.args[0]
        self.assertIn("Notification preferences are not available yet", text)
        self.assertIn("reminders are postponed", text)
        markup = query.message.edit_text.await_args.kwargs["reply_markup"]
        callbacks = [
            button.callback_data
            for row in markup.inline_keyboard
            for button in row
        ]
        self.assertNotIn("sett:reminders:0", callbacks)
        self.assertNotIn("sett:reminders:1", callbacks)

    async def test_stale_reminder_callback_cannot_change_preference(self):
        message = type("Message", (), {"edit_text": AsyncMock()})()
        query = type("CallbackQuery", (), {
            "data": "sett:reminders:1",
            "from_user": type("User", (), {"id": 17})(),
            "answer": AsyncMock(),
            "message": message,
        })()
        update = type("Update", (), {"callback_query": query})()

        await bot.callback_router(update, type("Context", (), {})())

        message.edit_text.assert_awaited_once()
        self.assertIn("reminders are postponed", message.edit_text.await_args.args[0])

    async def test_settings_edits_photo_caption_instead_of_missing_text(self):
        message = type("PhotoMessage", (), {
            "photo": [object()],
            "edit_caption": AsyncMock(),
            "edit_text": AsyncMock(),
        })()
        query = type("CallbackQuery", (), {
            "data": "hm:settings",
            "from_user": type("User", (), {"id": 17})(),
            "answer": AsyncMock(),
            "message": message,
        })()
        update = type("Update", (), {"callback_query": query})()

        await bot.callback_router(update, type("Context", (), {})())

        message.edit_caption.assert_awaited_once()
        message.edit_text.assert_not_awaited()
        self.assertIn(
            "Notification preferences are not available yet",
            message.edit_caption.await_args.kwargs["caption"],
        )


if __name__ == "__main__":
    unittest.main()
