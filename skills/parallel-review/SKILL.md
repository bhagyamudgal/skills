---
name: parallel-review
description: Run every code reviewer in parallel over a local diff and merge their findings into one ranked list. Use when the user asks for a review of uncommitted changes, says "quick review", or after significant code changes; and when another skill needs the local-diff review (`done` runs it as its review step).
---

# Parallel code review

I run every reviewer at once over the local diff and merge what they find into one ranked list. No reviewer sees another's work, so the findings stay independent.

## Workflow

### Step 1: Determine scope

- When the user specifies files, I review those files.
- Otherwise I review all unstaged and staged changes through `git diff HEAD`, plus the untracked files this task created. `git diff` never shows those, so I name each one in the reviewer prompts.
- I pin the comparison base before dispatch. When the caller supplies a merge-base SHA, as `done` does, I use it. Otherwise I resolve `git merge-base HEAD origin/<default branch>`, reading the default from `gh repo view --json defaultBranchRef`. Reviewers need it as context to tell base-branch behavior from behavior that earlier commits on this branch introduced. It never widens the review target, which stays the Step 1 scope.
- When a prior convergence artifact exists, I invoke `converge-reviews` with the pinned comparison base as baseline, the current diff hash, paths, request, planned roster and lenses, and, for a re-review after fixes, the finding IDs those fixes address, before I dispatch. I reuse an unchanged result. When it returns `continue`, I dispatch only the invalidated coverage it names. I apply any other result without starting another review round.

### Step 2: Build the roster, then dispatch

I name the roster first, then launch every member in parallel.

Members 1, 3, 4 and 5 are Agent tool `subagent_type` dispatches. Member 2 is a shell command I run myself. `/web-interface-guidelines`, `/rams` and `/backend-perf` are skills, not agent types, so members 4 and 5 are `general-purpose` agents prompted to invoke them.

On a host without Claude Code agent types, such as Codex or OpenCode, I dispatch each member as the host's general agent (Codex `spawn_agent`, OpenCode `general`) with that member's lens in the prompt. The lens for members 1 and 3 is the body of `${CLAUDE_SKILL_DIR}/agents/lean-code-reviewer.md` and `${CLAUDE_SKILL_DIR}/agents/lean-silent-failure-hunter.md`. When that file is missing, empty or unreadable, the member is `unavailable(lens not loaded)`. I run member 2 the same way as on Claude Code, and name the dispatch type I used in the roster.

When member 2 is on the roster, I load `${CLAUDE_SKILL_DIR}/references/coderabbit.md` before dispatching and follow it. It holds the trust, secret and upload-scope checks, the command, and how to read the output. When it is missing, empty or unreadable, member 2 is `unavailable(reference not loaded)` and does not run.

On every host, a member whose run exits non-zero, hits an auth or rate limit, times out, reports `review_skipped`, or returns empty output is `unavailable(<reason>)`. A missing CodeRabbit CLI counts the same way. I never fill an unavailable member's place with a stand-in.

I size the roster to the diff before I name it. `done` runs this skill after every task, so an unsized roster charges a one-line fix what a rewrite costs. I measure the Step 1 scope with `git diff --shortstat HEAD -- <paths>` when files were specified, or bare `git diff --shortstat HEAD` when they were not, and add every untracked file in scope to both the file count and the line count.

I take the first bullet that matches.

- The user asked for a quick review, then the roster is member 1 alone.
- One file and under 50 changed lines, then the roster is member 1, plus member 5 when its condition holds.
- Anything else builds the roster from the members below.

These bullets pick the members. Each member's definition, the shared prompt, and the product-intent instruction below apply at every size.

A re-review after fixing findings covers the fix delta, never the whole diff again, and I size it by that delta. That sizing picks who I dispatch this round, never the convergence scope, which `converge-reviews` keeps from the opening round. A re-review leaves member 2 off, because it is the slowest member.

Always on the roster:

1. Code Review Agent with `subagent_type: "lean-code-reviewer"`.
2. CodeRabbit, run as a shell command.

Members 1 and 3 carry only Bash and Read, which cuts their starting context. When a Claude Code host does not list a `lean-*` type, I dispatch `pr-review-toolkit:code-reviewer` or `pr-review-toolkit:silent-failure-hunter` in its place and say so in the roster.

I add to the roster when the condition holds:

3. Silent Failure Hunter with `subagent_type: "lean-silent-failure-hunter"`. I add it when the diff touches error handling, try-catch, or fallback logic.
4. UI Review Agent with `subagent_type: "general-purpose"`. I add it when the diff touches frontend or UI code. I prompt it to invoke `/web-interface-guidelines` and `/rams` against the diff and return their merged findings. When either is not loadable as a skill, it reads `~/.claude/commands/web-interface-guidelines.md` or `~/.claude/commands/rams.md` by path instead. When neither the skill nor that file exists, member 4 is `unavailable(<reason>)`, never skipped silently.
5. Backend Performance Agent with `subagent_type: "general-purpose"`. I add it when the diff touches a server-side endpoint or service, a database query, a database schema, or a database migration. I prompt it to invoke `/backend-perf`, name the source it loaded, give every check a verdict against the diff, and return each failed check as a finding. When the skill is not loadable, it reads the first of `~/.agents/skills/backend-perf/SKILL.md`, `~/.claude/skills/backend-perf/SKILL.md`, `~/.codex/skills/backend-perf/SKILL.md` or `~/.config/opencode/skills/backend-perf/SKILL.md` that exists. When none exists, member 5 returns `unavailable(<reason>)` without reviewing, never skipped silently.

The shared prompt, plus the per-agent lens, reads "Review these changed files for bugs, logic errors, and adherence to project CLAUDE.md conventions: [files]. The review target is [scope diff command] plus [in-scope untracked files] only, the Step 1 scope or the fix delta. The comparison base, [merge-base SHA], is context for the product-intent check alone: `git show [merge-base SHA]:<file>` is what the base branch has. Read the code and run no tests, type-check, lint or build. These checks already ran on this content: [each command and its result, or none]. When only a run can settle a finding, tag it `needs-run` with the exact command."

That prompt goes to every dispatched agent, members 4 and 5 and any `pr-review-toolkit` stand-in included, since none of them sees this file.

Every reviewer also carries the product-intent instruction. When a finding's fix would change observable behavior that already exists on the base branch, meaning at the pinned merge-base rather than in this branch's earlier commits, the reviewer adds a `product-intent` tag to it and reports what it found: whether a test asserts the current behavior, whether a comment or doc explains it, and which commit introduced it per `git blame` or `git log -S`, including "found nothing". Reviewers report tagged findings at their real severity and do not fix them.

I state the roster before dispatching, and I name every one of the five members I left off with its reason: the condition it failed, the roster size, the quick-review request, or the re-review rule for member 2. It is the checklist Step 3 merges against.

### Step 3: Merge

The merge is not done while any reviewer on the roster is outstanding. I account for all five members by name as reported, failed and re-dispatched, `unavailable(<reason>)`, reused from the prior convergence artifact, or left off with the reason Step 2 named, and I emit one roster coverage line that lists each of the five in its final state.

1. I merge all findings, collapsing duplicates across reviewers. A `product-intent` tag on any source finding survives the collapse, and its evidence carries into the merged finding. A `partial` tag, which marks a finding from a run that stopped early, survives only when every source carries it, and never changes the severity. A `needs-run` tag also survives only when every source carries it. I run each surviving command once, unless a recorded pass on the current content answers it, and only when it is the project's own test, type-check, lint or build command. I then remove the tag and keep, re-rank or dismiss the finding on that output. When I cannot run the command, the finding keeps its tag and severity, and I name the reason.
2. I assign each merged finding a stable ID from its file, enclosing symbol, normalized defect class, and defect-instance fingerprint. I derive the fingerprint from the smallest stable semantic code anchor, such as a callee, accessed field, branch label, or data-flow endpoints, plus the violated invariant. When two defects still share an anchor, I extend it with the nearest distinct semantic parent or operand. I normalize incidental formatting, literals, and reviewer wording, and I exclude raw line numbers. I merge only when all four parts match, and I preserve every source reviewer. The caller owns these IDs and their dispositions. I do not create a shared finding-ID authority.
3. Rank: Critical > Serious > Moderate > Minor, then present one traceable list. A `product-intent` tag rides alongside the severity and never lowers it. The tag is binding: no agent fixes a tagged finding without the user's approval, and no agent drops or downgrades it when handing the list on.
4. I invoke `converge-reviews` with the originating request, the pinned comparison base as baseline, the current diff hash, this round's reviewed paths, dispatched roster and lenses, the finding IDs a fix-delta round re-reviews, merged findings, dispositions, and prior convergence artifact. I apply its result contract, then hand the ranked list and convergence result back to the caller.
