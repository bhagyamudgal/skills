import json
import pathlib
import sqlite3
import tempfile
import unittest
from unittest import mock

import skill_usage

SINCE = "2026-06-01"
STAMP = "2026-11-02T10:00:00.000Z"
CREATED_MS = 1793000000000


def write_lines(directory, name, records):
    path = pathlib.Path(directory) / name
    path.write_text("\n".join(json.dumps(record) for record in records) + "\n{truncated")
    return str(path)


def skill_call(uuid, skill, session="parent"):
    return {"type": "assistant", "uuid": uuid, "sessionId": session, "timestamp": STAMP, "cwd": "/w/app",
            "message": {"content": [{"type": "tool_use", "id": f"t-{uuid}", "name": "Skill", "input": {"skill": skill}}]}}


class ClaudeTranscriptTest(unittest.TestCase):
    def scan(self, *records, name="parent.jsonl"):
        with tempfile.TemporaryDirectory() as directory:
            return skill_usage.scan_claude_file(write_lines(directory, name, records), SINCE)

    def test_skill_tool_call_counts_as_a_model_load(self):
        events = self.scan(skill_call("u1", "done"))
        self.assertEqual([(event["skill"], event["how"]) for event in events], [("done", "model")])

    def test_typed_slash_command_counts_as_a_user_load(self):
        events = self.scan({"type": "user", "uuid": "u2", "timestamp": STAMP, "cwd": "/w/app",
                            "message": {"content": "<command-name>/grill-me</command-name>"}})
        self.assertEqual([(event["skill"], event["how"]) for event in events], [("grill-me", "user")])

    def test_records_before_the_window_are_skipped(self):
        events = self.scan({"type": "user", "uuid": "u3", "timestamp": "2026-01-01T00:00:00Z",
                            "message": {"content": "<command-name>/done</command-name>"}})
        self.assertEqual(events, [])

    def test_subagent_transcript_counts_toward_its_parent_session(self):
        events = self.scan(skill_call("u4", "rams", session="parent"), name="agent-a1b2.jsonl")
        self.assertEqual([event["session"] for event in events], ["parent"])

    def test_command_quoted_in_a_subagent_prompt_is_not_a_typed_use(self):
        events = self.scan({"type": "user", "uuid": "u5", "isSidechain": True, "timestamp": STAMP,
                            "message": {"content": "Run <command-name>/review-pr</command-name> on this"}})
        self.assertEqual(events, [])

    def test_listing_a_skill_file_in_bash_is_not_a_load(self):
        record = {"type": "assistant", "uuid": "u6", "timestamp": STAMP, "message": {"content": [
            {"type": "tool_use", "id": "t6", "name": "Bash", "input": {"command": "ls ~/.agents/skills/done/SKILL.md"}}]}}
        self.assertEqual(self.scan(record), [])


