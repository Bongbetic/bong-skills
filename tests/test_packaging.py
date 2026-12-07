#!/usr/bin/env python3
"""Tests for the repository layout: skill frontmatter and instruction symlinks."""

from __future__ import annotations

import re
import unittest

from helpers import REPO_ROOT


class TestRepoSkillPackaging(unittest.TestCase):
    def test_all_skills_have_valid_frontmatter_and_symlinks(self) -> None:
        skills_dir = REPO_ROOT / "skills"
        found = sorted(p.name for p in skills_dir.iterdir() if p.is_dir())
        expected = [
            "bong-orchestrate",
            "bong-plan",
            "bong-prototype",
            "bong-review",
            "bong-triage",
            "setup-bong-skills",
        ]
        self.assertEqual(found, expected)

        for name in expected:
            skill_md = skills_dir / name / "SKILL.md"
            self.assertTrue(skill_md.exists(), f"Missing {skill_md}")
            text = skill_md.read_text(encoding="utf-8")
            m = re.match(r"^---\n(.*?)\n---\n", text, re.DOTALL)
            self.assertIsNotNone(m, f"Missing YAML frontmatter in {skill_md}")
            fm = m.group(1)  # type: ignore[union-attr]
            self.assertIsNotNone(re.search(rf"^name:\s*{re.escape(name)}\s*$", fm, re.MULTILINE))
            self.assertIn("description:", fm)

        self.assertEqual((REPO_ROOT / "CLAUDE.md").resolve(), (REPO_ROOT / "AGENTS.md").resolve())
        self.assertEqual((REPO_ROOT / ".claude" / "skills").resolve(), skills_dir.resolve())


if __name__ == "__main__":
    unittest.main()
