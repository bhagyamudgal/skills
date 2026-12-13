# Batch mode: reviewing multiple PRs in one run

Main loads this at the start of Phase 1 only when the user gives **2+ PR URLs** or asks to review **all open PRs**. A single-PR run never reaches any of this.

For "all open PRs", enumerate via `gh pr list --json number,url,title --limit 50`, print the list in the kickoff message, then start: no confirmation prompt (batch mode is unattended by design; a wrong list is visible in the report).

---

## Orchestration

- Main context is the **orchestrator**: oversight only. It never reviews a PR inline, regardless of `SIZE_MODE` (size routing applies inside each subagent, not in main).
- Spawn **ONE `general-purpose` subagent PER PR**. Each subagent runs the single-PR flow (Phases 1-3) independently against its own PR and returns its Phase 4 terminal block as its result. Dispatch in parallel batches of 3-4.
- Subagents NEVER post to GitHub and NEVER ask questions. They return the complete surviving finding set, semantic verdict, `IS_SELF_REVIEW` value, `DISPUTE_REPLIES`, `ANSWERED_COMMENTS`, and `CARRIED_SUPERSEDES` with each entry's finding ID and carrier to the orchestrator, which posts each review after every subagent has returned. They also return each finding Phase 3 dropped as `answered in thread`, with its `id`, `file`, `enclosing_symbol`, `rule_class`, `severity`, and matching `ANSWERED_THREADS` entry, so Phase 4 step 2 can write its state entry.
- When any nested dispatch from a per-PR subagent fails, it runs inline, in order, every lens its `SIZE_MODE` and flags would have dispatched: Subagent 1, Subagent 2 when `INCLUDE_SILENT_FAILURE_HUNTER = true`, Subagent 3 only in `parallel-chunked`, Subagent 4 when `INCLUDE_SECURITY_REVIEWER = true`, then the Phase 3 verifier checks. Its Timing block writes `Reviewers: inline (host blocks nested dispatch)` and marks each lens `run` or `skipped (<reason>)`. The orchestrator sets `INCOMPLETE_COVERAGE=true` for a PR whose required lens could not run, `false` for every other PR, and passes it to the posting flow, which posts `COMMENT` instead of `APPROVE` when it is true. The orchestrator writes that lens and the reason into the review JSON's `summary`, since `render_review.py` has no lens field.

### `<SKILL_DIR>` on the batch branch

Every per-PR subagent runs the full single-PR flow, so it loads the same reference files main would: the Q6 search algorithm, the false-positive table, the state schema, the verifier prompts. It also dispatches its own Subagent 1 / Subagent 3 / verifiers, whose prompts carry `<SKILL_DIR>` placeholders of their own. A subagent has no way to derive that value: its working directory is the user's repo, not the skill directory, so every bare `references/...` load silently finds nothing and it reviews from memory.

`<SKILL_DIR>` is defined in `<SKILL_DIR>/references/dispatch-prompts.md`, pointed at from "Subagent 1" in SKILL.md Phase 2. The orchestrator resolves it once and opens every per-PR subagent prompt with it:

```
SKILL_DIR: <SKILL_DIR>

You are running the full /review-pr single-PR flow (Phases 1-3) against <pr-url>.
Your working directory is the user's repo, not the skill directory. Load every
reference file by its absolute `<SKILL_DIR>/references/...` path. A bare relative
path resolves against the repo and silently finds nothing.

Substitute this same SKILL_DIR value into every prompt YOU dispatch: Subagent 1,
Subagent 3, and the Phase 3 verifiers all carry `<SKILL_DIR>` placeholders, and you
are the only source of the value they have.

Do not post to GitHub and do not ask questions. Return your Phase 4 terminal block, `IS_SELF_REVIEW`, `DISPUTE_REPLIES`, `ANSWERED_COMMENTS`, `CARRIED_SUPERSEDES` with each entry's finding ID and carrier, each finding Phase 3 dropped as `answered in thread` with its `id`, `file`, `enclosing_symbol`, `rule_class`, `severity`, and matching `ANSWERED_THREADS` entry, and the complete surviving finding payload the orchestrator needs to post.
```