class CodexRolloutTest(unittest.TestCase):
    ROLLOUT = "rollout-2026-11-02-0199aaaa-bbbb-cccc-dddd-eeeeffff0000.jsonl"

    def scan(self, *records):
        with tempfile.TemporaryDirectory() as directory:
            return skill_usage.scan_codex_file(write_lines(directory, self.ROLLOUT, records), SINCE)

    @staticmethod
    def user_message(timestamp, text):
        return {"type": "response_item", "timestamp": timestamp,
                "payload": {"type": "message", "role": "user", "content": [{"text": text}]}}

    def test_one_call_reading_two_skill_files_counts_each_skill_once(self):
        command = ("cat ~/.codex/skills/done/SKILL.md | head -50; cat ~/.codex/skills/done/SKILL.md | tail -50; "
                   "cat ~/.agents/skills/backend-perf/SKILL.md")
        events = self.scan({"type": "session_meta", "payload": {"id": "own", "cwd": "/w/app"}},
                           {"type": "response_item", "timestamp": STAMP,
                            "payload": {"type": "function_call", "call_id": "c1", "arguments": json.dumps({"cmd": command})}})
        self.assertEqual(sorted(event["skill"] for event in events), ["backend-perf", "done"])

    def test_whole_file_rg_reads_count_in_both_quote_styles(self):
        for command in ("rg -n '^' ~/.codex/skills/done/SKILL.md", 'rg -n "^" ~/.codex/skills/done/SKILL.md'):
            with self.subTest(command=command):
                events = self.scan({"type": "response_item", "timestamp": STAMP, "payload": {
                    "type": "function_call", "call_id": "c3", "arguments": json.dumps({"cmd": command})}})
                self.assertEqual([event["skill"] for event in events], ["done"])

    def test_echoed_read_command_is_not_a_load(self):
        events = self.scan({"type": "response_item", "timestamp": STAMP, "payload": {
            "type": "function_call", "call_id": "c5", "arguments": json.dumps({"cmd": "echo 'cat ~/.agents/skills/done/SKILL.md'"})}})
        self.assertEqual(events, [])

    def test_read_passed_to_bash_lc_counts(self):
        events = self.scan({"type": "response_item", "timestamp": STAMP, "payload": {
            "type": "function_call", "call_id": "c6", "arguments": json.dumps({"cmd": 'bash -lc "cat ~/.agents/skills/done/SKILL.md"'})}})
        self.assertEqual([event["skill"] for event in events], ["done"])

    def test_quoted_command_on_its_own_line_in_a_script_counts(self):
        script = 'const commands = [\n  "sed -n \'1,200p\' ~/.codex/skills/done/SKILL.md",\n];'
        events = self.scan({"type": "response_item", "timestamp": STAMP, "payload": {
            "type": "custom_tool_call", "call_id": "c7", "input": script}})
        self.assertEqual([event["skill"] for event in events], ["done"])

    def test_rg_pattern_search_in_a_skill_file_is_not_a_load(self):
        events = self.scan({"type": "response_item", "timestamp": STAMP, "payload": {
            "type": "function_call", "call_id": "c4", "arguments": json.dumps({"cmd": 'rg -n "foo" ~/.codex/skills/done/SKILL.md'})}})
        self.assertEqual(events, [])

    def test_typed_mention_and_its_injected_skill_block_count_once(self):
        events = self.scan(self.user_message(STAMP, "$review-pr https://example.test/pull/1"),
                           self.user_message("2026-11-02T10:00:00.054Z", "<skill>\n<name>review-pr</name>\n</skill>"))
        self.assertEqual([(event["skill"], event["how"]) for event in events], [("review-pr", "user")])

    def test_handoff_summaries_are_not_read_as_typed_commands(self):
        self.assertEqual(self.scan(self.user_message(STAMP, "[Historical user] /done ran here")), [])

    CHILD_META = {"type": "session_meta", "payload": {"id": "child", "cwd": "/w/app", "source": {
        "subagent": {"thread_spawn": {"parent_thread_id": "parent"}}}}}

    def test_spawned_agent_replaying_the_parent_prompt_adds_no_typed_use(self):
        self.assertEqual(self.scan(self.CHILD_META, self.user_message(STAMP, "$grill-me lets plan")), [])

    def test_spawned_agent_skill_reads_keep_its_own_thread_until_folded(self):
        read = {"type": "response_item", "timestamp": STAMP, "payload": {
            "type": "function_call", "call_id": "c2", "arguments": json.dumps({"cmd": "cat ~/.codex/skills/done/SKILL.md"})}}
        self.assertEqual([event["session"] for event in self.scan(self.CHILD_META, read)], ["child"])

    def test_nested_spawns_fold_to_the_root_thread(self):
        root = skill_usage.root_resolver({"grandchild": "child", "child": "root", "root": None})
        self.assertEqual(root("grandchild"), "root")

    def test_string_subagent_source_keeps_the_rollouts_own_thread(self):
        meta = {"payload": {"id": "review-thread", "source": {"subagent": "review"}}}
        self.assertEqual(skill_usage.codex_thread(meta, "fallback")[:2], ("review-thread", None))


