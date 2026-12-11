#!/usr/bin/env python3
"""Number, read and write the /review-pr state file for one PR, and compute finding IDs.

id prints the finding ID of one file, enclosing symbol and rule class, as finding-state-schema.md defines it.
migrate-ids recomputes every stored finding ID that is not the hash of its identity fields, merging collisions, before a run reads the state.
round prints CURRENT_ROUND, one past the highest round the viewer posted on the PR or recorded in the state file.
read prints the state as JSON, converting a legacy YAML state file on every read until write saves JSON.
write validates a new state and, holding a lock on the state directory, replaces the file atomically, refusing to lower last_round, drop a stored finding or top-level block, or name another PR.
Exits 2 with one line per problem on stderr, or 3 when a legacy YAML state file does not convert cleanly.
"""

import argparse
import contextlib
import fcntl
import hashlib
import json
import os
import pathlib
import re
import subprocess
import sys
import tempfile

STATUSES = ["active", "resolved", "dismissed", "wontfix", "regression"]
STATUS_RANK = {"resolved": 0, "dismissed": 1, "wontfix": 1, "regression": 2, "active": 2}
IDENTITY_FIELDS = ["file", "enclosing_symbol", "rule_class"]
RUN_MARKER_ROUND = re.compile(r"review-pr:run [^>]*round=([0-9]{1,6})(?![0-9])")
REPO_NAME = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")
PROBLEM_EXIT = 2
COMMAND_TIMEOUT_SECONDS = 60
LEGACY_EXIT = 3
REPAIR_ADVICE = "if a newer ruby parses it, put that ruby first on PATH; otherwise repair the file in place until review_state.py read converts it"
RUBY_ADVICE = "put a working ruby first on PATH, which converts it"
STOP_ADVICE = "stop and report it, never delete or replace it"
YAML_TO_JSON = """
require "yaml"
require "json"
typed_keys = %w[pr last_round round round_first_seen round_resolved github_comment_id handled]
null_text = /\\A(~|null|Null|NULL|)\\z/
begin
  stream = Psych.parse_stream(File.read(ARGV[0]))
rescue Psych::SyntaxError => error
  abort "ruby #{RUBY_VERSION} cannot parse it: #{error.message}"
end
abort "it holds #{stream.children.size} YAML documents, expected one" unless stream.children.size == 1
as_text = ->(node) do
  return unless node.is_a?(Psych::Nodes::Scalar) && node.plain && !node.value.match?(null_text)
  node.plain = false
  node.quoted = true
  node.style = Psych::Nodes::Scalar::SINGLE_QUOTED
end
walk = ->(node) do
  case node
  when Psych::Nodes::Mapping
    node.children.each_slice(2) { |key, value| as_text.(value) unless typed_keys.include?(key.value) }
  when Psych::Nodes::Sequence
    node.children.each(&as_text)
  end
  (node.children || []).each(&walk)
end
walk.(stream)
puts JSON.generate(YAML.safe_load(stream.to_yaml))
"""


class StateError(Exception):
    def __init__(self, message, exit_code=PROBLEM_EXIT):
        super().__init__(message)
        self.exit_code = exit_code


def finding_id(file, enclosing_symbol, rule_class):
    return hashlib.sha1(f"{file}::{enclosing_symbol}::{rule_class}".encode("utf-8")).hexdigest()[:10]


def identity_id(finding):
    return finding_id(*(finding[field] for field in IDENTITY_FIELDS))


def run_marker(head_sha, round_number):
    return f"<!-- review-pr:run sha={head_sha} round={round_number} -->"


def run_command(arguments, failure):
    try:
        return subprocess.run(arguments, capture_output=True, text=True, check=False, timeout=COMMAND_TIMEOUT_SECONDS)
    except FileNotFoundError:
        raise failure(f"{arguments[0]} is not installed", False)
    except subprocess.TimeoutExpired:
        raise failure(f"{arguments[0]} did not finish within {COMMAND_TIMEOUT_SECONDS} seconds", True)
    except OSError as error:
        raise failure(f"{arguments[0]} could not run: {error.strerror or error}", False)


def viewer_login():
    completed = run_command(["gh", "api", "user", "--jq", ".login"],
                            lambda reason, timed_out: StateError(f"{reason}, so the viewer whose rounds count cannot be read"))
    login = completed.stdout.strip()
    if completed.returncode != 0 or not login:
        raise StateError(f"gh api user failed: {completed.stderr.strip() or 'no login returned'}")
    return login


