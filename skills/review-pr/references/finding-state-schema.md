# Finding-state schema for multi-round dedup

This document defines both of `/review-pr`'s per-PR persistence files, the state file `.claude/review-state/<pr-number>.json` and the run-over-run cache, plus the stable finding-ID strategy that survives rewordings + line shifts across review rounds.

**Why this exists**: in real production usage, `/review-pr` ran 6 rounds on a production PR; round 5 resolved finding M3, but round 6 still listed M3 as "deferred", confusing the user about whether they'd shipped the fix. Root cause: dedup keyed on `(file, line, symbol)` breaks when lines shift, and there was no persistent `resolved` marker. This schema fixes both problems.

`converge-reviews` may add one top-level `convergence` block to this state file after Phase 4. Preserve that block during finding-state write-back. It references finding IDs from this schema; it does not copy or replace their authoritative bodies or statuses.

---

## The two persistence files

| File | Holds | Written by |
|---|---|---|
| `.claude/review-state/<pr-number>.json` | Per-finding lifecycle: `active` / `resolved` / `dismissed` / `wontfix` / `regression`, plus the cascade fields | Phase 4 write-back: the only automated writer (see the writer caveat at the end of "Phase 4: write back" in `finding-state-phase4.md`) |
| `$HOME/.claude/review-state/cache/<owner>_<repo>_<pr-number>.json` | Per-run and per-comment GitHub facts: last reviewed SHA, last posted review IDs, and `posted_comments` (for `resolveReviewThread` + dedup against re-posting) | End of Phase 4, independent of GitHub state |

`posted_comments` works alongside the state file: the cache holds per-comment GitHub IDs, the state file holds per-finding lifecycle. Both are necessary; neither is sufficient alone. The state file is the schema described first below; the cache follows under "Run-over-run cache".

---

## File location

```
<repo-root>/.claude/review-state/<pr-number>.json
```

One file per PR, scoped to the repo's working tree. The file is local-only: Phase 1 seeds `review-state/.gitignore` with `*` when it creates the directory, so the whole dir self-ignores. Don't assume `.claude/` is already ignored: many repos commit it for settings and skills, and unignored state files show up as untracked noise in `git status`.

In **cross-repo mode** (running `/review-pr` from a directory that's not the PR's repo), state lives at `~/.claude/review-state/<owner>__<repo>__<pr-number>.json` (double underscore separator to avoid path collisions).

---

## Schema

```json
{
  "pr": 4785,
  "repo": "fileseye-org/fileseye",
  "created_at": "2026-04-12T13:29:50Z",
  "updated_at": "2026-05-08T19:11:42Z",
  "last_round": 6,
  "findings": [
    {
      "id": "b4d3657f6e",
      "file": "src/services/upsert-bundle.helper.ts",
      "enclosing_symbol": "upsertBundle",
      "rule_class": "error-code-wrong-branch",
      "severity": "Moderate",
      "label_history": ["M3", "M3", "M3"],
      "status": "resolved",
      "origin": "introduced",
      "tracking_issue": null,
      "round_first_seen": 1,
      "round_resolved": 5,
      "commit_sha_resolved": "ced1f1930",
      "dismissal_reason": null,
      "last_message": "INSERT_RETURNED_NO_ROW error code/message wrong for UPDATE branch",
      "github_thread_id": "PRRT_kwDO123abc",
      "github_comment_id": 2145678901,
      "inverse_risk": "returning early leaves the bundle row uncommitted",
      "caused_by": null,
      "depends_on": null,
      "class_sites": [
        { "site": "src/services/upsert-bundle.helper.ts::upsertBundle", "handled": true },
        { "site": "src/services/upsert-item.helper.ts::upsertItem", "handled": true }
      ]
    },
    {
      "id": "b7e8c7bd8e",
      "file": "src/handlers/import-pdf.ts",
      "enclosing_symbol": "importPdfBatch",
      "rule_class": "silent-failure",
      "severity": "Serious",
      "label_history": ["S2", "S2"],
      "status": "active",
      "round_first_seen": 5,
      "round_resolved": null,
      "commit_sha_resolved": null,
      "dismissal_reason": null,
      "last_message": "Promise.allSettled errors swallowed, failed names never logged",
      "github_thread_id": "PRRT_kwDO456def",
      "github_comment_id": 2145678902,
      "inverse_risk": "logging every rejected settlement floods the batch log when a whole batch fails",
      "caused_by": null,
      "depends_on": null,
      "class_sites": [
        { "site": "src/handlers/import-pdf.ts::importPdfBatch", "handled": false },
        { "site": "src/handlers/import-image.ts::importImageBatch", "handled": false }
      ]
    }
  ]
}
```

