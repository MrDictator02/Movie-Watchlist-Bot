"""Shared, PTB 21.10-compatible Telegram HTML formatting and editing helpers.

Uses only basic Telegram HTML supported by Bot API 7.0–8.2 (<b>, <i>, <code>,
<pre>, <blockquote>, <a href="...">) — no expandable blockquotes, <tg-time>,
or inline button style attributes.
"""

from __future__ import annotations

from collections.abc import Sequence
import hashlib
import html
import os
import re
from typing import Any
from urllib.parse import urlparse

from telegram import InlineKeyboardButton, LinkPreviewOptions
from telegram.constants import ParseMode

TELEGRAM_MESSAGE_LIMIT = 3900
TELEGRAM_CAPTION_LIMIT = 1024
MAX_BANNER_URL_LENGTH = 2048

NO_LINK_PREVIEW = LinkPreviewOptions(is_disabled=True)

_HTML_TOKEN_RE = re.compile(
    r"(</?([a-zA-Z][a-zA-Z0-9-]*)(?:\s+[^>]*)?>|&(?:#\d+|#x[0-9a-fA-F]+|[a-zA-Z][a-zA-Z0-9]*);|.)"
    ,
    re.DOTALL,
)
_TAG_STRIP_RE = re.compile(r"<[^>]*>")
_WHITESPACE_RE = re.compile(r"\s+")
_VOID_TAGS = frozenset({"br", "hr"})


def esc(value: Any) -> str:
    """Escape dynamic text for Telegram HTML text nodes."""
    return html.escape("" if value is None else str(value), quote=False)


def esc_attr(value: Any) -> str:
    """Escape dynamic values for HTML attribute contexts."""
    return html.escape("" if value is None else str(value), quote=True)


def bold(value: Any) -> str:
    return f"<b>{esc(value)}</b>"


def italic(value: Any) -> str:
    return f"<i>{esc(value)}</i>"


def code(value: Any) -> str:
    return f"<code>{esc(value)}</code>"


def blockquote(text: str, *, escape_text: bool = False) -> str:
    """Wrap content in a standard Telegram HTML blockquote."""
    inner = esc(text) if escape_text else text
    return f"<blockquote>{inner}</blockquote>"


def hub_header(icon: str, title: str, subtitle: str | None = None) -> str:
    """Layer 1 hub header: title and short subtitle inside a blockquote."""
    lines = [f"<b>{esc(icon)} {esc(title)}</b>"]
    if subtitle:
        lines.append(esc(subtitle))
    return blockquote("\n".join(lines))


def tip_box(text: str, *, escape_text: bool = True) -> str:
    """Layer 3 hub footer: concise tip or deterministic quip in a blockquote."""
    return blockquote(text, escape_text=escape_text)


def build_hub_message(
    icon: str,
    title: str,
    subtitle: str | None,
    body_lines: Sequence[str],
    tip_text: str,
) -> str:
    """Build a three-layer hub message: header quote, live body, tip quote."""
    sections = [hub_header(icon, title, subtitle)]
    body = "\n".join(line for line in body_lines if line is not None).strip("\n")
    if body:
        sections.append(body)
    if tip_text:
        sections.append(tip_box(tip_text))
    return "\n\n".join(sections)


def pick_quip(pool: Sequence[str], seed_key: str) -> str:
    """Select a deterministic quip or tip for the same rendered state."""
    if not pool:
        return ""
    digest = hashlib.blake2b(seed_key.encode("utf-8"), digest_size=4).digest()
    index = int.from_bytes(digest, "big") % len(pool)
    return pool[index]


def strip_html_tags(value: Any) -> str:
    """Strip HTML tags and decode HTML entities into clean plain text."""
    text = _TAG_STRIP_RE.sub(" ", "" if value is None else str(value))
    text = html.unescape(text)
    return _WHITESPACE_RE.sub(" ", text).strip()


