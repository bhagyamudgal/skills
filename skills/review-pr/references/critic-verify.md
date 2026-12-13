# Critic pass, verify steps

### 1. Dedupe

Merge findings describing the same issue across reviewers AND within a reviewer's output.

**Dedupe key**: `(file_path, post_image_line, normalized_symbol_name)`, NOT `Category`. For findings without a valid diff line, use `"file-level:<category>"` in place of `post_image_line` (e.g., `(config.ts, file-level:Architecture, missingvalidation)`). Two findings on the same `(file, line, symbol)` that describe the same defect are duplicates regardless of category: merge, keep higher severity, concatenate reasoning. Two different defects that share the key stay separate findings.

Lowercase symbol names and strip CamelCase boundaries. `renderUserCard` becomes `renderusercard`.

Dedupe priority when merging:
1. Severity wins: `Critical > Serious > Moderate > Minor`.
2. Category precedence for ties: `Security > Reusability > Silent-failure > Breaking-change > Performance > DRY > Unnecessary > Intent > Architecture > Testing`.
3. Keep the highest confidence.
4. **Site list always survives.** When a cross-file finding (Subagent 3) merges with a
   single-file one, keep the UNION of their sites in `Class-sites`. Collapsing a
   "3 of 4 hooks handled" finding down to the one hook a chunk reviewer happened to cite
   re-creates the exact blind spot Subagent 3 exists to close.

### 1.5. Cheap line-count sanity

For each finding with a `File: <path:line>` reference, before expensive Step 2 verification:

1. Compute `max_valid_line(path)` from `gh pr view --json files`:
   - NEW file: `max_valid_line = file.additions`
   - MODIFIED file: `max_valid_line ≈ file.additions + file.deletions_original_side + ~200 buffer`. When suspicious, fetch HEAD file length via `gh api 'repos/<owner>/<repo>/contents/<path>?ref=<head-sha>'`.
   - Cheap heuristic: if `line > (file.additions + 500)` for a NEW file, almost certainly hallucinated.

2. If `cited_line > max_valid_line`: drop and log `hallucinated reference (line <N> exceeds <M> available)`. Drop it as cited. A line that doesn't exist is not rescued by shifting it to one that does.

### 2. Verify `file:line`

Verify every finding against the stashed diff regardless of size or severity, independently of the subagent now-discarded context.

- **Routing.** Line-numbered findings go to line verification. Findings without a line number go to file-level verification. The two never mix.
- **Line verification.** `<path:line>` must point to a line on the **post-image / new side** of the hunk. Line 1 counts only when the diff adds it; anywhere else it is a placeholder. For a placeholder, an old-side-only reference, a deleted line, or a line outside any hunk, first look for the cited `Enclosing-symbol` on a changed post-image line and re-anchor the finding there. A finding whose defective site is an unchanged caller of a contract the diff changed, such as an entry point that omits a new required value, anchors at the changed line that adds the requirement and names the caller's `file:line` in its `Trigger path`. When neither applies, drop it as `hallucinated reference`.
- **File-level verification.** Verify `path` against the staged diff's files, not the metadata list (truncates past 100). A path in neither drops as `hallucinated file reference`.

### 3. Drop already-known

A match follows "Match findings to `/review-pr` threads" in `phase1-timeline-state.md`: the same file plus the same finding id, or the same rule class and the same described defect, or, for a thread with no marker, the same defect on the same symbol, at any line, against every thread `/review-pr` posted on this PR, from any round or commit, the current head included. Other reviewers' threads match on the same file and the same issue as their first comment. While a matched `/review-pr` thread is open, other than one marked `origin=pre-existing`, which step 4.57 decides, no branch below opens a second thread: the finding drops, or it replies on that thread. Check the marker branches first, then the answered branch:

