from __future__ import annotations

import unittest
from unittest.mock import patch

import database


class FakeCursor:
    def __init__(self, rows=None, one=None):
        self.rows = rows or []
        self.one = one

    def fetchall(self):
        return self.rows

    def fetchone(self):
        return self.one


class FakeConnection:
    def __init__(self):
        self.calls = []
        self.closed = False

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, traceback):
        return False

    def execute(self, sql, params=()):
        query = " ".join(sql.split())
        self.calls.append((query, params))
        self_test = unittest.TestCase()
        self_test.assertEqual(query.count("%s"), len(params))
        if query.startswith("SELECT content_type, item_id"):
            return FakeCursor(rows=[
                ("movie", 101, "A Film", 2024, "unwatched", 0, None, "Films", 3),
                ("anime", 202, "A Show", 2023, "watching", 4, 12, "Anime", 4),
            ])
        if query.startswith("SELECT COUNT(*) FROM watchlist"):
            return FakeCursor(one=(1,))
        return FakeCursor(one=(2,))


class UnifiedLibraryTests(unittest.TestCase):
    def test_all_items_returns_movies_and_shows_with_group_ids(self):
        connection = FakeConnection()
        with patch.object(database, "get_connection", return_value=connection):
            rows, total = database.get_library_page(7, None, "all", 5, 0)

        self.assertEqual(total, 2)
        self.assertEqual(rows[0][0], "movie")
        self.assertEqual(rows[0][8], 3)
        self.assertEqual(rows[1][0], "anime")
        self.assertEqual(rows[1][8], 4)
        self.assertEqual(len(connection.calls), 2)

    def test_movie_filter_uses_movie_count(self):
        connection = FakeConnection()
        with patch.object(database, "get_connection", return_value=connection):
            rows, total = database.get_library_page(7, None, "movie", 5, 0)

        self.assertEqual(total, 1)
        self.assertEqual(rows[0][8], 3)
        self.assertIn("FROM watchlist", connection.calls[-1][0])

    def test_invalid_content_filter_is_rejected(self):
        with patch.object(database, "get_connection") as get_connection:
            with self.assertRaises(ValueError):
                database.get_library_page(7, None, "favourites", 5, 0)
        get_connection.assert_not_called()


if __name__ == "__main__":
    unittest.main()