def highest_posted_round(repo, pr):
    viewer = viewer_login()
    completed = run_command(["gh", "pr", "view", str(pr), "--repo", repo, "--json", "reviews"],
                            lambda reason, timed_out: StateError(f"{reason}, so the rounds posted on {repo}#{pr} cannot be read"))
    if completed.returncode != 0:
        raise StateError(f"gh pr view {pr} --repo {repo} failed: {completed.stderr.strip()}")
    try:
        bodies = [review.get("body") or "" for review in json.loads(completed.stdout)["reviews"]
                  if (review.get("author") or {}).get("login") == viewer]
        return max((int(found) for body in bodies for found in RUN_MARKER_ROUND.findall(body)), default=0)
    except (json.JSONDecodeError, KeyError, TypeError, AttributeError) as error:
        raise StateError(f"gh pr view {pr} --repo {repo} returned unreadable reviews: {error!r}")


def empty_state(repo, pr):
    return {"pr": pr, "repo": repo, "findings": [], "last_round": 0}


def legacy_path(path):
    return path.with_suffix(".yml")


def read_text(path):
    try:
        return path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    except (OSError, UnicodeDecodeError) as error:
        raise StateError(f"cannot read state file {path}: {error}; {STOP_ADVICE}")


def legacy_error(path, reason, advice=REPAIR_ADVICE):
    return StateError(f"legacy YAML state {path} does not convert ({reason}); {advice}; never write JSON over it", LEGACY_EXIT)


def convert_legacy(path):
    completed = run_command(["ruby", "-e", YAML_TO_JSON, str(path)], lambda reason, timed_out: legacy_error(path, reason, REPAIR_ADVICE if timed_out else RUBY_ADVICE))
    if completed.returncode != 0:
        raise legacy_error(path, next(iter(completed.stderr.strip().splitlines()), f"ruby exited {completed.returncode}"))
    try:
        return json.loads(completed.stdout)
    except json.JSONDecodeError as error:
        raise legacy_error(path, f"ruby printed no JSON: {error}")


def is_count(value, minimum):
    return isinstance(value, int) and not isinstance(value, bool) and value >= minimum


def shape_problems(state):
    if not isinstance(state, dict):
        return ["it must hold one JSON object"]
    problems = []
    if "pr" in state and not is_count(state["pr"], 1):
        problems.append("pr must be the PR number")
    if not is_count(state.get("last_round"), 0):
        problems.append("last_round must be a whole number")
    if not isinstance(state.get("findings"), list):
        problems.append("findings must be a list")
    return problems


def identity_mismatches(state, repo, pr):
    mismatches = []
    if "pr" in state and state["pr"] != pr:
        mismatches.append((f"PR {state['pr']!r}", f"PR {pr}"))
    if isinstance(state.get("repo"), str) and state["repo"].lower() != repo.lower():
        mismatches.append((state["repo"], repo))
    return mismatches


def load_stored(path):
    text = read_text(path)
    if text is None:
        legacy = legacy_path(path)
        if read_text(legacy) is None:
            return None
        state = convert_legacy(legacy)
        problems = shape_problems(state)
        if problems:
            raise legacy_error(legacy, "; ".join(problems))
        return state
    try:
        state = json.loads(text)
    except json.JSONDecodeError as error:
        raise StateError(f"state file {path} is not valid JSON ({error}); {STOP_ADVICE}")
    problems = shape_problems(state)
    if problems:
        raise StateError("\n".join(f"state file {path}: {problem}; {STOP_ADVICE}" for problem in problems))
    return state


def read_state(path, repo, pr):
    stored = load_stored(path)
    if stored is None:
        return empty_state(repo, pr)
    mismatches = identity_mismatches(stored, repo, pr)
    if mismatches:
        raise StateError("\n".join(f"state file {path} belongs to {stored_value}, not {given}; {STOP_ADVICE}" for stored_value, given in mismatches))
    return stored


def is_identity_value(field, value):
    return isinstance(value, str) and (field == "file" or value.strip() != "")


def finding_problems(index, finding):
    label = f"findings[{index}]"
    if not isinstance(finding, dict):
        return [f"{label} must be an object"]
    problems = [f"{label}.{field} is required" for field in IDENTITY_FIELDS if not is_identity_value(field, finding.get(field))]
    if not isinstance(finding.get("id"), str) or not re.fullmatch(r"[0-9a-f]{10}", finding["id"]):
        problems.append(f"{label}.id must be the 10-hex finding ID from finding-state-schema.md, not a label like S1")
    elif not problems and finding["id"] != (expected := identity_id(finding)):
        problems.append(f"{label}.id {finding['id']} is not the ID of its file, enclosing_symbol and rule_class; "
                        f"write {expected}, as review_state.py id prints, and pass --drop {finding['id']} when the stored state holds it")
    if finding.get("status") not in STATUSES:
        problems.append(f"{label}.status must be one of {STATUSES}")
    return problems


