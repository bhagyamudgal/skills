# Phase 1 context detail

### Build the prior-review timeline

Fetch all reviews, not just the latest. The critic tracks which findings came up at which commit, whether they resolved, and whether an unresolved finding still holds on the current head.

```bash
gh api graphql -f query='
query($owner:String!, $repo:String!, $num:Int!, $after:String = null) {
  repository(owner:$owner, name:$repo) {
    pullRequest(number:$num) {
      reviewThreads(first:100, after:$after) {
        pageInfo { hasNextPage endCursor }
        nodes {
          id isResolved isOutdated path line subjectType
          comments(first:20) {
            pageInfo { hasNextPage endCursor }
            nodes {
              databaseId author { __typename login } body createdAt
              pullRequestReview { id submittedAt commit { oid } state }
            }
          }
        }
      }
    }
  }
}' -f owner=<owner> -f repo=<repo> -F num=<num>   # -f for String!, -F for Int!
```

Paginate: while `pageInfo.hasNextPage` is true, repeat with `-f after=<endCursor>` and accumulate every page before building the timeline. Past 100 threads an unpaginated fetch silently drops history the dedupe needs.

Paginate thread comments the same way, per thread. After the thread list is complete, for every thread whose comments `pageInfo.hasNextPage` is true, fetch the remaining pages before classifying anything:

```bash
gh api graphql -f query='
query($threadId:ID!, $after:String = null) {
  node(id:$threadId) {
    ... on PullRequestReviewThread {
      comments(first:100, after:$after) {
        pageInfo { hasNextPage endCursor }
        nodes {
          databaseId author { __typename login } body createdAt
          pullRequestReview { id submittedAt commit { oid } state }
        }
      }
    }
  }
}' -f threadId=<thread id> -f after=<endCursor>
```

Accumulate every page per thread. Never classify a thread as having no human reply while its comments connection still has an unfetched page: an unseen page may hold the rationale.

Build:

```
prior_findings:
  - thread_id: <PRRT_...>
    first_raised_at: <review_id>
    first_raised_commit: <sha>
    file: <path>
    line: <post-image line at the time, absent for file-level threads>
    is_resolved: <bool>
    is_outdated: <bool: later commits invalidated the line>
    author_login: <thread author login>
    body_excerpt: <first 200 chars>
    owned_by_viewer: <bool: the first comment's author is VIEWER>
    marker_id: <finding_id from the first comment's review-pr:finding marker, or none>
    marker_rule: <rule_class from that marker, or none>
    severity: <Critical | Serious | Moderate | Minor from the first comment's header, viewer-owned threads only>
    duplicate_of: <thread_id of the original this thread duplicates, or none; see "Match findings to `/review-pr` threads">
    author_rationale: <none | design-decision | out-of-scope | refuted-with-evidence | fix-promised | disputed, read from the newest human reply AFTER the first comment that takes a position on the finding; a reply that only thanks or acknowledges, such as "Thanks", is skipped, while one that concedes, such as "you're right", sets none>
    rationale_pointer: <doc path, ADR, issue number, test name, measurement, or file:line cited in the reply, else the head file:line that confirms its claim, or none>
    rationale_reply: <full text of the human reply that set author_rationale, or none>
    rationale_comment_id: <databaseId of that reply, or none>
    resolution_state: open | resolved | outdated | stale
```

This enables (a) accurate dedupe in Phase 3, (b) reply-aware reopening. A **human reply** is a comment after the first whose author `__typename` is not `Bot` and whose body carries no `review-pr:` marker, excluding the `/review-pr` `Tracked in <issue URL>` reply (a `VIEWER` comment on a thread whose first comment carries `review-pr:origin=pre-existing`).

`ANSWERED_COMMENTS` maps each author comment `/review-pr` already answered to the answer's kind. Read it from `VIEWER` content outside `PENDING` reviews only, since a leftover draft was never published: thread comments carrying `<!-- review-pr:reply to=<id> kind=<kind> -->`, and review bodies carrying `<!-- review-pr:answered <id>=<kind> ... -->`. Fetch the reviews once here, into a file, since each shell call starts fresh; the response includes the viewer's pending reviews:

