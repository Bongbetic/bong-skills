"""Contract examples for v10. These tests require a disposable test environment."""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/setup-bong-skills/scripts"))
import bong_contract


BODY = """Blocked by: T1
Touches: literal:pages/[id].tsx
Verification: python -m unittest tests.test_page
Review depth: standard

## Scope
Render the page.
## Out of Scope
Change other routes.
## Acceptance Criteria
- [ ] AC-1: A saved page renders after reload.
"""


class ContractExamples(unittest.TestCase):
    def intent(self, body=BODY, title="Render page", dependencies=None):
        return bong_contract.canonical_intent(title, body, dependencies or ["T1"])

    def test_blank_or_repeated_control_fields_are_rejected(self):
        for body in (BODY + "\nVerification: \n", BODY.replace("Touches: ", "Touches: \nTouches: ")):
            with self.subTest(body=body), self.assertRaises(ValueError):
                self.intent(body)

    def test_fenced_control_text_and_incidental_comments_do_not_change_scope(self):
        original = self.intent()
        extra = "\n<!-- tracker metadata: time -->\n```text\nVerification: evil\n```\n"
        with_note = self.intent(BODY + extra)
        self.assertEqual(bong_contract.fingerprint(original), bong_contract.fingerprint(with_note))

    def test_scope_change_is_detected_and_returns_its_delta(self):
        approved = self.intent()
        changed = self.intent(BODY.replace("literal:pages/[id].tsx", "glob:pages/**"))
        self.assertNotEqual(bong_contract.fingerprint(approved), bong_contract.fingerprint(changed))
        self.assertIn("touches", bong_contract.intent_delta(approved, changed))

    def test_duplicate_and_unidentified_conditions_are_rejected(self):
        for body in (BODY + "- [ ] AC-1: Another case\n", BODY.replace("AC-1: ", "")):
            with self.subTest(body=body), self.assertRaises(ValueError):
                self.intent(body)

    def test_bold_and_heading_sections_share_the_same_contract(self):
        bold = BODY.replace("## Scope", "**Scope**").replace("## Out of Scope", "**Out of Scope**")
        bold = bold.replace("## Acceptance Criteria", "**Acceptance Criteria**")
        self.assertEqual(self.intent(BODY), self.intent(bold))

    def test_conflicting_states_and_prototype_ready_are_rejected(self):
        for labels in ({"ticket", "ready-for-agent", "needs-human"}, {"ticket", "prototype", "ready-for-agent"}, {"spec", "ticket"}):
            with self.subTest(labels=labels), self.assertRaises(ValueError):
                bong_contract.validate_labels(labels)
        self.assertEqual(bong_contract.validate_labels({"ticket", "needs-human"}), "needs-human")

    def test_explicit_literal_brackets_and_invalid_selectors(self):
        self.assertTrue(bong_contract.selector_matches("literal:pages/[id].tsx", "pages/[id].tsx"))
        self.assertFalse(bong_contract.selector_matches("literal:pages/[id].tsx", "pages/i.tsx"))
        for selector in (".", "src/**", "literal:../outside", "glob:/src/**", "literal:C:/foo", "glob:**"):
            with self.subTest(selector=selector), self.assertRaises(ValueError):
                bong_contract.validate_selector(selector)

    def test_a_changed_file_must_stay_inside_its_checkout(self):
        with tempfile.TemporaryDirectory() as folder:
            checkout, outside = Path(folder) / "checkout", Path(folder) / "outside"
            (checkout / "src").mkdir(parents=True)
            outside.mkdir()
            (checkout / "src" / "app.py").write_text("x")
            (checkout / "src" / "escape.py").symlink_to(outside / "secret.py")
            (checkout / "linked").symlink_to(outside, target_is_directory=True)
            self.assertTrue(bong_contract.contained_path(checkout, "src/app.py"))
            for name in ("src/escape.py", "linked/file.py", "../outside/file.py", "/etc/passwd", "src/./app.py",
                         ".bong/runtime/current.json"):
                with self.subTest(name=name):
                    self.assertFalse(bong_contract.contained_path(checkout, name))

    def test_glob_double_star_obeys_directory_boundaries(self):
        self.assertTrue(bong_contract.selector_matches("glob:src/**/view?.tsx", "src/view1.tsx"))
        self.assertTrue(bong_contract.selector_matches("glob:src/**/view?.tsx", "src/nested/view1.tsx"))
        self.assertFalse(bong_contract.selector_matches("glob:src/*.tsx", "src/nested/view1.tsx"))


if __name__ == "__main__":
    unittest.main()
