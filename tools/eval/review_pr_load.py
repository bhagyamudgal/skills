#!/usr/bin/env python3
"""Static context accounting for the review-pr skill.

Walks the load pointers in skills/review-pr/SKILL.md ("## Reference files": which
reader loads which file on which branch) and prints, per run path, the bytes main
loads (distinct and with repeats), the bytes each dispatched subagent receives, and
the prescribed gh network call count.

Static numbers are the repeatable check from bhagyamudgal/skills#60: live token
counts move with the model and the diff, but a skill edit that adds a file to a
hot path shows up here deterministically. tools/eval/test_review_pr_load.py pins
every cell below as a ceiling, so a later PR that raises any of them fails the
suite. Live tokens and wall time come from tools/eval/review_pr_tokens.py.

Model assumptions the skill text leaves open (see #60 decision 6), each
encoded in exactly one place below so a later PR can flip it and watch the
ceilings move. Monorepo: the target has packages/ or apps/, so main loads
repo-map.md (--no-monorepo drops it). Main loads only the "Severity scale"
section of finding-output-format.md, at Phase 3 step 7; finding emitters
(Subagent 1, Subagent 3, V3) load the whole file. V1/V2 report compact verdicts and load no references; V3 emits findings
and loads finding-output-format.md. Subagent prompts are counted by source
file: reviewer-prompt.md is the whole Subagent 1 prompt,
cross-cutting-prompt.md the whole Subagent 3 prompt,
verification-subagents.md the whole V1/V2/V3 prompts, and the hunter packet
is the fenced block under "Subagent 2" in dispatch-prompts.md.

Usage:
    python3 tools/eval/review_pr_load.py [--chunks N] [--json] [--no-monorepo]
"""
import argparse
import json
import pathlib

HERE = pathlib.Path(__file__).resolve().parent
SKILL_DIR = HERE.parents[1] / "skills" / "review-pr"
REF = SKILL_DIR / "references"


def size(name):
    path = SKILL_DIR / name if name == "SKILL.md" else REF / name
    return path.stat().st_size


def section_size(name):
    file_name, heading = name.split("#")
    text = (REF / file_name).read_text(encoding="utf-8")
    start = text.index(f"## {heading}\n")
    end = text.find("\n## ", start + 1)
    return len(text[start:end if end != -1 else len(text)].encode("utf-8"))


FILES = [
    "SKILL.md",
    "batch-mode.md",
    "class-sweep-and-inverse-risk.md",
    "critic-round2.md",
    "critic-verify.md",
    "cross-cutting-prompt.md",
    "dispatch-prompts.md",
    "false-positive-rules.md",
    "finding-output-format.md",
    "finding-state-phase4.md",
    "finding-state-schema.md",
    "github-posting.md",
    "github-posting-recovery.md",
    "github-posting-rerun.md",
    "phase1-timeline-state.md",
    "q5-type-coercion.md",
    "q6-cross-repo.md",
    "q6-reusability-search.md",
    "repo-map.md",
    "reviewer-prompt.md",
    "schema-design-checks.md",
    "security-prompt.md",
    "verification-subagents.md",
]

# Assumptions the skill text leaves open (see #60 decision 6). Each is encoded in
# exactly one place below so a later PR can flip it and watch the ceilings move.
#  - Monorepo: the target repo has packages/ or apps/, so main loads repo-map.md.
#    --no-monorepo drops it.
#  - V1/V2 report compact verdicts and load no references. V3 emits findings and
#    loads finding-output-format.md.
#  - Subagent prompts are counted by their source file: reviewer-prompt.md is the
#    whole Subagent 1 prompt, cross-cutting-prompt.md the whole Subagent 3
#    prompt, verification-subagents.md the whole V1/V2/V3 prompts. The hunter
#    packet is the fenced block under "Subagent 2" in dispatch-prompts.md.
MAIN_ALWAYS = [
    "SKILL.md",
    "reviewer-prompt.md",
    "dispatch-prompts.md",
    "phase1-timeline-state.md",
    "finding-state-schema.md",
    "github-posting.md",
    "critic-verify.md",
    "repo-map.md",
]