```bash
REVIEWS_FILE="${TMPDIR:-/tmp}/review-pr-<owner>-<repo>-<pr-number>-reviews.json"
gh pr view <url> --json reviews > "$REVIEWS_FILE" \
  || { echo "GitHub reviews query failed; stop before reading answers" >&2; exit 1; }
```

Each rendered summary carries every prior entry forward, so a body update never loses one. Read every human reply on every prior thread, open or resolved, before any prior finding is carried, re-verified, or re-raised. An author who answers a finding often leaves the thread open for a human reviewer. Code that still exhibits the issue is not by itself grounds to raise it again. A thread is **answered** when its `author_rationale` is out-of-scope (points at a follow-up issue), or design-decision or refuted-with-evidence whose claim checks out at `CURRENT_HEAD`, with or without a pointer (doc, ADR, issue, test, measurement, file:line). Verify "Fixed" (the head contains the change) and "per CLAUDE.md" or "per our policy" (the rule is in `PROJECT_RULES`, read at the base) before believing them. A thread whose `rationale_comment_id` `ANSWERED_COMMENTS` records as `correction` or `needs-pointer` is not answered: `/review-pr` already ruled that reply insufficient. A disagreeing reply whose claim the code contradicts or cannot confirm sets `disputed`, which is not answered; any other reply with no checkable claim sets `none`. Record an answered finding as `dismissed` or `wontfix` in the state file with that rationale in `dismissal_reason` and the code condition it rests on in `depends_on`, and do not re-raise it. "The new commits did not touch this code" is never a reason to re-raise an answered finding. The author already said why the code stays. Re-raise with `Category: Prior-finding-correction` only when the thread is not answered, the reply promised a fix the diff shows never landed, a later commit voided `depends_on`, or you have new evidence that a specific claim in `rationale_reply` is false. A correction on an answered thread quotes the claim it refutes, names the new evidence, and links the prior thread.

### Match findings to `/review-pr` threads

Every thread `/review-pr` posts carries `<!-- review-pr:finding id=<finding_id> rule=<rule_class> -->` in its first comment. Read it into each viewer-owned timeline entry as `marker_id` and `marker_rule`, and read `severity` from the first comment's header (`🔴 **Critical**`, `🟠 **Serious**`, `🟡 **Moderate**`, `🔵 **Minor**`).

A finding **matches** a viewer-owned thread when both name the same file and any one of these holds: the same `marker_id`; the same `marker_rule` and a first comment that describes the same defect; or, for a thread posted before the marker existed, a first comment that describes the same defect on the same symbol. A rule class alone never decides a match, since one file can hold several findings of one class. The line never decides a match, because lines shift between commits. Match against every viewer-owned thread on the PR, open or resolved, from any round or commit, the current head included, so a same-commit rerun finds its own threads too. Among unresolved, non-outdated viewer-owned threads that match each other this way, the oldest is the original and every later one is a **duplicate** of it. A thread marked `origin=pre-existing` is never the original of an unmarked thread: that later thread holds the finding step 4.57 turned introduced, and it counts on its own. A thread whose earlier match was resolved or went outdated is no duplicate: it is the open original now. When a finding posts a new thread over unresolved, outdated viewer-owned matches that hold no human reply, those are **superseded**: critic step 3 lists them in the finding's `supersedes`, and Phase 4 replies on each with a link to the new thread and resolves it (Step 5-superseded and 8g in `github-posting-rerun.md`), so one finding never holds two open threads. Being outdated, they never count in `OPEN_BLOCKERS`.

### Derive `OPEN_BLOCKERS`