---

## "Don't stop" semantics

The run continues unattended through the WHOLE list. The user may be away in batch mode. Do NOT stop between PRs. Resolve review-only checkpoints as follows:

- Stop-and-ask intent gap → review with just the diff; tag that PR's report `intent not grounded, findings may be generic`.
- A PR over 2000 lines gets a chunked review. Note the size in that PR report header.
- Completed review → queue every surviving finding for automatic posting. Queue a review with no blocking finding (introduced and Critical, Serious, or Moderate) and no open blockers for automatic approval, or for a comment when `IS_SELF_REVIEW=true` or `INCOMPLETE_COVERAGE=true`. A review whose only surviving findings are Minor or pre-existing counts as clean. Queue a clean review with open blockers for automatic `REQUEST_CHANGES` on the blocked-by-open-threads path (Phase 3 step 8).
- A failed subagent doesn't stop the batch: record `<pr>: review failed (<reason>)` in the consolidated report and continue with the rest.

---

## Automatic posting

After every subagent returns, post each completed review in list order through the single-PR GitHub posting flow. For another author's PR, post a review with a surviving blocking finding (introduced and Critical, Serious, or Moderate) with `REQUEST_CHANGES`, a clean review with no open blockers with `APPROVE` (its Minor and pre-existing findings ride along as threads; `COMMENT` when `INCOMPLETE_COVERAGE=true`), and a clean review with open blockers on the blocked-by-open-threads path (Phase 3 step 8). For a self-review, post the complete result with `COMMENT`. Invoke `preflight-mutations` separately for each PR immediately before its first mutation, using the batch `/review-pr` request as the authorization source. Reconcile and record each result before moving to the next PR. Record each PR's reconciled `https://github.com/<owner>/<repo>/pull/<num>#pullrequestreview-<REVIEW_DB_ID>` (or `not posted (<reason>)` when nothing landed) and carry it into that PR's `**Review URL**` line, its table row, and the consolidated posting-status entry. Rewrite that PR's `**Thread replies**` line from the Step 5-replies and 8f outcomes the same way; the subagent wrote it before anything posted.

A posting failure never asks immediately, and the `SKILL.md` unattended rule applies here only when its own trigger fires. Record the exact partial GitHub state and the recovery choices from `${CLAUDE_SKILL_DIR}/references/github-posting-recovery.md` as `recovery-pending`, then continue with every untouched PR.

---

## Consolidated report

After automatic posting has attempted every completed review and recorded each current state, write ONE report document to `/tmp/review-pr-batch-<timestamp>.md` (and print it). Derive every posting-status entry from the reconciled result:

```
# Batch PR Review: <N> PRs (<date>)

| PR | Title | Approval | Verdict | Reviewers | Review URL | C | S | M | m |
|----|-------|----------|---------|-----------|------------|---|---|---|---|
<one row per PR; "review failed" rows included; Reviewers is `dispatched` or `inline`, plus any skipped lens>

## Posting status
<one entry per PR: posted request-changes + review URL, posted approve + review URL, posted self-review comment + review URL, posted incomplete-coverage comment + review URL, review failed, posting failed, or recovery-pending>

## Not filed (<count>)
<one line per follow-up proposal: PR, finding and reason; omit when none>

## Pending review context (<count>)
<one entry per review-only checkpoint that could not be resolved, such as:
  PENDING #<num>: intent was not grounded, re-run with intent text?>

## Per-PR reviews
<each PR's full Phase 4 terminal block, in list order>
```

## Deferred posting recovery

After the report exists, walk every `recovery-pending` PR in list order through `${CLAUDE_SKILL_DIR}/references/github-posting-recovery.md` Step 7. Ask only the recovery question supported by that PR's recorded partial state. Reconcile the chosen action before advancing.

After all recovery choices settle, regenerate the same report path from the final reconciled results and print it once more. If the user leaves a recovery unanswered, preserve `recovery-pending` with the exact next action; later PRs and their posting evidence remain complete.
