"""Count which skills Claude Code, Codex and OpenCode loaded, per skill, from local session logs."""
import argparse
import collections
import functools
import json
import pathlib
import re
import sqlite3
import subprocess
import sys
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, timedelta, timezone

import harness

HOME = pathlib.Path.home()
CLAUDE_PROJECTS_DIR = HOME / ".claude" / "projects"
CODEX_SESSIONS_DIR = HOME / ".codex" / "sessions"
OPENCODE_DB = HOME / ".local" / "share" / "opencode" / "opencode.db"
SKILL_DIRS = {
    "agents": HOME / ".agents" / "skills",
    "claude": HOME / ".claude" / "skills",
    "codex": HOME / ".codex" / "skills",
    "opencode": HOME / ".config" / "opencode" / "skills",
}
CLAUDE_COMMANDS_DIR = HOME / ".claude" / "commands"
REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
REPO_SKILLS_DIR = REPO_ROOT / "skills"
DEFAULT_WINDOW_DAYS = 182

SKILL_PATH_RE = re.compile(r"(?:\.codex|\.agents|\.claude|\.config/opencode)/skills/([A-Za-z0-9_.-]+)/SKILL\.md")
SHELL_SEGMENT_RE = re.compile(r";|&&|\|\||\||\\n|\n")
SHELL_READ_RE = re.compile(r"(?:^\s*\\*[\"']|^|[\s(]|(?:-\w*c\s+|[:,\[]\s*)\\*[\"'])(?:cat|head|tail|less|bat|nl|sed\s+-n|rg\s+(?:-[\w-]+\s+)*\\*[\"']\^\\*[\"'])\s")
COMMAND_NAME_RE = re.compile(r"<command-name>/?([A-Za-z0-9_.:-]+)</command-name>")
LEADING_COMMAND_RE = re.compile(r"^\s*[/$]([a-z][a-z0-9_-]+)")
INJECTED_SKILL_RE = re.compile(r"<skill>\s*<name>([A-Za-z0-9_.:-]+)</name>")
CODEX_CALL_TYPES = ("function_call", "custom_tool_call", "local_shell_call")
CODEX_CONTEXT_PREFIXES = ("[Historical", "Context handoff", "# AGENTS.md", "<environment_context>")
AUTOMATED_CWD_MARKERS = ("/.reqlook/worktrees/", "/scratchpad/")
AUTOMATED_CWD_ROOTS = tuple(pathlib.PurePath(root) for root in ("/private/tmp", "/tmp", "/var/folders", "/private/var/folders"))
T3_WORKTREE_RE = re.compile(r"/\.t3/worktrees/([^/]+)")
T3_WORKTREES_DIR = HOME / ".t3" / "worktrees"


def main_checkout(root):
    result = subprocess.run(["git", "-C", str(root), "rev-parse", "--path-format=absolute", "--git-common-dir"],
                            capture_output=True, text=True)
    return pathlib.Path(result.stdout.strip()).parent if result.returncode == 0 else root


MAIN_CHECKOUT = main_checkout(REPO_ROOT)
AUTHORING_ROOTS = {REPO_ROOT, MAIN_CHECKOUT, SKILL_DIRS["agents"]}
AUTHORING_PROJECTS = {MAIN_CHECKOUT.name}


def make_event(tool, session, cwd, timestamp, skill, how, key):
    return dict(tool=tool, session=session, cwd=cwd or "", ts=timestamp, skill=skill.split(":")[-1], how=how, key=key)


def parse_line(line):
    try:
        return json.loads(line)
    except json.JSONDecodeError:
        return None


def skill_files_read(text, is_shell):
    if not is_shell:
        return list(dict.fromkeys(SKILL_PATH_RE.findall(text)))
    names = [name for segment in SHELL_SEGMENT_RE.split(text) if SHELL_READ_RE.search(segment)
             for name in SKILL_PATH_RE.findall(segment)]
    return list(dict.fromkeys(names))


def scan_claude_file(path, since):
    fallback_session = pathlib.Path(path).stem
    events = []
    with open(path, errors="replace") as handle:
        for line in handle:
            if '"Skill"' not in line and "<command-name>" not in line and "SKILL.md" not in line:
                continue
            record = parse_line(line)
            if record and record.get("timestamp", "") >= since:
                events.extend(claude_record_events(record, record.get("sessionId") or fallback_session))
    return events


