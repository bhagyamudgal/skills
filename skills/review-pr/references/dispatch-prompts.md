# Dispatch prompts

### Subagent 1: Claude reviewer (`general-purpose`)

Substitute `<SKILL_DIR>` throughout the prompt before use, in every mode. Derive it from the SKILL.md location through any symlink; never hardcode a path. Subagents inherit the user's repo as their working directory, so a bare `references/...` path resolves against that repo and silently finds nothing. The same substitution applies to Subagents 3 and 4 and to the Phase 3 verifiers.

#### Prompt substitutions

`<PROMPT_PREAMBLE>` and `<GROUND_TRUTH>` are each substituted into more than one prompt, so
this is their one definition. Every prompt that carries them names them by these tokens.
Substitute the block as written, with `<SKILL_DIR>` already resolved. `<DIFF_FILE>`,
`<TIMELINE_FILE>`, and `<REPO_MAP_FILE>` take the staged paths from the end of Phase 1
at each dispatch that names them.

**`<PROMPT_PREAMBLE>`**: opens Subagent 1, Subagent 3, Subagent 4 and V3, the four prompts that
emit findings. Each of them follows it with its own one-line statement of whether it closes on a
run-level verdict:

```text
## Where the reference files live
SKILL_DIR: <SKILL_DIR>
Your working directory is the user's repo, not the skill directory, so every
`<SKILL_DIR>/references/...` path in this prompt is absolute and must be used as written.
A bare `references/...` resolves against the repo and silently finds nothing.

## Output format, load this FIRST
Load `<SKILL_DIR>/references/finding-output-format.md` before you write anything. It holds
the per-finding field block, meaning `Rule-class`, `Enclosing-symbol`, `Class-sites`,
`Inverse risk` and the `class_completeness:` audit, plus the post-image line-number
convention and the run-level closing block. Emit every finding in exactly that shape; a finding in any other
shape is unparseable to the Phase 3 critic and is dropped.
```

**`<GROUND_TRUTH>`**. Opens Subagent 1, Subagent 2 and Subagent 4. Prior findings live in the staged timeline file, not pasted here:

```text
## Ground truth
Goal: <from Phase 1>
Expected touches: <from Phase 1>
Out of scope: <from Phase 1>
Timeline: <TIMELINE_FILE>. Prior findings already reported there are raised again only as a correction.
Project rules: project-rules.md beside <TIMELINE_FILE>, read at the base. A decision it records as settled is not a finding.
```

#### The prompt

Load `${CLAUDE_SKILL_DIR}/references/reviewer-prompt.md` at this dispatch. It
holds the prompt, the anti-slop rules the reviewer works under, and the note on why the
finding shape is never restated inside it.

### Subagent 2 (conditional): Silent-failure hunter

The context packet is part of the prompt, not commentary around it. Dispatch the whole block below. Without the timeline file, this subagent does not know what the PR is for or what earlier rounds closed. It re-finds settled issues and misses the rest.

Prompt:

```
Check for silent failures, swallowed errors, and inadequate error handling in the staged diff at <DIFF_FILE>. Read it; never fetch the diff yourself.

<GROUND_TRUTH>

## Already closed in earlier rounds, do not re-raise
Read the closed-findings list in <TIMELINE_FILE>.
Re-raise one only when the diff shows the resolving code was reverted.

## Trigger path
End every finding with `Trigger path:` naming the production caller, user action, or data that reaches it, as file:line, or `latent: <why>`. Tests are not production callers, but broken test or build tooling and the exports of a package published to a registry (not a private workspace package) are reachable. A latent finding is Minor.
```