From the same list, collect every entry with `is_resolved == false` AND `is_outdated == false`,
keeping its `file`, `line` (absent for file-level threads), `author_login`, and `body_excerpt`.
Copy `line` from GitHub only when `subjectType` is `LINE`. GitHub reports a file-level thread (`subjectType: FILE`) at line 1, so that thread lists `path` alone; never fill in `1` or any other placeholder.
Outdated threads stay out: the code moved under them, so they no longer describe the head
under review. Of those, a viewer-owned thread counts only when it holds an introduced finding at Moderate or above that this PR has not withdrawn. Leave out each viewer-owned thread that:

- is a duplicate. Its group of matching threads counts once, through its original, when any thread in the group would count on its own, so a finding is listed once and a Moderate duplicate of a Minor original still blocks.
- carries `<!-- review-pr:origin=pre-existing -->` in its first comment: that code predates the PR, so its thread is never this PR's to clear.
- carries `<!-- review-pr:blocking=false -->` in its first comment, or opens with a Minor header (threads posted before the marker existed). A Minor finding never blocks, in the round that posts it or any later one. The exceptions are a missing migration `PROJECT_RULES` make blocking, and a thread whose newest viewer-owned comment carrying a `review-pr:reply ... kind=correction` marker lacks `blocking=false`: that correction promoted the finding above Minor, so the thread blocks.
- has its newest human reply recorded in `ANSWERED_COMMENTS` as `accepted`, or matches a thread that does. `/review-pr` already withdrew that finding, even if resolving a thread failed, and the withdrawal covers its duplicates. `/review-pr`'s own reply after it does not change this. A newer human reply, or a later `correction` or `needs-pointer` answer on that thread, puts it back.

A thread another author opened counts when a human opened it, since `/review-pr` cannot grade a person's open question. A bot's thread counts only when its first comment labels the finding Critical or Major, such as CodeRabbit's `🔴 Critical` or `🟠 Major`, or asks only for a missing migration `PROJECT_RULES` make blocking. A bot's Minor, Trivial, or Nitpick thread never blocks. Nor does any thread whose only ask is a missing migration, whoever opened it and whatever its label, unless `PROJECT_RULES` say a missing migration blocks.

Markers live in the comments, so this works before the state file loads and when no state file exists. Dedupe drops re-reported findings by the match rule above, so no duplicate thread opens while a matched `/review-pr` thread is open, other than one marked `origin=pre-existing`, which step 4.57 decides; critic step 3 lists the cases that post again, and it reads `OPEN_BLOCKERS` only to decide them. `OPEN_BLOCKERS` feeds the Phase 3 step 8 and step 9
verdict guards: neither an approve nor a senior-engineer Yes may stand while blockers are open.

### Load review-state (multi-round dedup)

Load `${CLAUDE_SKILL_DIR}/references/finding-state-schema.md` before reading the state file. It defines the schema, the legal `status` values, and the finding-ID strategy every later phase writes against.

```bash
# Local mode: state lives next to the working tree
STATE_FILE=".claude/review-state/<pr-number>.json"
# Cross-repo mode: state is keyed by owner__repo__pr in the user's home
[ "$CROSS_REPO_MODE" = "true" ] && \
  STATE_FILE="$HOME/.claude/review-state/<owner>__<repo>__<pr-number>.json"

STATE_DIR="$(dirname "$STATE_FILE")"
mkdir -p "$STATE_DIR"
# Review state is per-machine scratch, never shared. A self-ignoring dir keeps it
# out of `git status` in repos that DO commit `.claude/` (settings, skills).
[ -f "$STATE_DIR/.gitignore" ] || printf '*\n' > "$STATE_DIR/.gitignore"

STATE_SCRIPT="${CLAUDE_SKILL_DIR:?}/scripts/review_state.py"
python3 "$STATE_SCRIPT" round --repo <owner>/<repo> --pr <pr-number> --file "$STATE_FILE" \
  || { code=$?; echo "round lookup failed (exit $code); stop before reviewing" >&2; exit $code; }
python3 "$STATE_SCRIPT" migrate-ids --repo <owner>/<repo> --pr <pr-number> --file "$STATE_FILE" \
  || { code=$?; echo "finding ID migration failed (exit $code); stop before reviewing" >&2; exit $code; }
HANDOFF_DIR="${STATE_FILE%.json}-handoff"
mkdir -p "$HANDOFF_DIR"
python3 "$STATE_SCRIPT" read --repo <owner>/<repo> --pr <pr-number> --file "$STATE_FILE" > "$HANDOFF_DIR/prior-state.json" \
  || { code=$?; echo "state read failed (exit $code); never continue as if no state exists" >&2; exit $code; }
echo "PRIOR_STATE: $HANDOFF_DIR/prior-state.json"
```

