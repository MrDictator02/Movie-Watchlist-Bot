from __future__ import annotations

import unittest
from unittest.mock import call, AsyncMock, patch

import v3_handlers


class V3SearchSessionTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        v3_handlers._clear_runtime_caches()

    def tearDown(self):
        v3_handlers._clear_runtime_caches()

    async def test_search_keeps_only_eight_recent_sessions(self):
        status = type("Status", (), {"edit_text": AsyncMock()})()
        message = type("Message", (), {
            "reply_text": AsyncMock(return_value=status),
        })()
        update = type("Update", (), {
            "effective_user": type("User", (), {"id": 7})(),
            "effective_message": message,
        })()
        context = type("Context", (), {
            "args": ["Example"],
            "user_data": {
                "v3_search_sessions": {
                    f"old{i}": {"user_id": 7, "content_type": "series"}
                    for i in range(8)
                }
            },
            "application": type("Application", (), {
                "bot_data": {"tmdb_session": None},
            })(),
        })()
        results = [{"id": i, "name": f"Series {i}"} for i in range(9)]

        with (
            patch.object(
                v3_handlers, "search_series",
                new=AsyncMock(return_value={"results": results}),
            ),
            patch.object(
                v3_handlers, "get_series_details",
                new=AsyncMock(side_effect=lambda item_id, session=None: {
                    "number_of_seasons": 3, "number_of_episodes": 24,
                }),
            ),
        ):
            await v3_handlers.series_command(update, context)

        rendered_markup = status.edit_text.await_args.kwargs["reply_markup"]
        search_labels = [
            button.text for row in rendered_markup.inline_keyboard for button in row
        ]
        self.assertTrue(any("Series 0 · 24 episodes" in label for label in search_labels))
        self.assertFalse(any("3S" in label or "24E" in label for label in search_labels))
        self.assertNotIn("S = seasons", status.edit_text.await_args.args[0])

        sessions = context.user_data["v3_search_sessions"]
        self.assertEqual(len(sessions), 8)
        self.assertNotIn("old0", sessions)
        self.assertTrue(any(
            state.get("query") == "Example"
            for state in sessions.values()
        ))


    async def test_overlong_series_and_anime_queries_are_rejected_before_provider_calls(self):
        for content_type, handler, provider in (
            ("series", v3_handlers.series_command, "search_series"),
            ("anime", v3_handlers.anime_command, "search_anime"),
        ):
            with self.subTest(content_type=content_type):
                message = type("Message", (), {"reply_text": AsyncMock()})()
                update = type("Update", (), {
                    "effective_user": type("User", (), {"id": 7})(),
                    "effective_message": message,
                })()
                context = type("Context", (), {
                    "args": ["x" * (v3_handlers.SEARCH_QUERY_MAX_LENGTH + 1)],
                    "user_data": {},
                    "application": type("Application", (), {
                        "bot_data": {"tmdb_session": None},
                    })(),
                })()
                with patch.object(v3_handlers, provider, new=AsyncMock()) as search:
                    await handler(update, context)

                search.assert_not_awaited()
                message.reply_text.assert_awaited_once()
                self.assertIn(
                    str(v3_handlers.SEARCH_QUERY_MAX_LENGTH),
                    message.reply_text.await_args.args[0],
                )
                self.assertNotIn("v3_search_sessions", context.user_data)

    async def test_another_user_cannot_open_or_select_private_search_results(self):
        for callback_data in ("v3results:private1", "v3pick:private1:0"):
            with self.subTest(callback_data=callback_data):
                query = type("CallbackQuery", (), {
                    "data": callback_data,
                    "from_user": type("User", (), {"id": 8})(),
                    "answer": AsyncMock(),
                    "edit_message_text": AsyncMock(),
                })()
                context = type("Context", (), {
                    "user_data": {
                        "v3_search_sessions": {
                            "private1": {
                                "user_id": 7,
                                "content_type": "series",
                                "query": "Private Series",
                                "results": [{"id": 101, "name": "Private Title"}],
                            }
                        }
                    }
                })()
                update = type("Update", (), {"callback_query": query})()

                with patch.object(
                    v3_handlers, "get_series_details", new=AsyncMock()
                ) as get_details:
                    await v3_handlers.v3_callback_router(update, context)

                query.answer.assert_awaited_once()
                rendered = query.edit_message_text.await_args.args[0]
                self.assertIn("expired", rendered.lower())
                self.assertNotIn("Private Title", rendered)
                get_details.assert_not_awaited()


    def test_session_token_retries_when_token_is_already_active(self):
        sessions = {"collisio": {"user_id": 7}}
        with patch.object(
            v3_handlers.secrets,
            "token_urlsafe",
            side_effect=["collision", "unique"],
        ) as token_factory:
            token = v3_handlers._session_token(sessions)

        self.assertEqual(token, "unique")
        self.assertEqual(token_factory.call_count, 2)


    async def test_anime_search_uses_tenrai_fallback_and_keeps_tracking_season_marker(self):
        status = type("Status", (), {"edit_text": AsyncMock()})()
        message = type("Message", (), {"reply_text": AsyncMock(return_value=status)})()
        update = type("Update", (), {
            "effective_user": type("User", (), {"id": 7})(),
            "effective_message": message,
        })()
        context = type("Context", (), {
            "args": ["Example"],
            "user_data": {},
            "application": type("Application", (), {
                "bot_data": {"tmdb_session": None},
            })(),
        })()
        anime = {
            "id": 1, "idMal": 21, "episodes": 24,
            "title": {"english": "Example Anime"}, "startDate": {"year": 2024},
        }
        with (
            patch.object(v3_handlers, "search_anime", new=AsyncMock(return_value={"results": [anime]})),
            patch.object(v3_handlers, "enrich_anime_results", new=AsyncMock(return_value=[anime])) as enrich,
        ):
            await v3_handlers.anime_command(update, context)
        enrich.assert_awaited_once()
        labels = [
            button.text for row in status.edit_text.await_args.kwargs["reply_markup"].inline_keyboard
            for button in row
        ]
        self.assertTrue(any("Example Anime (2024) · 24 episodes" in label for label in labels))
        rendered = status.edit_text.await_args.args[0]
        self.assertNotIn("1S*", rendered)
        self.assertNotIn("AniList", rendered)
        self.assertNotIn("Tenrai", rendered)
        self.assertNotIn("Simkl", rendered)
        self.assertNotIn("Episode source:", rendered)


    async def test_search_results_are_paginated_and_global_selection_indices_work(self):
        status = type("Status", (), {"edit_text": AsyncMock()})()
        message = type("Message", (), {
            "reply_text": AsyncMock(return_value=status),
        })()
        update = type("Update", (), {
            "effective_user": type("User", (), {"id": 7})(),
            "effective_message": message,
        })()
        context = type("Context", (), {
            "args": ["Example"],
            "user_data": {},
            "application": type("Application", (), {
                "bot_data": {"tmdb_session": None},
            })(),
        })()
        results = [
            {"id": i, "name": f"Series {i}", "first_air_date": "2020-01-01"}
            for i in range(12)
        ]

        async def details(item_id, session=None):
            return {
                "id": item_id,
                "name": f"Series {item_id}",
                "first_air_date": "2020-01-01",
                "number_of_seasons": 2,
                "number_of_episodes": 20,
            }

        with (
            patch.object(v3_handlers, "search_series", new=AsyncMock(return_value={"results": results})),
            patch.object(v3_handlers, "get_series_details", new=AsyncMock(side_effect=details)),
        ):
            await v3_handlers.series_command(update, context)

        sessions = context.user_data["v3_search_sessions"]
        token, state = next(iter(sessions.items()))
        self.assertEqual(len(state["results"]), 12)
        first_markup = status.edit_text.await_args.kwargs["reply_markup"]
        first_callbacks = [
            button.callback_data for row in first_markup.inline_keyboard for button in row
        ]
        self.assertIn(f"v3pick:{token}:0", first_callbacks)
        self.assertIn(f"v3pick:{token}:4", first_callbacks)
        self.assertIn(f"v3sresults:{token}:5", first_callbacks)
        self.assertNotIn(f"v3pick:{token}:5", first_callbacks)

        page_message = type("PageMessage", (), {
            "photo": None,
            "edit_text": AsyncMock(),
        })()
        page_query = type("CallbackQuery", (), {
            "data": f"v3sresults:{token}:5",
            "from_user": type("User", (), {"id": 7})(),
            "answer": AsyncMock(),
            "message": page_message,
            "edit_message_text": AsyncMock(),
        })()
        page_update = type("Update", (), {"callback_query": page_query})()
        with patch.object(v3_handlers, "get_series_details", new=AsyncMock(side_effect=details)):
            await v3_handlers.v3_callback_router(page_update, context)

        page_markup = page_message.edit_text.await_args.kwargs["reply_markup"]
        page_callbacks = [
            button.callback_data for row in page_markup.inline_keyboard for button in row
        ]
        self.assertIn(f"v3pick:{token}:5", page_callbacks)
        self.assertIn(f"v3pick:{token}:9", page_callbacks)
        self.assertIn(f"v3sresults:{token}:0", page_callbacks)
        self.assertIn(f"v3sresults:{token}:10", page_callbacks)

        pick_query = type("CallbackQuery", (), {
            "data": f"v3pick:{token}:7",
            "from_user": type("User", (), {"id": 7})(),
            "answer": AsyncMock(),
            "message": type("Message", (), {"photo": None})(),
            "edit_message_text": AsyncMock(),
        })()
        pick_update = type("Update", (), {"callback_query": pick_query})()
        with patch.object(v3_handlers, "get_series_details", new=AsyncMock(side_effect=details)):
            await v3_handlers.v3_callback_router(pick_update, context)

        self.assertEqual(state["selected_index"], 7)
        self.assertEqual(state["selected"]["id"], 7)
        pick_query.edit_message_text.assert_awaited_once()

    async def test_search_fetches_next_provider_page_when_local_results_are_exhausted(self):
        status = type("Status", (), {"edit_text": AsyncMock()})()
        message = type("Message", (), {"reply_text": AsyncMock(return_value=status)})()
        update = type("Update", (), {
            "effective_user": type("User", (), {"id": 7})(),
            "effective_message": message,
        })()
        context = type("Context", (), {
            "args": ["Example"],
            "user_data": {},
            "application": type("Application", (), {"bot_data": {"tmdb_session": None}})(),
        })()
        first_page = {
            "page": 1, "total_pages": 2,
            "results": [{"id": i, "name": f"Series {i}"} for i in range(10)],
        }
        second_page = {
            "page": 2, "total_pages": 2,
            "results": [{"id": i, "name": f"Series {i}"} for i in range(10, 20)],
        }

        async def details(item_id, session=None):
            return {"id": item_id, "name": f"Series {item_id}", "number_of_seasons": 1, "number_of_episodes": 10}

        with (
            patch.object(v3_handlers, "search_series", new=AsyncMock(side_effect=[first_page, second_page])) as search,
            patch.object(v3_handlers, "get_series_details", new=AsyncMock(side_effect=details)),
        ):
            await v3_handlers.series_command(update, context)
            token, state = next(iter(context.user_data["v3_search_sessions"].items()))
            self.assertTrue(state["has_more"])
            page_message = type("PageMessage", (), {"photo": None, "edit_text": AsyncMock()})()
            page_query = type("CallbackQuery", (), {
                "data": f"v3sresults:{token}:10",
                "from_user": type("User", (), {"id": 7})(),
                "answer": AsyncMock(),
                "message": page_message,
                "edit_message_text": AsyncMock(),
            })()
            await v3_handlers.v3_callback_router(
                type("Update", (), {"callback_query": page_query})(), context
            )

        search.assert_has_awaits([
            call("Example", session=None),
            call("Example", page=2, session=None),
        ])
        self.assertEqual(search.await_count, 2)
        self.assertEqual(len(state["results"]), 20)
        self.assertEqual(state["provider_page"], 2)
        self.assertFalse(state["has_more"])
        callbacks = [
            button.callback_data
            for row in page_message.edit_text.await_args.kwargs["reply_markup"].inline_keyboard
            for button in row
        ]
        self.assertIn(f"v3pick:{token}:10", callbacks)
        self.assertIn(f"v3pick:{token}:14", callbacks)
 
    async def test_anime_search_fetches_next_anilist_page_when_local_results_are_exhausted(self):
        status = type("Status", (), {"edit_text": AsyncMock()})()
        message = type("Message", (), {"reply_text": AsyncMock(return_value=status)})()
        update = type("Update", (), {
            "effective_user": type("User", (), {"id": 7})(),
            "effective_message": message,
        })()
        context = type("Context", (), {
            "args": ["Example Anime"],
            "user_data": {},
            "application": type("Application", (), {"bot_data": {"tmdb_session": None}})(),
        })()
        first_page = {
            "page": 1, "has_next_page": True,
            "results": [
                {"id": i, "title": {"english": f"Anime {i}"}, "episodes": 12}
                for i in range(10)
            ],
        }
        second_page = {
            "page": 2, "has_next_page": False,
            "results": [
                {"id": i, "title": {"english": f"Anime {i}"}, "episodes": 12}
                for i in range(10, 20)
            ],
        }

        async def enrich(items, session=None):
            return items

        with (
            patch.object(v3_handlers, "search_anime", new=AsyncMock(side_effect=[first_page, second_page])) as search,
            patch.object(v3_handlers, "enrich_anime_results", new=AsyncMock(side_effect=enrich)),
        ):
            await v3_handlers.anime_command(update, context)
            token, state = next(iter(context.user_data["v3_search_sessions"].items()))
            self.assertTrue(state["has_more"])
            page_message = type("PageMessage", (), {"photo": None, "edit_text": AsyncMock()})()
            page_query = type("CallbackQuery", (), {
                "data": f"v3sresults:{token}:10",
                "from_user": type("User", (), {"id": 7})(),
                "answer": AsyncMock(),
                "message": page_message,
                "edit_message_text": AsyncMock(),
            })()
            await v3_handlers.v3_callback_router(
                type("Update", (), {"callback_query": page_query})(), context
            )

        search.assert_has_awaits([
            call("Example Anime", session=None),
            call("Example Anime", page=2, session=None),
        ])
        self.assertEqual(search.await_count, 2)
        self.assertEqual(len(state["results"]), 20)
        self.assertEqual(state["provider_page"], 2)
        self.assertFalse(state["has_more"])
        callbacks = [
            button.callback_data
            for row in page_message.edit_text.await_args.kwargs["reply_markup"].inline_keyboard
            for button in row
        ]
        self.assertIn(f"v3pick:{token}:10", callbacks)
        self.assertIn(f"v3pick:{token}:14", callbacks)

    async def test_series_photo_card_save_and_add_edit_caption(self):
        selected = {
            "id": 1396,
            "name": "Breaking Bad",
            "first_air_date": "2008-01-20",
            "number_of_seasons": 5,
            "number_of_episodes": 62,
            "poster_path": "/poster.jpg",
        }
        photo_message = type("PhotoMessage", (), {"photo": [object()]})()
        context = type("Context", (), {
            "user_data": {
                "v3_search_sessions": {
                    "tokphoto": {
                        "user_id": 7,
                        "content_type": "series",
                        "query": "Breaking Bad",
                        "results": [selected],
                        "selected": selected,
                    }
                }
            }
        })()

        save_query = type("CallbackQuery", (), {
            "data": "v3save:tokphoto",
            "from_user": type("User", (), {"id": 7})(),
            "answer": AsyncMock(),
            "message": photo_message,
            "edit_message_caption": AsyncMock(),
            "edit_message_text": AsyncMock(),
        })()
        with patch.object(
            v3_handlers.asyncio, "to_thread",
            new=AsyncMock(return_value=[(3, "Drama", 1)]),
        ):
            await v3_handlers.v3_callback_router(
                type("Update", (), {"callback_query": save_query})(), context
            )
        save_query.edit_message_caption.assert_awaited_once()
        save_query.edit_message_text.assert_not_awaited()

        add_query = type("CallbackQuery", (), {
            "data": "v3grp:tokphoto:3",
            "from_user": type("User", (), {"id": 7})(),
            "answer": AsyncMock(),
            "message": photo_message,
            "edit_message_caption": AsyncMock(),
            "edit_message_text": AsyncMock(),
        })()
        with patch.object(
            v3_handlers.asyncio, "to_thread",
            new=AsyncMock(side_effect=[("added", None), (3, "Drama")]),
        ):
            await v3_handlers.v3_callback_router(
                type("Update", (), {"callback_query": add_query})(), context
            )
        add_query.edit_message_caption.assert_awaited_once()
        add_query.edit_message_text.assert_not_awaited()
        self.assertIn("Breaking Bad added", add_query.edit_message_caption.await_args.kwargs["caption"])

    async def test_series_photo_card_expired_callbacks_edit_caption(self):
        photo_message = type("PhotoMessage", (), {"photo": [object()]})()
        context = type("Context", (), {"user_data": {"v3_search_sessions": {}}})()
        for callback_data in ("v3save:expired", "v3results:expired", "v3detail:expired", "v3ngsave:series:expired"):
            with self.subTest(callback_data=callback_data):
                query = type("CallbackQuery", (), {
                    "data": callback_data,
                    "from_user": type("User", (), {"id": 7})(),
                    "answer": AsyncMock(),
                    "message": photo_message,
                    "edit_message_caption": AsyncMock(),
                    "edit_message_text": AsyncMock(),
                })()
                await v3_handlers.v3_callback_router(
                    type("Update", (), {"callback_query": query})(), context
                )
                query.edit_message_caption.assert_awaited_once()
                query.edit_message_text.assert_not_awaited()

    async def test_series_pick_falls_back_when_details_request_fails(self):
        selected = {
            "id": 1396,
            "name": "Breaking Bad",
            "first_air_date": "2008-01-20",
            "overview": "A chemistry teacher turns to crime.",
            "number_of_seasons": 5,
            "number_of_episodes": 62,
        }
        context = type("Context", (), {
            "user_data": {
                "v3_search_sessions": {
                    "tokpick": {
                        "user_id": 7,
                        "content_type": "series",
                        "query": "Breaking Bad",
                        "results": [selected],
                    }
                }
            },
            "application": type("Application", (), {"bot_data": {"tmdb_session": None}})(),
        })()
        pick_query = type("CallbackQuery", (), {
            "data": "v3pick:tokpick:0",
            "from_user": type("User", (), {"id": 7})(),
            "answer": AsyncMock(),
            "message": type("Message", (), {"photo": None})(),
            "edit_message_caption": AsyncMock(),
            "edit_message_text": AsyncMock(),
        })()
        with patch.object(
            v3_handlers, "get_series_details",
            new=AsyncMock(side_effect=RuntimeError("provider timeout")),
        ):
            await v3_handlers.v3_callback_router(
                type("Update", (), {"callback_query": pick_query})(), context
            )
        pick_query.edit_message_text.assert_awaited_once()
        self.assertIn("Breaking Bad", pick_query.edit_message_text.await_args.args[0])

    async def test_series_pick_skips_redundant_details_fetch_when_already_enriched(self):
        selected = {
            "id": 1396,
            "name": "Breaking Bad",
            "first_air_date": "2008-01-20",
            "overview": "A chemistry teacher turns to crime.",
            "number_of_seasons": 5,
            "number_of_episodes": 62,
            "status": "Ended",
            "genres": [{"id": 18, "name": "Drama"}],
        }
        context = type("Context", (), {
            "user_data": {
                "v3_search_sessions": {
                    "tokrich": {
                        "user_id": 7,
                        "content_type": "series",
                        "query": "Breaking Bad",
                        "results": [selected],
                    }
                }
            },
            "application": type("Application", (), {"bot_data": {"tmdb_session": None}})(),
        })()
        pick_query = type("CallbackQuery", (), {
            "data": "v3pick:tokrich:0",
            "from_user": type("User", (), {"id": 7})(),
            "answer": AsyncMock(),
            "message": type("Message", (), {"photo": None})(),
            "edit_message_caption": AsyncMock(),
            "edit_message_text": AsyncMock(),
        })()
        with patch.object(v3_handlers, "get_series_details", new=AsyncMock()) as get_details:
            await v3_handlers.v3_callback_router(
                type("Update", (), {"callback_query": pick_query})(), context
            )
        get_details.assert_not_awaited()
        pick_query.edit_message_text.assert_awaited_once()

    async def test_series_pick_fetches_details_when_enrichment_keys_are_incomplete(self):
        cases = (
            {"number_of_seasons": 0, "status": None, "genres": []},
            {"number_of_seasons": 2, "status": "   ", "genres": [{"id": 18, "name": "Drama"}]},
            {"number_of_seasons": 2, "status": "Ended", "genres": [{"id": 18, "name": ""}]},
            {"number_of_seasons": True, "status": "Ended", "genres": [{"id": 18, "name": "Drama"}]},
            {"number_of_seasons": -1, "status": "Ended", "genres": [{"id": 18, "name": "Drama"}]},
        )
        for overrides in cases:
            with self.subTest(overrides=overrides):
                selected = {
                    "id": 1396,
                    "name": "Breaking Bad",
                    "first_air_date": "2008-01-20",
                    "overview": "A chemistry teacher turns to crime.",
                    **overrides,
                }
                context = type("Context", (), {
                    "user_data": {
                        "v3_search_sessions": {
                            "tokinc": {
                                "user_id": 7,
                                "content_type": "series",
                                "query": "Breaking Bad",
                                "results": [selected],
                            }
                        }
                    },
                    "application": type("Application", (), {"bot_data": {"tmdb_session": None}})(),
                })()
                pick_query = type("CallbackQuery", (), {
                    "data": "v3pick:tokinc:0",
                    "from_user": type("User", (), {"id": 7})(),
                    "answer": AsyncMock(),
                    "message": type("Message", (), {"photo": None})(),
                    "edit_message_caption": AsyncMock(),
                    "edit_message_text": AsyncMock(),
                })()
                enriched = {
                    "number_of_seasons": 5,
                    "number_of_episodes": 62,
                    "status": "Ended",
                    "genres": [{"id": 18, "name": "Drama"}],
                }
                with patch.object(
                    v3_handlers, "get_series_details",
                    new=AsyncMock(return_value=enriched),
                ) as get_details:
                    await v3_handlers.v3_callback_router(
                        type("Update", (), {"callback_query": pick_query})(), context
                    )
                get_details.assert_awaited_once_with(1396, None)
                self.assertEqual(
                    context.user_data["v3_search_sessions"]["tokinc"]["selected"]["number_of_seasons"],
                    5,
                )
                pick_query.edit_message_text.assert_awaited_once()

    async def test_v3save_uses_two_column_grid_and_paired_footer(self):
        context = type("Context", (), {
            "user_data": {
                "v3_search_sessions": {
                    "tokgrid": {
                        "user_id": 7,
                        "content_type": "series",
                        "selected": {"id": 1, "name": "Show"},
                    }
                }
            }
        })()
        save_query = type("CallbackQuery", (), {
            "data": "v3save:tokgrid",
            "from_user": type("User", (), {"id": 7})(),
            "answer": AsyncMock(),
            "message": type("Message", (), {"photo": None})(),
            "edit_message_text": AsyncMock(),
        })()
        with patch.object(
            v3_handlers.asyncio, "to_thread",
            new=AsyncMock(return_value=[(1, "General", 2), (2, "Drama", 3), (3, "Sci-Fi", 1)]),
        ):
            await v3_handlers.v3_callback_router(
                type("Update", (), {"callback_query": save_query})(), context
            )
        rows = save_query.edit_message_text.await_args.kwargs["reply_markup"].inline_keyboard
        self.assertEqual([len(row) for row in rows], [2, 1, 1, 2])
        self.assertEqual([b.callback_data for b in rows[-1]], ["v3detail:tokgrid", "hm:home"])

    async def test_duplicate_v3grp_links_to_existing_group_id(self):
        context = type("Context", (), {
            "user_data": {
                "v3_search_sessions": {
                    "tokdup": {
                        "user_id": 7,
                        "content_type": "series",
                        "selected": {"id": 1396, "name": "Breaking Bad"},
                    }
                }
            }
        })()
        query = type("CallbackQuery", (), {
            "data": "v3grp:tokdup:1",
            "from_user": type("User", (), {"id": 7})(),
            "answer": AsyncMock(),
            "message": type("Message", (), {"photo": None})(),
            "edit_message_text": AsyncMock(),
        })()
        with patch.object(
            v3_handlers.asyncio, "to_thread",
            new=AsyncMock(side_effect=[("exists", "Drama"), (9, "Drama")]),
        ):
            await v3_handlers.v3_callback_router(
                type("Update", (), {"callback_query": query})(), context
            )
        callbacks = [
            b.callback_data
            for row in query.edit_message_text.await_args.kwargs["reply_markup"].inline_keyboard
            for b in row
        ]
        self.assertEqual(callbacks, ["lib:series:9:0", "hm:home"])

    async def test_search_revisiting_enriched_page_skips_duplicate_enrichment(self):
        context = type("Context", (), {
            "user_data": {},
            "application": type("Application", (), {"bot_data": {"tmdb_session": None}})(),
        })()
        state = {
            "user_id": 7,
            "content_type": "anime",
            "query": "example",
            "results": [
                {
                    "id": i,
                    "title": {"english": f"Anime {i}"},
                    "startDate": {"year": 2024},
                    "episodes": 12,
                }
                for i in range(6)
            ],
        }
        msg = type("Message", (), {"photo": None, "edit_text": AsyncMock()})()
        with patch.object(
            v3_handlers, "enrich_anime_results",
            new=AsyncMock(side_effect=lambda items, session=None: items),
        ) as enrich:
            await v3_handlers._render_search_results(msg, context, state, "tokp", 0)
            await v3_handlers._render_search_results(msg, context, state, "tokp", 5)
            await v3_handlers._render_search_results(msg, context, state, "tokp", 0)

        self.assertEqual(enrich.await_count, 2)


if __name__ == "__main__":
    unittest.main()