class OpenCodeDatabaseTest(unittest.TestCase):
    def scan(self, statements):
        with tempfile.TemporaryDirectory() as directory:
            db_path = pathlib.Path(directory) / "opencode.db"
            database = sqlite3.connect(db_path)
            for statement, *parameters in statements:
                database.execute(statement, *parameters)
            database.commit()
            database.close()
            return skill_usage.scan_opencode(db_path, SINCE)

    V2_TABLES = [
        ("create table session_v2 (id text, directory text, parent_id text)",),
        ("create table session_part (message_id text, session_id text, ordinal integer, type text, time_created integer, data text)",),
        ("create table session_message (id text, session_id text, type text, time_created integer, data text)",),
        ("insert into session_v2 values ('root', '/w/app', null), ('child', '/w/app', 'root')",),
    ]

    def test_newer_session_part_rows_name_the_skill_under_input_id(self):
        events = self.scan(self.V2_TABLES + [(
            "insert into session_part values ('m1', 'root', 0, 'tool', ?, ?)",
            (CREATED_MS, json.dumps({"name": "skill", "state": {"input": {"id": "review-pr"}}})))])
        self.assertEqual([(event["skill"], event["cwd"]) for event in events], [("review-pr", "/w/app")])

    def test_newer_user_messages_count_their_selected_skills_as_typed(self):
        events = self.scan(self.V2_TABLES + [(
            "insert into session_message values ('m2', 'root', 'user', ?, ?)",
            (CREATED_MS, json.dumps({"text": "$standup", "skills": [{"id": "standup"}]})))])
        self.assertEqual([(event["skill"], event["how"]) for event in events], [("standup", "user")])

    def test_malformed_user_message_data_is_skipped(self):
        events = self.scan(self.V2_TABLES + [(
            "insert into session_message values ('m4', 'root', 'user', ?, '{truncated')", (CREATED_MS,))])
        self.assertEqual(events, [])

    def test_child_session_counts_toward_its_root_session(self):
        events = self.scan(self.V2_TABLES + [(
            "insert into session_part values ('m3', 'child', 0, 'tool', ?, ?)",
            (CREATED_MS, json.dumps({"name": "skill", "state": {"input": {"id": "done"}}})))])
        self.assertEqual([event["session"] for event in events], ["root"])

    def test_older_part_rows_name_the_skill_under_input_id(self):
        events = self.scan([
            ("create table session (id text, directory text, parent_id text)",),
            ("create table part (id text, message_id text, session_id text, time_created integer, data text)",),
            ("insert into session values ('s1', '/w/app', null)",),
            ("insert into part values ('p2', 'm1', 's1', ?, ?)", (CREATED_MS, json.dumps(
                {"type": "tool", "tool": "skill", "state": {"input": {"id": "done"}}}))),
        ])
        self.assertEqual([(event["skill"], event["how"]) for event in events], [("done", "model")])

    def test_reading_a_skill_file_directly_counts_as_a_load(self):
        events = self.scan([
            ("create table session (id text, directory text, parent_id text)",),
            ("create table part (id text, message_id text, session_id text, time_created integer, data text)",),
            ("insert into session values ('s1', '/w/app', null)",),
            ("insert into part values ('p1', 'm1', 's1', ?, ?)", (CREATED_MS, json.dumps(
                {"type": "tool", "tool": "read", "state": {"input": {"filePath": "/Users/x/.agents/skills/done/SKILL.md"}}}))),
        ])
        self.assertEqual([(event["skill"], event["how"]) for event in events], [("done", "file-read")])