1. A match whose prior thread's first comment carries `<!-- review-pr:origin=pre-existing -->`: HOLD it rather than drop it, even though the `/review-pr` reply on that thread reads as answered. Step 4.57 decides it once the finding has an origin, because a PR commit may have rewritten that old line.
2. A match whose prior thread's first comment carries `<!-- review-pr:blocking=false -->` or a Minor header, when the new finding is Moderate or above, that thread is unresolved and holds no human reply, and neither that thread nor any other matched thread is an open blocker in `OPEN_BLOCKERS`: KEEP it as a `Prior-finding-correction` that names what changed, such as a new caller, and post it as a reply on that thread, the original when duplicates also match. Set the finding's `thread_id` to that thread and add a `DISPUTE_REPLIES` entry of kind `correction` that answers the thread's first comment, with `quote` the Minor issue and `evidence` what changed. The reply carries the finding's full comment without the non-blocking marker, so the next round's `OPEN_BLOCKERS` counts the thread. That thread stays out of `OPEN_BLOCKERS`, so a drop here would let a now-reachable defect pass. If a later step lowers it to Minor, DROP it as `already reported in prior review`. Whenever a later step drops the finding or lowers it to Minor, remove its `DISPUTE_REPLIES` entry too, so the Minor thread stays as it was. A marked thread with a human reply goes to items 3 to 5, which answer that reply first; a match that also hits an open blocker goes to item 5, since that thread already blocks. A resolved or outdated match does not count.
3. The matched thread is answered, as defined in `phase1-timeline-state.md`: keep a `Prior-finding-correction` only if it quotes the reply claim it refutes, names new evidence, and links the thread, and mark it `answered-correction`. When that thread has a `DISPUTE_REPLIES` entry, note the pairing. Once step 7 has ranked the final set, set that entry's `kind` to `correction`, drop `reason`, and add `quote` (the refuted claim, one line) and `evidence` (the new evidence with its file:line, one line), but only if the correction survived every later step. A correction dropped later leaves the entry `accepted`. Otherwise DROP, log `answered in thread <thread_id>: <author_rationale>`; Phase 4 step 2 reads this log.
4. A `Prior-finding-correction` whose matched thread holds a reply `ANSWERED_COMMENTS` records as `correction`, with no newer human reply that takes a position on the finding (`phase1-timeline-state.md` skips one that only thanks or acknowledges): DROP, log `correction already delivered in thread <thread_id>`. The finding stays open on that thread.
5. Any other match NOT marked `Prior-finding-correction`: DROP, log `already reported in prior review`. Three exceptions. A finding graded Moderate or above whose only open matches are other authors' unresolved, non-outdated threads that `OPEN_BLOCKERS` leaves out for their label, such as a bot's Minor or unlabelled thread, none holding a human reply: KEEP it as a new finding with its own thread, so it decides the verdict, and DROP it as `already reported in prior review` if a later step lowers it to Minor. Then a match whose every matched thread is resolved or outdated, at least one of them outdated, is HELD for step 4.95, since the code moved under that thread and `OPEN_BLOCKERS` no longer counts it; and a match whose every matched thread is resolved, when the finding claims `status: regression` or its id is `resolved` in `PRIOR_STATE`: HOLD it for step 4.95, which decides whether the fix was reverted. An outdated thread alone never suppresses a held finding: list every matched unresolved, outdated, viewer-owned thread that holds no human reply in its `supersedes`, so its new thread replaces that thread instead of standing beside it. An outdated thread with any human reply stays open and out of `supersedes`: an answered or disputed finding is never closed by a reply that does not address it. A match whose unresolved, non-outdated thread holds a human reply that `ANSWERED_COMMENTS` does not record always drops here or in items 3 and 4: the reply flow in `DISPUTE_REPLIES` answers it, and a new thread would talk past the author.

### 4. Challenge with the 3-prong test

For each remaining finding, drop **only if all three** hold:
- (a) symptom is purely cosmetic or a nit
- (b) no user-visible behavior changes if ignored
- (c) no downstream refactor cost

Keep if **any one** fails. Log drops as `noise / 3-prong test`.

### 4.5. Reusability audit verification

For each reviewer Q6 No issues response, verify the audit. It catches a missing audit field, an insufficient search count, and uncounted class-method definitions.

#### 4.5a: Count new definitions in the diff

Match added lines (starting with `+`) against:

```
+\s*(export\s+(default\s+)?)?(async\s+)?(function|class|interface|type)\s+\w+
+\s*(export\s+)?const\s+\w+\s*(:\s*[^=]+)?=\s*(async\s+)?(\([^)]*\)|[a-zA-Z_$][\w$]*)\s*=>
+\s*(export\s+default\s+function|export\s+default\s+class|export\s+default\s+async\s+function)\s+\w+
+\s+(?:(?:private|protected|public|async|static)\s+)*\w+\s*\(
```