SEVERITY_SECTION = "finding-output-format.md#Severity scale"
MAIN_IF_FINDINGS = ["false-positive-rules.md", SEVERITY_SECTION]
MAIN_IF_CODE_CHANGE_FINDINGS = ["verification-subagents.md"]

SUBAGENT_1_ALWAYS = ["reviewer-prompt.md", "finding-output-format.md"]
SUBAGENT_1_COND = [
    "q5-type-coercion.md",
    "q6-reusability-search.md",
    "class-sweep-and-inverse-risk.md",
    "schema-design-checks.md",
]
SUBAGENT_1_XREPO_EXTRA = ["q6-cross-repo.md"]


def hunter_prompt_bytes():
    text = (REF / "dispatch-prompts.md").read_text(encoding="utf-8")
    start = text.index("### Subagent 2")
    fence = text.index("```", start)
    close = text.index("```", fence + 3)
    return len(text[fence + 3:close].encode("utf-8"))


def main_loads(mode, round2=False, step6_reload=False, monorepo=True,
               security=False):
    """Ordered file list main loads, repeats kept. Subagent 1 always
    dispatches, so the reviewer references never land in main. The
    cross-cutting prompt loads only in parallel-chunked, the only mode that
    dispatches Subagent 3. The trailing phase4 entry is the Phase 4
    write-back file, loaded after posting; the rerun and recovery posting
    files load only on re-runs and failures and stay out of the fresh-run
    paths. The critic-verify entry is the step-6 reload for findings routed
    back through 4.55 to 4.57. The security prompt loads only when sensitive
    paths or patterns set INCLUDE_SECURITY_REVIEWER, in either mode."""
    loads = [f for f in MAIN_ALWAYS if monorepo or f != "repo-map.md"]
    if mode == "parallel-chunked":
        loads += ["cross-cutting-prompt.md"]
    if security:
        loads += ["security-prompt.md"]
    loads += MAIN_IF_FINDINGS + MAIN_IF_CODE_CHANGE_FINDINGS
    loads += ["finding-state-phase4.md"]
    if step6_reload:
        loads += ["critic-verify.md"]
    if round2:
        loads += ["critic-round2.md"]
    return loads


def subagent_loads(chunks, hunter=True, worst=True):
    """role -> ordered reference list. Chunk reviewers share one shape; the
    xrepo-worst row adds the cross-repo Q6 block a cross-repository run
    loads on top of the local worst case."""
    cond = SUBAGENT_1_COND if worst else []
    out = {}
    for i in range(chunks):
        out[f"chunk-reviewer-{i + 1}"] = SUBAGENT_1_ALWAYS + cond
    if worst:
        out["chunk-reviewer-xrepo-worst"] = (SUBAGENT_1_ALWAYS + cond
                                             + SUBAGENT_1_XREPO_EXTRA)
    if hunter:
        out["silent-failure-hunter"] = []
    out["cross-cutting"] = ["cross-cutting-prompt.md", "finding-output-format.md"]
    out["security-reviewer"] = ["security-prompt.md", "finding-output-format.md"]
    if worst:
        out["security-reviewer"] += ["q5-type-coercion.md"]
    return out


def network_calls(mode, chunks=1, hunter=True, linked_issues=0,
                  file_level_findings=0, cross_repo=True):
    """Prescribed gh calls for a fresh run. Phase 1 is view, diff, the
    post-diff OID re-read, viewer, threads, cwd repo lookup and
    coderabbit-config, plus the tree fetch, suppressions read, and the three
    root project-rule reads (CLAUDE.md, AGENTS.md, review-guidelines.md) when
    cross-repo, plus one fetch per linked issue. Nested project-rule reads
    scale with the changed directories and are reported separately. The author comes from the
    metadata response, never a second fetch. Phase 2 dispatches subagents
    through the Agent tool with staged files, so it costs zero gh calls in
    every mode. Phase 4 is the prior-review query, create, the create
    read-backs, submit, and the submit read-back, plus one GraphQL call per
    file-level thread; the renderer routes findings against the staged diff. The Step 0
    collapse (one prior-review query instead of three) applies to re-runs
    only and stays out of the fresh-run counts. Evidence fetches inside
    V1/V2/V3, the per-finding blame and base comparison of step 4.57, the
    pre-existing tracking of posting step 8c, and re-run thread resolution
    are unbounded by the text and reported separately."""
    phase1 = 12 if cross_repo else 7
    phase1 += linked_issues
    phase2 = 0
    phase4 = 6 + file_level_findings
    return {"phase1": phase1, "phase2": phase2, "phase4": phase4,
            "total": phase1 + phase2 + phase4}