Read the state and the round only through `review_state.py`, never with `cat`, `yq`, or a parser you write. `migrate-ids` rewrites any stored `id` that is not the hash of its `file`, `enclosing_symbol`, and `rule_class`, such as one an older run invented, so this round's suppression and regression sweep match by the computed IDs; colliding entries merge per `finding-state-phase4.md` step 6, entries without identity fields drop, and stderr names each old ID. List each thread stderr says a merge dropped in the terminal report, since nothing resolves it. Its exit codes mean what `read`'s do. The first line printed is `CURRENT_ROUND`, and `PRIOR_STATE` is the JSON file the last line names; each shell call starts fresh, so carry the round from this output and read that file before Phase 2. `read` writes the empty state `{pr, repo, findings: [], last_round: 0}` when this PR has none. When only a legacy `<pr-number>.yml` exists, it converts that file on every read until Phase 4 saves JSON. Exit 3 means the legacy file does not convert: follow the advice on stderr, which names the ruby version, and never write JSON over it. Exit 2 from `round` with a `gh` error on stderr is a GitHub failure: retry once, then stop and report it; the state file is untouched. Any other exit 2 names a corrupt state file or one that belongs to another PR: stop the run and report it, never delete or replace it. `round` prints one past the higher of the viewer's own GitHub `review-pr:run` markers, which it fetches in full itself, and the state file's `last_round`.

The viewer's `review-pr:run` markers on GitHub are the round every machine the viewer runs on shares; the state file is this machine's copy, missing on any other machine or worktree. Another account's markers never count. The state file and cache are keyed by repo and PR only, so two accounts on one worktree share them: the shared `last_round` can push this account's round past its own markers, and `PRIOR_STATE` holds the other account's findings too, which suppress or reopen matches as if this account had raised them. On separate machines or worktrees each account keeps its own copy. A leftover pending review's marker counts too, so this run's summary can never equal an earlier run's draft and Phase A reconciliation never adopts that draft as its own.

`PRIOR_STATE.findings` is passed into Subagent 1's prompt (filtered to `status in {resolved, dismissed, wontfix}`, minus `origin: pre-existing` entries) so the reviewer suppresses already-handled findings upfront. Pre-existing entries stay reportable so Phase 3 step 4.57 can notice a later commit rewriting their line. Phase 3 step 4.95 enforces this as a safety net.

### Record author rationale (reply-aware dispositions)

Do this after state load, before Phase 2 dispatch. Start `ANSWERED_THREADS` as an empty list; it is a Phase 3 and Phase 4 input only. For every answered timeline entry:

1. Match the timeline `thread_id` to the state entry whose `github_thread_id` equals it. No match happens when the state file is missing, comes from another worktree, or was written without thread IDs. The reply still holds: add the thread to `ANSWERED_THREADS` with its `thread_id`, `file`, `line`, `body_excerpt`, `author_rationale`, `rationale_reply`, `dismissal_reason` (the rationale plus its pointer), and `depends_on` (the code condition the rationale rests on). Phase 3 drops findings that match it per `critic-verify.md` step 3, and Phase 4 writes the state entry from the dropped finding's identity. Never fall back to letting reviewers raise an answered thread again.
2. On a match, set the entry deterministically: `out-of-scope` becomes `wontfix`; `design-decision` or `refuted-with-evidence` becomes `dismissed`. Write `dismissal_reason` as the rationale plus its pointer, `depends_on` as the code condition the rationale rests on, and refresh `updated_at`. Leave round counters untouched.
3. Entries written here enter Phase 3 as `dismissed`/`wontfix` and suppress normally, except an `answered-correction` per `critic-round2.md` step 4.95; a later commit that voids `depends_on` reopens them through the existing rule, not through a new finding.

