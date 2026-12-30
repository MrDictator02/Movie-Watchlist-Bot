"""Small validation helpers shared by the bot and its unit tests."""

MAX_GROUP_NAME_LENGTH = 40


def validate_group_name(name: str) -> str:
    """Normalize and validate a user-supplied watchlist group name."""
    cleaned = " ".join(name.split())
    if not cleaned:
        raise ValueError("Please provide a group name.")
    if len(cleaned) > MAX_GROUP_NAME_LENGTH:
        raise ValueError(
            f"Group names must be {MAX_GROUP_NAME_LENGTH} characters or fewer."
        )
    if not cleaned.isprintable():
        raise ValueError("Group names cannot contain control characters.")
    if cleaned.casefold() == "general":
        raise ValueError("General is reserved as your default group.")
    return cleaned
