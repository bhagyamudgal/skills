---
name: watch-pr
description: "Drive an open PR until CI is green, review bots have caught up with the head, and no thread is open. Waits on the PR watch, sends review rounds to fix-pr-review and red checks to fix-ci, merges the base on conflicts, stops at 5 pushes, never merges. Use when asked to watch or babysit a PR, keep fixing CodeRabbit rounds, or after file-pr opens one."
---

# Watch a PR until it is clean

CI usually goes green before a review bot finishes re-reviewing a push. A CI-only watch ends there, and the next round of threads lands with nobody watching. This skill keeps the PR bound until reviewers and checks agree, then reports. The watch stays on after that report until the PR merges or closes, because reviews from people, conflicts with the base and the merge itself all arrive after the bots finish.

It fixes nothing itself. `fix-pr-review` owns reviews and threads, `fix-ci` owns red checks, and `resolving-merge-conflicts` owns conflicts. Their own gates, `done` runs and push preflights apply on every round, and so do the stop-and-ask conditions in the global rules' "Commit and PR autonomy" section. It never runs `review-pr`. The reviewers are the ones already on the PR. Human approval and the merge stay with the user.

## 1. Bind the PR

Bind the PR the way `fix-ci` step 1 does, which also records the head remote, branch owner and expected remote SHA that a merge push in step 5 needs. Record `headRefOid` as the **starting head** and the current time as the **watch start**, and print both in your first message so a compaction summary keeps them. The review IDs that every earlier `watch-pr` report for this PR in the conversation handled stay handled. When `done`'s readiness card hands the PR back after a Clean report, keep that report's starting head and watch start instead, so the push budget keeps counting from the first watch. When `state` is not `OPEN`, report it and stop.

Only the thread that owns the PR watches it. A delegated child (reviewer, `delegate_task` child, subagent) never runs this skill. It reports to its parent, which watches.

When `isDraft` is true, say so in every idle line, because reviewers such as CodeRabbit skip drafts.

## 2. The stop rule

The PR is **clean** when all of these hold on the current head SHA:

1. **Checks are green.** The required checks are the contexts in the base branch's rulesets and classic protection. A required context with no check on the head is pending. When nothing is required, every check counts. A check in bucket `pass` or `skipping` is green, `fail` or `cancel` is red, anything else is pending. No check on the head at all is pending when the base branch's latest commit has check runs, and green when it has none.
2. **No unresolved review threads, except threads parked as NEEDS-INPUT or held open.** Rule 5 keeps parked ones from counting as clean. Held-open threads are ones `fix-pr-review` deliberately leaves open, PENDING-ACTION and SETTLED, which only the people in them close.
3. **Every review is handled.** A review with a body or inline comments is handled once a `fix-pr-review` run took its `#pullrequestreview-<id>` URL, and a review with neither needs no handling. Neither does a review with an empty body whose inline comments all set `in_reply_to_id`, which is what GitHub creates for every thread reply, the watch's own fix replies included. A reply in an unresolved thread already falls under rule 2. A reply posted after the watch start by a `User` account other than the watch's own, in a resolved thread, goes in the report, because `fix-pr-review` reads only unresolved threads. CodeRabbit puts nitpicks and outside-diff findings in the review body, so thread state alone misses them. A review submitted before the watch start on a commit older than the starting head counts as handled, and the report lists it when it has a body, so its nitpicks stay visible. Its open threads that are not parked still keep rule 2 from holding. A review on the starting head itself still needs a run.
4. **Every expected bot has reviewed this head.** A bot is expected when it has reviews on two or more distinct commits, or when it is `coderabbitai[bot]` and has reviewed or commented on the PR. Until a bot has reviewed this PR, it is also expected when it reviewed every one of the repository's 5 most recently updated merged PRs and its app ran at least one check run on the last commit of one of them, since a first push's checks can pass before it posts anything. The merged-PR expectation ends when its app's check run on the head completes with no review from it on this PR and an `output.title` that does not say the review was skipped, paused or rate limited, and the report names the bot as not reviewed. A title that does say so keeps the bot expected, so step 3's won't-review case names it. A bot that `reviewRequests` lists as `Bot` is expected while it stays listed, and GitHub drops it once it reviews or the request is removed. Other bots that only comment, such as deploy previews, are never expected. It is caught up when its latest review that is not reply-only, as rule 3 defines it, has a `commit_id` equal to the head SHA, or when a check run from its app concluded `success` on the head. A bot that reviews only once, such as Copilot, counts through rules 2 and 3 alone.
5. **Nothing is parked.** No `fix-pr-review` item sits as NEEDS-INPUT.

