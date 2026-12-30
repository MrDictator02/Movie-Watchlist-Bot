from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock

import bot
import v3_handlers
from telegram_security import is_valid_callback_data


class TelegramCallbackSecurityTests(unittest.IsolatedAsyncioTestCase):
    def test_callback_data_enforces_utf8_byte_limit(self):
        self.assertTrue(is_valid_callback_data("a" * 64))
        self.assertFalse(is_valid_callback_data("a" * 65))
        self.assertFalse(is_valid_callback_data("é" * 33))
        self.assertFalse(is_valid_callback_data(""))
        self.assertFalse(is_valid_callback_data(None))

    async def test_both_callback_routers_reject_oversized_payloads(self):
        for router in (bot.callback_router, v3_handlers.v3_callback_router):
            with self.subTest(router=router.__module__):
                query = SimpleNamespace(
                    data="x" * 65,
                    from_user=SimpleNamespace(id=123),
                    answer=AsyncMock(),
                    edit_message_text=AsyncMock(),
                )
                update = SimpleNamespace(callback_query=query)
                await router(update, SimpleNamespace())
                query.answer.assert_awaited_once_with(
                    "Invalid button. Please reopen the menu.", show_alert=True
                )
                query.edit_message_text.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()


class CallbackNumericValidationTests(unittest.TestCase):
    def test_callback_numbers_require_bounded_ascii_decimal_values(self):
        for value in ("", "-1", "+1", "1.0", "١", "999999999999999999999"):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    bot._callback_int(value)

    def test_callback_number_bounds_are_enforced(self):
        self.assertEqual(bot._callback_int("0"), 0)
        self.assertEqual(bot._callback_int("12", minimum=1, maximum=12), 12)
        with self.assertRaises(ValueError):
            bot._callback_int("0", minimum=1)
        with self.assertRaises(ValueError):
            bot._callback_int("13", maximum=12)