def truncate_plain(value: Any, limit: int, suffix: str = "...") -> str:
    """Truncate plain text cleanly without exceeding limit."""
    text = "" if value is None else str(value)
    if limit <= 0:
        return ""
    if len(text) <= limit:
        return text
    if len(suffix) >= limit:
        return suffix[:limit]
    cutoff = limit - len(suffix)
    clipped = text[:cutoff]
    if " " in clipped:
        word_safe = clipped.rsplit(" ", 1)[0].rstrip(".,;: ")
        if word_safe:
            clipped = word_safe
    return clipped + suffix


def truncate_html(text: str, limit: int, suffix: str = "...") -> str:
    """Truncate Telegram HTML without splitting tags/entities or leaving tags unclosed.

    Guarantees the returned HTML string is at most ``limit`` characters long.
    """
    if limit <= 0:
        return ""
    if len(text) <= limit:
        return text
    if len(suffix) >= limit:
        # Never cut raw markup when the limit is smaller than the suffix.
        plain = strip_html_tags(text)
        return plain[:limit] if plain else suffix[:limit]

    out: list[str] = []
    open_tags: list[str] = []
    out_len = 0

    def _closing_suffix() -> str:
        return "".join(f"</{tag}>" for tag in reversed(open_tags))

    for match in _HTML_TOKEN_RE.finditer(text):
        token = match.group(0)
        tag_name = match.group(2)
        if tag_name:
            tag_lower = tag_name.lower()
            is_close = token.startswith("</")
            if is_close:
                if tag_lower in open_tags:
                    close_len = len(token)
                    if out_len + close_len > limit:
                        break
                    out.append(token)
                    out_len += close_len
                    # Close innermost matching tag cleanly.
                    for idx in range(len(open_tags) - 1, -1, -1):
                        if open_tags[idx] == tag_lower:
                            open_tags.pop(idx)
                            break
                continue

            if tag_lower in _VOID_TAGS or token.endswith("/>"):
                continue
            projected_close = len(f"</{tag_lower}>") + len(_closing_suffix())
            if out_len + len(token) + len(suffix) + projected_close > limit:
                break
            out.append(token)
            out_len += len(token)
            open_tags.append(tag_lower)
            continue

        closing_len = len(_closing_suffix())
        if out_len + len(token) + len(suffix) + closing_len > limit:
            break
        out.append(token)
        out_len += len(token)

    # Trim trailing tokens (and drop empty trailing open tags) if needed to fit suffix + closes.
    while out and out_len + len(suffix) + len(_closing_suffix()) > limit:
        removed = out.pop()
        out_len -= len(removed)
        rm_match = _HTML_TOKEN_RE.fullmatch(removed)
        if rm_match and rm_match.group(2) and not removed.startswith("</"):
            tag_lower = rm_match.group(2).lower()
            for idx in range(len(open_tags) - 1, -1, -1):
                if open_tags[idx] == tag_lower:
                    open_tags.pop(idx)
                    break

    # Remove dangling empty tags right before appending the ellipsis.
    while out:
        last_match = _HTML_TOKEN_RE.fullmatch(out[-1])
        if last_match and last_match.group(2) and not out[-1].startswith("</"):
            removed = out.pop()
            out_len -= len(removed)
            tag_lower = last_match.group(2).lower()
            for idx in range(len(open_tags) - 1, -1, -1):
                if open_tags[idx] == tag_lower:
                    open_tags.pop(idx)
                    break
            continue
        break

    closing = _closing_suffix()
    if out_len + len(suffix) + len(closing) <= limit:
        return "".join(out) + suffix + closing
    return "".join(out) + closing


def safe_caption(html_text: str, limit: int = TELEGRAM_CAPTION_LIMIT) -> str:
    """Safely truncate an HTML photo caption within Telegram's caption limit."""
    return truncate_html(html_text, limit)


def safe_text(html_text: str, limit: int = TELEGRAM_MESSAGE_LIMIT) -> str:
    """Safely truncate an HTML text message within Telegram's message limit."""
    return truncate_html(html_text, limit)


