#!/usr/bin/env python3
"""Check the complete v10 package and its documented public interfaces."""

from __future__ import annotations

import json
import ast
import re
import shutil
import unittest
from pathlib import Path

from helpers import REPO_ROOT, make_repo, run_cli
import bong_common
import bong_flow
import bong_migrate
import bong_runtime
import bong_tracker
import check_skill

SKILLS = REPO_ROOT / "skills"
SCRIPTS = SKILLS / "setup-bong-skills" / "scripts"
TEMPLATES = SKILLS / "setup-bong-skills" / "templates"
SKILL_FILES = sorted(SKILLS.glob("*/SKILL.md"))
REFERENCE_FILES = sorted(SKILLS.glob("*/references/*.md"))
DOC_FILES = [REPO_ROOT / "README.md", *SKILL_FILES, *REFERENCE_FILES, *TEMPLATES.glob("*.md")]
PUBLIC = {"bong_flow.py", "bong_tracker.py", "bong_runtime.py", "bong_worktree.py"}


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


class PackageTests(unittest.TestCase):
    def test_private_runtime_artifacts_are_excluded_without_reclassifying_project_settings(self) -> None:
        self.assertIn(".bong/runtime/", read(REPO_ROOT / ".gitignore").splitlines())
        setup = read(SKILLS / "setup-bong-skills" / "SKILL.md")
        self.assertIn("exclude private runtime", setup)
        self.assertIn("without automatically editing", setup)
        self.assertIn("approved shared settings", setup)

    def test_public_entrypoint_guards_remain_identical(self) -> None:
        guards: dict[str, dict[str, str]] = {}
        expected = {"_read_only_entrypoint", "_verify_entrypoint"}
        for name in sorted(PUBLIC):
            tree = ast.parse(read(SCRIPTS / name), filename=name)
            definitions = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name in expected]
            self.assertEqual(len(definitions), len(expected), name)
            guards[name] = {node.name: ast.dump(node, include_attributes=False) for node in definitions}
            self.assertEqual(set(guards[name]), expected, name)
        baseline = guards["bong_runtime.py"]
        for name, guard in guards.items():
            with self.subTest(script=name):
                self.assertEqual(guard, baseline)

    def test_complete_inventory_includes_six_skills_and_references(self) -> None:
        inventory = bong_migrate.inventory(REPO_ROOT)
        files = set(inventory["files"])
        self.assertEqual(inventory["version"], 10)
        self.assertEqual(len(SKILL_FILES), 6)
        self.assertTrue(set(bong_migrate.REQUIRED_FILES).issubset(files))
        self.assertIn("skills/bong-orchestrate/references/runtime.md", files)
        self.assertIn("skills/bong-plan/references/interview.md", files)
        self.assertFalse(any(name.endswith(("bong_herdr.py", "herdr.md")) for name in files))
        self.assertEqual((REPO_ROOT / "CLAUDE.md").resolve(), (REPO_ROOT / "AGENTS.md").resolve())
        self.assertEqual((REPO_ROOT / ".claude" / "skills").resolve(), SKILLS.resolve())

    def test_all_skills_use_current_preflight_and_pass_checker(self) -> None:
        self.assertEqual(bong_common.BONG_VERSION, 10)
        for path in SKILL_FILES:
            with self.subTest(skill=path.parent.name):
                self.assertIn("preflight --need 10", read(path))
                self.assertEqual(check_skill.check_skill_file(path), [])
        result = run_cli(check_skill, ["--all"])
        self.assertEqual(result.exit_code, 0, result.stdout)
        self.assertIn("descriptions within 1200", result.stdout)

    def test_old_version_is_rejected(self) -> None:
        from unittest import mock

        with mock.patch.object(bong_flow, "BONG_VERSION", 9):
            result = bong_flow._version_check(10)
        self.assertEqual(result["status"], "fail")
        self.assertIn("upgrade", result["detail"])

    def test_public_interfaces_and_migration_operations_match_docs(self) -> None:
        self.assertEqual(set(check_skill.SCRIPT_MODULES), PUBLIC)
        parser = bong_runtime.build_parser()
        commands = check_skill._subcommands(parser)
        self.assertTrue({"host", "authority", "migrate", "recover-attempt", "failure",
                         "advisor-request", "advisor-answer", "resolve-failure"}.issubset(commands))
        self.assertEqual(set(check_skill._subcommands(commands["migrate"])), {"preview", "activate", "recover"})
        readme = read(REPO_ROOT / "README.md")
        for name in PUBLIC:
            self.assertIn(name, readme)
        for phrase in ("trusted in-process `installation_authorizer`", "stock CLI", "does not authenticate",
                       ".bong/runtime/current.json", "inventory SHA256", "A person"):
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

    def test_checker_rejects_regressions(self) -> None:
        path = SKILLS / "bong-orchestrate" / "SKILL.md"
        source = read(path)
        for original, replacement, expected in (
            ("preflight --need 10", "preflight --need 9", "preflight"),
            ("Never launch a second writer until", "Launch a second writer before", "must-keep"),
            ("A person merges", "The agent merges", "must-keep"),
        ):
            with self.subTest(expected=expected):
                self.assertIn(original, source)
                self.assertIn(expected, {code for code, _ in check_skill.check_skill_text(path.parent.name,
                                                                                         source.replace(original, replacement))})
        for call in (
            check_skill.ScriptCall("bong_runtime.py", ["migrate", "preview", "--typo", "x"]),
            check_skill.ScriptCall("bong_runtime.py", ["migrate", "unknown"]),
        ):
            self.assertTrue(check_skill.split_call(call)[2])

    def test_config_and_template_keep_project_and_personal_settings_separate(self) -> None:
        config = json.loads(read(TEMPLATES / "config.example.json"))
        self.assertNotIn("roles", config)
        self.assertIn(config["runtime"]["mode"], {"single", "subagents"})
        self.assertGreaterEqual(config["runtime"]["max_parallel_workers"], 1)
        self.assertTrue({"format", "lint", "typecheck", "test", "build", "e2e"}.issubset(config["checks"]))
        self.assertLessEqual(len((TEMPLATES / "AGENTS.md").read_bytes()), 2200)
        self.assertLessEqual(len((SKILLS / "setup-bong-skills" / "references" / "protocol.md").read_bytes()), 5908)
        self.assertIn("Discuss before prototyping", read(TEMPLATES / "design.md"))
        self.assertIn("GPL-3.0-or-later", read(REPO_ROOT / "README.md"))
        self.assertIn("GNU GENERAL PUBLIC LICENSE", read(REPO_ROOT / "LICENSE"))

    def test_plan_syntax_has_distinct_condition_and_requirement_ids(self) -> None:
        source = read(SKILLS / "bong-plan" / "SKILL.md")
        self.assertRegex(source, r"- \[ \] AC-1: REQ-1 ")
        self.assertIn("literal:src/name", source)
        self.assertIn("glob:tests/**", source)
        self.assertNotRegex(source, r"(?m)^- \[ \] REQ-1:")