Then build `DISPUTE_REPLIES`, the answers Phase 4 lists in the review body and, when it creates a pending review, attaches to the disputed threads. Add one entry per `owned_by_viewer` timeline entry on an unresolved, non-outdated thread whose `rationale_comment_id` is not in `ANSWERED_COMMENTS` and whose `author_rationale` is answered or `disputed`. A thread someone already resolved needs no answer. Each entry has `thread_id`, `answers_comment_id` (its `rationale_comment_id`), `location` (`file:line`, or `file` for a file-level thread), and `kind`: `accepted` for answered with `reason` (the rationale plus its pointer, one line), `needs-pointer` for `disputed`. Phase 3 step 3 turns an entry into `correction` when it keeps an `answered-correction` for that thread. Threads other reviewers opened get no reply. `ANSWERED_COMMENTS` is the dedup record: an answered comment never enters this list again, and a new reply from the author is a new comment ID. No step posts on a thread whose newest comment is already a `/review-pr` reply (a marked `VIEWER` comment after the opener, or the `Tracked in` reply): a changed head alone is not news.

### Run-over-run cache check

```bash
CACHE_DIR="$HOME/.claude/review-state/cache"
LEGACY_CACHE_DIR="$HOME/.claude/skills/review-pr/cache"
mkdir -p "$CACHE_DIR"
if [ -d "$LEGACY_CACHE_DIR" ]; then
  find "$LEGACY_CACHE_DIR" -maxdepth 1 -name '*.json' -exec mv -n -- {} "$CACHE_DIR"/ \;
  find "$LEGACY_CACHE_DIR" -maxdepth 1 -name '*.json' | grep -q . \
    && echo "legacy cache files not moved from $LEGACY_CACHE_DIR; the copies in $CACHE_DIR are used" >&2
fi
CACHE_FILE="$CACHE_DIR/<owner>_<repo>_<pr-number>.json"
```

The cache lives outside the skill folder, because a skills sync reinstalls that folder and deletes anything inside it. The move runs on every run while the old folder holds `*.json` files, so an interrupted move finishes next time. A file left behind means `$CACHE_DIR` already holds that name: report the warning, keep going, and leave both files for the user.

Use the `CURRENT_HEAD` pinned in Phase 1. Do not re-read it here: a fresh read can move past the stashed diff and select a cache branch for a different revision.

Use `REVIEW_CACHE_CONTRACT_VERSION` from `references/finding-state-schema.md`, already loaded for the review-state read. Validate `contract_version` before reading any cache field. A missing or mismatched version invalidates the complete cache and starts a full fresh review. For a current cache, comparing `last_run_sha` to `CURRENT_HEAD` and the stored `base_sha` to the pinned base OID selects one of three branches: replay the cached run unchanged, re-review only the new commits, or invalidate and start fresh. An unanswered dispute, or a human reply newer than the cached post, blocks the replay, per the reply check in branch 1. The cache schema and the full body of each branch live in that reference under "Run-over-run cache".

After a successful run, write `contract_version: REVIEW_CACHE_CONTRACT_VERSION` with the result plus `last_run_sha`, `base_sha` (the pinned base OID), and `incomplete_coverage` with `skipped_lenses` (`true` and each skipped lens with its reason when `INCOMPLETE_COVERAGE=true`, else `false` and `[]`) in `$CACHE_FILE` at the end of Phase 4. The cache stays local and never touches GitHub state.
