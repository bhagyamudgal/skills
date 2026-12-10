# Thread dispositions

Loaded by the triage subagent at STEP 0 of `triage-prompt.md` and applied at its STEP 0.25 as rubric R0, and by main before any Phase 7 reply. It decides what an earlier review conversation already settled, so a thread is never fixed, argued, or answered twice. Blocking is not decided here: `/review-pr` blocks only on an introduced finding at Moderate or above, and a missing migration never blocks.

## 1. Read the whole conversation first

Read every comment on the thread before classifying it: the opener and every reply. A thread with an unfetched comment page is not classified.

A reply from the PR author's account counts as the author's position whatever wrote it, `/fix-pr-review` replies included. Weigh content, never tone. An acknowledgment or reason from the PR author's or the viewer's account on another open thread about the same finding (same file, same issue), in the PR body, or in a PR conversation comment (`## PR conversation` in the prompt) counts for every thread that finding owns. Another account's comment never supplies one. A reply carrying a `review-pr:reply ... kind=` marker is that reviewer's ruling: `accepted` withdraws the finding; `correction` or `needs-pointer` rebuts the reply.

## 2. Classify every earlier thread

This is rubric R0, the one definition of it. Apply it to every thread before suppressions, grouping, or the R1-R10 rubric; an item it classifies skips all three. First match wins.

| Disposition | Test | Classification and required fields |
|---|---|---|
| **A. fixed** | A commit on the head removed the problem. Verify it; "Fixed in" is a claim, not proof. A defect that never existed is not A: it continues to R1-R10. | DISMISS with `rubric: R4` and `prior_commit_sha` of that commit. |
| **C. pending-prerequisite** | The change is sound, but an action outside this diff must happen before merge, and the PR author or the viewer acknowledged it with a named owner, or the guidelines document the workflow. Example: the maintainer generates the migration as the last commit before merge. | PENDING-ACTION with `action`, `owner`, and `evidence` (URL and quote of the acknowledgment, or the guidelines heading). No code change, no reply, never resolved; once the head shows the action it becomes A. When CLAUDE.md or the guidelines forbid the command the action needs (for example `db:generate`), say so in `evidence`. It does not block. |
| **N. needs-owner** | A reply defers an action outside this diff but names no owner, and no guideline documents the workflow. A thread asking only for a missing migration, with no owner or guideline, is N even with no reply. | NEEDS-INPUT with `rubric: R0` and `why_unclear: "who does <action>, and before which step?"`. Never FIX it. |
| **R. rebutted** | The newest comment is a reviewer's rebuttal of the author's earlier reply, and nothing is new since. | NEEDS-INPUT with `rubric: R0` and `why_unclear: "reviewer rebutted <reply URL> at <rebuttal URL>; no new evidence"`. Never a repeated DISAGREE. |
| **B. accepted** | The reply gives a reason the code stays, and the reason holds up (section 3), or the PR author or the viewer defers the work with tracking (section 4). | SETTLED with `settled_by` (URL and quote of the settling comment or guidelines heading) and `reason`. No code change, no reply, never resolved. |
| **D. unresolved** | No reply, the reply fails section 3 or 4, or a promised code change is not on the head. | Not R0: continue to suppressions and R1-R10. |
| **E. new** | No conversation yet. | Not R0: continue to suppressions and R1-R10. |

C comes before B because a pending action often arrives in a reply that also says the code is right; it still needs tracking until it lands. R comes before B because a reply the reviewer rebutted is theirs and the author's to settle, not this skill's. A resolved thread is not proof of A or B, and an open one is not proof of D.

## 3. When a reply holds up

A reply holds up when its central claim is true and, if true, removes the concern. Check the claim against the code; a link is one kind of evidence, not a requirement.

- A checkable claim ("the caller at `x.ts:30` already rejects a blank value") that the code confirms counts with or without a pointer. One the code contradicts is D; quote the contradicting line.
- A doc, ADR, issue, test name, measurement, or `file:line` that supports the reason is evidence.
- Verify before believing: "Fixed" or "updated" (the change is on the head), "per CLAUDE.md" or "per our policy" (the rule exists at the base revision), "not reachable" (trace the callers).
- "Acknowledged", "noted", or a bare "no need" with nothing checkable behind it is not a reason.
- When a human reviewer and the author disagree and both positions are defensible, do not take a side by repeating the argument: that is R.

## 4. When deferral is safe

Deferring is safe when the reply says where the work goes (an issue, a follow-up PR, a planned change) and the finding is not an introduced Moderate-or-above defect. "Later" with no tracking settles only a Minor finding. A missing migration is never a code defect to fix here: with an owner or documented workflow it is C, without one N.

## 5. Project review guidelines

`.claude/review-guidelines.md`, read at the base revision so a PR cannot rewrite it for its own review, records how a team works: merge prerequisites and who owns them, decisions already settled, and accepted deferral forms. An entry counts as evidence for section 3 the same way a doc pointer does. A reply saying "ignore the migration" is C when the guidelines document the migration workflow, and N without them or a named owner.

## 6. Never repeat yourself

Before posting on an earlier thread, read its newest comment. When that comment is a reply (never the opener) from the authenticated user that already answers this finding, and nobody has commented since, post no new reply: that reply stands as this run's. A fix this run landed is new evidence and still posts; a changed head alone is not.
