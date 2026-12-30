"""GitHub Actions worker for sending due V3 episode reminders."""

from __future__ import annotations

import asyncio
import logging
import os
from datetime import datetime, timezone

import aiohttp
from zoneinfo import ZoneInfo

from anilist import get_anime_airing_schedule
from telegram import Bot
from telegram.error import TelegramError

from database import (
    claim_due_episode_reminders,
    list_anime_for_schedule_sync,
    mark_episode_reminder_failed,
    mark_episode_reminder_sent,
    sync_anime_airing_schedule,
)

LOG = logging.getLogger("reminder_worker")
IST = ZoneInfo("Asia/Kolkata")


def _worker_id() -> str:
    run_id = os.getenv("GITHUB_RUN_ID", "local")
    attempt = os.getenv("GITHUB_RUN_ATTEMPT", "1")
    return f"github-actions-{run_id}-{attempt}"[:120]


def _message(title: str, content_type: str, season: int, episode: int, airing_at) -> str:
    local_time = airing_at.astimezone(IST)
    if content_type == "anime":
        episode_label = f"Episode {episode}"
    else:
        episode_label = f"Season {season}, Episode {episode}"
    minutes_remaining = max(
        1,
        int((airing_at - datetime.now(timezone.utc)).total_seconds() + 59) // 60,
    )
    return (
        f"⏰ Episode reminder\n\n"
        f"{title}\n"
        f"{episode_label} is scheduled to air in approximately {minutes_remaining} minute(s).\n"
        f"Scheduled airing: {local_time:%d %b %Y, %I:%M %p} IST"
    )


async def sync_upcoming_anime_schedules() -> tuple[int, int]:
    """Refresh a small batch of AniList schedules before reminder delivery.

    AniList supplies exact Unix airing timestamps. They are converted to
    timezone-aware UTC datetimes for storage; user-facing messages are
    formatted in IST by the delivery worker.
    """
    targets = await asyncio.to_thread(list_anime_for_schedule_sync, 5, 30)
    if not targets:
        return 0, 0

    timeout = aiohttp.ClientTimeout(total=20, connect=7)
    scheduled = 0
    cancelled = 0
    async with aiohttp.ClientSession(timeout=timeout) as session:
        for user_id, tracked_show_id, media_id in targets:
            try:
                schedule = await get_anime_airing_schedule(
                    media_id,
                    per_page=50,
                    session=session,
                )
                events = [
                    (
                        int(item["episode"]),
                        datetime.fromtimestamp(
                            int(item["airing_at"]),
                            tz=timezone.utc,
                        ),
                    )
                    for item in schedule
                ]
                added, removed = await asyncio.to_thread(
                    sync_anime_airing_schedule,
                    user_id,
                    tracked_show_id,
                    events,
                )
                scheduled += added
                cancelled += removed
            except Exception as exc:
                # A failed provider request is not marked as synced, so the
                # next worker run can retry it. Other shows still proceed.
                LOG.warning(
                    "Airing schedule refresh failed for tracked show %s (%s).",
                    tracked_show_id,
                    type(exc).__name__,
                )

    LOG.info(
        "Anime schedule refresh finished: reminders_added_or_updated=%s stale_cancelled=%s",
        scheduled,
        cancelled,
    )
    return scheduled, cancelled


async def run_worker() -> int:
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        raise RuntimeError("TELEGRAM_BOT_TOKEN is not configured.")

    worker_id = _worker_id()
    try:
        await sync_upcoming_anime_schedules()
    except Exception:
        # Keep delivering already-scheduled reminders even if schedule sync
        # temporarily cannot reach the database or AniList.
        LOG.exception("Anime schedule refresh could not run; continuing with due reminders.")

    reminders = await asyncio.to_thread(
        claim_due_episode_reminders,
        worker_id,
        25,
        240,
    )
    if not reminders:
        LOG.info("No due reminders.")
        return 0

    bot = Bot(token=token)
    sent = 0
    failed = 0
    await bot.initialize()
    try:
        for reminder_id, user_id, _show_id, season, episode, title, content_type, airing_at in reminders:
            try:
                await bot.send_message(
                    chat_id=user_id,
                    text=_message(title, content_type, season, episode, airing_at),
                    disable_web_page_preview=True,
                )
                marked = await asyncio.to_thread(
                    mark_episode_reminder_sent, reminder_id, worker_id
                )
                if marked:
                    sent += 1
                else:
                    # The Telegram message was accepted but the lease changed.
                    # Log for audit; the database remains authoritative.
                    LOG.error("Reminder %s sent but its lease could not be marked.", reminder_id)
            except TelegramError as exc:
                failed += 1
                await asyncio.to_thread(
                    mark_episode_reminder_failed,
                    reminder_id,
                    worker_id,
                    f"TelegramError: {type(exc).__name__}: {exc}",
                    5,
                )
                LOG.warning("Reminder %s failed to send (%s).", reminder_id, type(exc).__name__)
            except Exception as exc:
                failed += 1
                await asyncio.to_thread(
                    mark_episode_reminder_failed,
                    reminder_id,
                    worker_id,
                    f"WorkerError: {type(exc).__name__}: {exc}",
                    5,
                )
                LOG.exception("Unexpected error processing reminder %s.", reminder_id)
    finally:
        await bot.shutdown()

    LOG.info("Reminder run finished: sent=%s failed=%s", sent, failed)
    return 1 if failed else 0


if __name__ == "__main__":
    logging.basicConfig(
        level=os.getenv("LOG_LEVEL", "INFO").upper(),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    raise SystemExit(asyncio.run(run_worker()))
