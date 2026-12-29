#!/usr/bin/env python3
"""Check the complete v10 package and its documented public interfaces."""

from __future__ import annotations

import re
import unittest
from pathlib import Path

from helpers import REPO_ROOT, run_cli
import bong_tracker
import check_skill

SKILLS = REPO_ROOT / "skills"
SCRIPTS = SKILLS / "setup-bong-skills" / "scripts"
TEMPLATES = SKILLS / "setup-bong-skills" / "templates"
SKILL_FILES = sorted(SKILLS.glob("*/SKILL.md"))
REFERENCE_FILES = sorted(SKILLS.glob("*/references/*.md"))
DOC_FILES = [REPO_ROOT / "README.md", *SKILL_FILES, *REFERENCE_FILES, *TEMPLATES.glob("*.md")]


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


class PackageTests(unittest.TestCase):
    def test_private_runtime_artifacts_are_excluded_without_reclassifying_project_settings(self) -> None:
        self.assertIn(".bong/runtime/", read(REPO_ROOT / ".gitignore").splitlines())
        setup = read(SKILLS / "setup-bong-skills" / "SKILL.md")
        self.assertIn("needs no installation in the project", setup)
        self.assertIn("leave it untouched", setup)
        self.assertIn("leave it untouched", read(SKILLS / "setup-bong-skills" / "references" / "legacy.md").lower())

    def test_the_controller_is_the_one_public_command_and_the_readme_names_it(self) -> None:
        self.assertEqual(set(check_skill.SCRIPT_MODULES), {"bong_build.py"})
        commands = check_skill._subcommands(check_skill.SCRIPT_MODULES["bong_build.py"].build_parser())
        self.assertTrue({"accept", "begin", "red", "green", "review", "merge", "finish", "status", "sync",
                         "capabilities"}.issubset(commands))
        readme = read(REPO_ROOT / "README.md")
        self.assertIn("bong_build.py", readme)
        for phrase in ("npx -y skills@latest add Bongbetic/bong-skills -g -s '*' -y", "## What Bong cannot protect against",
                       "Bong is not a sandbox", "A person merges", "**not tested**",
                       "Other trackers (such as Jira or Linear) are not in this version"):
            self.assertIn(phrase, readme)

    def test_documented_calls_and_references_are_valid(self) -> None:
        self.assertTrue(check_skill.find_calls(read(REPO_ROOT / "README.md")))
        for path in DOC_FILES:
            with self.subTest(file=path.relative_to(REPO_ROOT).as_posix()):
                self.assertEqual(check_skill.check_commands(read(path)), [])
                self.assertEqual(check_skill.check_labels(read(path)), [])
        for path in SKILL_FILES:
            with self.subTest(skill=path.parent.name):
                self.assertEqual(check_skill.check_references(path.parent.name, read(path), SKILLS), [])

    def test_label_checker_flags_labels_that_are_not_standard(self) -> None:
        self.assertEqual(check_skill.check_labels("- Labels: ticket, ready-for-agent"), [])
        for text in ("- Labels: ticket, advisor-answer", "Use label `advisor-answer`.", "Use label: `advisor-answer`.",
                     "Use `needs-review`."):
            with self.subTest(text=text):
                self.assertTrue(check_skill.check_labels(text))

    def test_checker_rejects_regressions(self) -> None:
        path = SKILLS / "bong-orchestrate" / "SKILL.md"
        source = read(path)
        for original, replacement, expected in (
            ("Never write tests, code, or reviews yourself", "Write tests yourself", "must-keep"),
            ("A person merges", "The agent merges", "must-keep"),
            ("your harness's own subagent tool", "the spawn_agent tool", "forbidden"),
            ("`setup-bong-skills/scripts` folder beside this skill's folder", "scripts folder", "scripts"),
        ):
            with self.subTest(expected=expected):
                self.assertIn(original, source)
                self.assertIn(expected, {code for code, _ in check_skill.check_skill_text(path.parent.name,
                                                                                         source.replace(original, replacement))})
        for call in (
            check_skill.ScriptCall("bong_build.py", ["begin", "1-T1", "--typo", "x"]),
            check_skill.ScriptCall("bong_build.py", ["unknown"]),
        ):
            self.assertTrue(check_skill.split_call(call)[2])

    def test_template_and_reference_budgets_and_license(self) -> None:
        self.assertLessEqual(len((TEMPLATES / "AGENTS.md").read_bytes()), 2200)
        # Round eight cut protocol.md from 5,625 to about 4,640 bytes; the budget follows it. Behaviour rules the first cut
        # had dropped (re-record cost, display names, pass reuse, merge pause, release approval, gc scope) were restored,
        # and the finish row now states pass reuse exactly (same commit, or only the plan's own documents changed).
        self.assertLessEqual(len((SKILLS / "setup-bong-skills" / "references" / "protocol.md").read_bytes()), 4700)
        self.assertLessEqual(len((SKILLS / "bong-plan" / "references" / "readiness.md").read_bytes()), 3700)
        adapter = read(SKILLS / "bong-plan" / "references" / "readiness-adapters.md")
        self.assertIn("references/readiness-adapters.md", read(SKILLS / "bong-plan" / "references" / "readiness.md"))
        self.assertIn("\"complete\"", adapter)
        self.assertIn("Discuss before prototyping", read(TEMPLATES / "design.md"))
        self.assertIn("GPL-3.0-or-later", read(REPO_ROOT / "README.md"))
        self.assertIn("GNU GENERAL PUBLIC LICENSE", read(REPO_ROOT / "LICENSE"))

    def test_plan_syntax_has_distinct_condition_and_requirement_ids(self) -> None:
        source = read(SKILLS / "bong-plan" / "references" / "plan-format.md")
        self.assertRegex(source, r"(?m)^- \[ \] AC-1: ")
        self.assertIn("literal:src/calc.mjs", source)
        self.assertIn("literal:src/calc.mjs", read(SKILLS / "bong-plan" / "SKILL.md"))


