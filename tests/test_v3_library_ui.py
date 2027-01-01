from __future__ import annotations

import unittest
from unittest.mock import AsyncMock, patch

import v3_handlers


class V3LibraryScreenTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        v3_handlers._clear_runtime_caches()

    def tearDown(self):
        v3_handlers._clear_runtime_caches()

    async def test_continue_watching_uses_compact_selectable_title_rows(self):
        message = type("Message", (), {"edit_text": AsyncMock()})()
        rows = [
            ("series", 42, "Example Series", 2024, "watching", 2, 5, 62, "Drama", 3),
            ("anime", 43, "Example Anime", 2025, "watching", 1, 1, 24, "Anime", 4),
        ]
        with patch.object(
            v3_handlers.asyncio, "to_thread", new=AsyncMock(return_value=(rows, 2))
        ):
            await v3_handlers._show_continue_watching(message, 7, "series", 0)

        rendered = message.edit_text.await_args.args[0]
        self.assertEqual(rendered, "📺 Continue Watching\n2 titles · Page 1/1")
        self.assertNotIn("Episodes unknown", rendered)
        self.assertNotIn("Drama", rendered)
        markup = message.edit_text.await_args.kwargs["reply_markup"]
        buttons = [button for row in markup.inline_keyboard for button in row]
        labels = [button.text for button in buttons]
        callbacks = [button.callback_data for button in buttons]
        self.assertIn("📺 Example Series (2024) · 2/5 seasons", labels)
        self.assertIn("🍥 Example Anime (2025) · 1/1 seasons", labels)
        self.assertIn("v3ep:42:series:0:0", callbacks)
        self.assertTrue(any("Back to Series Groups" in label for label in labels))
        self.assertFalse(any(label == "📚 View Seasons" for label in labels))

    async def test_anime_watchlist_uses_clean_header_and_short_title_rows(self):
        message = type("Message", (), {"edit_text": AsyncMock()})()
        row = ("anime", 43, "ONE PIECE", 1999, "plan_to_watch", 0, 1, 1184, "Anime", 4)
        with patch.object(
            v3_handlers.asyncio, "to_thread",
            new=AsyncMock(return_value=([row], 1)),
        ):
            await v3_handlers._show_library(message, 7, "anime", 0, 0)

        rendered = message.edit_text.await_args.args[0]
        self.assertEqual(
            rendered,
            "🍥 Anime Watchlist\n1 title · Page 1/1\nChoose a title to manage it.\n\nONE PIECE\n1999 · ? · ? seasons · 1,184 episodes",
        )
        buttons = [
            button.text
            for row in message.edit_text.await_args.kwargs["reply_markup"].inline_keyboard
            for button in row
        ]
        self.assertTrue(any(label == "📌 ONE PIECE (1999)" for label in buttons))
        self.assertEqual(len(message.edit_text.await_args.kwargs["reply_markup"].inline_keyboard[0]), 1)
        self.assertFalse(any("1S*" in label or "1184" in label for label in buttons))

    async def test_tracked_show_actions_use_balanced_labels_and_clear_heading(self):
        message = type("Message", (), {"edit_text": AsyncMock()})()
        show = (43, 4, 7, "anime", 0, "ONE PIECE")
        with patch.object(v3_handlers.asyncio, "to_thread", new=AsyncMock(return_value=show)):
            await v3_handlers._show_tracked_show_actions(message, 7, 43, "anime", 4, 0)

        self.assertEqual(
            message.edit_text.await_args.args[0],
            "🍥 ONE PIECE\nSeasons: ? · Episodes: ?\n\nNo description available.\n\nManage this anime:",
        )
        rows = message.edit_text.await_args.kwargs["reply_markup"].inline_keyboard
        self.assertEqual(rows[0][0].text, "📚 Seasons")
        self.assertEqual([button.text for button in rows[1]], ["⚙️ Status", "🗑 Remove"])
        self.assertEqual(rows[2][0].text, "↔ Move Group")
        self.assertTrue(rows[3][0].text.startswith("⬅️ Back to Anime"))

    async def test_stale_group_page_clamps_and_keeps_group_filters(self):
        message = type("Message", (), {"edit_text": AsyncMock()})()
        remaining_row = (
            "series", 42, "Example Series", 2024, "watching", 3, 5, 62,
            "Drama", 3,
        )

        with patch.object(
            v3_handlers.asyncio,
            "to_thread",
            new=AsyncMock(side_effect=[
                ([], 6),
                (3, "Drama"),
                ([remaining_row], 6),
            ]),
        ) as run_in_thread:
            await v3_handlers._show_library(message, 7, "series", 3, 100)

        calls = run_in_thread.await_args_list
        self.assertEqual(calls[0].args[1:], (7, 3, "series", 5, 100))
        self.assertEqual(calls[2].args[1:], (7, 3, "series", 5, 5))

        text = message.edit_text.await_args.args[0]
        self.assertIn("Drama", text)
        markup = message.edit_text.await_args.kwargs["reply_markup"]
        labels = [button.text for row in markup.inline_keyboard for button in row]
        self.assertTrue(any(label == "▶️ Example Series (2024)" for label in labels))

        markup = message.edit_text.await_args.kwargs["reply_markup"]
        callbacks = [
            button.callback_data
            for row in markup.inline_keyboard
            for button in row
        ]
        self.assertNotIn("lib:movie:3:0", callbacks)
        self.assertIn("lib:series:3:0", callbacks)
        self.assertNotIn("lib:series:3:10", callbacks)




    async def test_movie_group_picker_uses_compact_management_hint(self):
        message = type("Message", (), {"edit_text": AsyncMock()})()
        with patch.object(
            v3_handlers.asyncio, "to_thread",
            new=AsyncMock(return_value=[(12, "Tollywood", 4)]),
        ):
            await v3_handlers._show_library_group_picker(message, 7, "movie")

        text = message.edit_text.await_args.args[0]
        self.assertEqual(
            text,
            "📁 Movie Groups\n1 group\nChoose a group to view your movies.",
        )

    async def test_show_group_picker_uses_compact_management_hint(self):
        message = type("Message", (), {"edit_text": AsyncMock()})()
        with patch.object(
            v3_handlers.asyncio, "to_thread",
            new=AsyncMock(return_value=[(21, "K-Drama", 3)]),
        ):
            await v3_handlers._show_library_group_picker(message, 7, "shows")

        text = message.edit_text.await_args.args[0]
        self.assertEqual(
            text,
            "Series and Anime have separate groups. Choose a category:",
        )
        callbacks = [
            button.callback_data
            for row in message.edit_text.await_args.kwargs["reply_markup"].inline_keyboard
            for button in row
        ]
        labels = [
            button.text
            for row in message.edit_text.await_args.kwargs["reply_markup"].inline_keyboard
            for button in row
        ]
        self.assertIn("🍥 Anime Groups", labels)
        self.assertIn("v3groups:series", callbacks)
        self.assertIn("v3groups:anime", callbacks)

    async def test_category_group_picker_has_manage_groups_action(self):
        for category in ("series", "anime"):
            with self.subTest(category=category):
                message = type("Message", (), {"edit_text": AsyncMock()})()
                with patch.object(
                    v3_handlers.asyncio, "to_thread",
                    new=AsyncMock(return_value=[(31, "General", 2), (32, "Custom", 4)]),
                ):
                    await v3_handlers._show_library_group_picker(message, 7, category)
                rows = message.edit_text.await_args.kwargs["reply_markup"].inline_keyboard
                callbacks = [button.callback_data for row in rows for button in row]
                self.assertIn(f"v3mg:{category}", callbacks)
                self.assertIn(f"lib:{category}:31:0", callbacks)
                self.assertIn("hm:mylists", callbacks)

    async def test_manage_category_groups_lists_counts_and_back_navigation(self):
        message = type("Message", (), {"edit_text": AsyncMock()})()
        with patch.object(
            v3_handlers.asyncio, "to_thread",
            new=AsyncMock(return_value=[(31, "General", 2), (32, "Drama", 4)]),
        ):
            await v3_handlers._show_manage_category_groups(message, 7, "series")
        self.assertIn("Manage Series Groups", message.edit_text.await_args.args[0])
        rows = message.edit_text.await_args.kwargs["reply_markup"].inline_keyboard
        self.assertEqual(rows[0][0].callback_data, "v3mgs:series:31")
        self.assertIn("Drama · 4 titles", rows[1][0].text)
        self.assertEqual(rows[-2][0].callback_data, "v3groups:series")
        self.assertEqual(rows[-1][0].callback_data, "hm:home")

    async def test_manage_category_groups_paginates_and_preserves_group_counts(self):
        groups = [(i, f"Group {i}", i * 2) for i in range(1, 8)]
        message = type("Message", (), {"edit_text": AsyncMock()})()
        with patch.object(v3_handlers.asyncio, "to_thread", new=AsyncMock(return_value=groups)):
            await v3_handlers._show_manage_category_groups(message, 7, "anime")
        text = message.edit_text.await_args.args[0]
        rows = message.edit_text.await_args.kwargs["reply_markup"].inline_keyboard
        callbacks = [button.callback_data for row in rows for button in row]
        self.assertIn("Page 1/2", text)
        self.assertEqual(len(rows[:5]), 5)
        self.assertIn("v3mg:anime:5", callbacks)
        self.assertIn("Group 5 · 10 titles", rows[4][0].text)
        self.assertNotIn("Group 6 · 12 titles", [button.text for row in rows for button in row])

    async def test_manage_category_groups_second_page_has_previous_only(self):
        groups = [(i, f"Group {i}", i) for i in range(1, 8)]
        message = type("Message", (), {"edit_text": AsyncMock()})()
        with patch.object(v3_handlers.asyncio, "to_thread", new=AsyncMock(return_value=groups)):
            await v3_handlers._show_manage_category_groups(message, 7, "series", 5)
        text = message.edit_text.await_args.args[0]
        rows = message.edit_text.await_args.kwargs["reply_markup"].inline_keyboard
        callbacks = [button.callback_data for row in rows for button in row]
        self.assertIn("Page 2/2", text)
        self.assertIn("Group 6 · 6 titles", rows[0][0].text)
        self.assertIn("Group 7 · 7 titles", rows[1][0].text)
        self.assertIn("v3mg:series:0", callbacks)
        self.assertNotIn("v3mg:series:10", callbacks)

    async def test_general_series_group_is_protected(self):
        message = type("Message", (), {"edit_text": AsyncMock()})()
        with patch.object(
            v3_handlers.asyncio, "to_thread",
            new=AsyncMock(return_value=[(31, "General", 2)]),
        ):
            await v3_handlers._show_category_group_actions(message, 7, "series", 31)
        rows = message.edit_text.await_args.kwargs["reply_markup"].inline_keyboard
        callbacks = [button.callback_data for row in rows for button in row]
        self.assertNotIn("v3mgr:series:31", callbacks)
        self.assertNotIn("v3mgd:series:31", callbacks)
        self.assertIn("v3mg:series", callbacks)

    async def test_missing_show_group_points_to_show_group_picker(self):
        update = type("Update", (), {
            "effective_user": type("User", (), {"id": 7})(),
            "effective_message": type("Message", (), {"reply_text": AsyncMock()})(),
        })()
        context = type("Context", (), {"args": ["Missing"]})()

        with patch.object(
            v3_handlers.asyncio, "to_thread", new=AsyncMock(return_value=None)
        ):
            await v3_handlers.shows_command(update, context)

        reply = update.effective_message.reply_text.await_args.args[0]
        self.assertIn("Series or Anime", reply)
        self.assertNotIn("Use /groups", reply)

    async def test_movie_library_titles_open_existing_movie_management_screen(self):
        message = type("Message", (), {"edit_text": AsyncMock()})()
        movie = ("movie", 101, "Example Movie", 2025, "unwatched", False, None, None, "Action", 12)
        with patch.object(
            v3_handlers.asyncio, "to_thread",
            new=AsyncMock(side_effect=[([movie], 1), (12, "Action")]),
        ):
            await v3_handlers._show_library(message, 7, "movie", 12, 0)

        rows = message.edit_text.await_args.kwargs["reply_markup"].inline_keyboard
        buttons = [button for row in rows for button in row]
        title_button = next(button for button in buttons if button.callback_data.startswith("wi:"))
        self.assertEqual(title_button.callback_data, "wi:101:12:0")
        self.assertIn("Example Movie (2025)", title_button.text)
        self.assertIn("Unwatched", title_button.text)
        self.assertFalse(any(button.callback_data.startswith("v3mw:") for button in buttons))

    async def test_movie_group_filters_never_offer_series_or_anime(self):
        message = type("Message", (), {"edit_text": AsyncMock()})()
        with patch.object(
            v3_handlers.asyncio,
            "to_thread",
            new=AsyncMock(side_effect=[
                ([], 0),
                (12, "Tollywood"),
            ]),
        ):
            await v3_handlers._show_library(message, 7, "movie", 12, 0)

        markup = message.edit_text.await_args.kwargs["reply_markup"]
        callbacks = [
            button.callback_data
            for row in markup.inline_keyboard
            for button in row
        ]
        self.assertIn("v3groups:movie", callbacks)
        self.assertIn("hm:mylists", callbacks)
        self.assertFalse(any(
            callback in {"lib:shows:12:0", "lib:series:12:0", "lib:anime:12:0"}
            for callback in callbacks
        ))

    async def test_stale_group_id_is_rejected_instead_of_crossing_sections(self):
        message = type("Message", (), {"edit_text": AsyncMock()})()
        with patch.object(
            v3_handlers.asyncio,
            "to_thread",
            new=AsyncMock(return_value=([], 0)),
        ) as run_in_thread:
            await v3_handlers._show_library(message, 7, "all", 12, 0)

        run_in_thread.assert_awaited_once()
        message.edit_text.assert_awaited_once_with(
            "Choose Series or Anime to open its separate groups."
        )

    async def test_season_page_does_not_fetch_provider_data_for_unowned_show(self):
        message = type("Message", (), {"edit_text": AsyncMock()})()
        with (
            patch.object(v3_handlers, "_get_owned_show", new=AsyncMock(return_value=None)),
            patch.object(v3_handlers, "get_series_details", new=AsyncMock()) as get_details,
        ):
            await v3_handlers._show_season_page(message, 8, 42, 0, "series", 0, 0)
        message.edit_text.assert_awaited_once_with(
            "This series/anime is no longer in your library."
        )
        get_details.assert_not_awaited()

    async def test_season_page_shows_five_seasons_and_toggles_whole_seasons(self):
        message = type("Message", (), {"edit_text": AsyncMock()})()
        details = {"name": "Example Series", "seasons": [
            {"season_number": n, "episode_count": n * 10, "name": f"Season {n}"}
            for n in range(1, 8)
        ]}
        with (
            patch.object(
                v3_handlers, "_get_owned_show",
                new=AsyncMock(return_value=("tmdb", 42, "series", 70)),
            ),
            patch.object(
                v3_handlers, "get_series_details",
                new=AsyncMock(return_value=details),
            ),
            patch.object(
                v3_handlers.asyncio, "to_thread",
                new=AsyncMock(return_value=[1, 2]),
            ),
        ):
            await v3_handlers._show_season_page(message, 7, 99, 0, "series", 3, 5)
        text = message.edit_text.await_args.args[0]
        self.assertIn("Season progress: 2/7 watched", text)
        season_labels = [
            button.text for row in message.edit_text.await_args.kwargs["reply_markup"].inline_keyboard
            for button in row
        ]
        self.assertIn("⬜ Season 5 · 50 eps", season_labels)
        self.assertNotIn("Episode 1:", text)
        keyboard = message.edit_text.await_args.kwargs["reply_markup"].inline_keyboard
        callbacks = [button.callback_data for row in keyboard for button in row]
        self.assertEqual(sum(x.startswith("v3toggle:") for x in callbacks), 6)
        self.assertIn("v3page:99:6:series:3:5", callbacks)

    async def test_anime_season_page_uses_provider_total_as_single_season(self):
        message = type("Message", (), {"edit_text": AsyncMock()})()
        with (
            patch.object(
                v3_handlers, "_get_owned_show",
                new=AsyncMock(return_value=("anilist", 42, "anime", 24)),
            ),
            patch.object(
                v3_handlers.asyncio, "to_thread",
                new=AsyncMock(return_value=[]),
            ),
        ):
            await v3_handlers._show_season_page(message, 7, 99, 0, "anime", 2, 0)
        text = message.edit_text.await_args.args[0]
        self.assertIn("Season progress: 0/1 watched", text)
        self.assertIn("Example Anime", text) if "Example Anime" in text else self.assertIn("Anime", text)
        self.assertIn("Season 1", [button.text for row in message.edit_text.await_args.kwargs["reply_markup"].inline_keyboard for button in row][0])

    async def test_season_callbacks_reject_invalid_values(self):
        invalid_callbacks = (
            "v3page:42:-5:series:0:0",
            "v3page:42:5:shows:0:0",
            "v3toggle:42:1000:0:series:0:0",
            "v3toggle:42:1:-5:series:0:0",
        )
        for callback_data in invalid_callbacks:
            with self.subTest(callback_data=callback_data):
                query = type("CallbackQuery", (), {
                    "data": callback_data,
                    "from_user": type("User", (), {"id": 7})(),
                    "answer": AsyncMock(),
                    "edit_message_text": AsyncMock(),
                    "message": type("Message", (), {"edit_text": AsyncMock()})(),
                })()
                update = type("Update", (), {"callback_query": query})()
                context = type("Context", (), {
                    "application": type("Application", (), {
                        "bot_data": {"tmdb_session": None},
                    })(),
                })()
                with (
                    patch.object(v3_handlers, "_show_season_page", new=AsyncMock()) as show_page,
                    patch.object(v3_handlers, "toggle_season_watched", new=AsyncMock()) as toggle,
                ):
                    await v3_handlers.v3_callback_router(update, context)
                query.answer.assert_awaited_once()
                query.edit_message_text.assert_awaited_once_with(
                    "This button is invalid or expired. Please try again."
                )
                show_page.assert_not_awaited()
                toggle.assert_not_awaited()

    async def test_group_selection_rejects_another_users_search_session(self):
        query = type("CallbackQuery", (), {
            "data": "v3grp:private-token:123",
            "from_user": type("User", (), {"id": 8})(),
            "answer": AsyncMock(),
            "edit_message_text": AsyncMock(),
        })()
        context = type("Context", (), {
            "user_data": {
                "v3_search_sessions": {
                    "private-token": {
                        "user_id": 7,
                        "content_type": "series",
                        "selected": {"id": 42, "name": "Private Series"},
                    }
                }
            }
        })()
        update = type("Update", (), {"callback_query": query})()

        with patch.object(
            v3_handlers, "add_tracked_show",
            new=AsyncMock(),
        ) as add_show:
            await v3_handlers.v3_callback_router(update, context)

        query.answer.assert_awaited_once()
        query.edit_message_text.assert_awaited_once_with(
            "This selection expired. Please search again."
        )
        add_show.assert_not_awaited()

    async def test_season_callback_rejects_another_users_show(self):
        query = type("CallbackQuery", (), {
            "data": "v3ep:42:series:0:0",
            "from_user": type("User", (), {"id": 8})(),
            "answer": AsyncMock(),
            "edit_message_text": AsyncMock(),
            "message": type("Message", (), {"edit_text": AsyncMock()})(),
        })()
        context = type("Context", (), {
            "application": type("Application", (), {
                "bot_data": {"tmdb_session": None},
            })(),
        })()
        update = type("Update", (), {"callback_query": query})()
        with (
            patch.object(v3_handlers, "_get_owned_show", new=AsyncMock(return_value=None)),
            patch.object(v3_handlers, "get_series_details", new=AsyncMock()) as get_details,
        ):
            await v3_handlers.v3_callback_router(update, context)
        query.answer.assert_awaited_once()
        query.message.edit_text.assert_awaited_once_with(
            "This series/anime is no longer in your library."
        )
        get_details.assert_not_awaited()

    async def test_status_menu_rejects_another_users_show(self):
        query = type("CallbackQuery", (), {
            "data": "v3sm:42:series:0:0",
            "from_user": type("User", (), {"id": 8})(),
            "answer": AsyncMock(),
            "edit_message_text": AsyncMock(),
        })()
        context = type("Context", (), {})()
        update = type("Update", (), {"callback_query": query})()

        with (
            patch.object(
                v3_handlers, "_get_owned_show", new=AsyncMock(return_value=None)
            ),
            patch.object(
                v3_handlers, "_show_status_menu", new=AsyncMock()
            ) as show_status,
        ):
            await v3_handlers.v3_callback_router(update, context)

        query.answer.assert_awaited_once()
        query.edit_message_text.assert_awaited_once_with(
            "That series/anime is no longer in your library."
        )
        show_status.assert_not_awaited()


    async def test_season_toggle_cannot_change_another_users_show(self):
        query = type("CallbackQuery", (), {
            "data": "v3toggle:42:1:0:series:3:0",
            "from_user": type("User", (), {"id": 8})(),
            "answer": AsyncMock(),
            "edit_message_text": AsyncMock(),
            "message": type("Message", (), {"edit_text": AsyncMock()})(),
        })()
        context = type("Context", (), {
            "application": type("Application", (), {
                "bot_data": {"tmdb_session": None},
            })(),
        })()
        update = type("Update", (), {"callback_query": query})()
        with (
            patch.object(v3_handlers, "toggle_season_watched", return_value=None) as toggle,
            patch.object(
                v3_handlers.asyncio,
                "to_thread",
                new=AsyncMock(side_effect=lambda fn, *args: fn(*args)),
            ),
        ):
            await v3_handlers.v3_callback_router(update, context)
        toggle.assert_called_once_with(8, 42, 1)
        query.edit_message_text.assert_awaited_once_with(
            "This series/anime is no longer in your library."
        )

    async def test_legacy_status_callback_cannot_change_another_users_show(self):
        query = type("CallbackQuery", (), {
            "data": "v3st:42:watching",
            "from_user": type("User", (), {"id": 8})(),
            "answer": AsyncMock(),
            "edit_message_text": AsyncMock(),
        })()
        context = type("Context", (), {})()
        update = type("Update", (), {"callback_query": query})()

        with patch.object(
            v3_handlers.asyncio,
            "to_thread",
            new=AsyncMock(return_value=False),
        ) as run_in_thread:
            await v3_handlers.v3_callback_router(update, context)

        run_in_thread.assert_awaited_once_with(
            v3_handlers.set_show_status, 8, 42, "watching"
        )
        query.edit_message_text.assert_awaited_once_with(
            "That series/anime is no longer in your library."
        )


    async def test_library_rows_show_season_progress_and_category_actions(self):
        message = type("Message", (), {"edit_text": AsyncMock()})()
        rows = [
            ("series", 42, "Example Series", 2024, "watching", 2, 5, 62, "Drama", 3),
        ]
        with patch.object(
            v3_handlers.asyncio, "to_thread",
            new=AsyncMock(return_value=(rows, 1)),
        ):
            await v3_handlers._show_library(message, 7, "series", 0, 0)

        rendered = message.edit_text.await_args.args[0]
        self.assertNotIn("episodes watched", rendered)
        self.assertNotIn("[ID:", rendered)

        markup = message.edit_text.await_args.kwargs["reply_markup"]
        buttons = [button for row in markup.inline_keyboard for button in row]
        labels = [button.text for button in buttons]
        callbacks = [button.callback_data for button in buttons]
        self.assertFalse(any("Move" in label for label in labels))
        self.assertIn("▶️ Example Series (2024)", labels)
        self.assertIn("v3item:42:series:0:0", callbacks)
        self.assertNotIn("📚 View Seasons", labels)
        self.assertNotIn("🗑 Remove", labels)

    async def test_selecting_series_title_opens_management_actions(self):
        message = type("Message", (), {"edit_text": AsyncMock()})()
        show = (42, 3, "tmdb", "series", 7001, "Example Series", 2024, None, "watching", 62)
        with patch.object(
            v3_handlers.asyncio, "to_thread", new=AsyncMock(return_value=show)
        ):
            await v3_handlers._show_tracked_show_actions(message, 7, 42, "series", 3, 5)
        self.assertIn("Example Series", message.edit_text.await_args.args[0])
        callbacks = [
            button.callback_data
            for row in message.edit_text.await_args.kwargs["reply_markup"].inline_keyboard
            for button in row
        ]
        self.assertIn("v3ep:42:series:3:5", callbacks)
        self.assertIn("v3sm:42:series:3:5", callbacks)
        self.assertIn("v3rm:42:series:3:5", callbacks)
        self.assertIn("v3move:42:series:3:5", callbacks)
        self.assertIn("lib:series:3:5", callbacks)

    async def test_series_and_anime_remove_confirmation_is_category_specific(self):
        show = (42, 3, "tmdb", "series", 7001, "Example Series", 2024, None, "watching", 62)
        for category, title in (("series", "Example Series"), ("anime", "Example Anime")):
            with self.subTest(category=category):
                query = type("CallbackQuery", (), {
                    "data": f"v3rm:42:{category}:3:0",
                    "from_user": type("User", (), {"id": 7})(),
                    "answer": AsyncMock(),
                    "edit_message_text": AsyncMock(),
                })()
                update = type("Update", (), {"callback_query": query})()
                context = type("Context", (), {})()
                category_show = (*show[:3], category, *show[4:5], title, *show[6:])
                with patch.object(
                    v3_handlers.asyncio, "to_thread",
                    new=AsyncMock(side_effect=[category_show, (3, "Drama")]),
                ):
                    await v3_handlers.v3_callback_router(update, context)
                rendered = query.edit_message_text.await_args.args[0]
                self.assertIn(f"Remove {category.title()}?", rendered)
                self.assertIn(f"remove {title} from Drama", rendered)
                markup = query.edit_message_text.await_args.kwargs["reply_markup"]
                buttons = [button for row in markup.inline_keyboard for button in row]
                self.assertIn("🗑️ Yes, Remove", [button.text for button in buttons])
                self.assertIn("❌ Cancel", [button.text for button in buttons])
                self.assertIn(f"lib:{category}:3:0", [button.callback_data for button in buttons])

    async def test_confirmed_series_removal_shows_success_only_after_delete(self):
        show = (42, 3, "tmdb", "series", 7001, "Example Series", 2024, None, "watching", 62)
        query = type("CallbackQuery", (), {
            "data": "v3rmc:42:series:3:3:0",
            "from_user": type("User", (), {"id": 7})(),
            "answer": AsyncMock(),
            "edit_message_text": AsyncMock(),
        })()
        update = type("Update", (), {"callback_query": query})()
        context = type("Context", (), {})()
        with patch.object(
            v3_handlers.asyncio, "to_thread",
            new=AsyncMock(side_effect=[show, (3, "Drama"), True]),
        ) as run_in_thread:
            await v3_handlers.v3_callback_router(update, context)
        rendered = query.edit_message_text.await_args.args[0]
        self.assertIn("Series Removed Successfully", rendered)
        self.assertIn("Example Series has been removed from Drama", rendered)
        callbacks = [
            button.callback_data
            for row in query.edit_message_text.await_args.kwargs["reply_markup"].inline_keyboard
            for button in row
        ]
        self.assertIn("lib:series:3:0", callbacks)
        self.assertIn("hm:home", callbacks)
        self.assertIs(run_in_thread.await_args_list[2].args[0], v3_handlers.remove_tracked_show)
        self.assertEqual(run_in_thread.await_args_list[2].args[1:], (7, 42))

    async def test_remove_confirmation_rejects_item_moved_to_another_group(self):
        moved_show = (42, 5, "tmdb", "series", 7001, "Example Series", 2024, None, "watching", 62)
        query = type("CallbackQuery", (), {
            "data": "v3rmc:42:series:3:3:0",
            "from_user": type("User", (), {"id": 7})(),
            "answer": AsyncMock(),
            "edit_message_text": AsyncMock(),
        })()
        update = type("Update", (), {"callback_query": query})()
        context = type("Context", (), {})()
        with patch.object(
            v3_handlers.asyncio, "to_thread",
            new=AsyncMock(return_value=moved_show),
        ) as run_in_thread:
            await v3_handlers.v3_callback_router(update, context)
        self.assertIn("Nothing was removed", query.edit_message_text.await_args.args[0])
        self.assertEqual(run_in_thread.await_count, 1)

    async def test_library_rows_do_not_offer_episode_level_controls(self):
        message = type("Message", (), {"edit_text": AsyncMock()})()
        rows = [
            ("anime", 43, "Example Anime", 2025, "plan_to_watch", 0, 1, 24, "Anime", 4),
        ]
        with patch.object(
            v3_handlers.asyncio, "to_thread",
            new=AsyncMock(return_value=(rows, 1)),
        ):
            await v3_handlers._show_library(message, 7, "anime", 0, 0)
        rendered = message.edit_text.await_args.args[0]
        self.assertNotIn("Anime progress is tracked as one season.", rendered)
        labels = [
            button.text
            for row in message.edit_text.await_args.kwargs["reply_markup"].inline_keyboard
            for button in row
        ]
        self.assertIn("📌 Example Anime (2025)", labels)
        self.assertNotIn("📖 Episodes", labels)


    async def test_anime_with_unknown_episode_total_still_uses_one_tracking_season(self):
        message = type("Message", (), {"edit_text": AsyncMock()})()
        row = ("anime", 43, "ONE PIECE", 1999, "plan_to_watch", 0, None, None, "Anime", 4)
        saved = (43, 7, "anilist", "anime", 42, "ONE PIECE", 1999, None, "plan_to_watch", None)
        with (
            patch.object(
                v3_handlers.asyncio, "to_thread",
                new=AsyncMock(side_effect=[([row], 1), saved]),
            ) as to_thread,
            patch.object(v3_handlers, "get_anime_details", new=AsyncMock(return_value=None)),
        ):
            await v3_handlers._show_library(message, 7, "anime", 0, 0)
        labels = [
            button.text
            for row in message.edit_text.await_args.kwargs["reply_markup"].inline_keyboard
            for button in row
        ]
        self.assertIn("📌 ONE PIECE (1999)", labels)
        self.assertIn("🏠 Home", labels)
        rendered = message.edit_text.await_args.args[0]
        self.assertIn("ONE PIECE\n1999 · ? · ? seasons · ? episodes", rendered)
        self.assertNotIn("S = seasons · E = episodes.", rendered)
        self.assertEqual(to_thread.await_count, 2)

    async def test_anime_library_shows_approximate_aired_count_without_saving_as_final_total(self):
        message = type("Message", (), {"edit_text": AsyncMock()})()
        row = ("anime", 43, "ONE PIECE", 1999, "plan_to_watch", 0, 1, None, "Anime", 4)
        saved = (43, 7, "anilist", "anime", 42, "ONE PIECE", 1999, None, "plan_to_watch", 1)
        with (
            patch.object(
                v3_handlers.asyncio, "to_thread",
                new=AsyncMock(side_effect=[([row], 1), saved]),
            ) as to_thread,
            patch.object(
                v3_handlers, "get_anime_details",
                new=AsyncMock(return_value={"episodes": None, "aired_episodes": 1180}),
            ),
        ):
            await v3_handlers._show_library(message, 7, "anime", 0, 0)

        labels = [
            button.text
            for row in message.edit_text.await_args.kwargs["reply_markup"].inline_keyboard
            for button in row
        ]
        self.assertIn("📌 ONE PIECE (1999)", labels)
        self.assertIn("ONE PIECE\n1999 · ? · ? seasons · ~1,180 episodes", message.edit_text.await_args.args[0])
        self.assertEqual(to_thread.await_count, 2)


    async def test_series_with_missing_season_total_is_hydrated_from_tmdb(self):
        message = type("Message", (), {"edit_text": AsyncMock()})()
        row = ("series", 42, "Breaking Bad", 2008, "completed", 0, None, 62, "Drama", 3)
        saved = (42, 3, "tmdb", "series", 1396, "Breaking Bad", 2008, None, "completed", 62)
        with (
            patch.object(
                v3_handlers.asyncio, "to_thread",
                new=AsyncMock(side_effect=[([row], 1), saved, True]),
            ) as to_thread,
            patch.object(
                v3_handlers, "get_series_details",
                new=AsyncMock(return_value={"number_of_seasons": 5, "number_of_episodes": 62}),
            ),
        ):
            await v3_handlers._show_library(message, 7, "series", 0, 0)
        labels = [
            button.text
            for row in message.edit_text.await_args.kwargs["reply_markup"].inline_keyboard
            for button in row
        ]
        self.assertIn("✅ Breaking Bad (2008)", labels)
        self.assertEqual(to_thread.await_args_list[2].args[1:], (7, 42, 5, 62))


    async def test_anime_season_page_refreshes_missing_count_with_aired_fallback(self):
        message = type("Message", (), {"edit_text": AsyncMock()})()
        saved_show = (None, None, "anime", None, None, "One Piece")
        with (
            patch.object(v3_handlers, "_get_owned_show", new=AsyncMock(
                return_value=("anilist", 21, "anime", None)
            )),
            patch.object(v3_handlers.asyncio, "to_thread", new=AsyncMock(
                side_effect=[saved_show, None, []]
            )) as run_in_thread,
            patch.object(v3_handlers, "get_anime_details", new=AsyncMock(
                return_value={"aired_episodes": 1155}
            )) as get_details,
        ):
            await v3_handlers._show_season_page(message, 7, 99)

        get_details.assert_awaited_once_with(21, session=None)
        text = message.edit_text.await_args.args[0]
        labels = [
            button.text
            for row in message.edit_text.await_args.kwargs["reply_markup"].inline_keyboard
            for button in row
        ]
        self.assertIn("Season progress: 0/1 watched", text)
        self.assertTrue(any("Season 1 · ~1155 eps" in label for label in labels))
        self.assertIsNone(run_in_thread.await_args_list[1].args[4])

    async def test_anime_season_page_does_not_replace_known_total_with_aired_count(self):
        message = type("Message", (), {"edit_text": AsyncMock()})()
        saved_show = (None, None, "anime", 12, None, "One Piece")
        with (
            patch.object(v3_handlers, "_get_owned_show", new=AsyncMock(
                return_value=("anilist", 21, "anime", 12)
            )),
            patch.object(v3_handlers.asyncio, "to_thread", new=AsyncMock(
                side_effect=[saved_show, None, []]
            )) as run_in_thread,
            patch.object(v3_handlers, "get_anime_details", new=AsyncMock()) as get_details,
        ):
            await v3_handlers._show_season_page(message, 7, 99)

        get_details.assert_not_awaited()
        labels = [
            button.text
            for row in message.edit_text.await_args.kwargs["reply_markup"].inline_keyboard
            for button in row
        ]
        self.assertTrue(any("Season 1 · 12 eps" in label for label in labels))
        self.assertEqual(run_in_thread.await_args_list[1].args[4], 12)



    async def test_anime_search_results_hide_provider_details_and_use_plain_episode_labels(self):
        message = type("Message", (), {"edit_text": AsyncMock()})()
        context = type("Context", (), {
            "application": type("Application", (), {
                "bot_data": {"tmdb_session": None},
            })(),
        })()
        state = {
            "content_type": "anime",
            "query": "one piece",
            "results": [
                {
                    "title": {"romaji": "One Piece"},
                    "startDate": {"year": 1999},
                    "episodes": None,
                    "aired_episodes": 1155,
                    "episode_source_url": "https://simkl.com/anime/38636/one-piece",
                },
                {
                    "title": {"romaji": "Example Anime"},
                    "startDate": {"year": 2024},
                    "episodes": 12,
                },
                {
                    "title": {"romaji": "Unknown Anime"},
                    "startDate": {},
                },
            ],
        }
        await v3_handlers._render_search_results(
            message, context, state, "token", 0, enrich=False
        )
        rendered = message.edit_text.await_args.args[0]
        self.assertIn("Choose the correct title:", rendered)
        self.assertNotIn("AniList", rendered)
        self.assertNotIn("Simkl", rendered)
        self.assertNotIn("Tenrai", rendered)
        self.assertNotIn("1S*", rendered)
        self.assertNotIn("https://", rendered)
        labels = [
            button.text
            for row in message.edit_text.await_args.kwargs["reply_markup"].inline_keyboard
            for button in row
        ]
        self.assertIn("One Piece (1999) · ~1155 episodes", labels)
        self.assertIn("Example Anime (2024) · 12 episodes", labels)
        self.assertIn("Unknown Anime · episode count unavailable", labels)

    async def test_series_management_screen_shows_totals_and_short_description(self):
        message = type("Message", (), {"edit_text": AsyncMock()})()
        show = (42, 3, "tmdb", "series", 71728, "Young Sheldon", 2017, None, "watching", 141)
        overview = "A brilliant young boy navigates family life and high school in East Texas. " * 6
        with (
            patch.object(v3_handlers.asyncio, "to_thread", new=AsyncMock(return_value=show)),
            patch.object(
                v3_handlers, "get_series_details",
                new=AsyncMock(return_value={
                    "number_of_seasons": 7,
                    "number_of_episodes": 141,
                    "overview": overview,
                }),
            ) as get_details,
        ):
            await v3_handlers._show_tracked_show_actions(message, 7, 42, "series", 3, 5, session="sess")

        get_details.assert_awaited_once_with(71728, "sess")
        text = message.edit_text.await_args.args[0]
        self.assertIn("📺 Young Sheldon\nSeasons: 7 · Episodes: 141\n\n", text)
        desc = text.split("\n\n", 2)[1]
        self.assertLessEqual(len(desc), 200)
        self.assertTrue(desc.endswith("..."))
        callbacks = [
            b.callback_data
            for row in message.edit_text.await_args.kwargs["reply_markup"].inline_keyboard
            for b in row
        ]
        self.assertEqual(
            callbacks,
            ["v3ep:42:series:3:5", "v3sm:42:series:3:5", "v3rm:42:series:3:5", "v3move:42:series:3:5", "lib:series:3:5"],
        )

    async def test_anime_management_screen_uses_question_mark_for_seasons_and_strips_html(self):
        message = type("Message", (), {"edit_text": AsyncMock()})()
        show = (43, 4, "anilist", "anime", 21, "One Piece", 1999, None, "watching", None)
        with (
            patch.object(v3_handlers.asyncio, "to_thread", new=AsyncMock(return_value=show)),
            patch.object(
                v3_handlers, "get_anime_details",
                new=AsyncMock(return_value={
                    "episodes": None,
                    "aired_episodes": 1180,
                    "description": "<p>Pirates <i>seek</i> the legendary treasure.</p>",
                }),
            ),
        ):
            await v3_handlers._show_tracked_show_actions(message, 7, 43, "anime", 4, 0)

        text = message.edit_text.await_args.args[0]
        self.assertEqual(
            text,
            "🍥 One Piece\nSeasons: ? · Episodes: ~1,180\n\n"
            "Pirates seek the legendary treasure.\n\n"
            "Manage this anime:",
        )
        self.assertNotIn("Seasons: 1", text)
        self.assertNotIn("<p>", text)

    async def test_anime_management_screen_handles_provider_failure_with_unknowns(self):
        message = type("Message", (), {"edit_text": AsyncMock()})()
        show = (43, 4, "anilist", "anime", 21, "Naruto", 2002, None, "plan_to_watch", None)
        with (
            patch.object(v3_handlers.asyncio, "to_thread", new=AsyncMock(return_value=show)),
            patch.object(
                v3_handlers, "get_anime_details",
                new=AsyncMock(side_effect=TimeoutError("timeout")),
            ),
        ):
            await v3_handlers._show_tracked_show_actions(message, 7, 43, "anime", 4, 0)

        text = message.edit_text.await_args.args[0]
        self.assertEqual(
            text,
            "🍥 Naruto\nSeasons: ? · Episodes: ?\n\n"
            "No description available.\n\n"
            "Manage this anime:",
        )
        callbacks = [
            b.callback_data
            for row in message.edit_text.await_args.kwargs["reply_markup"].inline_keyboard
            for b in row
        ]
        self.assertIn("lib:anime:4:0", callbacks)

    async def test_anime_management_screen_reuses_watchlist_metadata_cache(self):
        message = type("Message", (), {"edit_text": AsyncMock()})()
        row = ("anime", 43, "One Piece", 1999, "watching", 0, 1, None, "Anime", 4)
        saved = (43, 4, "anilist", "anime", 21, "One Piece", 1999, None, "watching", None)
        with (
            patch.object(
                v3_handlers.asyncio, "to_thread",
                new=AsyncMock(side_effect=[([row], 1), saved, saved]),
            ),
            patch.object(
                v3_handlers, "get_anime_details",
                new=AsyncMock(return_value={
                    "status": "RELEASING",
                    "episodes": None,
                    "aired_episodes": 1180,
                    "description": "<b>Luffy</b> sets sail.",
                }),
            ) as get_details,
        ):
            await v3_handlers._show_library(message, 7, "anime", 0, 0)
            await v3_handlers._show_tracked_show_actions(message, 7, 43, "anime", 4, 0)

        get_details.assert_awaited_once_with(21, session=None)
        self.assertIn(
            "Seasons: ? · Episodes: ~1,180\n\nLuffy sets sail.",
            message.edit_text.await_args.args[0],
        )

    async def test_series_and_anime_watchlist_use_full_width_single_line_title_buttons(self):
        for content_type, rows in (
            (
                "series",
                [
                    ("series", 1, "Young Sheldon", 2017, "watching", 2, 7, 141, "Comedy", 3),
                    ("series", 2, "Breaking Bad", 2008, "completed", 5, 5, 62, "Comedy", 3),
                    ("series", 3, "A Very Long Series\nTitle " * 4, 2024, "plan_to_watch", 0, 1, 10, "Comedy", 3),
                ],
            ),
            (
                "anime",
                [
                    ("anime", 11, "One Piece", 1999, "watching", 0, 1, 1184, "Shonen", 4),
                    ("anime", 12, "Naruto", 2002, "completed", 1, 1, 220, "Shonen", 4),
                    ("anime", 13, "An Extremely Long Anime\nTitle " * 4, 2025, "on_hold", 0, 1, 24, "Shonen", 4),
                ],
            ),
        ):
            with self.subTest(content_type=content_type):
                message = type("Message", (), {"edit_text": AsyncMock()})()
                group_id = 3 if content_type == "series" else 4
                with patch.object(
                    v3_handlers.asyncio, "to_thread",
                    new=AsyncMock(side_effect=[(rows, 8), (group_id, "Test Group")]),
                ):
                    await v3_handlers._show_library(message, 7, content_type, group_id, 0)

                kb = message.edit_text.await_args.kwargs["reply_markup"].inline_keyboard
                title_rows = kb[:3]
                self.assertEqual([len(r) for r in title_rows], [1, 1, 1])
                for idx, row in enumerate(title_rows):
                    btn = row[0]
                    self.assertNotIn("\n", btn.text)
                    self.assertLessEqual(len(btn.text), 60)
                    self.assertEqual(btn.callback_data, f"v3item:{rows[idx][1]}:{content_type}:{group_id}:0")
                self.assertTrue(title_rows[2][0].text.endswith(f"({rows[2][3]})"))
                # Pagination and navigation rows remain intact.
                self.assertEqual([b.callback_data for b in kb[3]], [f"lib:{content_type}:{group_id}:5"])
                self.assertEqual([b.callback_data for b in kb[4]], [f"v3groups:{content_type}", "hm:mylists"])
                self.assertEqual([b.callback_data for b in kb[5]], ["hm:home"])

    async def test_format_library_metadata_handles_missing_approximate_and_verified_values(self):
        self.assertEqual(
            v3_handlers._format_library_metadata(1999, "Ongoing", 1, None, 1180),
            "1999 · Ongoing · 1 season · ~1,180 episodes",
        )
        self.assertEqual(
            v3_handlers._format_library_metadata(2008, "Completed", 5, 62, None),
            "2008 · Completed · 5 seasons · 62 episodes",
        )
        self.assertEqual(
            v3_handlers._format_library_metadata(2025, "Completed", 1, 12, 10),
            "2025 · Completed · 1 season · 12 episodes",
        )
        self.assertEqual(
            v3_handlers._format_library_metadata(2024, "Completed", 1, 1, None),
            "2024 · Completed · 1 season · 1 episode",
        )
        self.assertEqual(
            v3_handlers._format_library_metadata(None, None, None, None, None),
            "? · ? · ? seasons · ? episodes",
        )
        self.assertEqual(
            v3_handlers._format_library_metadata(0, "HIATUS", 0, 0, False),
            "? · ? · ? seasons · ? episodes",
        )

    async def test_anime_watchlist_renders_ongoing_metadata_and_caches_repeated_opens(self):
        message = type("Message", (), {"edit_text": AsyncMock()})()
        row = ("anime", 43, "One Piece", 1999, "watching", 0, 1, None, "Anime", 4)
        saved = (43, 4, "anilist", "anime", 21, "One Piece", 1999, None, "watching", None)
        with (
            patch.object(
                v3_handlers.asyncio, "to_thread",
                new=AsyncMock(side_effect=[([row], 1), saved, ([row], 1)]),
            ) as to_thread,
            patch.object(
                v3_handlers, "get_anime_details",
                new=AsyncMock(return_value={
                    "status": "RELEASING",
                    "episodes": None,
                    "aired_episodes": 1180,
                }),
            ) as get_details,
        ):
            await v3_handlers._show_library(message, 7, "anime", 0, 0)
            await v3_handlers._show_library(message, 7, "anime", 0, 0)

        get_details.assert_awaited_once_with(21, session=None)
        self.assertEqual(to_thread.await_count, 3)
        rendered = message.edit_text.await_args.args[0]
        self.assertIn("One Piece\n1999 · Ongoing · ? seasons · ~1,180 episodes", rendered)
        self.assertNotIn("AniList", rendered)
        self.assertNotIn("Simkl", rendered)
        self.assertNotIn("Tenrai", rendered)

    async def test_series_watchlist_renders_metadata_and_skips_duplicate_calls_when_complete(self):
        message = type("Message", (), {"edit_text": AsyncMock()})()
        row = ("series", 42, "Breaking Bad", 2008, "completed", 5, 5, 62, "Drama", 3)
        v3_handlers._remember_show_provider_key(7, 42, "tmdb", 1396)
        v3_handlers._store_provider_metadata("tmdb", 1396, {
            "status": "Ended",
            "number_of_seasons": 5,
            "number_of_episodes": 62,
        })
        with (
            patch.object(
                v3_handlers.asyncio, "to_thread",
                new=AsyncMock(return_value=([row], 1)),
            ) as to_thread,
            patch.object(v3_handlers, "get_series_details", new=AsyncMock()) as get_details,
        ):
            await v3_handlers._show_library(message, 7, "series", 0, 0)

        to_thread.assert_awaited_once()
        get_details.assert_not_awaited()
        rendered = message.edit_text.await_args.args[0]
        self.assertIn("Breaking Bad\n2008 · Completed · 5 seasons · 62 episodes", rendered)

    async def test_series_watchlist_pagination_keeps_metadata_and_unknown_values(self):
        message = type("Message", (), {"edit_text": AsyncMock()})()
        rows = [
            ("series", 51, "Unknown Show", None, "plan_to_watch", 0, None, None, "Drama", 3),
            ("series", 52, "Known Show", 2022, "watching", 1, 2, 16, "Drama", 3),
        ]
        saved = (51, 3, "tmdb", "series", 9001, "Unknown Show", None, None, "plan_to_watch", None)
        with (
            patch.object(
                v3_handlers.asyncio, "to_thread",
                new=AsyncMock(side_effect=[(rows, 7), saved]),
            ),
            patch.object(
                v3_handlers, "get_series_details",
                new=AsyncMock(return_value={"status": "Canceled"}),
            ),
        ):
            await v3_handlers._show_library(message, 7, "series", 0, 0)

        rendered = message.edit_text.await_args.args[0]
        self.assertIn("Page 1/2", rendered)
        self.assertIn("Unknown Show\n? · ? · ? seasons · ? episodes", rendered)
        self.assertIn("Known Show\n2022 · ? · 2 seasons · 16 episodes", rendered)
        callbacks = [
            b.callback_data
            for row in message.edit_text.await_args.kwargs["reply_markup"].inline_keyboard
            for b in row
        ]
        self.assertIn("lib:series:0:5", callbacks)

    async def test_series_watchlist_does_not_rehammer_failed_provider_during_cooldown(self):
        message = type("Message", (), {"edit_text": AsyncMock()})()
        row = ("series", 61, "Slow Show", 2023, "watching", 0, None, None, "Drama", 3)
        saved = (61, 3, "tmdb", "series", 6100, "Slow Show", 2023, None, "watching", None)
        with (
            patch.object(
                v3_handlers.asyncio, "to_thread",
                new=AsyncMock(side_effect=[([row], 1), saved, ([row], 1)]),
            ),
            patch.object(
                v3_handlers, "get_series_details",
                new=AsyncMock(side_effect=TimeoutError("timeout")),
            ) as get_details,
        ):
            await v3_handlers._show_library(message, 7, "series", 0, 0)
            await v3_handlers._show_library(message, 7, "series", 0, 0)

        get_details.assert_awaited_once_with(6100, None)
        self.assertIn("Slow Show\n2023 · ? · ? seasons · ? episodes", message.edit_text.await_args.args[0])

    async def test_series_season_toggle_reuses_cached_seasons_and_skips_totals_sync(self):
        details = {
            "name": "Example Series",
            "status": "Returning Series",
            "number_of_seasons": 2,
            "number_of_episodes": 20,
            "seasons": [
                {"season_number": 1, "episode_count": 10, "name": "Season 1"},
                {"season_number": 2, "episode_count": 10, "name": "Season 2"},
            ],
        }
        msg = type("Message", (), {"message_id": 10, "edit_text": AsyncMock()})()
        context = type("Context", (), {
            "application": type("Application", (), {"bot_data": {"tmdb_session": None}})(),
        })()
        ep_query = type("CallbackQuery", (), {
            "data": "v3ep:99:series:3:0",
            "from_user": type("User", (), {"id": 7})(),
            "message": msg,
            "answer": AsyncMock(),
            "edit_message_text": AsyncMock(),
        })()
        toggle_query = type("CallbackQuery", (), {
            "data": "v3toggle:99:1:0:series:3:0:1",
            "from_user": type("User", (), {"id": 7})(),
            "message": msg,
            "answer": AsyncMock(),
            "edit_message_text": AsyncMock(),
        })()
        to_thread_calls = []

        async def fake_to_thread(fn, *args):
            to_thread_calls.append(fn)
            if fn is v3_handlers.update_tracked_show_totals:
                return True
            if fn is v3_handlers.set_season_watched:
                return True
            if fn is v3_handlers.list_watched_seasons:
                return [1]
            return []

        with (
            patch.object(v3_handlers, "_get_owned_show", new=AsyncMock(return_value=("tmdb", 42, "series", 20))),
            patch.object(v3_handlers, "get_series_details", new=AsyncMock(return_value=details)) as get_details,
            patch.object(v3_handlers.asyncio, "to_thread", new=AsyncMock(side_effect=fake_to_thread)),
        ):
            await v3_handlers.v3_callback_router(type("Update", (), {"callback_query": ep_query})(), context)
            await v3_handlers.v3_callback_router(type("Update", (), {"callback_query": toggle_query})(), context)

        get_details.assert_awaited_once_with(42, None)
        self.assertEqual(to_thread_calls.count(v3_handlers.update_tracked_show_totals), 1)
        self.assertIn(v3_handlers.set_season_watched, to_thread_calls)
        labels = [
            b.text
            for row in msg.edit_text.await_args.kwargs["reply_markup"].inline_keyboard
            for b in row
        ]
        self.assertIn("✅ Season 1 · 10 eps", labels)
        self.assertIn("⬜ Season 2 · 10 eps", labels)

    async def test_series_season_provider_failure_shows_error_with_back_button(self):
        msg = type("Message", (), {"edit_text": AsyncMock()})()
        with (
            patch.object(v3_handlers, "_get_owned_show", new=AsyncMock(return_value=("tmdb", 500, "series", 10))),
            patch.object(v3_handlers, "get_series_details", new=AsyncMock(side_effect=TimeoutError("timeout"))),
        ):
            await v3_handlers._show_season_page(msg, 7, 50, 0, "series", 3, 5)

        self.assertIn("temporarily unavailable", msg.edit_text.await_args.args[0])
        callbacks = [
            b.callback_data
            for row in msg.edit_text.await_args.kwargs["reply_markup"].inline_keyboard
            for b in row
        ]
        self.assertEqual(callbacks, ["lib:series:3:5"])

    async def test_overlapping_callback_taps_are_deduplicated(self):
        import asyncio

        started = asyncio.Event()
        release = asyncio.Event()
        msg = type("Message", (), {"message_id": 55, "edit_text": AsyncMock()})()
        context = type("Context", (), {
            "application": type("Application", (), {"bot_data": {"tmdb_session": None}})(),
        })()
        q1 = type("CallbackQuery", (), {
            "data": "v3toggle:99:1:0:anime:4:0:1",
            "from_user": type("User", (), {"id": 7})(),
            "message": msg,
            "answer": AsyncMock(),
            "edit_message_text": AsyncMock(),
        })()
        q2 = type("CallbackQuery", (), {
            "data": "v3toggle:99:1:0:anime:4:0:1",
            "from_user": type("User", (), {"id": 7})(),
            "message": msg,
            "answer": AsyncMock(),
            "edit_message_text": AsyncMock(),
        })()
        set_calls = 0

        async def slow_to_thread(fn, *args):
            nonlocal set_calls
            if fn is v3_handlers.set_season_watched:
                set_calls += 1
                started.set()
                await release.wait()
                return True
            if fn is v3_handlers.get_tracked_show:
                return (99, 4, "anilist", "anime", 21, "One Piece", 1999, None, "watching", 12)
            if fn is v3_handlers.list_watched_seasons:
                return [1]
            return True

        with (
            patch.object(v3_handlers, "_get_owned_show", new=AsyncMock(return_value=("anilist", 21, "anime", 12))),
            patch.object(v3_handlers.asyncio, "to_thread", new=AsyncMock(side_effect=slow_to_thread)),
        ):
            t1 = asyncio.create_task(v3_handlers.v3_callback_router(type("Update", (), {"callback_query": q1})(), context))
            await started.wait()
            await v3_handlers.v3_callback_router(type("Update", (), {"callback_query": q2})(), context)
            release.set()
            await t1

        self.assertEqual(set_calls, 1)
        q1.answer.assert_awaited_once()
        q2.answer.assert_awaited_once()
        self.assertEqual(v3_handlers._inflight_callbacks, set())

    async def test_expired_query_ack_and_not_modified_error_are_handled_gracefully(self):
        from telegram.error import BadRequest, TelegramError

        msg = type("Message", (), {
            "message_id": 77,
            "edit_text": AsyncMock(side_effect=BadRequest("Message is not modified")),
        })()
        query = type("CallbackQuery", (), {
            "data": "lib:anime:0:0",
            "from_user": type("User", (), {"id": 7})(),
            "message": msg,
            "answer": AsyncMock(side_effect=TelegramError("Query is too old")),
            "edit_message_text": AsyncMock(),
        })()
        context = type("Context", (), {
            "application": type("Application", (), {"bot_data": {"tmdb_session": None}})(),
        })()
        with patch.object(v3_handlers.asyncio, "to_thread", new=AsyncMock(return_value=([], 0))):
            await v3_handlers.v3_callback_router(type("Update", (), {"callback_query": query})(), context)

        query.answer.assert_awaited_once()
        msg.edit_text.assert_awaited_once()
        self.assertEqual(v3_handlers._inflight_callbacks, set())

    async def test_database_failure_reports_error_and_releases_callback_guard(self):
        msg = type("Message", (), {"message_id": 88, "edit_text": AsyncMock()})()
        query = type("CallbackQuery", (), {
            "data": "v3toggle:99:1:0:anime:4:0:1",
            "from_user": type("User", (), {"id": 7})(),
            "message": msg,
            "answer": AsyncMock(),
            "edit_message_text": AsyncMock(),
        })()
        context = type("Context", (), {
            "application": type("Application", (), {"bot_data": {"tmdb_session": None}})(),
        })()
        with patch.object(
            v3_handlers.asyncio, "to_thread",
            new=AsyncMock(side_effect=RuntimeError("database unavailable")),
        ):
            await v3_handlers.v3_callback_router(type("Update", (), {"callback_query": query})(), context)

        rendered = query.edit_message_text.await_args.args[0]
        self.assertIn("Something went wrong", rendered)
        self.assertNotIn("Season progress", rendered)
        callbacks = [
            b.callback_data
            for row in query.edit_message_text.await_args.kwargs["reply_markup"].inline_keyboard
            for b in row
        ]
        self.assertEqual(callbacks, ["hm:home"])
        self.assertEqual(v3_handlers._inflight_callbacks, set())

    async def test_show_library_edits_caption_on_photo_message(self):
        photo_msg = type("Message", (), {
            "photo": [object()],
            "edit_caption": AsyncMock(),
            "edit_text": AsyncMock(),
        })()
        row = ("anime", 43, "One Piece", 1999, "watching", 0, 1, 1184, "Anime", 4)
        with patch.object(
            v3_handlers.asyncio, "to_thread",
            new=AsyncMock(return_value=([row], 1)),
        ):
            await v3_handlers._show_library(photo_msg, 7, "anime", 0, 0)

        photo_msg.edit_caption.assert_awaited_once()
        photo_msg.edit_text.assert_not_awaited()
        self.assertIn("1999 · ? · ? seasons · 1,184 episodes", photo_msg.edit_caption.await_args.kwargs["caption"])

    async def test_anime_episode_hydration_never_persists_synthetic_season_count(self):
        message = type("Message", (), {"edit_text": AsyncMock()})()
        row = ("anime", 43, "Cowboy Bebop", 1998, "completed", 0, None, None, "Anime", 4)
        saved = (43, 4, "anilist", "anime", 1, "Cowboy Bebop", 1998, None, "completed", None)
        with (
            patch.object(
                v3_handlers.asyncio, "to_thread",
                new=AsyncMock(side_effect=[([row], 1), saved, True]),
            ) as to_thread,
            patch.object(
                v3_handlers, "get_anime_details",
                new=AsyncMock(return_value={"status": "FINISHED", "episodes": 26}),
            ),
        ):
            await v3_handlers._show_library(message, 7, "anime", 0, 0)

        self.assertEqual(to_thread.await_count, 3)
        self.assertIs(to_thread.await_args_list[2].args[0], v3_handlers.update_tracked_show_totals)
        self.assertEqual(to_thread.await_args_list[2].args[1:], (7, 43, None, 26))
        self.assertIn("Cowboy Bebop\n1998 · Completed · ? seasons · 26 episodes", message.edit_text.await_args.args[0])


if __name__ == "__main__":
    unittest.main()
