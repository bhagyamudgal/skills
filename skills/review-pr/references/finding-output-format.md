# Finding output format

The single shape every reviewer and verifier uses for a finding. **Subagent 1** in Phase 2 loads it, and so do **Subagent 3** and **V3** in Phase 3. All three produce findings that Phase 3 dedupes, sweeps and persists. Without this file each invents a shape that dedupe and step 4.55 cannot parse.
`q6-reusability-search.md` points here too, so a Q6a finding comes out in the same shape
as every other finding.

Emit the fields verbatim, one per line, in the order below.

Every finding is posted to GitHub verbatim, so write it as an engineer writes to another engineer. Nothing you compose carries an em or en dash: a period or a comma does the same work, and a range takes a hyphen. Text you quote from the diff or the issue stays exactly as you found it, and the arrows and pipes in the field templates below are structure rather than prose. No bold label that restates the line it opens.

## Line number convention

`File: <path:line>` must use the **post-image line number**, the line as it appears in
the new version (the `+` side of the unified diff hunk, or unchanged context on the new
side). NOT old-side. NOT the diff hunk header offset. Omit `:line` for module-scope
findings; they route to file-level review comments.

## Per-finding block

```
Severity:    Critical | Serious | Moderate | Minor
Confidence:  high | medium | low
File:        <path:line> (or <path> alone for module-scope)
Category:    Intent | Unnecessary | DRY | Performance | Security |
             Reusability | Silent-failure | Breaking-change |
             Architecture | Testing | Prior-finding-correction
Rule-class:  <2-3 word slug: e.g. silent-failure, n+1-query, error-code-wrong-branch>
Enclosing-symbol: <function/class/component containing the cited line, or "<module>">
Issue:       <one sentence>
Why it matters: <one sentence>
Trigger path:   <the concrete real-world sequence that reaches the defect: which
                 caller/user action/data state, through which code, producing what
                 observable failure; or "latent: <why unreachable today>">
Suggested fix:  <one sentence, actionable>
Inverse risk:   <the failure mode this fix trades INTO if implemented literally,
                 or "none, pure addition">
Class-sites:    <A>/<N> (affected sites over sites searched, from the
                class_completeness audit below)
```

## Severity scale

Grade by the impact a user or operator can reach on the code as it stands, not the worst outcome you can imagine. Every model grades against these anchors, so the same defect gets the same label whoever reviews it.

- **Critical**: data loss or corruption, a security or tenancy breach, wrong money, or a crash on a common path, reachable now. Example: a write endpoint that updates a record without checking the caller's account.
- **Serious**: a wrong result or a failure on a realistic path, bounded to one feature or recoverable. Example: a filter that silently drops rows created after a cutoff.
- **Moderate**: a real defect on an edge path, or a maintainability cost that already shows. Examples: a first-save race that returns a 500 and succeeds on retry; two copies of one rule that have started to differ.
- **Minor**: correct today. Naming, a dead branch, small duplication, wording, or a real defect no caller, user, or data can reach yet. Also two kinds of finding whose outcome is right: a failure that already reaches the user or caller as an error (a failed state, an error toast, a nonzero exit) where the finding asks only for more detail in a log or message, and a message that misdescribes an operation whose result is correct. A schema change with no migration is Minor too, whatever its trigger: a `Needs a migration before merge:` note, unless the base branch's project rules say a missing migration blocks: then it is at least Moderate, with the deploy as its trigger.

A trigger that needs a request to fail names how it fails in production, such as a timeout to a remote host or an error the handler can return. A request to the app's own local server whose only failure is that server being down is latent, since the down server already causes that harm. A timeout, reset, or hang while the server runs is traced like any other trigger.

A missing migration the project rules make blocking is never latent, since the deploy reaches it. A finding whose `Trigger path` is `latent` is Minor: the path is unreachable today, no current writer can create the state it needs, and no earlier version's writer can have left that state in deployed data. A query showing zero affected rows is not enough while a current writer can still add one. Two paths are reachable without a production caller in this repo: an exported symbol of a package published to a registry, not a private workspace package, whose callers live elsewhere (cite the export and the package name), and test or build tooling that breaks the suite or CI. Moderate and above need a `Trigger path` that starts from production code, a real user action, or data that exists or can exist under current writers, and that you traced by reading the call sites. Cite those call sites as `file:line` in the field. A path you imagined but did not trace is latent. Between two levels, take the lower one and give the reason in your terminal report. A check that states its own default severity, such as Q5, Q6a, or the security reviewer's scale, keeps that default when its `Trigger path` is traced; a latent one is still Minor, and so is one about test code alone unless it breaks or hangs the suite or CI. These anchors grade every other finding.

