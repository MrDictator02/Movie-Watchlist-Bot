from __future__ import annotations

import unittest
from unittest.mock import patch

import database


class FakeCursor:
    def __init__(self, one=None, many=None):
        self.one = one
        self.many = many or []

    def fetchone(self):
        return self.one

    def fetchall(self):
        return self.many


class FakeConnection:
    def __init__(self, one=None, many=None):
        self.one = one
        self.many = many or []
        self.calls = []

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, traceback):
        return False

    def execute(self, sql, params=()):
        normalized = " ".join(sql.split())
        self.calls.append((normalized, params))
        self_test = unittest.TestCase()
        self_test.assertEqual(normalized.count("%s"), len(params))
        if normalized.startswith("SELECT is_favorite, reaction"):
            return FakeCursor(one=self.one)
        if normalized.startswith("SELECT COUNT(*) FROM movie_preferences"):
            return FakeCursor(one=(len(self.many),))
        if normalized.startswith("SELECT movie_id, title, release_year"):
            return FakeCursor(many=self.many)
        return FakeCursor()


class MoviePreferenceTests(unittest.TestCase):
    def test_set_favourite_writes_independent_favourite_state(self):
        connection = FakeConnection()

        with patch.object(database, "get_connection", return_value=connection):
            result = database.set_movie_favourite(
                7, 101, "Example", 2024, "/poster.jpg", True
            )

        self.assertTrue(result)
        sql = connection.calls[0][0]
        self.assertIn("is_favorite", sql)
        self.assertIn("ON CONFLICT (user_id, movie_id)", sql)

    def test_set_reaction_uses_one_mutually_exclusive_value(self):
        connection = FakeConnection()

        with patch.object(database, "get_connection", return_value=connection):
            result = database.set_movie_reaction(
                7, 101, "Example", 2024, "/poster.jpg", "dislike"
            )

        self.assertEqual(result, "dislike")
        self.assertIn("reaction = EXCLUDED.reaction", connection.calls[0][0])

    def test_clear_reaction_does_not_clear_favourite(self):
        connection = FakeConnection()

        with patch.object(database, "get_connection", return_value=connection):
            result = database.set_movie_reaction(
                7, 101, "Example", 2024, "/poster.jpg", None
            )

        self.assertIsNone(result)
        self.assertIn("SET reaction = NULL", connection.calls[0][0])
        self.assertIn("AND is_favorite = FALSE", connection.calls[1][0])

    def test_get_preference_returns_favourite_and_reaction(self):
        connection = FakeConnection(one=(True, "like"))

        with patch.object(database, "get_connection", return_value=connection):
            result = database.get_movie_preference(7, 101)

        self.assertEqual(result, (True, "like"))

    def test_favourites_page_returns_rows_and_total(self):
        connection = FakeConnection(
            many=[(101, "Example", 2024), (102, "Second", None)]
        )

        with patch.object(database, "get_connection", return_value=connection):
            rows, total = database.get_favourites_page(7, 5, 0)

        self.assertEqual(rows, [(101, "Example", 2024), (102, "Second", None)])
        self.assertEqual(total, 2)

    def test_invalid_reaction_is_rejected_before_database_access(self):
        with patch.object(database, "get_connection") as get_connection:
            with self.assertRaises(ValueError):
                database.set_movie_reaction(
                    7, 101, "Example", 2024, None, "love"
                )
        get_connection.assert_not_called()


if __name__ == "__main__":
    unittest.main()