```bash
gh api repos/<owner>/<repo>/rules/branches/<base> -q '.[] | select(.type == "required_status_checks") | .parameters.required_status_checks[].context'
gh api repos/<owner>/<repo>/branches/<base>/protection/required_status_checks -q '.contexts[]'
gh pr checks <pr> --json name,bucket,link
gh api repos/<owner>/<repo>/pulls/<n>/reviews --paginate \
  -q '.[] | [.id, .user.login, .user.type, .commit_id, .submitted_at, .state, (.body | length), .html_url, .user.id] | @tsv'
gh api user -q .login
gh api repos/<owner>/<repo>/pulls/<n>/comments --paginate -q '.[] | [.pull_request_review_id, (.in_reply_to_id // ""), .user.login, .user.type, .html_url, .created_at, .updated_at] | @tsv'
gh api repos/<owner>/<repo>/issues/<n>/comments --paginate -q '.[] | select(.user.type == "Bot") | [.user.login, .updated_at, (.body | test("review (skipped|paused)|rate limit|limit reached"; "i")), .user.id] | @tsv'
gh api repos/<owner>/<repo>/issues/<n>/comments --paginate -q '.[] | [.id, .user.login, .updated_at] | @tsv'
gh api repos/<owner>/<repo>/commits/<sha>/check-runs --paginate -q '.check_runs[] | [.app.slug, .name, .status, .conclusion, .output.title] | @tsv'
gh api graphql -f query='query($o:String!,$r:String!){repository(owner:$o,name:$r){pullRequests(states:MERGED,first:5,orderBy:{field:UPDATED_AT,direction:DESC}){nodes{number reviews(first:100){nodes{author{__typename login ... on Bot{databaseId}}}} commits(last:1){nodes{commit{checkSuites(first:100){nodes{app{slug} checkRuns(first:1){totalCount}}}}}}}}}}' -F o=<owner> -F r=<repo> -q '.data.repository.pullRequests.nodes[] | [.number, ([.reviews.nodes[].author | select(.__typename == "Bot") | "\(.databaseId):\(.login)"] | unique | join(",")), ([.commits.nodes[].commit.checkSuites.nodes[] | select(.checkRuns.totalCount > 0) | .app.slug] | unique | join(","))] | @tsv'
gh pr view <pr> --json reviewRequests -q '.reviewRequests[] | select(.__typename == "Bot") | .login'
gh api graphql -f query='query($o:String!,$r:String!,$n:Int!,$after:String){repository(owner:$o,name:$r){pullRequest(number:$n){reviewThreads(first:100,after:$after){pageInfo{hasNextPage endCursor} nodes{isResolved comments(first:1){nodes{url pullRequestReview{databaseId} author{login}}}}}}}}' -F o=<owner> -F r=<repo> -F n=<n>
```

A 404 from the protection call means no classic protection. Run the check-runs query with `<sha>` set to the head for rule 4, and set to `<base>` for rule 1's no-checks case, since the commits endpoint accepts a branch name. A reply's `in_reply_to_id` is the `<id>` in its thread's `#discussion_r<id>` first-comment URL, which gives the thread's `isResolved`. The merged-PR query prints each PR's bots as `databaseId:login`. The ID equals REST's `.user.id`, so match a bot's reviews and comments by it, because logins differ between the two APIs. The login equals the `.app.slug` of its check runs and of the apps in the third column, which lists only check suites holding at least one check run. Page the thread query with `-F after=<endCursor>` while `hasNextPage` is true.

## 3. One round

A round runs on start and on every wake. Read `gh pr view <pr> --json state,isDraft,headRefOid,mergeStateStatus` again, then take the first case that applies:

- **Merged or closed.** Report and stop. The watch ends on its own. When it merged and an approved plan in this conversation has a next PR, start that PR, as the global rules' "Plan and orchestrate" section says.
- **A report already covers this state.** This case applies only on a wake, never when the user or `done` invokes the skill. When a step 6 report from an earlier round exists and every field of its state line still matches, the wake brought no news. End the turn with `no change since the report on <head SHA>` and print nothing more.
- **The push budget is spent.** Go to step 6.
- **`mergeStateStatus` is `DIRTY`.** Go to step 5. `UNKNOWN` is pending, not clean.
- **A check counted by stop rule 1 is red.** Invoke `fix-ci` with the PR URL, only when at least 2 pushes remain, because one call can push twice. Otherwise go to step 6. Its own watch covers the run it starts. When it returns without green, for base breakage, its two-round limit, an external check, or a head it cannot push, go to step 6 with its report. Never invoke it again on the same failure.
- **A review is unhandled, or a thread is open and neither parked nor held open.** Invoke `fix-pr-review` once per unhandled review, while at least 1 push remains, with its `#pullrequestreview-<id>` URL, on whatever head it landed. Use the `#discussion_r<id>` URL for an open thread whose `pullRequestReview` is not one of those reviews. Never edit, reply to, or resolve a thread inline. A `watch-pr` round runs `fix-pr-review` unattended, so it decides `Minor`, `Refactor` and `Nitpick` items itself where its auto-decidable rule allows, auto-confirms what passes a mechanical check, and parks the rest as NEEDS-INPUT. The parked set is the `#discussion_r` or `#pullrequestreview-` URLs each run's report lists as NEEDS-INPUT, each with the start time of the latest run that listed it. Carry it from round to round. Drop a thread entry once its thread resolves, or once any comment in the thread, from any account, has a `created_at` newer than that start time, so a reply sends the question back to triage. The held-open set is the thread URLs each run's report lists under Pending pre-merge actions or Settled, each with the head SHA and the start time of the run that listed it. Carry it the same way. Drop an entry once its thread resolves, the head moves off that SHA, or any comment in the thread, from any account, has a `created_at` newer than that start time, so the next round triages it again. An unattended `fix-pr-review` run never posts on a parked or held-open thread, so its own runs never drop them. An edit to an older comment drops neither kind of entry, because review bots edit their own comments in place. Only threads in those two sets are exempt from rule 2. Every parked entry counts for rule 5, and a `#pullrequestreview-` entry, which has no thread to reply in, stays until the user answers it in this conversation or a later `fix-pr-review` run on that URL stops listing it as NEEDS-INPUT. Held-open entries never count for rule 5.
- **An expected bot says it will not review the head.** Its PR comment, updated after the head was pushed, or the `output.title` of its app's check run on the head says the review was skipped, paused or rate limited. Go to step 6 and name the bot.
- **Everything else in the stop rule holds.** Go to step 6, clean when nothing is parked, questions-only otherwise.
- **Otherwise wait.** End the turn with one line naming the head SHA, what is still pending, the review IDs handled so far, and the parked set, for example `waiting on coderabbitai[bot] to review 3f2a91c (handled 2318845, 2319012; parked #discussion_r4805914638)`. Say nothing more.

When a delegate stops without finishing, go to step 6 with its report. That covers a question it asks, an abort, a fix left unpushed, and a dirty worktree. The next delegate would only abort on the same state.

## 4. Waiting

**In T3 Code**, after the first round call `watch_pull_request` once with the PR URL and `until: "merged"`, so the thread stays Working until the PR merges or closes, or step 6 turns the watch off. The watch stays on across wakes, so never call it again on a wake, and skip the call when a watch from an earlier invocation in this conversation is still on. T3 wakes the thread when a check fails, required checks pass, someone comments or reviews, the branch conflicts, or the PR merges or closes. A wake is news, not a verdict. Run the round and check the stop rule yourself. T3 does not wake on a non-required check finishing, so when a bot expected through merged-PR history finishes its check run without posting, the wait lasts until the next wake, and the idle line names that bot. Never write a `sleep` or polling loop, and never use `gh pr checks --watch`, Monitor or ScheduleWakeup for this wait. When T3 says it stopped watching because it could not read the PR, check `gh api rate_limit --jq .resources.graphql` before watching again, and never re-watch in a tight loop.