`id` is `sha1(file::enclosing_symbol::rule_class)`, first 10 hex chars, computed by `scripts/review_state.py id` (see the finding-ID strategy). `label_history` holds the label each round assigned, from `round_first_seen` to `last_round`. The last four fields are the cascade fields, described under "Cascade fields" below; they are required on every finding that proposes a fix.

`scripts/review_state.py write` is the only writer. It checks every entry's `id`, `file`, `enclosing_symbol`, `rule_class`, and `status`, refuses an `id` that is not the hash of that entry's three identity fields, refuses a `last_round` below the stored one, a state that drops a stored finding without `--drop <id>`, a state that drops a stored top-level block, or one that names another PR. It holds a lock on the state directory from that check until it has replaced the file atomically, so a second writer is checked against the first one's saved state. It saves the input exactly as given, so build it from `review_state.py read` and keep every top-level block, `convergence` and `publication` included. `review_state.py read` converts a legacy `<pr-number>.yml` file until the first write saves JSON; after that write it is never edited again.

### Field reference

| Field | Type | Required | Notes |
|---|---|---|---|
| `pr` | int | yes | PR number |
| `repo` | string | yes | `<owner>/<name>` form |
| `created_at` | ISO 8601 UTC | yes | When the state file was first written |
| `updated_at` | ISO 8601 UTC | yes | Last write timestamp |
| `last_round` | int | yes | Highest round number observed (1-indexed) |
| `findings[].id` | string | yes | First 10 hex chars of `sha1(...)`: see ID strategy below |
| `findings[].file` | string | yes | Repo-relative path, or `""` for a finding with no file, which `render_review.py` and `review_state.py id` hash the same way |
| `findings[].enclosing_symbol` | string | yes | Function/class/component containing the finding |
| `findings[].rule_class` | string | yes | 2 to 3 word slug categorizing the issue (see vocabulary below) |
| `findings[].severity` | enum | yes | `Critical \| Serious \| Moderate \| Minor` |
| `findings[].label_history` | string[] | yes | Per-round label (e.g., `M3`), useful for debugging label drift |
| `findings[].status` | enum | yes | `active \| resolved \| dismissed \| wontfix \| regression` |
| `findings[].round_first_seen` | int | yes | Round number when the finding was first emitted |
| `findings[].round_resolved` | int | nullable | Round when status flipped to `resolved` |
| `findings[].commit_sha_resolved` | string | nullable | Head commit SHA when the resolving change landed |
| `findings[].inverse_risk` | string | conditional | Failure mode the suggested fix trades into. Round N+1 checks this first. A fix landing on its own inverse is one of the two cascade feeders. **Required whenever the finding carries a `Suggested fix:`**; `"none, pure addition"` when the fix trades nothing away; null ONLY when the finding proposes no code change |
| `findings[].caused_by` | string | nullable | ID of the finding whose *fix* created this one. This is what lets a later round see that a "new" finding is the previous round's remedy landing badly, instead of counting it as unrelated fresh work |
| `findings[].depends_on` | string | nullable | For `dismissed`/`wontfix` only: the code condition the rationale rests on (e.g. `"the early-break at search.ts:88 keeps serial decrypt cheap"`). When a later commit voids it, the dismissal is void and the finding reopens as `active` |
| `findings[].class_sites` | list | conditional | Every site of this `rule_class` with a `handled` flag: item schema below. Resolution is gated on ALL sites handled, not just the cited one; this is what prevents a 3-of-4-sites fix from being marked resolved. **Required whenever the finding carries a `Suggested fix:`**; null ONLY when the finding proposes no code change |
| `findings[].dismissal_reason` | string | nullable | Free-form note when status = `dismissed` or `wontfix` |
| `findings[].origin` | enum | yes | `introduced \| pre-existing`, from Phase 3 step 4.57. Only `introduced` findings decide the verdict. Entries written before this field existed read as `introduced` |
| `findings[].tracking_issue` | string | nullable | Issue URL `github-posting.md` step 8c filed for a `pre-existing` finding. Null means not filed yet, and the next round retries |
| `findings[].last_message` | string | yes | Most-recent `Issue:` text, used in audit logs / human-readable diffs |
| `findings[].github_thread_id` | string | nullable | `PRRT_...` GraphQL node ID, for resolveReviewThread / re-comments |
| `findings[].github_comment_id` | int | nullable | REST databaseId, for cache-key parity with the existing `posted_comments` array |

