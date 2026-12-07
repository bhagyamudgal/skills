import contextlib
import importlib.util
import json
import pathlib
import sqlite3
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

SCRIPT = pathlib.Path(__file__).resolve().parents[2] / "skills" / "standup" / "scripts" / "gather.py"
SPEC = importlib.util.spec_from_file_location("gather", SCRIPT)
gather = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(gather)

IST = timezone(timedelta(hours=5, minutes=30))
START = datetime(2026, 12, 7, 10, tzinfo=IST)
END = datetime(2026, 12, 8, 10, tzinfo=IST)
IN_WINDOW_MS = int(datetime(2026, 12, 7, 15, tzinfo=IST).timestamp() * 1000)
BEFORE_WINDOW_MS = int(datetime(2026, 12, 5, 15, tzinfo=IST).timestamp() * 1000)
REPO = "/w/skills"

LEGACY_SCHEMA = (
    "create table session (id text, directory text, title text, time_created integer, time_updated integer)",
    "create table message (id text, session_id text, time_created integer, time_updated integer, data text)",
    "create table part (id text, message_id text, session_id text, time_created integer, time_updated integer, data text)",
)
V2_SCHEMA = (
    "create table session_v2 (id text, directory text, title text, time_created integer, time_updated integer)",
    "create table session_message (id text, session_id text, type text, seq integer, time_created integer, time_updated integer, data text)",
)


def add_legacy_prompt(database, session_id, message_id, text, created_ms):
    database.execute("insert into message values (?, ?, ?, ?, ?)",
                     (message_id, session_id, created_ms, created_ms, json.dumps({"role": "user"})))
    database.execute("insert into part values (?, ?, ?, ?, ?, ?)",
                     (f"{message_id}-p", message_id, session_id, created_ms, created_ms,
                      json.dumps({"type": "text", "text": text})))


def add_v2_message(database, session_id, message_id, seq, message_type, text, created_ms):
    database.execute("insert into session_message values (?, ?, ?, ?, ?, ?, ?)",
                     (message_id, session_id, message_type, seq, created_ms, created_ms,
                      json.dumps({"time": {"created": created_ms}, "text": text})))


class OpenCodeSessionsTest(unittest.TestCase):
    def gather_from(self, schema, populate, folder_name="store", is_relative_path=False):
        with tempfile.TemporaryDirectory() as directory:
            db_path = pathlib.Path(directory) / folder_name / "opencode.db"
            db_path.parent.mkdir()
            database = sqlite3.connect(db_path)
            for statement in schema:
                database.execute(statement)
            populate(database)
            database.commit()
            database.close()
            configured_path = db_path.relative_to(directory) if is_relative_path else db_path
            with contextlib.chdir(directory), mock.patch.object(gather, "OPENCODE_DB", str(configured_path)):
                return gather.gather_opencode_sessions("skills", START, END, IST)

    def test_v2_session_prompts_are_gathered(self):
        def populate(database):
            database.execute("insert into session_v2 values ('s1', ?, 'Fix standup', ?, ?)",
                             (REPO, IN_WINDOW_MS, IN_WINDOW_MS))
            add_v2_message(database, "s1", "m1", 0, "user", "read the v2 tables", IN_WINDOW_MS)
            add_v2_message(database, "s1", "m2", 1, "synthetic", "Called the Read tool", IN_WINDOW_MS)
            add_v2_message(database, "s1", "m3", 2, "user", "older prompt", BEFORE_WINDOW_MS)

        found, errors = self.gather_from(V2_SCHEMA, populate)
        self.assertEqual(errors, [])
        self.assertEqual([(s["session_file"], s["title"], s["prompts"]) for s in found],
                         [("s1", "Fix standup", ["read the v2 tables"])])

    def test_session_migrated_to_v2_is_counted_once(self):
        def populate(database):
            database.execute("insert into session values ('s1', ?, 'Old title', ?, ?)",
                             (REPO, IN_WINDOW_MS, IN_WINDOW_MS))
            add_legacy_prompt(database, "s1", "m1", "first prompt", IN_WINDOW_MS)
            database.execute("insert into session_v2 values ('s1', ?, 'New title', ?, ?)",
                             (REPO, IN_WINDOW_MS, IN_WINDOW_MS + 1000))
            add_v2_message(database, "s1", "m2", 1, "user", "second prompt", IN_WINDOW_MS + 1000)
            add_v2_message(database, "s1", "m1", 0, "user", "first prompt", IN_WINDOW_MS)

        found, errors = self.gather_from(LEGACY_SCHEMA + V2_SCHEMA, populate)
        self.assertEqual(errors, [])
        self.assertEqual([(s["session_file"], s["prompts"]) for s in found],
                         [("s1", ["first prompt", "second prompt"])])

    def test_pre_migration_database_is_still_gathered(self):
        def populate(database):
            database.execute("insert into session values ('old', ?, 'Legacy', ?, ?)",
                             (REPO, IN_WINDOW_MS, IN_WINDOW_MS))
            add_legacy_prompt(database, "old", "m1", "legacy prompt", IN_WINDOW_MS)

        found, errors = self.gather_from(LEGACY_SCHEMA, populate)
        self.assertEqual(errors, [])
        self.assertEqual([(s["session_file"], s["prompts"]) for s in found],
                         [("old", ["legacy prompt"])])

    def test_unknown_schema_reports_an_error(self):
        schema = ("create table session_v3 (id text)",)
        found, errors = self.gather_from(schema, lambda database: None)
        self.assertEqual((found, errors), ([], ["opencode session query: no such table: session or session_v2"]))

    def test_database_path_with_uri_characters_still_opens(self):
        def populate(database):
            database.execute("insert into session_v2 values ('s1', ?, 'Odd path', ?, ?)",
                             (REPO, IN_WINDOW_MS, IN_WINDOW_MS))
            add_v2_message(database, "s1", "m1", 0, "user", "still found", IN_WINDOW_MS)

        found, errors = self.gather_from(V2_SCHEMA, populate, folder_name="odd #?% name")
        self.assertEqual(errors, [])
        self.assertEqual([s["prompts"] for s in found], [["still found"]])

    def test_relative_database_path_still_opens(self):
        def populate(database):
            database.execute("insert into session_v2 values ('s1', ?, 'Relative home', ?, ?)",
                             (REPO, IN_WINDOW_MS, IN_WINDOW_MS))
            add_v2_message(database, "s1", "m1", 0, "user", "found from a relative path", IN_WINDOW_MS)

        found, errors = self.gather_from(V2_SCHEMA, populate, is_relative_path=True)
        self.assertEqual(errors, [])
        self.assertEqual([s["prompts"] for s in found], [["found from a relative path"]])


if __name__ == "__main__":
    unittest.main()
