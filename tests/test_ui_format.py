from __future__ import annotations

import os
import unittest
from unittest.mock import AsyncMock, patch

from telegram import LinkPreviewOptions
from telegram.constants import ParseMode

import anilist
import bot
import tmdb
import ui_format


class UiFormatHelpersTests(unittest.TestCase):
    def test_esc_escapes_html_special_chars_without_quoting_apostrophes(self):
        self.assertEqual(
            ui_format.esc("Tom & Jerry <2026> Don't \"Stop\""),
            "Tom &amp; Jerry &lt;2026&gt; Don't \"Stop\"",
        )
        self.assertEqual(ui_format.esc(None), "")

    def test_truncate_html_never_splits_tags_or_entities_and_closes_open_tags(self):
        markup = "<b>Title</b>\n\n<blockquote>" + ("Fast &amp; Furious " * 80) + "</blockquote>"
        truncated = ui_format.truncate_html(markup, 120)
        self.assertLessEqual(len(truncated), 120)
        self.assertTrue(truncated.endswith("...</blockquote>"))
        self.assertEqual(truncated.count("<blockquote>"), truncated.count("</blockquote>"))
        self.assertNotRegex(truncated, r"&(?:amp|lt|gt|quot)?$")
        self.assertNotIn("<b", truncated.split("</b>")[0][3:])

    def test_truncate_html_respects_caption_limit_and_handles_tiny_limits(self):
        long_card = ui_format.format_detail_card_html(
            "🎬 A & B <Special> (2026)\n⭐ Rating: 8.1/10\n\n" + ("Plot twist & mystery. " * 120)
        )
        caption = ui_format.safe_caption(long_card)
        self.assertLessEqual(len(caption), ui_format.TELEGRAM_CAPTION_LIMIT)
        self.assertTrue(caption.endswith("</blockquote>"))
        self.assertEqual(caption.count("<blockquote>"), caption.count("</blockquote>"))
        self.assertEqual(ui_format.truncate_html("<b>Hello</b>", 0), "")
        self.assertLessEqual(len(ui_format.truncate_html("<b>Hello world</b>", 2)), 2)

    def test_pick_quip_is_deterministic_for_same_seed(self):
        pool = ("One", "Two", "Three", "Four")
        first = ui_format.pick_quip(pool, "home:1:2:3")
        second = ui_format.pick_quip(pool, "home:1:2:3")
        self.assertEqual(first, second)
        self.assertIn(first, pool)

    def test_home_link_preview_options_valid_unset_and_invalid(self):
        valid_url = "https://example.com/banner.jpg"
        configured = ui_format.home_link_preview_options(valid_url)
        self.assertEqual(
            configured,
            LinkPreviewOptions(
                url=valid_url,
                prefer_large_media=True,
                show_above_text=True,
            ),
        )
        for bad in ("", "   ", None, "ftp://example.com/a.jpg", "not-a-url", "https://bad url.com/a", "javascript:alert(1)"):
            with self.subTest(raw_url=bad):
                opts = ui_format.home_link_preview_options(bad if bad is not None else "")
                self.assertEqual(opts, LinkPreviewOptions(is_disabled=True))
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(ui_format.home_link_preview_options(), LinkPreviewOptions(is_disabled=True))

    def test_format_detail_card_html_escapes_markup_and_quotes_synopsis(self):
        card = ui_format.format_detail_card_html(
            "🎬 A <B> & C (2025)\n⭐ Rating: 7.5/10\n\nSynopsis with <script> & drama."
        )
        self.assertIn("<b>🎬 A &lt;B&gt; &amp; C (2025)</b>", card)
        self.assertIn("<blockquote>Synopsis with &lt;script&gt; &amp; drama.</blockquote>", card)