### Cascade fields

**`class_sites` item schema**

```json
{ "site": "<repo-relative-file>::<enclosing_symbol>", "handled": <bool> }
```

`site` anchors on `<file>::<symbol>`, never on a line number. A stored site list is re-checked one or more rounds later, by which time every line number in it is stale. Same anchoring rule as the finding ID, for the same reason.

`handled: true` means **this PR's changes cover that site**. The defect of this `rule_class` is not present there at the current head. It is not "someone looked at it" and not "it's fixed on main".

Phase 4 write-back is the only writer. It records the list when the finding is first appended (every affected site in the finding's `class_completeness:` audit, `handled: false` unless the diff already covers it) and rewrites the flags on every later round from the Phase 3 sweep verdicts. Flags move in both directions: a site handled in round 3 goes back to `handled: false` in round 4 if a commit reverted it.

**`caused_by` cardinality**

One id, not a list: the single *nearest* cause. When several closed findings could plausibly have spawned this one, pick the one whose `commit_sha_resolved` introduced the cited lines; if that is still ambiguous, pick the most recent and leave the rest out. A chain is represented by following `caused_by` from entry to entry, never by widening the field.

`caused_by` records history, not a live pointer. If the referenced finding is later dismissed, or its entry is dropped by garbage collection, leave the id in place. A dangling `caused_by` is not an error, and the cascade check simply skips links it cannot resolve.

### Status state machine

```
                          (subagent emits a new finding with this id)
                           │
         ┌─────────────────▼─────────────────┐
┌───────►│             active                │
│        └────┬─────────┬──────────────┬─────┘
│             │         │              │
│             │         │              │
│  (fix landed,         │      (explicit external  (subagent emits SAME id
│   confirmed in        │       disposition)       after status was resolved
│   diff, AND every     │                          because code regressed)
│   class_sites entry   │
│   handled)            │
│             ▼         ▼              ▼
│      ┌──────────┐ ┌──────────┐  ┌──────────┐
│      │ resolved │ │ dismissed│  │regression│
│      └──────────┘ │ wontfix  │  └────┬─────┘
│                   └────┬─────┘       │
│                        │             │  (external triage marks the regression
│                        │             │   resolved or dismissed)
│                        │             ▼
│                        │        back to resolved/dismissed
│                        │
└────────────────────────┘
  (a later commit voids the depends_on condition, so the dismissal
   is void and the finding reopens as active)
```

- **`dismissed`**: an explicit disposition imported from prior state, a downstream triage workflow, or a Phase 1 author-reply read (an open or resolved thread whose human reply carries a rationale plus pointer, see "Build the prior-review timeline" in `references/phase1-timeline-state.md`). `dismissal_reason` is required. `/review-pr` never creates this status by deselecting a finding.
- **`wontfix`**: user rejected the finding as wrong / out-of-scope, either imported or recorded from a Phase 1 author-reply read. `dismissal_reason` is required (e.g., "intentional design, see the linked design issue"). Phase 4 also writes it for a `pre-existing` finding once its own issue exists, with `dismissal_reason: "pre-existing, tracked in <issue URL>"`.
- **`regression`**: subagent emits a finding whose `id` matches an existing `resolved` entry, AND the diff shows the resolving code was reverted/edited. Treat as a fresh active finding but keep the history.
- **`dismissed`/`wontfix` → `active`**: the code condition recorded in `depends_on` no longer holds at the current head, so the rationale that closed the finding no longer applies. Reopen as `active`; keep `dismissal_reason` and the original `round_resolved` as history, and note which commit voided the condition. There is no separate "voided" status. A void dismissal is just an open finding again.

---

## Finding-ID strategy

```python
id = sha1(f"{file}::{enclosing_symbol}::{rule_class}").hexdigest()[:10]
```

Never write an ID by hand: a model cannot compute SHA-1, and an invented one (`a1b2c3d4e5`) matches nothing next round. Compute it with `python3 "${CLAUDE_SKILL_DIR:?}/scripts/review_state.py" id --path <file> --symbol <enclosing_symbol> --rule-class <rule_class>`, using an empty `--path` for a finding with no file. `render_review.py` computes the same ID for every finding it renders, rejects an input `finding_id` that differs, and writes the computed one to `ids.json`; `review_state.py write` rejects a state entry whose `id` differs.

### Why this combination

- **`file`**: stable across line shifts, breaks only on file rename (acceptable, rename = legit new finding scope).
- **`enclosing_symbol`**: function/class/component containing the cited line. Subagent extracts via tree-sitter / regex match for `function|class|const|export default function|const X = (` upward from the cited line. Stable across line shifts within the same function.
- **`rule_class`**: a 2-3 word slug emitted by the subagent describing the *kind* of issue, independent of wording. This is the key insight: the subagent rephrases the issue text every round (`"wrong error code"` → `"incorrect error message"`), but the rule class stays the same.

### Required `rule_class` vocabulary

The subagent prompt MUST emit `rule_class` for every finding. Use a slug from this controlled list whenever possible. Extending the list is allowed, but consistency across rounds matters.

| Category | Slugs |
|---|---|
| Errors / failures | `silent-failure`, `swallowed-exception`, `error-code-wrong-branch`, `unhandled-rejection`, `missing-error-wrap`, `untyped-error` |
| Performance | `n+1-query`, `sequential-await`, `unbounded-loop`, `missing-index`, `oversized-payload` |
| Security | `injection-risk`, `auth-bypass`, `unvalidated-input`, `secret-in-code`, `cross-tenant-leak`, `type-coercion-write`, `weak-hash` |
| Reusability | `reimplements-existing` |
| Schema / data | `schema-overlap`, `table-consolidation-candidate`, `cross-table-fk-mismatch` |
| Intent | `feature-flagged-as-bug`, `out-of-scope`, `unmet-goal` |
| Quality | `magic-number`, `dead-code`, `unused-import`, `dead-import`, `obsolete-comment` |
| Architecture | `wrong-layer`, `breaking-api-change` |
| Prior-finding | `unresolved-prior-finding`, `regressed-prior-finding` |

### Edge cases

- **Cited line is a top-level statement** (no enclosing function): use `enclosing_symbol = "<module>"`.
- **Subagent fails to emit `rule_class`**: critic-pass synthesizes one from the `Issue:` words: lowercase them, remove stop-words, strip every character outside `[a-z0-9]`, drop words left empty, then hyphen-join the first 3; use `unclassified` when no word remains. Log a warning so the prompt can be tuned.
- **Same logical issue in two different functions**: distinct IDs (different `enclosing_symbol`), correctly treated as separate findings for reporting and suppression. Fixing one doesn't auto-resolve the other. They are not fully independent, though: the class sweep puts both sites in the `class_sites` list of whichever finding cited the class first, so that finding cannot reach `resolved` until the sibling site is handled too. Distinct IDs, shared resolution gate.

---

## Run-over-run cache

Phase 1 computes `$CACHE_FILE`, `CURRENT_HEAD`, and the pinned base OID; everything below describes what that file contains and which of three replay branches the comparison selects.

```bash
REVIEW_CACHE_CONTRACT_VERSION=4
```

```json
{
  "contract_version": 4,
  "last_run_sha": "abc123...",
  "base_sha": "def456...",
  "last_run_timestamp": "2026-04-11T13:29:50Z",
  "last_run_verdict": "request-changes",
  "incomplete_coverage": false,
  "skipped_lenses": [],
  "findings": [...],
  "filtered_out": [...],
  "last_posted_review_id": 12345678,
  "last_posted_review_node_id": "PRR_kwDO...",
  "last_posted_verdict": "request-changes",
  "last_posted_at": "2026-04-11T13:30:15Z",
  "publication_evidence": {
    "publication_mode": "threaded",
    "review_node_id": "PRR_kwDO...",
    "review_database_id": 12345678
  },
  "posted_comments": [
    { "finding_key": "(file.ts, 47, processrequest)", "finding_id": "<id-hash>",
      "github_comment_id": 12345, "github_thread_id": "PRRT_abc123",
      "review_database_id": 12345678, "review_node_id": "PRR_kwDO...",
      "finding_severity": "Serious" }
  ]
}
```

`REVIEW_CACHE_CONTRACT_VERSION` is the automatic-posting contract. Before reading any replay or `posted_comments` data, require `.contract_version == REVIEW_CACHE_CONTRACT_VERSION`. A missing or mismatched value marks the cache as legacy: ignore all of its contents, run a full fresh review, and replace it atomically only after the fresh run succeeds. Do not migrate `filtered_out` or thread ownership from a legacy cache.

### Three replay branches

These branches apply only after the contract-version check succeeds. A cache recording `incomplete_coverage: true` skips branches 1 and 2 for a full fresh review.

1. **`last_run_sha == CURRENT_HEAD` with stored `base_sha` equal to the pinned base OID**: no new commits on either side. Reuse the cached review result, subject to the blocker check below. If authoritative cache evidence confirms the same review body, head SHA, required GitHub state, and threaded publication ownership are already posted, print the cached result and exit. Otherwise continue directly to Phase 4 and post the cached complete finding set; do not ask whether to replay or post.

   Pending-tracking check (runs before either same-head outcome): when any state entry has `origin: pre-existing` and either no `tracking_issue` or an unresolved thread, skip the replay exit and run `github-posting.md` step 8c alone for those entries. Never repost the confirmed review to get there.

   Superseded check (runs before either same-head outcome): when the Phase 1 timeline holds an unresolved viewer-owned thread carrying a `VIEWER` `review-pr:superseded` reply outside a `PENDING` review, run `github-posting-rerun.md` step 8g alone for those threads, then continue. A leftover that never got its reply needs a pending review, so it waits for the next run that posts one.

   Reply check (runs before either same-head outcome): when Phase 1's `DISPUTE_REPLIES` is non-empty, or any thread in the Phase 1 timeline holds a human reply, as defined in `phase1-timeline-state.md`, whose `createdAt` is later than the cache's `last_posted_at` (`last_run_timestamp` when that is absent), skip both the replay exit and the direct-to-Phase-4 post and run Phase 3 fresh over the cached findings and the current timeline, as the blocker check below does. Main reads the code each disputed claim cites at the current head; Phase 2 reuse still follows the convergence gate in `SKILL.md`. Matching SHAs say nothing about a dispute posted after the cached run, and branch 2 cannot judge one at the same head, because its new-commits diff is empty. `DISPUTE_REPLIES` catches what the timestamp misses: a reply posted while the cached run was reviewing, and one a crashed run never answered. Once a review carries an answer, its `review-pr:answered` marker takes that comment out of `DISPUTE_REPLIES`, so the check stops firing.

   Blocker check (runs before either same-head outcome): compare live `OPEN_BLOCKERS` (Phase 1) against the cached verdict. Thread state moves without SHA movement, so matching SHAs cannot prove the verdict still holds. If blockers are open now and the cached verdict was `approve`, the cached verdict is stale: skip both the replay exit and the direct-to-Phase-4 post, run the Phase 3 verdict fresh, and post on the blocked-by-open-threads path when it fires.

2. **New commits since last run**, when cached SHA is an ancestor of HEAD, means PARTIAL re-review:
   - `git diff <last_run_sha>..<CURRENT_HEAD>` (or `gh api compare` cross-repo) for new-commits diff.
   - Dispatch Phase 2 with NEW diff and FULL file context to report findings on new commits only.
   - Phase 3 merges new findings with cached findings still applicable (re-verify each cached finding against current HEAD; drop with `stale after new commits` if changed). Then drop every cached finding whose thread is answered (defined in `phase1-timeline-state.md`), logged `answered in thread <thread_id>: <author_rationale>` for Phase 4 step 2. Unchanged code does not carry an answered finding forward. Unanswered cached findings stay.
   - Phase 4 header: `Mode: partial re-review (N new commits since cached run at <sha>)`.

3. **Cache exists but `last_run_sha` is NOT an ancestor** (force-push, branch reset), **or stored `base_sha` differs from the pinned base OID** (base moved): invalidate cache, full fresh run.

---

## Integration points

### Phase 1: load

Both files load in Phase 1: the cache check above (compare `last_run_sha` to `CURRENT_HEAD`, pick a branch) and the state-file read below.

Fetch PR metadata, then read the state file only through the guarded block under "Load review-state" in `${CLAUDE_SKILL_DIR}/references/phase1-timeline-state.md`, which saves `PRIOR_STATE` to `<pr-number>-handoff/prior-state.json`.

Pass `PRIOR_STATE.findings` (filtered to status in `{resolved, dismissed, wontfix}`, minus `origin: pre-existing` entries) into Subagent 1's prompt as:

> The following findings were resolved or dismissed in earlier rounds. Do NOT re-report them unless the diff shows the fix was reverted or the underlying code regressed:
> ```
> - id: <id>, file: <file>, enclosing_symbol: <sym>, rule_class: <class>, status: <status>, last_round: <n>
> ...
> ```

The same filtered set goes to the regression-sweep verifier in Phase 3, which re-checks every closed finding at the current head. Send that set with each entry's `class_sites`, `inverse_risk`, `depends_on`, and `commit_sha_resolved`. Those four fields are the entire reason the state file persists them. A round that loads the state file but drops them degrades the sweep to an ID-hash match, which is exactly what the sweep exists to replace.

### Phase 3: filter

After existing critic-pass steps 1-4 + 4.5 + unified rules table (4.6), add:

Ahead of suppression, the regression sweep re-checks every entry with `status in {resolved, dismissed, wontfix}` against the current head, using the fields loaded in Phase 1: is every `class_sites` entry still handled, has the recorded `inverse_risk` failure mode appeared, does the `depends_on` condition still hold? Its per-entry verdicts are what Phase 4 (step 4 below) writes back.

**Step 4.95: Apply prior-state suppression**

For each remaining finding:
1. Compute its `id` from the subagent-emitted `(file, enclosing_symbol, rule_class)` with `review_state.py id`.
2. Look up `id` in `PRIOR_STATE.findings`.
3. If a match exists with `status in {resolved, dismissed, wontfix}`:
   - If `status == resolved`: verify the diff doesn't reintroduce the issue at `commit_sha_resolved..HEAD`. If reintroduced → mark as `regression`, keep the finding. Otherwise drop with reason: `prior-state suppression, resolved in round <round_resolved> (commit <commit_sha_resolved>)`.
    - If `status in {dismissed, wontfix}`: drop with reason: `prior-state suppression, <status> in round <round_resolved>: "<dismissal_reason>"`.

Phase 4 writes everything back per `${CLAUDE_SKILL_DIR}/references/finding-state-phase4.md`, loaded then. Past 50 state files, 30-day-untouched ones are swept there too, disk-only; run that sweep on Phase 1 startup when the state directory is non-empty.