def format_detail_card_html(plain_card: str) -> str:
    """Convert a plain-text detail card into safe, structured Telegram HTML.

    Bolds the title line, escapes all dynamic metadata, and places the synopsis
    paragraph (when present) inside a standard blockquote.
    """
    sections = plain_card.split("\n\n", 1)
    header_lines = sections[0].splitlines()
    if not header_lines:
        return ""
    formatted_lines = [bold(header_lines[0])]
    formatted_lines.extend(esc(line) for line in header_lines[1:])
    result = "\n".join(formatted_lines)
    if len(sections) == 2 and sections[1].strip():
        result += "\n\n" + blockquote(sections[1].strip(), escape_text=True)
    return result


def build_pagination_row(
    page: int,
    total_pages: int,
    prev_callback: str,
    next_callback: str,
) -> list[InlineKeyboardButton]:
    """Build a standard paired Previous/Next pagination button row."""
    nav: list[InlineKeyboardButton] = []
    if page > 0:
        nav.append(InlineKeyboardButton("⬅️ Previous", callback_data=prev_callback))
    if page + 1 < total_pages:
        nav.append(InlineKeyboardButton("Next ➡️", callback_data=next_callback))
    return nav


def normalize_banner_url(raw_url: str | None) -> str | None:
    """Validate an optional HTTP(S) banner URL without logging its contents."""
    if not isinstance(raw_url, str):
        return None
    cleaned = raw_url.strip()
    if not cleaned or len(cleaned) > MAX_BANNER_URL_LENGTH:
        return None
    if any(ch.isspace() or ord(ch) < 32 for ch in cleaned):
        return None
    try:
        parsed = urlparse(cleaned)
    except ValueError:
        return None
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
        return None
    if not parsed.hostname:
        return None
    return cleaned


def home_link_preview_options(raw_url: str | None = None) -> LinkPreviewOptions:
    """Return LinkPreviewOptions for Home: large banner above text, or disabled."""
    value = os.getenv("HOME_BANNER_URL") if raw_url is None else raw_url
    url = normalize_banner_url(value)
    if url is not None:
        return LinkPreviewOptions(
            url=url,
            prefer_large_media=True,
            show_above_text=True,
        )
    return NO_LINK_PREVIEW


async def safe_edit_message(
    target: Any,
    text: str,
    reply_markup: Any = None,
    *,
    parse_mode: str | None = ParseMode.HTML,
    link_preview_options: LinkPreviewOptions | None = NO_LINK_PREVIEW,
    caption_limit: int = TELEGRAM_CAPTION_LIMIT,
    text_limit: int = TELEGRAM_MESSAGE_LIMIT,
) -> Any:
    """Safely edit either a Message or CallbackQuery, respecting photo vs text.

    Photo messages always use edit_caption/edit_message_caption with HTML-safe
    caption truncation and never receive link_preview_options. Text messages use
    edit_text/edit_message_text with link_preview_options scoped explicitly.
    """
    is_message = hasattr(target, "edit_text") or hasattr(target, "edit_caption")
    # Some mocks expose only edit_message_text / edit_message_caption (CallbackQuery).
    if not is_message and (
        hasattr(target, "edit_message_text") or hasattr(target, "edit_message_caption")
    ):
        message_obj = getattr(target, "message", None)
        is_photo = bool(message_obj is not None and getattr(message_obj, "photo", None))
        kwargs: dict[str, Any] = {}
        if reply_markup is not None:
            kwargs["reply_markup"] = reply_markup
        if parse_mode is not None:
            kwargs["parse_mode"] = parse_mode
        if is_photo:
            return await target.edit_message_caption(
                caption=safe_caption(text, caption_limit),
                **kwargs,
            )
        if link_preview_options is not None:
            kwargs["link_preview_options"] = link_preview_options
        return await target.edit_message_text(
            safe_text(text, text_limit),
            **kwargs,
        )

    is_photo = bool(getattr(target, "photo", None))
    kwargs = {}
    if reply_markup is not None:
        kwargs["reply_markup"] = reply_markup
    if parse_mode is not None:
        kwargs["parse_mode"] = parse_mode
    if is_photo:
        return await target.edit_caption(
            caption=safe_caption(text, caption_limit),
            **kwargs,
        )
    if link_preview_options is not None:
        kwargs["link_preview_options"] = link_preview_options
    return await target.edit_text(
        safe_text(text, text_limit),
        **kwargs,
    )