class SafeEditMessageTests(unittest.IsolatedAsyncioTestCase):
    async def test_safe_edit_message_uses_caption_without_preview_options_for_photos(self):
        photo = type("PhotoMessage", (), {
            "photo": [object()],
            "edit_caption": AsyncMock(),
            "edit_text": AsyncMock(),
        })()
        long_text = "<blockquote>" + ("Hello &amp; world " * 100) + "</blockquote>"
        await ui_format.safe_edit_message(photo, long_text)

        photo.edit_caption.assert_awaited_once()
        photo.edit_text.assert_not_awaited()
        kwargs = photo.edit_caption.await_args.kwargs
        self.assertEqual(kwargs["parse_mode"], ParseMode.HTML)
        self.assertNotIn("link_preview_options", kwargs)
        self.assertLessEqual(len(kwargs["caption"]), ui_format.TELEGRAM_CAPTION_LIMIT)
        self.assertEqual(kwargs["caption"].count("<blockquote>"), kwargs["caption"].count("</blockquote>"))

    async def test_safe_edit_message_disables_link_preview_for_text_submenus(self):
        msg = type("TextMessage", (), {"edit_text": AsyncMock()})()
        await ui_format.safe_edit_message(msg, "<b>Submenu</b>")
        kwargs = msg.edit_text.await_args.kwargs
        self.assertEqual(kwargs["parse_mode"], ParseMode.HTML)
        self.assertEqual(kwargs["link_preview_options"], LinkPreviewOptions(is_disabled=True))


class MetadataSafetyTests(unittest.TestCase):
    def test_tmdb_safe_int_rejects_booleans_and_malformed_values(self):
        self.assertEqual(tmdb._safe_int(True, 9), 9)
        self.assertEqual(tmdb._safe_int(False, 9), 9)
        self.assertEqual(tmdb._safe_int("bad", 9), 9)
        self.assertEqual(tmdb._safe_int(float("nan"), 9), 9)
        self.assertEqual(tmdb._safe_int(float("inf"), 9), 9)
        self.assertEqual(tmdb._safe_int(-5, 9), 9)
        self.assertEqual(tmdb._safe_int(12, 0, maximum=10), 10)
        self.assertEqual(tmdb._safe_int("7", 0), 7)

    def test_format_series_handles_malformed_and_boolean_counts(self):
        rendered = tmdb.format_series({
            "name": "Weird Show",
            "number_of_seasons": "invalid",
            "number_of_episodes": True,
            "episode_run_time": [True, False, float("nan"), 45],
            "overview": "Safe text.",
        })
        self.assertIn("Seasons: ? · Episodes: ?", rendered)
        self.assertIn("Episode runtime: 45 minutes", rendered)

    def test_format_movie_rejects_boolean_and_non_finite_runtime(self):
        for bad_runtime in (True, False, float("nan"), float("inf"), -10):
            with self.subTest(runtime=bad_runtime):
                rendered = tmdb.format_movie({"title": "Test", "runtime": bad_runtime})
                self.assertNotIn("Runtime:", rendered)

    def test_anilist_safe_int_and_format_anime_handle_bool_and_entities(self):
        self.assertEqual(anilist._safe_int(True, 0), 0)
        self.assertEqual(anilist._safe_int(False, 0), 0)
        rendered = anilist.format_anime({
            "title": {"english": "Example"},
            "episodes": True,
            "aired_episodes": 12,
            "description": "<b>Bold</b> &amp; bright<br>story.",
        })
        self.assertIn("Episodes: ~12 aired", rendered)
        self.assertIn("Bold & bright story.", rendered)
        self.assertNotIn("&amp;", rendered)
        self.assertNotIn("<b>", rendered)