class ExistingPackagingCoverage(unittest.TestCase):
    def test_frontmatter_and_all_six_skill_names(self) -> None:
        expected = {"setup-bong-skills", "bong-plan", "bong-prototype", "bong-triage", "bong-orchestrate", "bong-review"}
        self.assertEqual({path.parent.name for path in SKILL_FILES}, expected)
        for path in SKILL_FILES:
            with self.subTest(skill=path.parent.name):
                fields, _ = check_skill._split_frontmatter(read(path))
                self.assertIsNotNone(fields)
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

    def test_template_config_keys_have_consumers(self) -> None:
        def paths(node: dict, prefix: str = "") -> list[str]:
            return [path for key, value in node.items()
                    for path in (paths(value, f"{prefix}{key}.") if isinstance(value, dict) else [f"{prefix}{key}"])]

        config = json.loads(read(TEMPLATES / "config.example.json"))
        scripts = "\n".join(read(path) for path in sorted(SCRIPTS.glob("*.py")))
        agent_read = {"context7.enabled", "context7.cmd"}
        for path in paths(config):
            if path in agent_read:
                continue
            name = "checks" if path.startswith("checks.") else path.rsplit(".", 1)[-1]
            quoted = rf"[\"']{re.escape(name)}[\"']"
            with self.subTest(key=path):
                self.assertRegex(scripts, rf"\.get\(\s*{quoted}|\[\s*{quoted}\s*\]")
        self.assertFalse({"spawn", "readonly"} & {path.rsplit(".", 1)[-1] for path in paths(config)})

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
        self.assertTrue(all(check_skill.find_calls(read(path)) for path in SKILL_FILES))
        self.assertGreaterEqual(sum(len(check_skill.find_calls(read(path))) for path in REFERENCE_FILES), 2)

    def test_rules_compact_and_pretty_output(self) -> None:
        from unittest import mock

        repo = make_repo()
        self.addCleanup(shutil.rmtree, repo, ignore_errors=True)
        (repo / ".bong" / "config.json").write_text('{"runtime":{"mode":"single"}}\n', encoding="utf-8")
        (repo / "docs").mkdir()
        (repo / "docs" / "rules.md").write_text("# Rules\n\n## Rules\n\n- R1 [must] Keep scope\n", encoding="utf-8")
        with mock.patch.object(bong_flow, "find_repo_root", return_value=repo):
            compact = run_cli(bong_flow, ["rules"])
            pretty = run_cli(bong_flow, ["--pretty", "rules"])
        self.assertEqual(compact.exit_code, 0, compact.stderr)
        self.assertEqual(pretty.exit_code, 0, pretty.stderr)
        self.assertEqual(len(compact.stdout.splitlines()), 1)
        self.assertGreater(len(pretty.stdout.splitlines()), 1)
        self.assertEqual(json.loads(compact.stdout), json.loads(pretty.stdout))
        self.assertEqual(json.loads(compact.stdout)["rules"][0]["id"], "R1")


if __name__ == "__main__":
    unittest.main()