def claude_record_events(record, session):
    cwd = record.get("cwd")
    timestamp = record.get("timestamp", "")
    content = (record.get("message") or {}).get("content")
    events = []
    if record.get("type") == "assistant" and isinstance(content, list):
        for index, name in enumerate(harness.parse_skill_names(record)):
            if name:
                events.append(make_event("claude", session, cwd, timestamp, name, "model", f"{record.get('uuid')}:{index}"))
        for block in content:
            if block.get("type") == "tool_use" and block.get("name") in ("Read", "Bash"):
                for name in skill_files_read(json.dumps(block.get("input")), block.get("name") == "Bash"):
                    events.append(make_event("claude", session, cwd, timestamp, name, "file-read", f"{block.get('id')}:{name}"))
    if record.get("type") == "user" and not record.get("isSidechain"):
        text = content if isinstance(content, str) else " ".join(
            block.get("text", "") for block in content or [] if isinstance(block, dict))
        for name in COMMAND_NAME_RE.findall(text):
            events.append(make_event("claude", session, cwd, timestamp, name, "user", f"{record.get('uuid')}:{name}"))
    return events


def codex_thread(meta, fallback_thread):
    payload = meta.get("payload") or {}
    source = payload.get("source")
    subagent = source.get("subagent") if isinstance(source, dict) else None
    spawn = subagent.get("thread_spawn") if isinstance(subagent, dict) else None
    parent = spawn.get("parent_thread_id") if isinstance(spawn, dict) else None
    return payload.get("id") or fallback_thread, parent, payload.get("cwd", "")


def codex_thread_link(path):
    fallback_thread = pathlib.Path(path).stem[-36:]
    with open(path, errors="replace") as handle:
        for line in handle:
            if '"session_meta"' in line:
                thread, parent, _ = codex_thread(parse_line(line) or {}, fallback_thread)
                return thread, parent
    return fallback_thread, None


def scan_codex_file(path, since):
    session = pathlib.Path(path).stem[-36:]
    parent = None
    cwd = ""
    has_meta = False
    previous_typed = set()
    events = []
    with open(path, errors="replace") as handle:
        for line in handle:
            if '"session_meta"' in line and not has_meta:
                has_meta = True
                session, parent, cwd = codex_thread(parse_line(line) or {}, session)
                continue
            if '"response_item"' not in line or ("SKILL.md" not in line and '"user"' not in line):
                continue
            record = parse_line(line)
            if not record or record.get("timestamp", "") < since:
                continue
            payload = record.get("payload") or {}
            if payload.get("type") == "message" and payload.get("role") == "user":
                if parent:
                    continue
                typed, injected = codex_user_names(payload)
                names = typed | (injected - previous_typed)
                previous_typed = typed
                events.extend(make_event("codex", session, cwd, record["timestamp"], name, "user",
                                         f"{session}:{record['timestamp']}:{name}") for name in names)
            else:
                events.extend(codex_call_events(record, session, cwd))
    return events


def codex_call_events(record, session, cwd):
    payload = record.get("payload") or {}
    if payload.get("type") not in CODEX_CALL_TYPES:
        return []
    call_text = json.dumps(payload.get("arguments") or payload.get("input") or payload.get("action"))
    call_id = payload.get("call_id") or payload.get("id")
    return [make_event("codex", session, cwd, record.get("timestamp", ""), name, "file-read", f"{call_id}:{name}")
            for name in skill_files_read(call_text, is_shell=True)]


def codex_user_names(payload):
    typed, injected = set(), set()
    for part in payload.get("content", []):
        text = part.get("text", "")
        if text.startswith(CODEX_CONTEXT_PREFIXES):
            continue
        injected |= set(INJECTED_SKILL_RE.findall(text))
        typed |= typed_skill_names(text) - injected
    return typed, injected


def typed_skill_names(text):
    names = set(INJECTED_SKILL_RE.findall(text)) | set(COMMAND_NAME_RE.findall(text))
    leading = LEADING_COMMAND_RE.match(text)
    if leading:
        names.add(leading.group(1))
    return names


def root_resolver(parents):
    def root(session):
        seen = set()
        while parents.get(session) and session not in seen:
            seen.add(session)
            session = parents[session]
        return session

    return root


def root_sessions(database, tables):
    parents, directories = {}, {}
    for table in ("session", "session_v2"):
        if table in tables:
            for session, directory, parent in database.execute(f"select id, directory, parent_id from {table}"):
                directories[session] = directory
                parents[session] = parent
    return root_resolver(parents), directories


