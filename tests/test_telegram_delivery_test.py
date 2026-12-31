from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from telegram_delivery_test import TEST_MESSAGE, send_test_message


class TelegramDeliveryTestTests(unittest.IsolatedAsyncioTestCase):
    async def test_sends_exactly_one_message_to_a_private_chat(self):
        fake_bot = SimpleNamespace(
            initialize=AsyncMock(),
            get_chat=AsyncMock(return_value=SimpleNamespace(type="private")),
            send_message=AsyncMock(),
            shutdown=AsyncMock(),
        )

        with patch("telegram_delivery_test.Bot", return_value=fake_bot) as bot_factory:
            await send_test_message("test-token", 123456789)

        bot_factory.assert_called_once_with(token="test-token")
        fake_bot.initialize.assert_awaited_once()
        fake_bot.get_chat.assert_awaited_once_with(chat_id=123456789)
        fake_bot.send_message.assert_awaited_once_with(
            chat_id=123456789,
            text=TEST_MESSAGE,
            disable_web_page_preview=True,
        )
        fake_bot.shutdown.assert_awaited_once()

    async def test_refuses_group_or_channel_without_sending(self):
        fake_bot = SimpleNamespace(
            initialize=AsyncMock(),
            get_chat=AsyncMock(return_value=SimpleNamespace(type="group")),
            send_message=AsyncMock(),
            shutdown=AsyncMock(),
        )

        with patch("telegram_delivery_test.Bot", return_value=fake_bot):
            with self.assertRaisesRegex(ValueError, "not a private chat"):
                await send_test_message("test-token", 123456789)

        fake_bot.send_message.assert_not_awaited()
        fake_bot.shutdown.assert_awaited_once()

    async def test_rejects_missing_token_before_bot_creation(self):
        with patch("telegram_delivery_test.Bot") as bot_factory:
            with self.assertRaisesRegex(ValueError, "TELEGRAM_BOT_TOKEN"):
                await send_test_message("", 123456789)
        bot_factory.assert_not_called()


    async def test_rejects_non_positive_or_boolean_chat_ids_before_network_calls(self):
        for chat_id in (0, -100123, True):
            with self.subTest(chat_id=chat_id):
                fake_bot = SimpleNamespace(
                    initialize=AsyncMock(),
                    get_chat=AsyncMock(),
                    send_message=AsyncMock(),
                    shutdown=AsyncMock(),
                )
                with patch("telegram_delivery_test.Bot", return_value=fake_bot):
                    with self.assertRaisesRegex(ValueError, "positive private-chat ID"):
                        await send_test_message("test-token", chat_id)

                fake_bot.initialize.assert_not_awaited()
                fake_bot.get_chat.assert_not_awaited()
                fake_bot.send_message.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
