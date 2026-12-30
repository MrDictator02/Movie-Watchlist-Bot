"""Small validation helpers for Telegram callback payloads."""


def is_valid_callback_data(data: object) -> bool:
    """Accept only non-empty callback strings within Telegram's 1–64 byte limit."""
    if not isinstance(data, str) or not data:
        return False
    try:
        return len(data.encode("utf-8")) <= 64
    except UnicodeEncodeError:
        return False
