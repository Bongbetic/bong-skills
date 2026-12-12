"""Extra development checks. Run with python3 -m unittest tests.properties."""

import unittest

from hypothesis import given, strategies as st

from tests.helpers import SCRIPTS_DIR
import bong_flow


class ProjectRules(unittest.TestCase):
    @given(st.lists(st.sampled_from(["must", "should"]), max_size=30))
    def test_setup_and_worker_agree_on_the_approved_rules(self, levels):
        template = SCRIPTS_DIR.parent / "templates" / "rules.md"
        text = template.read_text(encoding="utf-8")
        text += "Rules decision: confirmed\n" if levels else "Rules decision: none\n"
        for i, level in enumerate(levels, 1):
            text += f"- R{i} [{level}] Reuse native DocTypes | applies: app/**\n"

        parsed = bong_flow.parse_rules(text, require_interview=True)
        self.assertEqual(parsed["errors"], [])
        self.assertEqual([rule["level"] for rule in parsed["rules"]], levels)
        expected = [f"R{i}" for i, level in enumerate(levels, 1) if level == "must"]
        worker_rules = bong_flow._applying_must(parsed, ["app/orders.py"])
        self.assertEqual([rule["id"] for rule in worker_rules], expected)
        self.assertEqual(bong_flow._applying_must(parsed, ["docs/guide.md"]), [])

    @given(st.lists(st.sampled_from(["confirmed", "none", "pending"]), max_size=5), st.booleans())
    def test_incomplete_or_conflicting_decisions_never_pass_setup(self, answers, has_rule):
        text = "## Rules\n" + "".join(f"Rules decision: {answer}\n" for answer in answers)
        if has_rule:
            text += "- R1 [must] Prefer native types\n"
        parsed = bong_flow.parse_rules(text, require_interview=True)
        expected = ["confirmed"] if has_rule else ["none"]
        self.assertEqual(not parsed["errors"], answers == expected)