def opencode_queries(tables):
    queries = []
    if "part" in tables:
        queries.append(("model", """select id, session_id, time_created,
            coalesce(json_extract(data,'$.state.input.name'), json_extract(data,'$.state.input.id'))
            from part where time_created >= ? and json_extract(data,'$.tool')='skill'"""))
        queries.append(("file-read", """select id, session_id, time_created, json_extract(data,'$.tool')||' '||json_extract(data,'$.state.input')
            from part where time_created >= ? and json_extract(data,'$.tool') in ('read','bash') and data like '%SKILL.md%'"""))
    if "session_part" in tables:
        queries.append(("model", """select message_id||':'||ordinal, session_id, time_created,
            coalesce(json_extract(data,'$.state.input.name'), json_extract(data,'$.state.input.id'))
            from session_part where type='tool' and time_created >= ? and json_extract(data,'$.name')='skill'"""))
        queries.append(("file-read", """select message_id||':'||ordinal, session_id, time_created,
            json_extract(data,'$.name')||' '||json_extract(data,'$.state.input')
            from session_part where type='tool' and time_created >= ? and json_extract(data,'$.name') in ('read','shell')
            and data like '%SKILL.md%'"""))
    if {"part", "message"} <= tables:
        queries.append(("user", """select p.id, p.session_id, p.time_created, json_extract(p.data,'$.text')
            from part p join message m on m.id = p.message_id
            where p.time_created >= ? and json_extract(p.data,'$.type')='text' and json_extract(m.data,'$.role')='user'"""))
    if "session_message" in tables:
        queries.append(("user-v2", """select id, session_id, time_created, data
            from session_message where type='user' and time_created >= ?"""))
    return queries


def opencode_skill_names(how, value):
    if not value:
        return []
    if how == "user":
        return sorted(typed_skill_names(value))
    if how == "user-v2":
        message = parse_line(value)
        if not isinstance(message, dict):
            return []
        selected = {skill.get("id") for skill in message.get("skills") or [] if isinstance(skill, dict)}
        return sorted((selected | typed_skill_names(message.get("text") or "")) - {None})
    if how == "file-read":
        tool, _, tool_input = value.partition(" ")
        return skill_files_read(tool_input, is_shell=tool != "read")
    return [value]


def scan_opencode(db_path, since):
    since_ms = int(datetime.fromisoformat(since).replace(tzinfo=timezone.utc).timestamp() * 1000)
    database = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    tables = {row[0] for row in database.execute("select name from sqlite_master where type='table'")}
    root, directories = root_sessions(database, tables)
    events = []
    for how, query in opencode_queries(tables):
        for key, session, created_ms, value in database.execute(query, (since_ms,)):
            timestamp = datetime.fromtimestamp(created_ms / 1000, timezone.utc).isoformat()
            events.extend(make_event("opencode", root(session), directories.get(session), timestamp, name,
                                     how.removesuffix("-v2"), f"{key}:{name}")
                          for name in opencode_skill_names(how, value))
    database.close()
    return events


@functools.lru_cache(maxsize=None)
def project_of(cwd):
    worktree = T3_WORKTREE_RE.search(cwd)
    if worktree:
        return worktree.group(1)
    path = pathlib.Path(cwd)
    for folder in (path, *path.parents):
        if (folder / ".git").exists():
            return folder.name
    return path.name


@functools.lru_cache(maxsize=None)
def classify_cwd(cwd):
    if not cwd:
        return "interactive", None
    path = pathlib.PurePath(cwd)
    if any(marker in cwd for marker in AUTOMATED_CWD_MARKERS) or any(path.is_relative_to(root) for root in AUTOMATED_CWD_ROOTS):
        return "automated", None
    project = project_of(cwd)
    is_worktree_of_this_repo = any(path.is_relative_to(T3_WORKTREES_DIR / name) for name in AUTHORING_PROJECTS)
    if is_worktree_of_this_repo or any(path.is_relative_to(root) for root in AUTHORING_ROOTS):
        return "authoring", project
    return "interactive", project


def installed_skills():
    inventory = collections.defaultdict(lambda: dict(locations=set(), is_manual_only=False))
    for location, root in SKILL_DIRS.items():
        for skill_file in root.glob("*/SKILL.md"):
            entry = inventory[skill_file.parent.name]
            entry["locations"].add(location)
            frontmatter = skill_file.read_text(errors="replace").split("\n---", 1)[0]
            entry["is_manual_only"] |= bool(re.search(r"^disable-model-invocation:\s*true", frontmatter, re.M))
    for command_file in CLAUDE_COMMANDS_DIR.glob("*.md"):
        inventory[command_file.stem]["locations"].add("claude-command")
    return inventory


def deduplicate(events):
    seen = set()
    for event in events:
        identity = (event["tool"], event["how"], event["key"])
        if identity not in seen:
            seen.add(identity)
            yield event


def summarize(events, inventory):
    tool_called = {event["skill"] for event in events if event["how"] != "user"}
    known = set(inventory) | tool_called
    usage = collections.defaultdict(lambda: dict(sessions=set(), by_tool=collections.Counter(), projects=set(),
                                                 typed=0, automated=set(), authoring=set(), last=""))
    for event in events:
        if event["skill"] not in known:
            continue
        kind, project = classify_cwd(event["cwd"])
        stats = usage[event["skill"]]
        session_id = f"{event['tool']}:{event['session']}"
        if kind != "interactive":
            stats[kind].add(session_id)
            continue
        if session_id not in stats["sessions"]:
            stats["by_tool"][event["tool"]] += 1
        stats["sessions"].add(session_id)
        if project:
            stats["projects"].add(project)
        stats["typed"] += event["how"] == "user"
        stats["last"] = max(stats["last"], event["ts"][:10])
    rows = [usage_row(name, usage.get(name), inventory.get(name)) for name in known]
    return sorted(rows, key=lambda row: (-row["sessions"], -row["automated"], row["name"]))