A wrong value in an API response is observable when a consumer at the head reads that field, when the API is public, or when a linked or stacked PR named in this PR's description reads it. Cite that consumer's `file:line`, in its own PR when it lives there. A field nothing reads, now or in a named PR, is latent.

A finding that claims no runtime failure (duplication, reusability, an unneeded file, a wrong layer) writes `Trigger path: n/a, no runtime claim: <the cost that already shows, with file:line>`. It keeps the severity its anchor or its check's default gives it.

A finding about test code alone, such as a weak assertion, a missing case, or flaky timing, takes `Category: Testing` and is Minor. A test or tooling change that breaks or hangs the suite or CI is graded by that impact instead. The other exception is a test that is the only guard on a shipped behavior and provably cannot fail: name the behavior, show that no other test covers it, and show the input under which the assertion still passes when the behavior breaks. A claim that a test misses a defect because a hook, query, or callback runs asynchronously needs the library citation the reviewer prompt asks for, checked against the version in the lockfile.

A finding about access control, under `Category: Security` or graded Serious or Critical, needs a traced path where one account or role reaches data or an action it should not. Other security findings, such as a committed secret or an injection, keep their own trigger path. For an access finding, read the route's auth decorators and guards (such as `@Authorize`, context guards, middleware) and the service-layer queries on that path, and cite them as `file:line` in the `Trigger path`. When either one already enforces the boundary the finding claims is crossed, there is no finding; a role check alone does not answer a cross-account claim. A lookup keyed by id alone is not proof of a leak.

Moderate is the blocking line. Phase 3 requests changes only for an introduced finding at Moderate or above. A Minor finding still posts as a thread, marked non-blocking.

`Inverse risk` and `Class-sites` are REQUIRED on every finding that proposes a code
change, one field per cascade feeder. `/fix-pr-review` seeds its own inverse-risk check
and class sweep from these two lines. A finding printed without them forces the next
skill into a full re-derivation.

`Rule-class` and `Enclosing-symbol` are required too. The finding ID is computed from them by
`scripts/review_state.py id` (`sha1(file::enclosing_symbol::rule_class)`), never written by hand, and survives line shifts
and rewordings across review rounds. Load
`<SKILL_DIR>/references/finding-state-schema.md` for the exact ID derivation, the
normalization it assumes on both fields, and the `status` values a finding may carry.

## `class_completeness:` audit

Every finding that proposes a code change needs this. Use this EXACT field name so
Phase 3 step 4.55 can parse it:

```
class_completeness:
  - finding: <the Issue, trimmed>
    rule_class: <slug>
    signature: <the literal/pattern actually searched>
    search: <tool>("<query>", "<path>") → <N> sites
    sites:
      - <file:line or symbol>: affected | not-affected, <one clause why>
    verdict: COMPLETE (all N sites reported) | INCOMPLETE (<M> unreported sites)
```

`affected` means the site exhibits this `rule_class`; `not-affected` means the sweep
looked and it does not. `Class-sites: <A>/<N>` is the count of `affected` entries over
the total number of entries in `sites:`.

Do NOT write `handled` in this audit. `handled` belongs to a different, later layer:
`class_sites[].handled` in `<SKILL_DIR>/references/finding-state-schema.md` records
whether the PR has since COVERED an affected site. Only affected sites move into that list. One word per layer. Mixing them makes a merely-swept finding look
fixed.

If the finding proposes no code change, write exactly:
`class_completeness: N/A (no code change proposed)`.

## Run-level closing block

Subagent 1 with WHOLE-PR scope in unchunked modes ends its output
with:

```
Senior engineer approval: Yes | No
Approval reason: <one sentence>
Summary: <3 sentences. What the PR does, the biggest concern, the overall verdict.>
Verdict: approve | request-changes
```

`request-changes` needs at least one finding at Moderate or above. Minor-only output closes on `approve` with senior engineer approval Yes, a Minor Q1 intent finding included.

Chunk reviewers, Subagent 3 and V3 report findings only. They cover part of the PR, so main
composes the run-level verdict in Phase 3.
