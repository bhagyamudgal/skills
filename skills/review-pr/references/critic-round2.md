# Critic pass, round 2 and later

### 4.9. Proactive regression sweep (runs before prior-state suppression, 4.95)

Skip the whole step when `CURRENT_ROUND == 1`.

Step 4.95 below only re-examines a resolved finding when a reviewer happens to re-raise
its exact ID: regressions caught by luck. This step catches them on purpose.

Dispatch **V2: Regression sweep verifier** over EVERY finding in `PRIOR_STATE` with
`status in {resolved, dismissed, wontfix}`, regardless of whether any reviewer mentioned it
this round. V2 gathers the evidence; main applies the rules below to its verdicts. Every
finding this step reopens gets its `Origin` by the step 4.57 method before the verdict.

1. **Re-verify by `rule_class`, not by ID hash.** The ID is
   `sha1(file::enclosing_symbol::rule_class)`, so the same defect resurfacing in a
   sibling symbol produces a DIFFERENT id and escapes matching entirely. Search the
   stored `class_sites`, plus any new sites the current diff added, for the class
   signature. A resolved finding whose class has an unhandled site is not resolved:
   reopen it with `status: regression` and cite the specific site.

2. **Check the stored `inverse_risk`.** If the fix that resolved this finding recorded
   an inverse risk, confirm that failure mode is absent at the current head. This is
   the cascade caught one round early.

3. **Re-validate dismissals against `depends_on`.** A `wontfix` records the code
   condition its rationale rests on. If a later commit invalidated that condition, the
   dismissal is void. Reopen with `status: active` and note which commit voided it.

4. **Attribute the lineage: bounded to one hop.** Blame the finding's cited line:
   `git blame -L <line>,<line>` locally, or the GraphQL blame in `critic-verify.md` step
   4.57 in cross-repo mode. Reload that file for the query when it has left context.

   Take the range covering the cited line and read its commit oid. Set
   `caused_by: <prior finding id>` ONLY when that commit is recorded as some
   prior finding's `commit_sha_resolved`. Otherwise `caused_by: null`. Stop there
   rather than walking back through parent commits.
   This covers the findings this step REOPENS. The findings this round raised fresh get
   the same treatment at step 4.96; both feed the count at step 7.5.

Done when every `PRIOR_STATE` entry with `status in {resolved, dismissed, wontfix}` has a
recorded V2 verdict, and the verdict count equals the dispatched count. A missing verdict
means V2 dropped that entry. Re-check it inline rather than reading silence as still-closed.

### 4.95. Apply prior-state suppression (multi-round dedup)

For each remaining finding:

1. Compute `id` with `python3 "${CLAUDE_SKILL_DIR:?}/scripts/review_state.py" id --path "$file" --symbol "$enclosing_symbol" --rule-class "$rule_class"`, one call per finding in a single shell loop, quoting each value and passing `--path ""` for a finding with no file. Never write the ID by hand.
   - If subagent failed to emit `Rule-class:` or `Enclosing-symbol:`, synthesize: `enclosing_symbol = "<module>"`, `rule_class` = the Issue's words lowercased, with stop-words removed, every character outside `[a-z0-9]` stripped, and words left empty dropped, then the first 3 hyphen-joined, so it matches the renderer's slug pattern; `unclassified` when no word remains. Log a warning so the prompt can be tuned.

2. Look up `id` in `PRIOR_STATE.findings`. If a match exists with `status in {resolved, dismissed, wontfix}`:

   - **`status == resolved`**: verify the diff between `commit_sha_resolved..HEAD` doesn't reintroduce the issue.
     - Re-introduced (resolving change reverted) → set this finding's status to `regression`, keep it (will be flagged as a fresh active finding with regression history in Phase 4).
     - Not re-introduced → DROP, log `prior-state suppression, resolved in round <round_resolved> by commit <commit_sha_resolved>`.

   - **`status in {dismissed, wontfix}`** → DROP, log `prior-state suppression, <status> in round <round_resolved>: "<dismissal_reason>"`. Exception: a finding step 3 marked `answered-correction` stays and becomes `active`, and so does any match against an `origin: pre-existing` entry that step 4.57 now marks `introduced`, held through step 3 or not.

3. A finding this step keeps, `regression` or `active`, that carries no `thread_id` and is not a `Prior-finding-correction` posts a new thread only when no `/review-pr` thread it matches under critic step 3's rule is open, leaving out threads marked `origin=pre-existing`, which step 4.57 already ruled on. Other authors' threads never stop it here, since step 3 already ruled on them. While a matched `/review-pr` thread is still open, that thread already carries it, so drop the finding as `already reported in prior review` and keep its state. Open here means unresolved and not outdated: a finding that posts keeps the `supersedes` list critic step 3 gave it, and a dropped one adds each listed thread to `CARRIED_SUPERSEDES`, rebuilt each time this step runs, which main carries into Phase 4 step 8g in `github-posting-rerun.md` as it does `DISPUTE_REPLIES`, with the finding's `id` and the open thread's first comment URL as carrier.

4. Report every finding's state as exactly one of: `active`, `resolved` (with commit), `dismissed` (with reason), `wontfix` (with reason), `regression`. The enum is closed, and it is the only status vocabulary that appears in output, logs, or comments.

### 4.96. Attribute lineage on this round's findings

Skip entirely when `CURRENT_ROUND == 1`. There is no earlier fix to attribute to, and
every finding gets `caused_by: null`.

Step 4.9 attributes lineage on findings it REOPENS from prior state. This step does it for
the findings this round raised fresh, which is the case the cascade check exists to
catch: a new finding sitting on a line the previous round's fix wrote. Skip this and
`cascade_share` is 0 by construction and the trend line always reads "Converging".

Run it over the findings that SURVIVED step 4.95, one hop, same bound as step 4.9:

1. Take the blame commit step 4.57 recorded for the finding's cited line. No recorded
   commit, because the finding cites no line or its blame failed, means `caused_by: null`.

2. Set the field:

   ```
   caused_by: <id of the prior finding whose commit_sha_resolved is that blame commit, or null>
   ```

   Set an id ONLY when the blame commit is recorded as some `PRIOR_STATE` finding's
   `commit_sha_resolved`. Otherwise `null`. Do not walk back through parent commits, and
   do not guess from proximity or topic.

3. A finding with no cited line (module-scope) gets `caused_by: null`; there is no line to
   blame. Same for a finding whose blame commit predates round 1.

4. When several prior findings share the blame commit, take the single nearest cause. The
   cardinality rule in `references/finding-state-schema.md` decides which.

Done when every surviving finding carries a `caused_by` value, `null` included. Step 7.5
counts the non-null ones; Phase 4 write-back persists them.
