# Sweep mode: before claiming the task done

The pre-creation search only sees what you were about to write. It cannot see what was already duplicated, and diff-scoped tools cannot either. `simplify` inspects duplication introduced by the change and explicitly leaves pre-existing code alone. A handler copied into two apps last month stays invisible to every check in the pipeline, forever, unless this sweep runs.

Scope it to every file the task touched plus their siblings, not the diff.

Prefer a real clone detector for copied blocks. `jscpd` does Rabin-Karp fingerprinting over token streams and finds cross-file copies in milliseconds, so you never guess which files to compare, which is the part of a manual sweep that fails silently. If the repo has it wired up, run it; if not, `npx jscpd@5` is usually worth it before hand-rolling greps. Do not pass only the touched paths. jscpd then compares them with one another and misses a touched file's copy of an untouched one. Scan the whole source tree with the JSON reporter instead, then keep the clones that involve a touched file or one of its siblings, as check 0 below does. That one recipe works for committed, uncommitted and mixed work, reports clones that existed before the branch as well as new ones, and writes no baseline file. To see which hits the branch added, also run `npx jscpd@5 --baseline-from-ref "$BASE" .`, which needs 5.1.1 or later and refuses to run alongside a `baseline` setting, so point it at a config without that key. It also flags old clones whose extent shifted, so read each hit before reporting it. Never set `crossFormats` to the `js-ts` preset, because it strips TypeScript types before comparing, so duplicated `type` blocks disappear. Group `typescript,tsx` instead. Use the canonical `jscpd@5`, the official Rust rewrite, shipped as a self-contained native binary through npm, cargo, brew or curl. Not the third-party `jscpd-rs` port, which is a separate project and benchmarks slower.

It will not find the classes below, so still run them. A literal duplicating a named constant, and a fact duplicated between docs and code, both stay invisible to token-level detection.

Derive the file set from git rather than typing paths. It respects `.gitignore`, cannot name a directory that does not exist, and skips `node_modules` without a flag.

```bash
BASE=<merge-base or the commit you branched from>
TOUCHED=$(git diff --name-only "$BASE" -- . 2>/dev/null; git ls-files --others --exclude-standard)
SIBLINGS=$(printf '%s\n' "$TOUCHED" | while IFS= read -r f; do [ -n "$f" ] && dirname -- "$f"; done | sort -u | while IFS= read -r d; do git ls-files -- "$d"; done)
FILES=$(printf '%s\n%s\n%s' "$(git ls-files 'apps' 'packages' 'src' 2>/dev/null)" "$TOUCHED" "$SIBLINGS" | grep -vE '\.d\.ts$' | sort -u)
[ -n "$FILES" ] || FILES=$(git ls-files | grep -vE '\.d\.ts$')

# 0. Clones that involve a touched file or a sibling, old ones included. The
#    whole tree is scanned, so a copy of an untouched file is still found. A
#    touched file is always listed, tracked or not, and a root-level one counts
#    alone, since its siblings would be the whole repo.
OUT=$(mktemp -d)
npx jscpd@5 . --reporters json --output "$OUT" --silent >/dev/null
printf '%s\n' "$TOUCHED" | while IFS= read -r f; do [ -n "$f" ] || continue; d=$(dirname -- "$f"); printf '%s\n' "$f"; [ "$d" = . ] || git ls-files -- "$d"; done | sort -u > "$OUT/scope"
jq -r --rawfile scope "$OUT/scope" '
  ($scope | split("\n") | map(select(length > 0))) as $files
  | .duplicates[]
  | select(any(.firstFile.name, .secondFile.name; IN($files[])))
  | "\(.firstFile.name):\(.firstFile.start) <-> \(.secondFile.name):\(.secondFile.start) (\(.lines) lines)"' \
  "$OUT/jscpd-report.json"

# 1. Literals repeated 3+ times: the ones worth naming, or already named
#    somewhere you never searched because a name search cannot find a value.
printf '%s\n' "$FILES" | tr '\n' '\0' | xargs -0 grep -hoE "['\"][A-Za-z][A-Za-z0-9:._/-]{5,}['\"]" \
  | tr -d "\"'" | sort | uniq -c | sort -rn | awk '$1 >= 3'

# 2. A specific literal you suspect is already an exported constant.
printf '%s\n' "$FILES" | tr '\n' '\0' | xargs -0 grep -n '"text/html"'

# 3. Facts stated in a comment that already live in the docs. This is the
#    class no clone detector sees, and the one that duplicates fastest when
#    the same change writes the spec section and the comment.
git diff -U0 "$BASE" \
  | grep -E '^\+\s*(//|\*)' | sed 's/^+[[:space:]]*//' \
  | grep -oE '[A-Za-z][A-Za-z ]{28,}' | sed 's/  */ /g; s/^ //; s/ $//' | sort -u \
  | while IFS= read -r phrase; do
      hit=$(git ls-files -z '*.md' | xargs -0 grep -lF "$phrase" 2>/dev/null | head -1)
      [ -n "$hit" ] && printf '  %s -> %s\n' "$phrase" "$hit"
    done
```

Do not hand-roll a check for near-identical function bodies. A grep over declaration lines dedupes on text that contains the name, so two helpers with different names, the case worth finding, can never collide, and the check quietly reports nothing while looking like it ran. Structural similarity needs a clone detector. That is what `jscpd` above is for. Add `--ignore-identifiers` for this case. It treats names as equal, so a helper copied and renamed still matches. It is noisier, so use it in the sweep, not in a CI gate.

`jscpd` also skips repeated sequences shorter than its minimum clone size. So for every function or API the diff calls at 3 or more sites, read the lines around each call with `printf '%s\n' "$FILES" | tr '\n' '\0' | xargs -0 grep -n -C3 -F '<callee>('` and compare them across sites. The same 3-line sequence at every site, for example a set-state call followed by a notify call at 7 call sites, is one helper the sweep should report.

Commands here assume GNU-compatible `grep`. `ugrep`, `busybox` and BSD `grep` differ on bracket classes and `--exclude` ordering, so if a check returns suspiciously zero, verify it finds a planted duplicate before trusting it.

Then ask, per hit:

- Does this fact/behavior have one home, or several that can drift apart?
- If two copies exist and one is fixed, does the other silently stay broken? That is the whole test. A bug fixed in one copy staying broken in the other is the cost; everything else is style.
- For monorepos, check shared packages even if it adds a dependency edge. Duplicating across packages is worse than coupling them.
- If you wrote a new utility, ask "Could I delete this and import from somewhere else?" If yes, do that instead.

Report the sweep even when it finds nothing. A silent sweep and a skipped sweep are indistinguishable to the person reading your completion report, and only one of them is honest.