def state_problems(state, minimum_round=1):
    if not isinstance(state, dict):
        return ["the state must be one JSON object"]
    problems = []
    if not is_count(state.get("pr"), 1):
        problems.append("pr must be the PR number")
    if not isinstance(state.get("repo"), str) or not REPO_NAME.fullmatch(state["repo"]):
        problems.append("repo must be <owner>/<name>")
    if not is_count(state.get("last_round"), minimum_round):
        problems.append(f"last_round must be the round this run posted, at least {minimum_round}")
    findings = state.get("findings")
    if not isinstance(findings, list):
        return problems + ["findings must be a list"]
    for index, finding in enumerate(findings):
        problems.extend(finding_problems(index, finding))
    ids = [finding.get("id") for finding in findings if isinstance(finding, dict)]
    problems.extend(f"finding id {finding_id} appears more than once" for finding_id in sorted({i for i in ids if isinstance(i, str) and ids.count(i) > 1}))
    return problems


def stored_ids(state):
    return {str(finding["id"]) for finding in state["findings"] if isinstance(finding, dict) and finding.get("id") is not None}


def history_problems(path, state, drops):
    stored = load_stored(path) or empty_state(state["repo"], state["pr"])
    problems = [f"the new state names {given}, but {path} holds {stored_value}; if {path} is not the state file for {given}, "
                f"stop and report it, otherwise rebuild the new state from review_state.py read"
                for stored_value, given in identity_mismatches(stored, state["repo"], state["pr"])]
    dropped_blocks = sorted(set(stored) - set(state))
    if dropped_blocks:
        problems.append(f"the new state drops stored top-level blocks {', '.join(dropped_blocks)}; carry every stored block forward")
    if state["last_round"] < stored["last_round"]:
        problems.append(f"last_round {state['last_round']} is below round {stored['last_round']} already stored for this PR; "
                        f"rebuild the state from review_state.py read instead of starting over")
    dropped = sorted(stored_ids(stored) - stored_ids(state) - set(drops))
    if dropped:
        problems.append(f"the new state drops stored findings {', '.join(dropped)}; carry every stored entry forward, "
                        f"or pass --drop <id> for each entry Phase 4 step 6 recomputed or removed")
    return problems


def replace_atomically(path, state):
    temporary = None
    try:
        handle, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
        with os.fdopen(handle, "w", encoding="utf-8") as file:
            json.dump(state, file, ensure_ascii=False, indent=2)
            file.write("\n")
            file.flush()
            os.fsync(file.fileno())
        os.replace(temporary, path)
    except OSError as error:
        if temporary is not None:
            pathlib.Path(temporary).unlink(missing_ok=True)
        raise StateError(f"cannot write {path}: {error}; {STOP_ADVICE}")
    sync_directory(path)


def sync_directory(path):
    try:
        directory = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    except OSError as error:
        print(f"saved {path}, but its directory could not be synced to disk: {error}", file=sys.stderr)


@contextlib.contextmanager
def state_directory_lock(path):
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        directory = os.open(path.parent, os.O_RDONLY)
    except OSError as error:
        raise StateError(f"cannot open state directory {path.parent}: {error}; {STOP_ADVICE}")
    try:
        try:
            fcntl.flock(directory, fcntl.LOCK_EX)
        except OSError as error:
            raise StateError(f"cannot lock state directory {path.parent}: {error}; {STOP_ADVICE}")
        yield
    finally:
        os.close(directory)


def write_state(path, state, drops=()):
    problems = state_problems(state)
    if problems:
        raise StateError("\n".join(problems))
    with state_directory_lock(path):
        write_locked(path, state, drops)


def write_locked(path, state, drops):
    problems = history_problems(path, state, drops)
    if problems:
        raise StateError("\n".join(problems))
    replace_atomically(path, state)


def has_identity(finding):
    return isinstance(finding, dict) and all(is_identity_value(field, finding.get(field)) for field in IDENTITY_FIELDS)


def merge_class_sites(first, second):
    handled = {}
    for site in (first or []) + (second or []):
        handled[site["site"]] = handled.get(site["site"], False) or site["handled"]
    return [{"site": site, "handled": is_handled} for site, is_handled in handled.items()] or None


def merge_entries(kept, other):
    if STATUS_RANK.get(other.get("status"), 3) < STATUS_RANK.get(kept.get("status"), 3):
        kept, other = other, kept
    merged = {key: other.get(key) if kept.get(key) is None else kept[key] for key in {**other, **kept}}
    first_seen = [entry["round_first_seen"] for entry in (kept, other) if isinstance(entry.get("round_first_seen"), int)]
    if first_seen:
        merged["round_first_seen"] = min(first_seen)
    if "class_sites" in merged:
        merged["class_sites"] = merge_class_sites(kept.get("class_sites"), other.get("class_sites"))
    has_unhandled_site = any(not site["handled"] for site in merged.get("class_sites") or [])
    if merged.get("status") == "resolved" and has_unhandled_site and other.get("status") != "resolved":
        merged["status"] = other.get("status")
    return merged