class SummarizeTest(unittest.TestCase):
    def test_parent_and_subagent_loads_in_one_session_count_as_one_session(self):
        events = [skill_usage.make_event("claude", "parent", "/w/app", STAMP, "rams", "model", key)
                  for key in ("parent-call", "subagent-call")]
        rows = skill_usage.summarize(events, {})
        self.assertEqual([(row["name"], row["sessions"], row["claude"]) for row in rows], [("rams", 1, 1)])

    def test_automated_and_authoring_sessions_count_only_in_their_own_columns(self):
        skill_usage.classify_cwd.cache_clear()
        self.addCleanup(skill_usage.classify_cwd.cache_clear)
        events = [skill_usage.make_event("codex", "s1", "/tmp/job", "2026-11-02T10:00:00Z", "rams", "user", "k1"),
                  skill_usage.make_event("claude", "s2", "/Users/x/code/skills", "2026-11-02T10:00:00Z", "rams", "model", "k2"),
                  skill_usage.make_event("claude", "s3", "/w/app", "2026-11-01T10:00:00Z", "rams", "model", "k3")]
        with mock.patch.object(skill_usage, "AUTHORING_ROOTS", {pathlib.PurePath("/Users/x/code/skills")}):
            row = skill_usage.summarize(events, {})[0]
        columns = {key: row[key] for key in ("sessions", "automated", "authoring", "typed", "last")}
        self.assertEqual(columns, {"sessions": 1, "automated": 1, "authoring": 1, "typed": 0, "last": "2026-11-01"})

    def test_typed_name_that_is_neither_installed_nor_loaded_adds_no_row(self):
        events = [skill_usage.make_event("codex", "s1", "/w/app", STAMP, "ghost-skill", "user", "k1")]
        self.assertEqual(skill_usage.summarize(events, {}), [])


class ClassifyTest(unittest.TestCase):
    def setUp(self):
        skill_usage.classify_cwd.cache_clear()
        self.addCleanup(skill_usage.classify_cwd.cache_clear)

    def test_reqlook_review_worktrees_are_automated(self):
        self.assertEqual(skill_usage.classify_cwd("/Users/x/.reqlook/worktrees/org/repo/pr-12")[0], "automated")

    def test_sessions_inside_this_checkout_are_authoring(self):
        with mock.patch.object(skill_usage, "AUTHORING_ROOTS", {pathlib.PurePath("/Users/x/code/skills")}):
            self.assertEqual(skill_usage.classify_cwd("/Users/x/code/skills/tools/eval")[0], "authoring")

    def test_unrelated_repo_named_like_this_one_is_interactive(self):
        with mock.patch.object(skill_usage, "AUTHORING_PROJECTS", {"skills"}):
            self.assertEqual(skill_usage.classify_cwd("/home/u/other/skills")[0], "interactive")

    def patch_worktrees(self):
        self.enterContext(mock.patch.object(skill_usage, "AUTHORING_PROJECTS", {"skills"}))
        self.enterContext(mock.patch.object(skill_usage, "T3_WORKTREES_DIR", pathlib.PurePath("/Users/x/.t3/worktrees")))

    def test_deleted_worktree_of_this_repo_is_authoring(self):
        self.patch_worktrees()
        self.assertEqual(skill_usage.classify_cwd("/Users/x/.t3/worktrees/skills/t3-gone"), ("authoring", "skills"))

    def test_worktree_shaped_path_outside_home_is_interactive(self):
        self.patch_worktrees()
        self.assertEqual(skill_usage.classify_cwd("/mnt/other/.t3/worktrees/skills/t3-abc"), ("interactive", "skills"))

    def test_temporary_checkout_of_this_repo_stays_automated(self):
        with mock.patch.object(skill_usage, "AUTHORING_ROOTS", {pathlib.PurePath("/tmp/skills")}):
            self.assertEqual(skill_usage.classify_cwd("/tmp/skills/tools"), ("automated", None))

    def test_installed_skill_folder_is_an_authoring_root(self):
        self.assertIn(skill_usage.SKILL_DIRS["agents"], skill_usage.AUTHORING_ROOTS)

    def test_temporary_directories_match_at_path_boundaries(self):
        kinds = {cwd: skill_usage.classify_cwd(cwd)[0] for cwd in ("/tmp", "/tmp/job", "/tmp-project/app")}
        self.assertEqual(kinds, {"/tmp": "automated", "/tmp/job": "automated", "/tmp-project/app": "interactive"})

    def test_unknown_cwd_names_no_project(self):
        self.assertEqual(skill_usage.classify_cwd(""), ("interactive", None))

    def test_other_worktrees_name_their_project(self):
        self.assertEqual(skill_usage.classify_cwd("/Users/x/.t3/worktrees/folslate/t3-abc"), ("interactive", "folslate"))


if __name__ == "__main__":
    unittest.main()
