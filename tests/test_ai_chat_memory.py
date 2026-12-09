"""Checks that chat turns resume the correct stored Responses API chain."""

from __future__ import annotations

import json
import os
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from sqlalchemy import create_engine, text
from sqlalchemy.pool import StaticPool
from starlette.requests import Request

from app.ai_chat import CHAT_TOOLS, _execute_tool, chat_with_library
from app.api import AIChatRequest, app as api_app, post_ai_chat


def response(response_id: str, output_text: str, output=()):
    return SimpleNamespace(id=response_id, output=list(output), output_text=output_text)


def http_request(ip: str = "203.0.113.10") -> Request:
    return Request(
        {
            "type": "http",
            "method": "POST",
            "path": "/api/ai/chat",
            "headers": [(b"x-real-ip", ip.encode("ascii"))],
            "client": (ip, 12345),
            "server": ("testserver", 80),
            "scheme": "http",
        }
    )


class AIChatMemoryTests(unittest.TestCase):
    def setUp(self):
        self.client = SimpleNamespace(responses=SimpleNamespace(create=Mock()))
        self.openai_patch = patch("app.ai_chat.OpenAI", return_value=self.client)
        self.openai_patch.start()
        self.addCleanup(self.openai_patch.stop)

    def test_tool_results_and_later_http_turns_keep_the_same_context(self):
        tool_call = SimpleNamespace(
            type="function_call",
            call_id="call-options-1",
            name="get_catalog_options",
            arguments="{}",
        )
        self.client.responses.create.side_effect = [
            response("resp-tool-step", "", [tool_call]),
            response("resp-first-turn", "Ось доступні настрої та жанри."),
            response("resp-second-turn", "Серед них ось трилери з несподіваним фіналом."),
            response("resp-third-turn", "Ця з них найкоротша за наявними даними."),
        ]
        engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        with engine.begin() as connection:
            connection.execute(text("CREATE TABLE moods (name TEXT)"))
            connection.execute(text("CREATE TABLE genres (name TEXT)"))
            connection.execute(text("CREATE TABLE keywords (name TEXT)"))
            connection.execute(text("INSERT INTO moods VALUES ('Mysterious')"))
            connection.execute(text("INSERT INTO genres VALUES ('Psychological thriller')"))
            connection.execute(text("INSERT INTO keywords VALUES ('unexpected ending')"))
        self.addCleanup(engine.dispose)

        first = chat_with_library(
            engine, "test-key", "test-model", "Порадь психологічні трилери"
        )
        second = chat_with_library(
            engine,
            "test-key",
            "test-model",
            "А тепер вибери з них щось із несподіваним фіналом",
            first["thread_id"],
        )
        third = chat_with_library(
            engine,
            "test-key",
            "test-model",
            "А яка з них найкоротша?",
            second["thread_id"],
        )

        calls = self.client.responses.create.call_args_list
        self.assertEqual(len(calls), 4)
        self.assertNotIn("previous_response_id", calls[0].kwargs)
        self.assertEqual(calls[1].kwargs["previous_response_id"], "resp-tool-step")
        tool_output = calls[1].kwargs["input"][0]
        self.assertEqual(tool_output["type"], "function_call_output")
        self.assertEqual(tool_output["call_id"], "call-options-1")
        self.assertIn("Mysterious", tool_output["output"])
        self.assertEqual(calls[2].kwargs["previous_response_id"], first["thread_id"])
        self.assertEqual(calls[3].kwargs["previous_response_id"], second["thread_id"])
        self.assertEqual(third["thread_id"], "resp-third-turn")

    def test_new_dialogs_start_independent_chains(self):
        self.client.responses.create.side_effect = [
            response("resp-dialog-a-1", "Відповідь A1."),
            response("resp-dialog-b-1", "Відповідь B1."),
            response("resp-dialog-a-2", "Відповідь A2."),
            response("resp-dialog-b-2", "Відповідь B2."),
        ]

        api_app.state.database_engine = None
        with patch.dict(os.environ, {"OPENAI_API_KEY": "test-key", "OPENAI_MODEL": "test-model"}):
            dialog_a_first = post_ai_chat(AIChatRequest(message="Діалог A"), http_request())
            dialog_b_first = post_ai_chat(AIChatRequest(message="Діалог B"), http_request())
            dialog_a_second = post_ai_chat(
                AIChatRequest(message="Продовження A", thread_id=dialog_a_first.thread_id),
                http_request(),
            )
            post_ai_chat(
                AIChatRequest(message="Продовження B", thread_id=dialog_b_first.thread_id),
                http_request(),
            )

        calls = self.client.responses.create.call_args_list
        self.assertNotEqual(dialog_a_first.thread_id, dialog_b_first.thread_id)
        self.assertNotIn("previous_response_id", calls[0].kwargs)
        self.assertNotIn("previous_response_id", calls[1].kwargs)
        self.assertEqual(calls[2].kwargs["previous_response_id"], dialog_a_first.thread_id)
        self.assertEqual(calls[3].kwargs["previous_response_id"], dialog_b_first.thread_id)
        self.assertEqual(dialog_a_second.thread_id, "resp-dialog-a-2")

    def test_history_tool_returns_recent_catalog_data_without_reader_identity(self):
        engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        self.addCleanup(engine.dispose)
        with engine.begin() as connection:
            connection.execute(text("CREATE TABLE moods (id INTEGER, name TEXT)"))
            connection.execute(text("CREATE TABLE genres (id INTEGER, name TEXT)"))
            connection.execute(text("CREATE TABLE keywords (id INTEGER, name TEXT)"))
            connection.execute(text("CREATE TABLE books (id INTEGER, title TEXT, author TEXT)"))
            connection.execute(text("CREATE TABLE recommendations (mood_search_id INTEGER, book_id INTEGER, position INTEGER)"))
            connection.execute(text("""
                CREATE TABLE mood_searches (
                    id INTEGER, matched_mood_id INTEGER, genre_text TEXT,
                    keyword_text TEXT, created_at TEXT, mood_text TEXT, user_id INTEGER
                )
            """))
            connection.execute(text("INSERT INTO moods VALUES (1, 'Mysterious')"))
            connection.execute(text("INSERT INTO genres VALUES (1, 'Psychological thriller')"))
            connection.execute(text("INSERT INTO keywords VALUES (1, 'unexpected ending')"))
            connection.execute(text("INSERT INTO books VALUES (1, 'The Silent Patient', 'Alex Michaelides')"))
            connection.execute(text("""
                INSERT INTO mood_searches VALUES
                    (10, 1, 'Psychological thriller', 'unexpected ending', '2026-12-08', 'PRIVATE RAW QUERY', 98765),
                    (11, NULL, 'unknown genre', 'unknown keyword', '2026-12-09', 'ANOTHER PRIVATE QUERY', 54321)
            """))
            connection.execute(text("INSERT INTO recommendations VALUES (10, 1, 1)"))

        serialized = _execute_tool(engine, "get_recommendation_history", '{"limit": 2}')
        result = json.loads(serialized)

        self.assertEqual(result["count"], 2)
        self.assertFalse(result["requests"][0]["has_recommendations"])
        self.assertEqual(result["requests"][0]["mood"], None)
        self.assertTrue(result["requests"][1]["has_recommendations"])
        self.assertEqual(
            result["requests"][1]["recommended_books"][0]["title"],
            "The Silent Patient",
        )
        self.assertNotIn("PRIVATE RAW QUERY", serialized)
        self.assertNotIn("98765", serialized)
        self.assertNotIn("internal_id", serialized)

    def test_book_details_tool_returns_existing_fields_and_handles_missing_books(self):
        engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        self.addCleanup(engine.dispose)
        with engine.begin() as connection:
            connection.execute(text("CREATE TABLE books (id INTEGER, title TEXT, author TEXT, description TEXT, publication_year INTEGER, cover_url TEXT)"))
            connection.execute(text("CREATE TABLE moods (id INTEGER, name TEXT)"))
            connection.execute(text("CREATE TABLE genres (id INTEGER, name TEXT)"))
            connection.execute(text("CREATE TABLE keywords (id INTEGER, name TEXT)"))
            connection.execute(text("CREATE TABLE book_moods (book_id INTEGER, mood_id INTEGER)"))
            connection.execute(text("CREATE TABLE book_genres (book_id INTEGER, genre_id INTEGER)"))
            connection.execute(text("CREATE TABLE book_keywords (book_id INTEGER, keyword_id INTEGER)"))
            connection.execute(text("INSERT INTO books VALUES (7, 'The Silent Patient', 'Alex Michaelides', 'A psychological thriller.', 2019, NULL)"))
            connection.execute(text("INSERT INTO moods VALUES (1, 'Mysterious')"))
            connection.execute(text("INSERT INTO genres VALUES (1, 'Psychological thriller')"))
            connection.execute(text("INSERT INTO keywords VALUES (1, 'unexpected ending')"))
            connection.execute(text("INSERT INTO book_moods VALUES (7, 1)"))
            connection.execute(text("INSERT INTO book_genres VALUES (7, 1)"))
            connection.execute(text("INSERT INTO book_keywords VALUES (7, 1)"))

        result = json.loads(_execute_tool(engine, "get_book_details", '{"book_id": 7}'))
        missing = json.loads(_execute_tool(engine, "get_book_details", '{"book_id": 999}'))
        invalid = json.loads(_execute_tool(engine, "get_book_details", '{"book_id": 0}'))

        self.assertEqual(result["book"]["title"], "The Silent Patient")
        self.assertEqual(result["book"]["publication_year"], 2019)
        self.assertEqual(result["book"]["genres"], ["Psychological thriller"])
        self.assertEqual(result["book"]["moods"], ["Mysterious"])
        self.assertEqual(result["book"]["keywords"], ["unexpected ending"])
        self.assertIsNone(missing["book"])
        self.assertIn("error", invalid)

    def test_required_tools_are_registered_and_validate_arguments(self):
        tool_names = {tool["name"] for tool in CHAT_TOOLS}
        self.assertTrue(
            {"search_books", "get_book_details", "get_recommendation_history"}
            <= tool_names
        )
        invalid_search = json.loads(
            _execute_tool(
                None,
                "search_books",
                '{"query": 7, "mood": null, "genre": null, "keyword": null, "limit": 4}',
            )
        )
        invalid_history = json.loads(
            _execute_tool(None, "get_recommendation_history", '{"limit": 0}')
        )
        self.assertIn("error", invalid_search)
        self.assertIn("error", invalid_history)


if __name__ == "__main__":
    unittest.main()