Patterns cover standard function/class/interface/type, arrow-function consts, default exports, and class methods inside class bodies for NestJS-style services, modifiers or not. Track `{`/`}` nesting from the nearest `class X {` to count only methods inside class blocks, and exclude control-flow keywords (`if`, `for`, `while`, `switch`, `catch`, `return`) and bare calls, which match the same shape without defining anything.

Combine into `new_definitions_count`.

#### 4.5b: Count and parse the audit

Match `(?:reusability|reuse)_searches?:` (canonical: `reusability_searches:`).

Three outcomes:

1. **Field entirely missing**: PROMPT NON-COMPLIANCE. Drop ALL Q6 "No issues" claims AND add a Serious finding "Reviewer did not include `reusability_searches:` audit, so Q6 was not performed."

2. **Field present with sentinel `N/A (no new definitions in diff)`**: verify `new_definitions_count == 0`. If holds, audit is valid. If not, treat as shallow per outcome 3.

3. **Field present with entries**: count entries. If `searches_count < new_definitions_count`, drop "Q6 No issues" claims AND add a Minor finding "Reusability check was shallow (<S> searches for <N> new definitions). Manual scan recommended before merging." with `Trigger path: n/a, no runtime claim`. It names a review gap, not a defect, so it never blocks. Give it `rule_class: shallow-reuse-check` and no `file`: it posts in the review body, not as a thread on the author's code.

   Additionally: for each entry where `N > 0` but `verified:` is missing or says `no`, mark the corresponding Q6a claim (if any) as low-confidence and log `search returned hits but reviewer did not verify semantic match`.

#### 4.5c: Log all drops to Filtered Out for auditability.

### 4.55. Class-completeness verification

For each surviving finding that proposes a code change, check its `class_completeness:` audit.
`Class-sites: <A>/<N>` counts the audit's `affected` sites over the total entries in its
`sites:` list. See "`class_completeness:` audit" in `references/finding-output-format.md`
for the vocabulary. `handled` is the state file's separate question and never appears here.

Steps 4.55 and 4.56 both run over the findings the step 6 gap check adds later, not only
over the ones the reviewers raised. See the routing note there. Every finding that
proposes a code change passes through this step; every finding carrying a `Suggested fix:`
passes through 4.56.

Batch every finding needing verification into **V1: Class-sweep verifier** and dispatch it
alongside V2/V3, within the 4-subagent cap and V1 batching in `${CLAUDE_SKILL_DIR}/references/verification-subagents.md`. Main applies the rules below to what V1 returns.

1. **Field missing entirely**: the sweep was not run. Keep the finding and let V1 run the
   sweep. Derive the signature from `Rule-class`, and append V1's result to the finding. Log
   `class sweep run by verifier because the reviewer omitted the audit`.

2. **`verdict: INCOMPLETE`**: the reviewer found sites it did not report. Fold every
   unreported site into the finding's `Class-sites` count and list them in the finding
   body. A finding covering 1 of 4 sites, reported as if it covered the defect, is a
   cascade in waiting.

3. **`verdict: COMPLETE` with `search:` naming zero tool calls**: treat as missing (case 1).

4. **Shared-symbol escalation**: if the finding's file sits in a shared package (use the
   Phase 1 repo map) OR `Enclosing-symbol` is exported, its blast radius includes every
   caller. Where the sweep stopped at the defining file, run the caller search yourself
   and note the behavioral delta at each call site. Enumerate them before the fix ships,
   not after.

Every finding that enters this step leaves it, widened. Log every widening.

Done when every finding proposing a code change exits this step with a non-empty
`Class-sites`.

### 4.56. Inverse-risk verification

For each surviving finding with a `Suggested fix:`:

1. **`Inverse risk:` missing**: derive it yourself before printing. Ask what breaks if
   the suggestion is implemented literally and nothing else changes.

2. **Inverse risk is worse than the finding**: the suggestion is not a fix. Either
   rewrite it into one that doesn't trade the defect for a bigger one, or keep the
   finding and replace the suggestion with `no safe one-line fix, needs design`.

3. **Record it.** The `inverse_risk` string is persisted to `.claude/review-state/<pr>.json`
   on the finding. Round N+1 checks it FIRST, before hunting anything new. See step 4.9.

`/fix-pr-review` implements these suggestions verbatim. An unvetted one-sentence
remedy becomes production code.

Done when every surviving finding carrying a `Suggested fix:` exits this step with a
non-empty `Inverse risk:`.

### 4.57. Attribute origin

