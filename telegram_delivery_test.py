"""One-message Telegram connectivity check; never connects to the database."""

from __future__ import annotations

import asyncio
import os

from telegram import Bot


TEST_MESSAGE = (
    "✅ Movie Watchlist Bot connectivity test successful. "
    "This was a single test message; no watchlist or reminder data was changed."
)


async def send_test_message(token: str, chat_id: int) -> None:
    """Send exactly one test message, and only to a private Telegram chat."""
    if not token or not token.strip():
        raise ValueError("TELEGRAM_BOT_TOKEN is not configured.")
    if isinstance(chat_id, bool) or int(chat_id) == 0:
        raise ValueError("TELEGRAM_TEST_CHAT_ID must be a non-zero Telegram chat ID.")

    bot = Bot(token=token.strip())
    initialized = False
    try:
        await bot.initialize()
        initialized = True

        chat = await bot.get_chat(chat_id=int(chat_id))
        if getattr(chat, "type", None) != "private":
            raise ValueError(
                "The test destination is not a private chat. No message was sent."
            )

        await bot.send_message(
            chat_id=int(chat_id),
            text=TEST_MESSAGE,
            disable_web_page_preview=True,
        )
    finally:
        if initialized:
            await bot.shutdown()


async def main() -> None:
    token = os.getenv("TELEGRAM_BOT_TOKEN", "")
    raw_chat_id = os.getenv("TELEGRAM_TEST_CHAT_ID", "").strip()
    if not raw_chat_id:
        raise SystemExit("Set TELEGRAM_TEST_CHAT_ID to your own private Telegram chat ID.")
    try:
        chat_id = int(raw_chat_id)
        await send_test_message(token, chat_id)
    except (ValueError, TypeError) as exc:
        raise SystemExit(str(exc)) from None
    except Exception as exc:
        # Avoid printing exception text, request URLs, or any credential data.
        raise SystemExit(
            f"Telegram connectivity test failed ({type(exc).__name__}). "
            "Check the bot token, chat ID, and whether you have started the bot."
        ) from None

    print("Test message delivered to the configured private Telegram chat.")


if __name__ == "__main__":
    asyncio.run(main())