class SurpriseAndBannerTests(unittest.IsolatedAsyncioTestCase):
    async def test_home_banner_env_configured_unset_and_invalid_and_submenu_disabled(self):
        valid_url = "https://cdn.example.com/home-banner.png"
        start_msg = type("Message", (), {"reply_text": AsyncMock()})()
        start_update = type("Update", (), {
            "effective_message": start_msg,
            "effective_user": type("User", (), {"id": 42})(),
        })()
        context = type("Context", (), {
            "user_data": {},
            "application": type("Application", (), {"bot_data": {}})(),
        })()
        with (
            patch.dict(os.environ, {"HOME_BANNER_URL": valid_url}),
            patch.object(bot, "_load_library_snapshot", return_value=None),
        ):
            await bot.start_command(start_update, context)
        self.assertEqual(
            start_msg.reply_text.await_args.kwargs["link_preview_options"],
            LinkPreviewOptions(url=valid_url, prefer_large_media=True, show_above_text=True),
        )
        self.assertEqual(start_msg.reply_text.await_args.kwargs["parse_mode"], ParseMode.HTML)

        submenu_msg = type("Message", (), {"edit_text": AsyncMock()})()
        submenu_query = type("CallbackQuery", (), {
            "data": "hm:discover",
            "from_user": type("User", (), {"id": 42})(),
            "answer": AsyncMock(),
            "message": submenu_msg,
        })()
        with patch.dict(os.environ, {"HOME_BANNER_URL": valid_url}):
            await bot.callback_router(type("Update", (), {"callback_query": submenu_query})(), context)
        self.assertEqual(
            submenu_msg.edit_text.await_args.kwargs["link_preview_options"],
            LinkPreviewOptions(is_disabled=True),
        )

        # Invalid URL falls back safely without crashing.
        bad_msg = type("Message", (), {"reply_text": AsyncMock()})()
        bad_update = type("Update", (), {"effective_message": bad_msg})()
        with (
            patch.dict(os.environ, {"HOME_BANNER_URL": "not-a-valid-url"}),
            patch.object(bot, "_load_library_snapshot", return_value=None),
        ):
            await bot.start_command(bad_update, context)
        self.assertEqual(
            bad_msg.reply_text.await_args.kwargs["link_preview_options"],
            LinkPreviewOptions(is_disabled=True),
        )

    async def test_surprise_me_state_survives_favourite_and_reaction_toggles(self):
        movie = {"id": 777, "title": "Surprise Hit", "release_date": "2024-05-01"}
        context = type("Context", (), {
            "user_data": {"search_sessions": {}},
            "application": type("Application", (), {"bot_data": {"tmdb_session": None}})(),
        })()
        surprise_msg = type("Message", (), {"edit_text": AsyncMock(), "reply_text": AsyncMock()})()
        surprise_query = type("CallbackQuery", (), {
            "data": "dsurprise",
            "from_user": type("User", (), {"id": 7})(),
            "answer": AsyncMock(),
            "message": surprise_msg,
        })()
        with (
            patch.object(bot, "get_random_popular_movie", new=AsyncMock(return_value=movie)),
            patch.object(bot, "_send_movie_details", new=AsyncMock()) as send_details,
        ):
            await bot.callback_router(type("Update", (), {"callback_query": surprise_query})(), context)

        token, state = next(iter(context.user_data["search_sessions"].items()))
        self.assertTrue(state.get("surprise"))
        self.assertTrue(send_details.await_args.kwargs["surprise"])

        for cb_data, side_effect in (
            (f"mf:{token}", [(False, None), True, (True, None)]),
            (f"mr:like:{token}", [(True, None), "like", (True, "like")]),
        ):
            with self.subTest(cb_data=cb_data):
                toggle_query = type("CallbackQuery", (), {
                    "data": cb_data,
                    "from_user": type("User", (), {"id": 7})(),
                    "answer": AsyncMock(),
                    "message": type("Message", (), {"edit_text": AsyncMock()})(),
                    "edit_message_reply_markup": AsyncMock(),
                })()
                with patch.object(bot.asyncio, "to_thread", new=AsyncMock(side_effect=side_effect)):
                    await bot.callback_router(type("Update", (), {"callback_query": toggle_query})(), context)
                callbacks = [
                    b.callback_data
                    for row in toggle_query.edit_message_reply_markup.await_args.kwargs["reply_markup"].inline_keyboard
                    for b in row
                ]
                self.assertIn("dsurprise:n", callbacks)
                self.assertIn("hm:discover", callbacks)
                self.assertNotIn(f"sback:{token}", callbacks)


if __name__ == "__main__":
    unittest.main()