Runs every round, round 1 included, over every surviving finding. It decides whether the
PR wrote the defect or inherited it. On the Claude Code team's internal PRs, 59% of what
their reviewer kept flagging was code that predated the PR: https://claude.dev/blog/solving-code-review-at-anthropic/

1. **No cited line** (module-scope or body-fallback): `Origin: introduced`. There is no line
   to blame, so the finding keeps blocking.

2. **Blame the cited line at the head.** Record the commit; step 4.96 reuses it.
   - In a shallow clone (`git rev-parse --is-shallow-repository` prints `true`), use the
     cross-repo commands for both blame and the step 3 comparison: missing local history must
     not read as a non-ancestor.
   - Local mode: `git blame --porcelain -L <line>,<line> "$CURRENT_HEAD" -- <path>`, first
     field of the first line. When `CURRENT_HEAD` is missing locally, run
     `git fetch --no-tags origin "pull/<number>/head"` once, and fall back to the cross-repo
     query if it is still missing.
   - Cross-repo mode: the query below with `$sha` set to `CURRENT_HEAD`. Take the range
     covering the cited line and read its commit oid. The REST commit list cannot blame a
     line, only a file, so it never supplies the commit here.

   ```graphql
   query($owner:String!, $repo:String!, $sha:String!, $path:String!) {
     repository(owner:$owner, name:$repo) {
       object(expression:$sha) {
         ... on Commit {
           blame(path:$path) {
             ranges { startingLine endingLine commit { oid } }
           }
         }
       }
     }
   }
   ```

3. **Compare with the pinned base.** The commit predates the PR when it is
   `PINNED_BASE_OID` or one of its ancestors:
   - Local mode: `git merge-base --is-ancestor <commit> "$PINNED_BASE_OID"` exits 0. When
     `PINNED_BASE_OID` is missing locally, run `git fetch --no-tags origin "$BASE_REF_NAME"`
     once first.
   - Cross-repo mode:
     `gh api "repos/<owner>/<repo>/compare/<commit>...$PINNED_BASE_OID" --jq .status`
     prints `ahead` or `identical`.

   Any other result, including a failed command, goes to item 3b.

3b. **Look for the same logic on the base.** Blame names the last commit that touched the
   line, so code the PR moved, renamed, extracted, or re-indented blames to the PR even when
   it behaves exactly as before. Before marking a finding `introduced`, pick a distinctive
   token from the cited logic (a call, a condition, a string literal, a loop header) and
   search the base for it:
   - The diff's removed lines first: the logic may sit in a `-` hunk at another path or
     indent.
   - Local mode: `git grep -n -F '<token>' "$PINNED_BASE_OID" --`, or
     `git log -S '<token>' --oneline -1 "$PINNED_BASE_OID"` when the token is rare.
   - Cross-repo mode: `gh api 'repos/<owner>/<repo>/contents/<path>?ref=<PINNED_BASE_OID>'`
     for each pre-image path the diff names for this file.

   When the base holds the same logic with the same behavior (same condition, same inputs,
   same result, only its place or shape changed), the finding is `Origin: pre-existing`.
   This covers logic the PR moved, not a new function, hook, or handler that repeats an old
   gap: new code is `introduced` even when a sibling on the base has the same defect. Any
   base sibling the class sweep folds into the finding is a separate `pre-existing` finding,
   not part of the blocking one.
   Blame the base line at `PINNED_BASE_OID` for its commit and name the base `file:line`
   beside it. Item 4 still applies: a move that also changed what the logic depends on is
   `introduced`. When no search finds it, or the behavior differs, `Origin: introduced`.

4. **Check that the PR did not make the old line wrong.** An old line can turn defective
   because the diff changed something it depends on: a caller, an argument, a type, a
   config value, or a contract. It also turns defective when the diff deletes a guard, a
   tenant filter, or a validation that protected it. Read the finding's `Why it matters`
   against the diff. When the defect needs any added, changed, or removed line to happen,
   the finding is `Origin: introduced`. When it would happen at `PINNED_BASE_OID` too, it is
   `Origin: pre-existing`. When unsure, `introduced`.

5. **Held matches from step 3.** A held finding that is still `pre-existing` drops, logged
   `already tracked in thread <thread_id>`. One that is now `introduced` stays: the PR
   rewrote the old line, so it blocks like any other finding.

Done when every surviving finding carries an `Origin`. Each `pre-existing` entry in the
Phase 4 Pre-existing section names its blame commit, so the mark can be audited.
