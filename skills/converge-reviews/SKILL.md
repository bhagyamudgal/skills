---
name: converge-reviews
description: Reconcile repeated code-review rounds against one scope and findings ledger. Use after any review round, or when review findings keep generating more review work.
---

# Converge reviews

I reuse valid review evidence, invalidate only changed coverage, and stop a stable scope after three review/fix rounds. Without that cap, every round finds something new to say about unchanged code and the review never lands. This skill coordinates review state. It does not review code, apply fixes, or create external issues.

## 1. Accept one review packet

I require all of these before I start.

- Originating request or ticket.
- Review base and current head, or the equivalent local baseline.
- Exact scope paths and current content/diff hash.
- Reviewer roster and lenses this round dispatched.
- For a round that re-reviews fixes, the finding IDs those fixes address.
- Findings with stable IDs, severity, source reviewer, evidence, and disposition.
- Any prior convergence ledger.

When the caller already owns richer finding state, I reference its artifact and finding IDs instead of copying finding bodies. The `review-pr` finding-state file stays authoritative for PR finding status.

**Gate.** Every reviewer is accounted for and every finding traces to one scope, reviewer, and disposition.

## 2. Identify scope and coverage

A stable scope is the canonical hash of the originating request and review baseline. Its `paths` and `reviewers` keep the round that opened it and never shrink. Each round's dispatched reviewers and covered paths go into `coverage` entries tagged with that round, so a smaller roster or path set changes coverage, never the scope ID. I record the current content/diff hash as the reviewed snapshot and on each coverage entry.

I keep convergence state in the caller's existing authorized review artifact. When that artifact is JSON, such as `/review-pr`'s `.claude/review-state/<pr>.json`, I hand the block back as JSON, an object under a top-level `convergence` key holding exactly the fields listed below, and the caller saves it with its own writer; I never write into it myself. When none exists and the workflow is authorized to maintain local review state, I use `.claude/review-state/local-<scope-id>.yml` and keep that directory ignored. Otherwise I render the block inline without creating a file. The block holds only these fields:

```yaml
convergence:
  scope_id: <stable ID>
  origin: <request or ticket>
  baseline: <base SHA or local baseline>
  snapshot: <head and content/diff hash>
  paths: [<paths the opening round reviewed>]
  reviewers: [<reviewer and lens the opening round dispatched>]
  round: <1..3>
  coverage: [<path or component, lens, reviewed hash, source round>]
  findings: [<finding ID, severity, normalized_status, disposition, source>]
  closure_check: not-needed | available | passed | failed
  result: continue | converged | blocked-at-cap | follow-up-proposed
  next_action: <exact next action>
```

The same snapshot and contract reuses the recorded result without incrementing the round. A round that re-reviews fixes for recorded findings advances the same scope at any roster or path size. I match every finding ID the caller supplies against the prior ledger and name each unmatched ID in `next_action`. A round is fix work only when at least one supplied ID matches. A round with no match that brings no new requirement, lens, or component still advances the same scope by one round, but it gets no lens closure, so its invalidated coverage stays marked for re-review. A lens or path a fix round adds that the opening round lacked becomes new coverage at that round. A new requirement, or a new review lens or materially new component outside fix work, creates a child scope at round 1, whose ID hashes the parent scope ID with that requirement, lens, or component. The child inherits active blockers on unchanged parent coverage and cannot reset a capped parent. Cosmetic, generated, and unrelated changes neither reset the round nor invalidate coverage.

I invalidate only coverage whose reviewed content, path, or lens changed, and keep unaffected reviewer evidence until its covered content changes. In a round that re-reviews fixes, and in the targeted closure check, the reviewers the caller dispatched over the changed content are its required coverage. A lens left off closes its coverage of that content at that point instead of awaiting re-review.

**Gate.** Each coverage entry is reused with a matching hash and contract, marked for re-review, or closed by a fix-delta round or closure check that left its lens off.

## 3. Reconcile the round

I merge findings by stable ID and preserve source reviewers and disposition history. The caller's finding status stays authoritative. I derive `normalized_status` at reconciliation time and never write it back as caller status. Map `active`, `regression`, and caller-specific open states to `open`; `resolved`, `dismissed`, and `wontfix` to `closed`; `follow-up` and `follow-up-declined` to `deferred` outside the current scope; and the filing outcome `filed <issue URL>` to `closed`. A legacy bare `declined` reads as `follow-up-declined`. A caller status that maps to `closed` wins over any disposition, so a finding resolved after a decline stops being proposed.

I count a round only after every planned reviewer returned or was explicitly recorded unavailable and the caller reconciled every finding. I record fixes, dismissals, regressions, and newly invalidated coverage before selecting the result.

**Gate.** The ledger explains what changed since the prior round and why every prior finding or coverage entry stays valid, changed, or closed.

## 4. Return one result

- `continue`: fewer than three rounds are complete and the result names the exact next fix or affected-coverage review.
- `converged`: no Critical or Serious finding is `open`, no Moderate or Minor finding is `open`, no finding that is not `closed` carries disposition `follow-up` or `follow-up-declined`, and all required coverage is current.
- `blocked-at-cap`: round three is complete and at least one Critical or Serious finding remains open. Stop review churn and name the exact blocker fix. After that fix, allow one targeted closure check over those blocker IDs and changed sites. It updates coverage and dispositions, runs no new-finding sweep, and does not count as round four. If the check fails, stay blocked until an explicit new plan or scope decision.
- `follow-up-proposed`: no Critical or Serious finding is `open`, and at least one finding remains that blocks `converged`: a Moderate or Minor finding still `open`, or a finding that is not `closed` with disposition `follow-up` or `follow-up-declined`. The result lists every such finding as a proposed follow-up issue, so nothing drops silently.

Round three is a hard cap for the stable scope. Reworded findings, another reviewer over unchanged coverage, or a cosmetic diff count as the same round, never round four. The one targeted blocker closure check only verifies named fixes. It cannot widen coverage or emit fresh findings.

The caller files a proposed issue automatically, after `preflight-mutations`, when its finding is Critical, Serious, or an important user-facing problem, one a user of the shipped product can hit. It asks the user about every other proposed issue. An unattended run files only that automatic class. Every proposed issue that ends unfiled, whether held by an unattended run, declined by the user, or blocked by `preflight-mutations`, goes under "Not filed" in the PR body or report with its reason. A caller whose findings already live as PR review threads, such as `review-pr`, files nothing and lists each proposal under "Not filed" with its reason. In the dispositions it passes to the next round, the caller records a filed issue as `filed <issue URL>`, which closes the finding, and a user decline as `follow-up-declined`, which keeps blocking `converged` while later rounds list it under "Not filed" as declined without asking again.

The caller applies this contract. It reruns affected review coverage only for `continue`, proceeds for `converged`, stops for `blocked-at-cap`, and applies the filing rule above for `follow-up-proposed`. After a named blocker fix at the cap, `closure_check: available` is the dispatch signal for the one targeted check. The caller passes only those blocker IDs and changed sites, leaves `round` unchanged, and rejects any new-finding sweep.

**Done.** The ledger is current, unchanged evidence was reused, affected coverage is explicit, the stable-scope round is at most three, and the caller received exactly one result and next action.