def usage_row(name, stats, entry):
    stats = stats or dict(sessions=(), by_tool={}, projects=(), typed=0, automated=(), authoring=(), last="")
    return dict(
        name=name,
        installed=sorted(entry["locations"]) if entry else [],
        is_own=(REPO_SKILLS_DIR / name / "SKILL.md").exists(),
        is_manual_only=bool(entry and entry["is_manual_only"]),
        sessions=len(stats["sessions"]),
        claude=stats["by_tool"].get("claude", 0),
        codex=stats["by_tool"].get("codex", 0),
        opencode=stats["by_tool"].get("opencode", 0),
        projects=len(stats["projects"]),
        typed=stats["typed"],
        automated=len(stats["automated"]),
        authoring=len(stats["authoring"]),
        last=stats["last"],
    )


def recent_logs(directory, cutoff):
    return [str(path) for path in directory.glob("**/*.jsonl") if path.stat().st_mtime >= cutoff]


def coverage_line(tool, location, is_present, scanned, event_count):
    if not is_present:
        return f"{tool}: {location} missing, column not counted"
    warning = ", none found so check whether the log format changed" if scanned and not event_count else ""
    return f"{tool}: {scanned} scanned in {location}, {event_count} skill events{warning}"


def collect(since):
    cutoff = datetime.fromisoformat(since).replace(tzinfo=timezone.utc).timestamp()
    claude_files = recent_logs(CLAUDE_PROJECTS_DIR, cutoff)
    codex_files = recent_logs(CODEX_SESSIONS_DIR, cutoff)
    all_codex_files = [str(path) for path in CODEX_SESSIONS_DIR.glob("**/*.jsonl")]
    with ProcessPoolExecutor() as pool:
        claude_events = [event for batch in pool.map(scan_claude_file, claude_files, [since] * len(claude_files), chunksize=8)
                         for event in batch]
        codex_events = [event for batch in pool.map(scan_codex_file, codex_files, [since] * len(codex_files), chunksize=8)
                        for event in batch]
        codex_root = root_resolver(dict(pool.map(codex_thread_link, all_codex_files, chunksize=32)))
    for event in codex_events:
        event["session"] = codex_root(event["session"])
    has_opencode = OPENCODE_DB.exists()
    opencode_events = scan_opencode(OPENCODE_DB, since) if has_opencode else []
    events = list(deduplicate(claude_events + codex_events + opencode_events))
    counts = collections.Counter(event["tool"] for event in events)
    coverage = [
        coverage_line("claude", CLAUDE_PROJECTS_DIR, CLAUDE_PROJECTS_DIR.is_dir(), len(claude_files), counts["claude"]),
        coverage_line("codex", CODEX_SESSIONS_DIR, CODEX_SESSIONS_DIR.is_dir(), len(codex_files), counts["codex"]),
        coverage_line("opencode", OPENCODE_DB, has_opencode, 1, counts["opencode"]),
    ]
    return events, coverage


def print_table(rows):
    print(f"{'skill':38} {'sess':>5} {'claude':>6} {'codex':>5} {'opencd':>6} {'proj':>4} {'typed':>5} {'auto':>5} {'auth':>4} {'last':>10}  installed")
    for row in rows:
        flags = (" own" if row["is_own"] else "") + (" manual" if row["is_manual_only"] else "")
        print(f"{row['name']:38} {row['sessions']:5} {row['claude']:6} {row['codex']:5} {row['opencode']:6} "
              f"{row['projects']:4} {row['typed']:5} {row['automated']:5} {row['authoring']:4} {row['last']:>10}  "
              f"{','.join(row['installed']) or '-'}{flags}")


def main():
    default_since = (datetime.now(timezone.utc) - timedelta(days=DEFAULT_WINDOW_DAYS)).date().isoformat()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--since", default=default_since, help="first UTC day to count, YYYY-MM-DD")
    parser.add_argument("--json", type=pathlib.Path, help="also write the per-skill rows here")
    args = parser.parse_args()
    events, coverage = collect(args.since)
    print("\n".join(coverage), file=sys.stderr)
    rows = summarize(events, installed_skills())
    print_table(rows)
    if args.json:
        args.json.write_text(json.dumps(rows, indent=1))


if __name__ == "__main__":
    main()