class ExistingPackagingCoverage(unittest.TestCase):
    def test_frontmatter_and_all_seven_skill_names(self) -> None:
        expected = {"setup-bong-skills", "bong-plan", "bong-prototype", "bong-triage",
                    "bong-orchestrate", "bong-review", "bong-release"}
        self.assertEqual({path.parent.name for path in SKILL_FILES}, expected)
        for path in SKILL_FILES:
            with self.subTest(skill=path.parent.name):
                fields, _ = check_skill._split_frontmatter(read(path))
                self.assertIsNotNone(fields)
                assert fields is not None
                self.assertEqual(fields["name"], path.parent.name)
                self.assertTrue(fields["description"].startswith("Use when"))

    def test_design_handoff_and_stable_principles(self) -> None:
        interview = read(SKILLS / "setup-bong-skills" / "references" / "interview.md")
        design = read(TEMPLATES / "design.md")
        self.assertIn("## Design inputs", design)
        self.assertEqual(re.findall(r"^Status: .+$", design, re.MULTILINE), ["Status: pending"])
        for text in (design, interview):
            self.assertIn("Discuss before prototyping", text)
        self.assertIn("Status: none", interview)
        self.assertIn("bong-prototype", read(TEMPLATES / "AGENTS.md"))
        self.assertIn("approval", read(SKILLS / "bong-prototype" / "SKILL.md"))
        principles = read(TEMPLATES / "principles.md")
        ids = re.findall(r"^- [*][*]P(\d+) ", principles, re.MULTILINE)
        self.assertEqual(sorted(map(int, ids)), list(range(1, 28)))
        for label in ("P11 YAGNI", "P13 Dependencies", "P14 DRY", "P16 KISS"):
            self.assertIn(label, principles)

    def test_shared_model_ids_remain_unpinned(self) -> None:
        model_id = re.compile(r"claude-(opus|sonnet|haiku)-\d|gpt-\d")
        url = re.compile(r"https?://\S+")
        for path in (*SKILL_FILES, *REFERENCE_FILES, *TEMPLATES.glob("*.md")):
            with self.subTest(path=path):
                self.assertIsNone(model_id.search(url.sub(" ", read(path))))

    def test_readme_labels_and_license(self) -> None:
        readme = read(REPO_ROOT / "README.md")
        line = next(line for line in readme.splitlines() if line.startswith("Standard labels"))
        self.assertEqual(sorted(re.findall(r"`([^`]+)`", line)), sorted(name for name, _, _ in bong_tracker.STANDARD_LABELS))
        self.assertIn("\n## License\n", readme)
        self.assertIn("any later version", readme)
        self.assertNotIn("GPL-3.0-only", readme)
        lines = [line.strip() for line in read(REPO_ROOT / "LICENSE").splitlines() if line.strip()]
        self.assertIn("GNU GENERAL PUBLIC LICENSE", lines[0])
        self.assertIn("Version 3", lines[1])

    def test_ci_runs_both_verification_groups(self) -> None:
        for name in (".github/workflows/test.yml", ".gitea/workflows/test.yml", ".gitlab-ci.yml"):
            with self.subTest(path=name):
                workflow = read(REPO_ROOT / name)
                for phrase in ("python scripts/verify.py --group standard", "python -m venv .venv",
                               ".venv/bin/python -m pip install -r requirements-dev.txt",
                               ".venv/bin/python scripts/verify.py --group dev"):
                    self.assertIn(phrase, workflow)
        self.assertIn("Platform note:", read(REPO_ROOT / "README.md"))

    def test_checker_self_test_and_call_finder_are_not_empty(self) -> None:
        result = run_cli(check_skill, ["--self-test"])
        self.assertEqual(result.exit_code, 0, result.stdout)
        for name in ("setup-bong-skills", "bong-plan", "bong-orchestrate"):
            self.assertTrue(check_skill.find_calls(read(SKILLS / name / "SKILL.md")), name)
        self.assertGreaterEqual(sum(len(check_skill.find_calls(read(path))) for path in REFERENCE_FILES), 2)


if __name__ == "__main__":
    unittest.main()
