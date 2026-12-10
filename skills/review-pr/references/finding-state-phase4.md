
# Finding-state write-back and sweep (Phase 4)

Main loads this in Phase 4 after posting succeeds. The schema, ID strategy, cache, and read path stay in `${CLAUDE_SKILL_DIR}/references/finding-state-schema.md`, already loaded since Phase 1. The sweep below also runs on Phase 1 startup when the state directory is non-empty.

### Phase 4: write back

After posting succeeds:

1. For each finding currently posted/active in this round:
   - If `id` not in `PRIOR_STATE.findings`: append new entry with `status: active`, `origin` from Phase 3 step 4.57, `round_first_seen: <current_round>`, and the cascade fields taken straight off the printed finding: `inverse_risk` from its `Inverse risk:` line, `class_sites` from the site list in its `class_completeness:` audit as verified in Phase 3 (each site `handled: false` unless this PR's diff already covers it), `caused_by` from the regression sweep's lineage attribution (null when it attributed none), `depends_on: null`.
   - If `id` already exists with `status: active`: append `<this-round-label>` to `label_history`, update `last_message`. Status stays `active`. Also refresh `inverse_risk` when the suggested fix changed this round, and rewrite `class_sites` with this round's `handled` flags, including sites the current diff newly introduced.
   - If `id` already exists with `status: regression` (entered via Phase 3 step 4.95 because the resolving code was reverted): treat exactly like `active`, append to `label_history`, update `last_message`, refresh `class_sites`. Set `caused_by` when the sweep traced the reopen to another finding's fix. The finding stays in `regression` until the user resolves OR dismisses it (rules below). The history of `round_resolved` + `commit_sha_resolved` is **preserved** (do NOT clear them; they document the prior resolve that got reverted).
   - If `id` already exists with `status in {dismissed, wontfix}` and Phase 3 kept the finding as `answered-correction`, or as a match against an `origin: pre-existing` entry that step 4.57 now marks `introduced`: set `status: active` (and `origin: introduced` for that match), keep `dismissal_reason` and `round_resolved` as history, append to `label_history`, update `last_message`, write the `github_thread_id` it posted under (the disputed thread for a correction rendered at tier `existing`, else the new thread), and take `inverse_risk` and `class_sites` from this round's finding as in the `active` case.
2. Preserve existing `dismissed` and `wontfix` entries unless the regression sweep reopens them or step 1 reactivated them. Automatic posting never converts a surviving finding to either status; every surviving finding remains `active` or `regression` and is posted. The one exception is a `pre-existing` finding that `github-posting.md` step 8c tracked: write `status: wontfix`, `tracking_issue: <issue URL>`, `dismissal_reason: "pre-existing, tracked in <issue URL>"`, and `round_resolved: <current_round>`. A later PR commit that rewrites the line reopens it through Phase 3 step 4.57, not through `depends_on`. Untracked, it stays `active` with `tracking_issue: null`. For each finding Phase 3 dropped with an `answered in thread` log against an `ANSWERED_THREADS` entry, write or update its entry so the next round matches by thread ID. Set `status` from the Phase 1 disposition (`out-of-scope` becomes `wontfix`, the others `dismissed`). Copy `dismissal_reason` and `depends_on` from the `ANSWERED_THREADS` entry, and write its `thread_id` as `github_thread_id`. Take `id`, `file`, `enclosing_symbol`, `rule_class`, and `severity` from the dropped finding. A new entry also gets `round_first_seen: <current_round>`, `label_history: []`, and `last_message` from `body_excerpt`.
3. For each finding whose fix has shipped (writer caveat below; this transition is currently made by hand): `status: resolved` + `commit_sha_resolved: <sha of the resolving commit>` regardless of prior status, but **only when every `class_sites` entry is `handled: true`**. If any site is still unhandled, keep the prior status (`active` / `regression`), write the updated `handled` flags, and leave `commit_sha_resolved` untouched: a fix covering part of the class is not a resolution. A regression that gets fully re-fixed goes back to `resolved` with the *new* commit SHA; the prior `commit_sha_resolved` is overwritten (only the latest resolving commit is kept; `label_history` retains the full timeline).
4. For each closed finding the Phase 3 regression sweep reopened: an entry reopened because a `class_sites` site went unhandled or its `inverse_risk` failure mode materialized becomes `status: regression`; a `dismissed`/`wontfix` entry whose `depends_on` condition was voided becomes `status: active`, keeping `dismissal_reason` and `round_resolved` as history and naming the voiding commit in `last_message`.
5. Set `last_round` to `CURRENT_ROUND`. Update `updated_at`.
6. Before writing, check every entry against the schema: `id` is the 10-hex hash from the finding-ID strategy, not a table label like `S1`, and `file`, `enclosing_symbol`, `rule_class`, and `status` are present. Every finding posted as a thread this round carries its `github_thread_id`. An entry written this round that fails was built wrong by steps 1 or 2, so rebuild it from the finding it records. A prior entry whose `id` is a label or any value other than `review_state.py id` prints for its `file`, `enclosing_symbol`, and `rule_class`, such as an invented `a1b2c3d4e5`, gets its `id` recomputed with that command; on collision with an existing entry, merge them and keep the more specific status (`resolved`, then `dismissed`/`wontfix`, then `active`). A prior entry missing any of those three fields has no identity to rebuild from, so drop it and log `dropped malformed state entry <id>`. Never make up identity fields. Write the complete new state to a temporary JSON file and save it with `python3 "${CLAUDE_SKILL_DIR:?}/scripts/review_state.py" write --file "$STATE_FILE" --input <that file> [--drop <old id> ...] || { code=$?; echo "state write failed (exit $code), nothing saved; handle this exit code as finding-state-phase4.md step 6 says" >&2; exit $code; }`, with one `--drop <old id>` before the `||` for each stored entry this step recomputed or removed; any other stored entry missing from the new state is refused. Exit 2 lists every problem on stderr: rebuild the entries it names and save again, except a line that says to stop and report, which ends the write-back. Exit 3 means a legacy YAML state file does not convert: follow the repair advice on stderr and save again only after the guarded `read` converts it, never writing JSON over it. The write-back is done only when `write` exits 0. Never write `$STATE_FILE` any other way.

Phase 4 writes these state transitions:

| Prior status     | Subagent emits finding? | Fix shipped? | New status           |
|------------------|-------------------------|--------------|----------------------|
| (no entry)       | yes                     | no           | `active` (new entry) |
| `active`         | yes                     | no           | `active`             |
| `active`         | (n/a)                   | yes: every `class_sites` entry `handled: true` | `resolved`  |
| `active`         | (n/a)                   | yes: some `class_sites` entry still unhandled  | `active` (partial fix is not a resolution; `handled` flags updated) |
| `resolved`       | yes (regression)        | no           | `regression`         |
| `regression`     | yes                     | no           | `regression`         |
| `regression`     | (n/a)                   | yes: every `class_sites` entry `handled: true` | `resolved` (new SHA) |
| `dismissed`/`wontfix` | yes (suppressed)   | (n/a)        | unchanged (suppressed in Phase 3 step 4.95) |
| `dismissed`/`wontfix` | yes, kept as `answered-correction` | (n/a) | `active` (`dismissal_reason` kept as history) |
| `dismissed`/`wontfix`, `depends_on` condition voided at current head | (n/a) | (n/a) | `active` (reopened; `dismissal_reason` + `round_resolved` kept as history) |
| (no entry) or `active` | yes, dropped as `answered in thread` | (n/a) | `dismissed` / `wontfix` with `github_thread_id` (step 2) |

An external triage workflow may import `dismissed` or `wontfix` before Phase 4 loads prior state. Phase 4 preserves those dispositions or reopens them when `depends_on` no longer holds; it creates either disposition only in step 2, for answered threads Phase 1 could not match to a state entry. Phase 1 records author thread replies as `dismissed`/`wontfix` on matched entries per "Build the prior-review timeline" in `phase1-timeline-state.md`.

**Writer caveat: `resolved` has no automated writer yet.** Every other transition in the table above is written by Phase 4 write-back, which is also the only writer of `class_sites`. `resolved` is the exception: `/fix-pr-review` applies fixes and resolves the GitHub threads, but it never opens this file. It has no `review-state` code path at all. Wiring that write-back into `/fix-pr-review` (locate the state file, match its FIX items to entries, check the gate, write) is follow-up work, out of scope here.

Until it lands, set the transition by hand: run `python3 "${CLAUDE_SKILL_DIR:?}/scripts/review_state.py" migrate-ids --repo <owner>/<repo> --pr <pr-number> --file "$STATE_FILE" || { code=$?; echo "finding ID migration failed (exit $code)" >&2; exit $code; }` first, where a non-zero exit ends this step and is reported, so the `write` below accepts every stored ID, then read the state with `mkdir -p "${STATE_FILE%.json}-handoff" && python3 "${CLAUDE_SKILL_DIR:?}/scripts/review_state.py" read --repo <owner>/<repo> --pr <pr-number> --file "$STATE_FILE" > "${STATE_FILE%.json}-handoff/current-state.json" || { code=$?; echo "state read failed (exit $code)" >&2; exit $code; }`, where a non-zero exit ends this step and is reported, flip `status` to `resolved` and record the resolving commit SHA in `commit_sha_resolved` in a copy, save it with the step 6 `write` command, and do it **only once every `class_sites` entry is `handled: true`**. A partial-class fix is not a resolution. Everything downstream reads only what is written here: round-over-round dedup (Phase 3 step 4.95), the regression sweep's `{resolved, dismissed, wontfix}` input set, and the thread resolution in `${CLAUDE_SKILL_DIR}/references/github-posting-rerun.md` step 8d. A state file where nothing is ever marked `resolved` degrades all three to user dismissals alone.

---

## Garbage collection

Once `$STATE_FILE` is defined, bound the state directory with no network calls. Past 50 state files, remove the ones untouched for 30 days. Small directories are never swept: no cache or thread can rebuild an idle PR's history; past the cap, resumed PRs re-report prior findings as new.

```bash
count=$(find "$STATE_DIR" -maxdepth 1 \( -name '*.json' -o -name '*.yml' \) 2>/dev/null | wc -l)
if [ "$count" -gt 50 ]; then
  find "$STATE_DIR" -maxdepth 1 \( -name '*.json' -o -name '*.yml' \) -mtime +30 2>/dev/null \
    | head -n 50 | while IFS= read -r stale; do rm -- "$stale"; done
fi
```

