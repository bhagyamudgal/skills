import importlib.util
import json
import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "skills" / "review-pr" / "scripts" / "render_review.py"
SPEC = importlib.util.spec_from_file_location("render_review", SCRIPT)
render_review = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(render_review)

SCENARIOS = json.loads((pathlib.Path(__file__).resolve().parent / "review_thread_scenarios.json").read_text(encoding="utf-8"))
DISPOSITIONS = {"fixed", "accepted", "pending-prerequisite", "needs-owner", "unresolved", "new"}
REQUIRED_CATEGORIES = {
    "blocking-bug", "valid-explanation", "accepted-deferral", "pre-merge-action", "follow-up-pr",
    "reviewer-disagreement", "resolved-but-unresolved", "unresolved-but-fixed", "duplicate-comment",
    "reintroduced-issue", "invalid-justification", "non-blocking-suggestion",
    "unverifiable-pending-action", "merge-critical-prerequisite-with-guideline",
}


def review_from(scenario):
    given = scenario["review_input"]
    finding = render_review.EXAMPLE["findings"][0]
    findings = [{**finding, "finding_id": f"{index:010x}", "blocking": entry["blocking"], "origin": entry["origin"],
                 **({"blame": "abc1234"} if entry["origin"] == "pre-existing" else {})}
                for index, entry in enumerate(given["findings"])]
    prerequisites = [{**render_review.ENTRY_SHAPES["prerequisites"], "merge_critical": entry["merge_critical"]}
                     for entry in given["prerequisites"]]
    return {
        **render_review.EXAMPLE,
        "verdict": scenario["expected_outcome"],
        "senior_approval": {"approved": False, "reason": "Scenario check."},
        "findings": findings,
        "blockers": [render_review.ENTRY_SHAPES["blockers"]] * given["blockers"],
        "prerequisites": prerequisites,
        "clarifications": [render_review.ENTRY_SHAPES["clarifications"]] * given["clarifications"],
    }


class ScenarioDatasetTest(unittest.TestCase):
    def test_every_required_category_has_a_case(self):
        self.assertEqual(REQUIRED_CATEGORIES - {scenario["category"] for scenario in SCENARIOS}, set())

    def test_ids_are_unique(self):
        ids = [scenario["id"] for scenario in SCENARIOS]
        self.assertEqual(len(ids), len(set(ids)))

    def test_every_case_names_a_known_disposition_and_outcome(self):
        for scenario in SCENARIOS:
            with self.subTest(id=scenario["id"]):
                self.assertIn(scenario["expected_disposition"], DISPOSITIONS)
                self.assertIn(scenario["expected_outcome"], render_review.VERDICT_EMOJI)

    def test_expected_outcome_follows_the_renderer_rules(self):
        for scenario in SCENARIOS:
            with self.subTest(id=scenario["id"]):
                self.assertEqual(render_review.expected_verdict(review_from(scenario)), scenario["expected_outcome"])

    def test_renderer_accepts_each_case_with_its_expected_outcome(self):
        for scenario in SCENARIOS:
            with self.subTest(id=scenario["id"]):
                self.assertEqual(render_review.verdict_problems(review_from(scenario)), [])


if __name__ == "__main__":
    unittest.main()
