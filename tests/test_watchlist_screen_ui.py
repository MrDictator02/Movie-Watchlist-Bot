from __future__ import annotations

import unittest
from unittest.mock import AsyncMock, patch

import bot


class MovieWatchlistScreenTests(unittest.IsolatedAsyncioTestCase):
    async def test_movie_list_uses_selectable_rows_and_one_button_per_title(self):
        message = type("Message", (), {"edit_text": AsyncMock()})()
        with patch.object(
            bot.asyncio,
            "to_thread",
            new=AsyncMock(return_value=(
                "Tollywood",
                [
                    (101, "New Movie", 2025, False),
                    (102, "Old Movie", 2020, True),
                ],
                2,
            )),
        ):
            await bot._show_watchlist(message, 7, 12, edit=True)

        text = message.edit_text.await_args.args[0]
        self.assertIn("🎬 MOVIES", text)
        self.assertIn("2 movies · Tollywood · Page 1/1", text)
        self.assertIn("Page 1/1", text)
        self.assertNotIn("Select a movie to manage it:", text)
        self.assertNotIn("New Movie (2025) — 🍿 Unwatched", text)
        markup = message.edit_text.await_args.kwargs["reply_markup"]
        rows = markup.inline_keyboard
        movie_buttons = [
            row[0] for row in rows
            if row and row[0].callback_data.startswith("wi:")
        ]
        self.assertEqual(len(movie_buttons), 2)
        self.assertEqual(
            [button.callback_data for button in movie_buttons],
            ["wi:101:12:0", "wi:102:12:0"],
        )
        self.assertIn("New Movie (2025) · 🍿 Unwatched", movie_buttons[0].text)
        self.assertIn("Old Movie (2020) · ✅ Watched", movie_buttons[1].text)
        self.assertFalse(any(
            button.callback_data.startswith(("wt:", "rm:", "mv:"))
            for row in rows for button in row
        ))
        self.assertIn("⬅️ Back to groups", [button.text for row in rows for button in row])

    async def test_favourites_use_compact_selectable_rows_without_duplicate_titles(self):
        message = type("Message", (), {"edit_text": AsyncMock()})()
        with patch.object(
            bot.asyncio, "to_thread",
            new=AsyncMock(return_value=(
                [(101, "Example Movie", 2025), (102, "Another Movie", None)], 2
            )),
        ):
            await bot._show_favourites(message, 7, 0, edit=True)

        rendered = message.edit_text.await_args.args[0]
        self.assertIn("⭐ FAVOURITES", rendered)
        self.assertIn("2 movies · Page 1/1", rendered)
        self.assertIn("Page 1/1", rendered)
        self.assertNotIn("• Example Movie", rendered)
        rows = message.edit_text.await_args.kwargs["reply_markup"].inline_keyboard
        buttons = [button for row in rows for button in row]
        self.assertIn("🎬 Example Movie (2025)", [button.text for button in buttons])
        self.assertIn("mfo:101", [button.callback_data for button in buttons])

    async def test_selected_movie_has_action_screen_and_returns_to_same_page(self):
        message = type("Message", (), {"edit_text": AsyncMock()})()
        with patch.object(
            bot.asyncio,
            "to_thread",
            new=AsyncMock(return_value=(
                "Tollywood",
                [(101, "New Movie", 2025, False)],
                1,
            )),
        ):
            await bot._show_movie_actions(message, 7, 101, 12, 0)

        text = message.edit_text.await_args.args[0]
        self.assertIn("New Movie (2025)", text)
        self.assertIn("Group: Tollywood", text)
        self.assertIn("Status: 🍿 Unwatched", text)
        markup = message.edit_text.await_args.kwargs["reply_markup"]
        rows = markup.inline_keyboard
        self.assertEqual(
            [button.text for button in rows[0]],
            ["✓ Mark Watched", "✕ Remove"],
        )
        self.assertEqual(rows[0][0].callback_data, "wt:101:12:0:1")
        self.assertEqual(rows[0][1].callback_data, "rm:101:12:0")
        self.assertEqual(rows[1][0].callback_data, "mv:101:12:0")
        self.assertEqual(rows[2][0].callback_data, "rn:12:0")

    async def test_movie_watchlist_edits_poster_message_caption(self):
        message = type("Message", (), {
            "photo": [object()],
            "edit_caption": AsyncMock(),
            "edit_text": AsyncMock(),
        })()
        with patch.object(
            bot.asyncio, "to_thread",
            new=AsyncMock(return_value=("Tollywood", [(101, "New Movie", 2025, False)], 1)),
        ):
            await bot._show_watchlist(message, 7, 12, edit=True)
        message.edit_caption.assert_awaited_once()
        message.edit_text.assert_not_awaited()
        self.assertIn("Tollywood", message.edit_caption.await_args.kwargs["caption"])

    async def test_selected_movie_edits_poster_message_caption(self):
        message = type("Message", (), {
            "photo": [object()],
            "edit_caption": AsyncMock(),
            "edit_text": AsyncMock(),
        })()
        with patch.object(
            bot.asyncio, "to_thread",
            new=AsyncMock(return_value=("Tollywood", [(101, "New Movie", 2025, False)], 1)),
        ):
            await bot._show_movie_actions(message, 7, 101, 12, 0)
        message.edit_caption.assert_awaited_once()
        message.edit_text.assert_not_awaited()
        self.assertIn("New Movie", message.edit_caption.await_args.kwargs["caption"])

    async def test_group_menu_pairs_create_and_manage_actions(self):
        message = type("Message", (), {"edit_text": AsyncMock()})()
        with patch.object(
            bot.asyncio, "to_thread",
            new=AsyncMock(return_value=[
                (1, "General", 2), (2, "Sci-Fi", 4), (3, "Comedy", 1),
            ]),
        ):
            await bot._show_group_menu(message, 7, edit=True)

        rows = message.edit_text.await_args.kwargs["reply_markup"].inline_keyboard
        self.assertEqual([button.callback_data for button in rows[0]], ["wg:1:0", "wg:2:0"])
        self.assertEqual([button.callback_data for button in rows[1]], ["wg:3:0"])
        self.assertEqual([button.callback_data for button in rows[2]], ["ng", "mg"])
        self.assertEqual([button.callback_data for button in rows[3]], ["hm:home"])

    def test_add_to_group_pairs_back_to_results_with_home(self):
        rows = bot._add_to_group_keyboard(
            "token", [(1, "General", 2), (2, "Sci-Fi", 4)]
        ).inline_keyboard
        self.assertEqual([button.callback_data for button in rows[-1]], [
            "sback:token", "hm:home",
        ])

    async def test_manage_movie_groups_screen_lists_counts_and_navigation(self):
        message = type("Message", (), {"edit_text": AsyncMock()})()
        with patch.object(
            bot.asyncio, "to_thread",
            new=AsyncMock(return_value=[(1, "General", 2), (2, "Sci-Fi", 4)]),
        ):
            await bot._show_manage_movie_groups(message, 7)
        self.assertIn("MANAGE MOVIE GROUPS", message.edit_text.await_args.args[0])
        rows = message.edit_text.await_args.kwargs["reply_markup"].inline_keyboard
        self.assertEqual([button.callback_data for button in rows[0]], ["mgs:1", "mgs:2"])
        self.assertIn("General · 2 movies", rows[0][0].text)
        self.assertEqual([button.callback_data for button in rows[-1]], ["hm:moviegroups", "hm:home"])

    async def test_general_group_is_protected_from_manage_actions(self):
        message = type("Message", (), {"edit_text": AsyncMock()})()
        with patch.object(
            bot.asyncio, "to_thread",
            new=AsyncMock(return_value=[(1, "General", 2)]),
        ):
            await bot._show_movie_group_actions(message, 7, 1)
        rows = message.edit_text.await_args.kwargs["reply_markup"].inline_keyboard
        callbacks = [button.callback_data for row in rows for button in row]
        self.assertNotIn("mgr:1", callbacks)
        self.assertNotIn("mgd:1", callbacks)
        self.assertNotIn("mgs:1", callbacks)
        self.assertEqual(callbacks, ["mg", "hm:home"])

    async def test_movie_group_actions_offer_rename_and_delete(self):
        message = type("Message", (), {"edit_text": AsyncMock()})()
        with patch.object(
            bot.asyncio, "to_thread",
            new=AsyncMock(return_value=[(2, "Sci-Fi", 4)]),
        ):
            await bot._show_movie_group_actions(message, 7, 2)
        rows = message.edit_text.await_args.kwargs["reply_markup"].inline_keyboard
        callbacks = [button.callback_data for row in rows for button in row]
        self.assertIn("mgr:2", callbacks)
        self.assertIn("mgd:2", callbacks)
        self.assertIn("mg", callbacks)
        self.assertIn("hm:home", callbacks)

    async def test_movie_group_rename_prompt_records_force_reply_message(self):
        message = type("Message", (), {
            "reply_text": AsyncMock(return_value=type("Prompt", (), {"message_id": 99})())
        })()
        query = type("Query", (), {
            "data": "mgr:2",
            "from_user": type("User", (), {"id": 7})(),
            "answer": AsyncMock(),
            "message": message,
        })()
        update = type("Update", (), {"callback_query": query})()
        context = type("Context", (), {
            "user_data": {},
            "application": type("Application", (), {"bot_data": {}})(),
        })()
        with patch.object(
            bot.asyncio, "to_thread",
            new=AsyncMock(return_value=(2, "Sci-Fi")),
        ):
            await bot.callback_router(update, context)
        self.assertEqual(
            context.user_data["pending_movie_group_rename"],
            {"group_id": 2, "prompt_message_id": 99},
        )

    async def test_movie_group_rename_only_accepts_reply_to_its_prompt(self):
        message = type("Message", (), {
            "text": "Science Fiction",
            "reply_to_message": type("Prompt", (), {"message_id": 99})(),
            "reply_text": AsyncMock(),
        })()
        update = type("Update", (), {
            "effective_message": message,
            "effective_user": type("User", (), {"id": 7})(),
        })()
        context = type("Context", (), {
            "user_data": {"pending_movie_group_rename": {
                "group_id": 2, "prompt_message_id": 99,
            }}
        })()
        with patch.object(
            bot.asyncio, "to_thread", new=AsyncMock(return_value="renamed")
        ) as run:
            await bot.movie_group_rename_text(update, context)
        run.assert_awaited_once_with(bot.rename_group, 7, 2, "Science Fiction", "movie")
        self.assertNotIn("pending_movie_group_rename", context.user_data)
        self.assertIn("renamed", message.reply_text.await_args.args[0])

    async def test_empty_group_has_clear_search_instruction(self):
        message = type("Message", (), {"reply_text": AsyncMock()})()
        with patch.object(
            bot.asyncio,
            "to_thread",
            new=AsyncMock(return_value=("General", [], 0)),
        ):
            await bot._show_watchlist(message, 7, 1)

        text = message.reply_text.await_args.args[0]
        self.assertIn("🍿 This Group Is Empty.", text)
        self.assertIn("Use /search", text)
        self.assertIn("🎬 MOVIES", text)
        self.assertIn("0 movies · General · Page 1/1", text)

    async def test_movie_watchlist_uses_full_width_single_line_title_buttons(self):
        message = type("Message", (), {"edit_text": AsyncMock()})()
        movies = [
            (101, "Spider-Man: No Way Home", 2021, True),
            (102, "Avatar: The Way of Water", 2022, False),
            (103, "Interstellar\nExtended Special Edition " * 3, 2014, False),
        ]
        with patch.object(
            bot.asyncio, "to_thread",
            new=AsyncMock(return_value=("Action", movies, 7)),
        ):
            await bot._show_watchlist(message, 7, 12, page=0, edit=True)

        rows = message.edit_text.await_args.kwargs["reply_markup"].inline_keyboard
        title_rows = rows[:3]
        self.assertEqual([len(row) for row in title_rows], [1, 1, 1])
        self.assertIn("Spider-Man: No Way Home (2021) · ✅ Watched", title_rows[0][0].text)
        self.assertIn("Avatar: The Way of Water (2022) · 🍿 Unwatched", title_rows[1][0].text)
        for idx, row in enumerate(title_rows):
            self.assertNotIn("\n", row[0].text)
            self.assertLessEqual(len(row[0].text), 60)
            self.assertEqual(row[0].callback_data, f"wi:{movies[idx][0]}:12:0")
        self.assertTrue(title_rows[2][0].text.endswith("..."))
        self.assertEqual([b.callback_data for b in rows[3]], ["pg:12:1"])
        self.assertEqual([b.callback_data for b in rows[4]], ["gl", "hm:home"])


if __name__ == "__main__":
    unittest.main()