def is_site_list(value):
    return value is None or (isinstance(value, list) and all(
        isinstance(site, dict) and isinstance(site.get("site"), str) and isinstance(site.get("handled"), bool) for site in value))


def merge_by_computed_id(findings):
    merged = {}
    thread_ids = {}
    for finding in findings:
        computed = {**finding, "id": identity_id(finding)}
        kept = merged.get(computed["id"])
        if kept is not None and not (is_site_list(finding.get("class_sites")) and is_site_list(kept.get("class_sites"))):
            raise StateError(f"stored finding {finding.get('id')} collides with {computed['id']}, and one of them has class_sites "
                             f"that is not a list of {{site, handled}} entries, so they cannot merge; {STOP_ADVICE}")
        merged[computed["id"]] = computed if kept is None else merge_entries(kept, computed)
        if isinstance(finding.get("github_thread_id"), str):
            thread_ids.setdefault(computed["id"], set()).add(finding["github_thread_id"])
    dropped_threads = [(thread_id, kept_id) for kept_id, threads in thread_ids.items()
                       for thread_id in sorted(threads) if thread_id != merged[kept_id].get("github_thread_id")]
    return list(merged.values()), dropped_threads


def migrate_ids(path, repo, pr):
    with state_directory_lock(path):
        if load_stored(path) is None:
            return [], []
        state = {"pr": pr, "repo": repo, **read_state(path, repo, pr)}
        findings = state["findings"]
        malformed = [finding for finding in findings if not has_identity(finding)]
        migrated, dropped_threads = merge_by_computed_id([finding for finding in findings if has_identity(finding)])
        old_ids = [str(finding["id"]) for finding in findings if isinstance(finding, dict) and finding.get("id") is not None]
        if not malformed and [finding["id"] for finding in migrated] == old_ids:
            return [], []
        drops = sorted(set(old_ids) - {finding["id"] for finding in migrated})
        new_state = {**state, "findings": migrated}
        problems = state_problems(new_state, minimum_round=0)
        if problems:
            raise StateError("\n".join(problems))
        write_locked(path, new_state, drops)
        return drops, dropped_threads


def current_round(path, repo, pr):
    return max(highest_posted_round(repo, pr), read_state(path, repo, pr)["last_round"]) + 1


def read_input(input_path):
    try:
        return json.loads(pathlib.Path(input_path).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise StateError(f"cannot read {input_path}: {error}")


def run(args):
    if args.command == "id":
        print(finding_id(args.path, args.symbol, args.rule_class))
        return
    path = pathlib.Path(args.file)
    if args.command == "round":
        print(current_round(path, args.repo, args.pr))
    elif args.command == "migrate-ids":
        drops, dropped_threads = migrate_ids(path, args.repo, args.pr)
        for old_id in drops:
            print(f"recomputed or dropped stored finding id {old_id}", file=sys.stderr)
        for thread_id, kept_id in dropped_threads:
            print(f"merged into {kept_id}, which no longer names thread {thread_id}", file=sys.stderr)
    elif args.command == "read":
        print(json.dumps(read_state(path, args.repo, args.pr), ensure_ascii=False, indent=2))
    else:
        write_state(path, read_input(args.input), args.drop)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    identity = commands.add_parser("id")
    identity.add_argument("--path", required=True, help="the finding's repo-relative file")
    identity.add_argument("--symbol", required=True, help="its enclosing symbol, or <module>")
    identity.add_argument("--rule-class", required=True, help="its rule_class slug")
    for name in ["round", "migrate-ids", "read"]:
        command = commands.add_parser(name)
        command.add_argument("--repo", required=True, help="<owner>/<name>")
        command.add_argument("--pr", type=int, required=True, help="PR number")
        command.add_argument("--file", required=True, help="$STATE_FILE")
    write = commands.add_parser("write")
    write.add_argument("--file", required=True, help="$STATE_FILE")
    write.add_argument("--input", required=True, help="JSON file holding the complete new state")
    write.add_argument("--drop", action="append", default=[], help="a stored finding id this write removes on purpose")
    args = parser.parse_args(argv)
    try:
        run(args)
    except StateError as error:
        print(error, file=sys.stderr)
        return error.exit_code
    return 0


if __name__ == "__main__":
    sys.exit(main())