def report(chunks=3, monorepo=True):
    sizes = {f: size(f) for f in FILES}
    load_sizes = {**sizes, SEVERITY_SECTION: section_size(SEVERITY_SECTION)}

    def sums(loads):
        distinct = sum(load_sizes[f] for f in dict.fromkeys(loads))
        repeated = sum(load_sizes[f] for f in loads)
        return distinct, repeated

    paths = {}
    for mode in ("parallel-standard", "parallel-chunked"):
        loads = main_loads(mode, round2=False, monorepo=monorepo)
        d, r = sums(loads)
        net = network_calls(mode, chunks=chunks)
        paths[f"{mode}/round-1"] = {
            "main_distinct": d, "main_with_repeats": r, "network": net["total"],
        }
    std = main_loads("parallel-standard", monorepo=monorepo)
    d, r = sums(std + ["critic-verify.md"])
    paths["parallel-standard/with-step6-reload"] = {
        "main_distinct": sums(std)[0], "main_with_repeats": r,
        "network": network_calls("parallel-standard", chunks=1)["total"],
    }
    r2 = main_loads("parallel-chunked", round2=True, monorepo=monorepo)
    r1 = main_loads("parallel-chunked", round2=False, monorepo=monorepo)
    d2, r2s = sums(r2)
    d1, r1s = sums(r1)
    paths["any/round-2-delta"] = {"delta_distinct": d2 - d1,
                                  "delta_with_repeats": r2s - r1s, "network": 0}
    sec = main_loads("parallel-standard", monorepo=monorepo, security=True)
    ds, rs = sums(sec)
    d0, r0 = sums(std)
    paths["any/security-reviewer-delta"] = {"delta_distinct": ds - d0,
                                            "delta_with_repeats": rs - r0,
                                            "network": 0}

    subs = subagent_loads(chunks)
    sub_bytes = {role: sums(loads) for role, loads in subs.items()}
    sub_prompts = {
        "chunk-reviewer-prompt": sizes["reviewer-prompt.md"],
        "silent-failure-hunter-prompt": hunter_prompt_bytes(),
        "cross-cutting-prompt": sizes["cross-cutting-prompt.md"],
        "security-reviewer-prompt": sizes["security-prompt.md"],
        "verifier-prompt": sizes["verification-subagents.md"],
    }
    return {"sizes": sizes, "paths": paths, "subagent_refs": sub_bytes,
            "subagent_prompts": sub_prompts, "chunks": chunks}


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--chunks", type=int, default=3)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--no-monorepo", action="store_true")
    args = parser.parse_args()
    rep = report(chunks=args.chunks, monorepo=not args.no_monorepo)
    if args.json:
        print(json.dumps(rep, indent=2))
        return
    print(f"review-pr static load accounting ({args.chunks}-chunk baseline, "
          f"{'monorepo' if not args.no_monorepo else 'non-monorepo'} target)")
    print(f"{'path':42} {'main distinct':>14} {'with repeats':>13} {'network':>8}")
    for name, cells in rep["paths"].items():
        net = cells["network"] or "-"
        if "delta_distinct" in cells:
            print(f"{name:42} {cells['delta_distinct']:>14,} "
                  f"{cells['delta_with_repeats']:>13,} {net:>8}")
        else:
            print(f"{name:42} {cells['main_distinct']:>14,} "
                  f"{cells['main_with_repeats']:>13,} {net:>8}")
    print("\nper-subagent references (distinct, with repeats):")
    for role, (d, r) in rep["subagent_refs"].items():
        print(f"  {role:24} {d:>8,} {r:>8,}")
    print("subagent prompt sources:")
    for role, n in rep["subagent_prompts"].items():
        print(f"  {role:24} {n:>8,}")
    print(f"\ncorpus: {sum(rep['sizes'].values()):,} bytes across "
          f"{len(rep['sizes'])} files")


if __name__ == "__main__":
    main()
