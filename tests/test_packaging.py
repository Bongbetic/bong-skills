#!/usr/bin/env python3
"""Tests for the repository layout, the skill checker, drift between documents and scripts, and output shape."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

# helpers puts the scripts directory on sys.path; import it before the scripts and the checker.
from helpers import REPO_ROOT, make_repo, run_cli
import bong_flow
import bong_tracker
import check_skill

SKILLS_DIR = REPO_ROOT / "skills"
SCRIPT_DIR = SKILLS_DIR / "setup-bong-skills" / "scripts"
TEMPLATES_DIR = SKILLS_DIR / "setup-bong-skills" / "templates"
CONFIG_TEMPLATE = TEMPLATES_DIR / "config.example.json"
SKILL_FILES = sorted(SKILLS_DIR.glob("*/SKILL.md"))
REFERENCE_FILES = sorted(SKILLS_DIR.glob("*/references/*.md"))
DOC_FILES = [REPO_ROOT / "README.md", *sorted(p for p in TEMPLATES_DIR.iterdir() if p.is_file()), *REFERENCE_FILES]

# Config keys that no script reads by name. Each entry says which agent reads it and where that is documented.
AGENT_READ_KEYS = {
    "context7.enabled",  # agents check it before each Context7 lookup (references/context7.md, interview.md)
    "context7.cmd",  # agents prefix each Context7 lookup with it (references/context7.md, Commands)
}
ITERATED_MAPS = {"checks"}  # bong_worktree.py runs every entry of the checks map, so its names are not literals
REMOVED_KEYS = ("spawn", "readonly")
# bong_common.py is a library the scripts import, not a command. A call with only --help names no subcommand.
LIBRARY_SCRIPTS = {"bong_common.py"}

RULES_FIXTURE = """# Rules

## Rules