**On every other host**, there is no watcher to wake the thread, so run one round only. Run `gh pr checks <pr> --watch --fail-fast` as a background command and wait for it through the host's background wait. Run `fix-ci` if it went red, then run step 3's review case once, one `fix-pr-review` per unhandled review URL and per open, unparked thread outside those reviews, while at least 1 push remains. Then report which expected bots have not reviewed the head yet and stop.

## 5. Base drift

On `DIRTY`, the branch conflicts with its base. The base is the PR's `baseRefName`, which may be `dev` or another branch, not always `main`.

1. Run `refresh-drizzle-migration`'s step 1 in full, its config discovery and head-migration listing, against the freshly fetched base. When the head carries a Drizzle migration, invoke `refresh-drizzle-migration` on the PR URL while at least 1 push remains, and skip items 2 and 4. It merges the base, regenerates the migration, runs `done`, and pushes behind its own preflight. The global rules allow a command that only writes migration files without asking. When it stops to ask or cannot finish, stop and hand back with its report.
2. Otherwise invoke `resolving-merge-conflicts` on the PR URL. It merges the base, runs `done`, and commits. Never rebase, because rebasing a published branch rewrites its history.
3. When it cannot resolve every hunk cleanly, or stops to ask, stop and hand back with its ledger.
4. It does not push. Push the merge commit the way `fix-ci` step 7 does, with its preflight, plain push and read-back, using the step 1 bindings.

`BEHIND` alone is not a conflict. Note it in the report and merge nothing.

## 6. Stop and hand back

The budget is 5 pushes from the starting head, whoever made them: each push read-back a delegate reports, and the merge push from step 5. After a compaction, recount as `git rev-list --first-parent --count <starting-head>..<head>`, which counts a two-commit push twice and so stops early, never late.

The stop reasons are:

- **Clean.** Before reporting it, read `headRefOid` once more. When it moved, run another round instead. List every held-open thread with the reason its report gave.
- **Only questions left.** Batch every parked question into this one handback.
- **A bot said it will not review the head.**
- **A delegate stopped.**
- **Budget spent.** 5 pushes, or too few left for the next delegate, whatever is still open.

A report does not end the watch. On Clean, Only questions left, and a bot that will not review, leave the watch on. The PR still waits on review by people and on the merge, so this report is not the handback a host means when it says to unwatch before handing back. A later review, comment, conflict or the merge wakes the thread, and step 3 runs again with the same starting head, watch start, handled review IDs and push budget. When that round reaches the same stop reason on the same head with the same open items as the last report, print one line naming what changed and the new state line, and do not resume `done` again.

Call `unwatch_pull_request` before reporting only when the budget is spent or a delegate stopped, because the next wake could not be acted on. Say in the report that the watch is off, and that invoking `watch-pr` on the PR again turns it back on once the blocker is cleared.

On clean, print the report first, because `done`'s readiness card quotes its stop-reason line as evidence, then resume `done`'s post-publication run on the card of the latest push, or on `file-pr`'s card when nothing was pushed and one exists. When the latest push was the base merge, the merge makes its card stale, so run `done` fresh on the merged head instead. Never merge.

## Report

Chat only, in this order:

1. The stop reason, the head SHA, the starting head, the watch start, the PR link, and whether the watch is still on.
2. One line per round: what triggered it, the review IDs it handled, what was fixed, the commit SHA it pushed, or `no push`, and any database warning a `refresh-drizzle-migration` run reported.
3. Every thread closed without a code change, dismissed or deferred, with its link and reason, every reply a `User` account other than the watch's own left in a resolved thread after the watch start, and every pre-watch review with a body that rule 3 counted as handled.
4. Parked questions, one per line with its thread link.
5. A `BEHIND` note when the branch trails its base, and the final check state with run links.
6. The state line the next wake compares against: `state: <head SHA> reviews=<n> review-comments=<n> issue-comments=<n> latest-comment=<newest updated_at across both comment lists> open-threads=<n> checks=<green|red|pending> merge=<mergeStateStatus>`. The timestamp catches a comment edited in place, which leaves every count the same. Count `review-comments` from the `pulls/<n>/comments` query. Count `issue-comments` from the issue-comments query without the `Bot` filter, so a person's comment on the PR conversation counts. Take `latest-comment` from the `updated_at` column of those two queries.
