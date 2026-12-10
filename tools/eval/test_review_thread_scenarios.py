import importlib.util
import json
import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
REFERENCES = ROOT / "skills" / "review-pr" / "references"
SCRIPT = ROOT / "skills" / "review-pr" / "scripts" / "render_review.py"
SPEC = importlib.util.spec_from_file_location("render_review", SCRIPT)
render_review = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(render_review)

SCENARIOS = json.loads((pathlib.Path(__file__).resolve().parent / "review_thread_scenarios.json").read_text(encoding="utf-8"))
OUTCOMES = {"approve", "request-changes"}
MIGRATION_NOTE = "Needs a migration before merge:"


def review_from(scenario, verdict):
    given = scenario["review_input"]
    finding = render_review.EXAMPLE["findings"][0]
    findings = [{**finding, "enclosing_symbol": f"symbol{index}", "severity": entry["severity"], "origin": entry["origin"],
                 **({"blame": "abc1234"} if entry["origin"] == "pre-existing" else {})}
                for index, entry in enumerate(given["findings"])]
    return {
        **render_review.EXAMPLE,
        "verdict": verdict,
        "senior_approval": {"approved": False, "reason": "Scenario check."},
        "findings": findings,
        "blockers": [render_review.ENTRY_SHAPES["blockers"]] * given["blockers"],
    }


def severity_line(level):
    text = (REFERENCES / "finding-output-format.md").read_text(encoding="utf-8")
    return next(line for line in text.splitlines() if line.startswith(f"- **{level}**:"))


class ScenarioVerdictTest(unittest.TestCase):
    def test_renderer_accepts_each_case_with_its_expected_outcome(self):
        for scenario in SCENARIOS:
            with self.subTest(id=scenario["id"]):
                self.assertEqual(render_review.verdict_problems(review_from(scenario, scenario["expected_outcome"])), [])

    def test_renderer_rejects_each_case_with_the_other_outcome(self):
        for scenario in SCENARIOS:
            other = (OUTCOMES - {scenario["expected_outcome"]}).pop()
            with self.subTest(id=scenario["id"]):
                self.assertNotEqual(render_review.verdict_problems(review_from(scenario, other)), [])


class MissingMigrationRuleTest(unittest.TestCase):
    def test_minor_anchor_holds_the_migration_note(self):
        self.assertIn("schema change with no migration is Minor", severity_line("Minor"))

    def test_no_blocking_anchor_names_a_migration(self):
        for level in ("Critical", "Serious", "Moderate"):
            with self.subTest(level=level):
                self.assertNotIn("migration", severity_line(level))

    def test_reviewer_files_it_as_a_non_blocking_note(self):
        text = (REFERENCES / "reviewer-prompt.md").read_text(encoding="utf-8")
        self.assertIn(MIGRATION_NOTE, text)
        self.assertIn("It never blocks", text)

    def test_a_migration_note_renders_non_blocking(self):
        finding = {**render_review.EXAMPLE["findings"][0], "severity": "Minor",
                   "issue": f"{MIGRATION_NOTE} the orders.notes column"}
        self.assertFalse(render_review.is_blocking(finding))
        self.assertEqual(render_review.verdict_problems({**render_review.EXAMPLE, "verdict": "approve",
                                                         "findings": [finding], "blockers": []}), [])

    def test_base_project_rules_can_make_it_block(self):
        for name in ("reviewer-prompt.md", "finding-output-format.md", "phase1-timeline-state.md"):
            with self.subTest(file=name):
                text = " ".join((REFERENCES / name).read_text(encoding="utf-8").split())
                self.assertIn("say a missing migration blocks", text)

    def test_migration_threads_stay_out_of_open_blockers(self):
        text = (REFERENCES / "phase1-timeline-state.md").read_text(encoding="utf-8")
        self.assertIn("only ask is a missing migration", text)


if __name__ == "__main__":
    unittest.main()