- R1 [must] Domain code never imports UI | applies: src/domain/**
- R2 [should] Keep commits small
"""


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _config_paths(node: dict, prefix: str = "") -> list[str]:
    paths: list[str] = []
    for key, value in node.items():
        if isinstance(value, dict):
            paths.extend(_config_paths(value, f"{prefix}{key}."))
        else:
            paths.append(f"{prefix}{key}")
    return paths


def _command_problems(text: str) -> list[tuple[str, str]]:
    """The checker's command check (check_skill.check_commands) without two false positives."""
    problems: list[tuple[str, str]] = []
    for call in check_skill.find_calls(text):
        if call.script in LIBRARY_SCRIPTS or call.args == ["--help"]:
            continue
        problems.extend(
            ("command", f"'{call.text}': {problem}") for problem in check_skill.split_call(call, check_required=True)[2]
        )
    for call in check_skill.find_shorthand_calls(text):
        problems.extend(
            ("command", f"'{call.text}': {problem}") for problem in check_skill.split_call(call, check_required=False)[2]
        )
    return problems


def _read_by_script(name: str, scripts: str) -> bool:
    """True when a script reads the key as config.get("name") or config["name"]; a bare quoted word is not enough."""
    quoted = rf"[\"']{re.escape(name)}[\"']"
    return re.search(rf"\.get\(\s*{quoted}|\[\s*{quoted}\s*\]", scripts) is not None


class TestRepoSkillPackaging(unittest.TestCase):
    def test_prior_version_is_rejected_by_current_skill_preflight(self) -> None:
        with mock.patch.object(bong_flow, "BONG_VERSION", 6):
            result = bong_flow._version_check(7)
        self.assertEqual(result["status"], "fail")
        self.assertIn("upgrade", result["detail"])
        for path in SKILL_FILES:
            self.assertIn("preflight --need 7", _read(path))

    def test_partial_upgrade_fails_preflight_even_with_new_common(self) -> None:
        for stale in ("bong_tracker.py", "bong_worktree.py", "bong_common.py", "bong_herdr.py"):
            with self.subTest(stale=stale), tempfile.TemporaryDirectory() as temp:
                scripts = Path(temp) / "scripts"
                shutil.copytree(SCRIPT_DIR, scripts)
                path = scripts / stale
                path.write_text(_read(path).replace("SCRIPT_VERSION = 7\n", ""))
                result = subprocess.run(
                    [sys.executable, str(scripts / "bong_flow.py"), "preflight", "--need", "7"],
                    cwd=temp, capture_output=True, text=True, check=False,
                )
                self.assertEqual(result.returncode, 1, result.stderr)
                data = json.loads(result.stdout)
                self.assertEqual(data["version"], 6)
                self.assertIn("upgrade", result.stdout)

    def test_old_flow_can_import_new_tracker_with_old_common(self) -> None:
        # Simulate an older common without operation_lock and an older flow that imports tracker
        # before it can emit the version failure.
        import ast
        with tempfile.TemporaryDirectory() as temp:
            scripts = Path(temp) / "scripts"
            shutil.copytree(SCRIPT_DIR, scripts)
            common = scripts / "bong_common.py"
            source = common.read_text()
            node = next(n for n in ast.parse(source).body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == "operation_lock")
            lines = source.splitlines(keepends=True)
            start = min([node.lineno, *(d.lineno for d in node.decorator_list)]) - 1
            common.write_text("".join(lines[:start] + lines[node.end_lineno:]))
            stub = scripts / "old_flow.py"
            stub.write_text('import json, bong_tracker\nprint(json.dumps({"status": "fail", "version": 4, "need": 6}))\n')
            result = subprocess.run([sys.executable, str(stub)], cwd=temp, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(result.stdout)["status"], "fail")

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

    def test_license_file_is_gpl_3_at_the_repository_root(self) -> None:
        license_path = REPO_ROOT / "LICENSE"
        self.assertTrue(license_path.is_file(), f"Missing {license_path}")
        lines = [line.strip() for line in _read(license_path).splitlines() if line.strip()]
        self.assertIn("GNU GENERAL PUBLIC LICENSE", lines[0])
        self.assertIn("Version 3", lines[1])

    def test_readme_states_gpl_3_or_later(self) -> None:
        readme = _read(REPO_ROOT / "README.md")
        self.assertIn("\n## License\n", readme)
        license_section = readme.split("\n## License\n", 1)[1]
        self.assertIn("GPL-3.0-or-later", license_section)
        self.assertIn("any later version", license_section)
        self.assertNotIn("GPL-3.0-only", readme)

    def test_readme_installs_dependencies_before_install_and_has_no_prerequisites(self) -> None:
        readme = _read(REPO_ROOT / "README.md")
        self.assertNotIn("\n## Prerequisites\n", readme)
        heading, install = "\n## Installing the dependencies\n", "\n## Install (`skills.sh`)\n"
        self.assertIn(heading, readme, "README has no '## Installing the dependencies' heading")
        self.assertIn(install, readme)
        self.assertLess(readme.index(heading), readme.index(install), "dependencies section is after Install")
        section = readme[readme.index(heading) : readme.index(install)]
        for text in (
            "nothing to `pip install`",
            "python3 --version",
            "git --version",
            "gh auth login",
            "brew install gitea-cli",
            "brew install glab",
            "brew install herdr",
            "npx --version",
        ):
            with self.subTest(text=text):
                self.assertIn(text, section)

    def test_setup_and_prototype_share_the_design_handoff(self) -> None:
        setup = SKILLS_DIR / "setup-bong-skills"
        interview = _read(setup / "references/interview.md")
        design = _read(TEMPLATES_DIR / "design.md")
        self.assertIn("## Design inputs", design)
        self.assertEqual(re.findall(r"^Status: .+$", design, re.MULTILINE), ["Status: pending"])
        for text in (design, interview):
            self.assertIn("Discuss before prototyping", text)
        self.assertIn("Status: none", interview)
        self.assertIn("Status: active", _read(SKILLS_DIR / "bong-review/SKILL.md"))
        self.assertIn("bong-prototype", _read(TEMPLATES_DIR / "AGENTS.md"))

    def test_principles_keep_stable_ids_and_cover_simple_design(self) -> None:
        principles = _read(TEMPLATES_DIR / "principles.md")
        ids = re.findall(r"^- [*][*]P(\d+) ", principles, re.MULTILINE)
        self.assertEqual(sorted(map(int, ids)), list(range(1, 28)))
        for label in ("P11 YAGNI", "P13 Dependencies", "P14 DRY", "P16 KISS"):
            self.assertIn(label, principles)

    def test_interview_advisor_question_offers_no_advisor(self) -> None:
        interview = _read(SKILLS_DIR / "setup-bong-skills" / "references" / "interview.md")
        bullet = next((line for line in interview.splitlines() if line.startswith("- `advisor`")), "")
        self.assertTrue(bullet, "interview.md has no advisor bullet")
        self.assertIn("No Advisor", bullet)
        self.assertIn("roles.advisor.enabled", bullet)

    def test_ci_checks_all_skills_and_readme_documents_ticket_edit_and_platform_note(self) -> None:
        for path in (".github/workflows/test.yml", ".gitea/workflows/test.yml", ".gitlab-ci.yml"):
            with self.subTest(path=path):
                workflow = _read(REPO_ROOT / path)
                self.assertIn("python scripts/verify.py --group standard", workflow)
                self.assertIn("python -m venv .venv", workflow)
                self.assertIn(".venv/bin/python -m pip install -r requirements-dev.txt", workflow)
                self.assertIn(".venv/bin/python scripts/verify.py --group dev", workflow)
        readme = _read(REPO_ROOT / "README.md")
        self.assertIn("ticket-edit", readme)
        self.assertIn("Platform note:", readme)


class TestSkillChecker(unittest.TestCase):
    def test_every_skill_passes_the_checker(self) -> None:
        self.assertEqual(len(SKILL_FILES), 6)
        for path in SKILL_FILES:
            with self.subTest(skill=path.parent.name):
                self.assertEqual(check_skill.check_skill_file(path), [])

    def test_descriptions_total_within_the_limit(self) -> None:
        # --all runs check_descriptions_total over the six bundled descriptions and prints its verdict.
        result = run_cli(check_skill, ["--all"])
        self.assertEqual(result.exit_code, 0, result.stdout)
        self.assertIn("ok: bundled descriptions within 1200 characters in total", result.stdout)


class TestDocumentDrift(unittest.TestCase):
    def test_references_and_skills_contain_script_calls(self) -> None:
        # A broken call finder would make the drift tests pass on empty input; these counts catch that.
        reference_calls = sum(len(check_skill.find_calls(_read(path))) for path in REFERENCE_FILES)
        self.assertGreaterEqual(reference_calls, 5)
        for path in SKILL_FILES:
            with self.subTest(skill=path.parent.name):
                self.assertTrue(check_skill.find_calls(_read(path)), "no script call found")

    def test_documents_name_only_existing_subcommands_and_flags(self) -> None:
        self.assertTrue(check_skill.find_calls(_read(REPO_ROOT / "README.md")), "README names no script call")
        for path in DOC_FILES:
            with self.subTest(doc=path.relative_to(REPO_ROOT).as_posix()):
                self.assertEqual(_command_problems(_read(path)), [])

    def test_documents_name_only_standard_labels(self) -> None:
        for path in DOC_FILES:
            with self.subTest(doc=path.relative_to(REPO_ROOT).as_posix()):
                self.assertEqual(check_skill.check_labels(_read(path)), [])

    def test_readme_standard_label_list_equals_the_scripts_list(self) -> None:
        line = next(
            (text for text in _read(REPO_ROOT / "README.md").splitlines() if text.startswith("Standard labels")),
            "",
        )
        self.assertTrue(line, "README has no line that starts with 'Standard labels'")
        readme_labels = re.findall(r"`([^`]+)`", line)
        script_labels = [name for name, _, _ in bong_tracker.STANDARD_LABELS]
        self.assertEqual(sorted(readme_labels), sorted(script_labels))


class TestDocumentBudgets(unittest.TestCase):
    def test_setup_agents_template_is_within_budget(self) -> None:
        size = len((TEMPLATES_DIR / "AGENTS.md").read_bytes())
        self.assertLessEqual(size, 2200, f"templates/AGENTS.md is {size} bytes, budget 2200")

    def test_protocol_reference_is_within_budget(self) -> None:
        path = SKILLS_DIR / "setup-bong-skills" / "references" / "protocol.md"
        size = len(path.read_bytes())
        # Audit hardening (+708 bytes): tracker, fetched and handoff text is data, not instructions; the decisions a
        # no-evidence close and ready-for-agent need, and how to handle a refusal that names a decision.
        self.assertLessEqual(size, 5908, f"protocol.md is {size} bytes, budget 5908")


class TestConfigTemplateKeys(unittest.TestCase):
    def test_every_config_key_is_read_by_a_script_or_listed(self) -> None:
        config = json.loads(_read(CONFIG_TEMPLATE))
        scripts = "\n".join(_read(p) for p in sorted(SCRIPT_DIR.glob("*.py")))
        for path in _config_paths(config):
            with self.subTest(key=path):
                if path in AGENT_READ_KEYS:
                    continue
                head = path.split(".")[0]
                name = head if head in ITERATED_MAPS else path.rsplit(".", 1)[-1]
                self.assertTrue(_read_by_script(name, scripts), f"no script reads config key {path}")

    def test_template_names_no_model_advisor_is_off_and_skills_name_no_model_id(self) -> None:
        """Model ids are matched after URLs are removed, so a source link such as .../gpt-5/guide is not a model id.

        The stripping is narrow: a model id written beside a URL still matches.
        """
        config = json.loads(_read(CONFIG_TEMPLATE))
        for name, role in config["roles"].items():
            with self.subTest(role=name):
                self.assertEqual(role["model"], "")
        self.assertIs(config["roles"]["advisor"]["enabled"], False)
        model_id = re.compile(r"claude-(opus|sonnet|haiku)-\d|gpt-\d")
        url = re.compile(r"https?://\S+")
        self.assertIsNotNone(model_id.search(url.sub(" ", "model gpt-5.4 see https://example.com/gpt-5/guide")))
        skill_files = sorted(
            p for p in SKILLS_DIR.rglob("*") if p.is_file() and "__pycache__" not in p.parts and p.suffix != ".pyc"
        )
        self.assertTrue(skill_files, "no files under skills/")
        for path in skill_files:
            with self.subTest(file=path.relative_to(REPO_ROOT).as_posix()):
                self.assertIsNone(model_id.search(url.sub(" ", _read(path))), "a model id is named under skills/")

    def test_removed_config_keys_are_not_in_the_template(self) -> None:
        names = {path.rsplit(".", 1)[-1] for path in _config_paths(json.loads(_read(CONFIG_TEMPLATE)))}
        for removed in REMOVED_KEYS:
            self.assertNotIn(removed, names)


class TestCompactOutput(unittest.TestCase):
    def test_rules_listing_is_one_compact_line_and_pretty_on_request(self) -> None:
        repo = make_repo()
        self.addCleanup(shutil.rmtree, repo, ignore_errors=True)
        # The rules command reads no config; a minimal file only shows the repository has one.
        (repo / ".bong" / "config.json").write_text('{"runtime": {"mode": "single"}}\n', encoding="utf-8")
        (repo / "docs").mkdir()
        (repo / "docs" / "rules.md").write_text(RULES_FIXTURE, encoding="utf-8")
        with mock.patch.object(bong_flow, "find_repo_root", return_value=repo):
            compact = run_cli(bong_flow, ["rules"])
            pretty = run_cli(bong_flow, ["--pretty", "rules"])

        self.assertEqual(compact.exit_code, 0, compact.stderr)
        self.assertEqual(compact.stdout, EXPECTED_COMPACT_RULES)
        self.assertEqual(pretty.exit_code, 0, pretty.stderr)
        self.assertEqual(pretty.stdout, EXPECTED_PRETTY_RULES)


EXPECTED_COMPACT_RULES = (
    '{"count":2,"rules":[{"id":"R1","level":"must","text":"Domain code never imports UI",'
    '"applies":["src/domain/**"],"check":""},{"id":"R2","level":"should","text":"Keep commits small",'
    '"applies":[],"check":""}]}\n'
)
EXPECTED_PRETTY_RULES = """{
  "count": 2,
  "rules": [
    {
      "id": "R1",
      "level": "must",
      "text": "Domain code never imports UI",
      "applies": [
        "src/domain/**"
      ],
      "check": ""
    },
    {
      "id": "R2",
      "level": "should",
      "text": "Keep commits small",
      "applies": [],
      "check": ""
    }
  ]
}
"""


if __name__ == "__main__":
    unittest.main()
