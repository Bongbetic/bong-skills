#!/usr/bin/env python3
"""Check the complete v10 package and its documented public interfaces."""

from __future__ import annotations

import json
import ast
import hashlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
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

    def test_label_checker_distinguishes_runtime_commands_from_labels(self) -> None:
        self.assertEqual(check_skill.check_labels("Runtime commands: `advisor-request`, `advisor-answer`."), [])
        for text in ("- Labels: ticket, advisor-answer", "Use label `advisor-answer`.", "Use label: `advisor-answer`.",
                     "Run `bong_tracker.py ticket-label 7 --add advisor-answer`.",
                     "Run `bong_tracker.py ticket-label 7 --add needs-review`.", "Use `needs-review`."):
            with self.subTest(text=text):
                self.assertTrue(check_skill.check_labels(text))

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


class InstalledGuardMetadataTests(unittest.TestCase):
    """Exercise the installed entry points in an independent disposable project."""

    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory(prefix="bong-guard-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.project = self.root / "project"
        self.project.mkdir()
        evidence = {"actor": "fixture", "processes": "settled", "queued_launches": "settled",
                    "worktrees": "settled", "submission_rights_revoked": True, "evidence": "fixture"}
        candidate = bong_migrate.preview(self.project, REPO_ROOT)
        installed = bong_migrate.activate(self.project, REPO_ROOT, candidate["fingerprint"], evidence,
                                          installation_authorizer=lambda *_args: True)
        self.runtime = self.project / ".bong" / "runtime"
        self.generation = self.runtime / "generations" / installed["generation"]
        self.pointer = self.runtime / "current.json"
        self.journal = self.runtime / "journal.json"
        self.pointer_bytes = self.pointer.read_bytes()
        self.journal_bytes = self.journal.read_bytes()

    def invoke(self, name: str, args: list[str] | None = None, *, generation: Path | None = None,
               env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
        script = (generation or self.generation) / "skills" / "setup-bong-skills" / "scripts" / name
        environment = os.environ.copy()
        environment["PYTHONDONTWRITEBYTECODE"] = "1"
        environment.update(env or {})
        return subprocess.run([sys.executable, str(script), *(args or ["--help"])], cwd=self.project,
                              env=environment, capture_output=True, text=True, timeout=30)

    def assert_refused(self, result: subprocess.CompletedProcess[str]) -> None:
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(json.loads(result.stdout)["status"], "refused")
        self.assertNotIn("Traceback", result.stderr)

    def install_next_generation(self) -> Path:
        candidate = self.root / "next-candidate"
        shutil.copytree(SKILLS, candidate / "skills")
        (candidate / "skills" / "bong-plan" / "SKILL.md").write_text("# changed candidate\n")
        evidence = {"actor": "fixture", "processes": "settled", "queued_launches": "settled",
                    "worktrees": "settled", "submission_rights_revoked": True, "evidence": "fixture"}
        planned = bong_migrate.preview(self.project, candidate)
        installed = bong_migrate.activate(self.project, candidate, planned["fingerprint"], evidence,
                                          installation_authorizer=lambda *_args: True)
        return self.runtime / "generations" / installed["generation"]

    def test_every_installed_entry_refuses_invalid_metadata_and_accepts_valid(self) -> None:
        pointer = json.loads(self.pointer_bytes)
        journal = json.loads(self.journal_bytes)
        missing_activation = {key: value for key, value in journal.items() if key != "activation_id"}
        mismatch_backup = {**journal, "backup": "0" * 32}
        cases = [(self.pointer, b"[]"), (self.pointer, b"null"),
                 (self.pointer, json.dumps({**pointer, "schema": True}).encode()),
                 (self.pointer, self.pointer_bytes.replace(b'"schema":1', b'"schema":1,"schema":1')),
                 (self.journal, b"[]"), (self.journal, b"null"),
                 (self.journal, json.dumps({**journal, "schema": True}).encode()),
                 (self.journal, self.journal_bytes.replace(b'"schema":1', b'"schema":1,"schema":1')),
                 (self.journal, json.dumps(missing_activation).encode()),
                 (self.journal, json.dumps(mismatch_backup).encode()),
                 (self.journal, json.dumps({**journal, "effects": None}).encode()),
                 (self.journal, json.dumps({**journal, "effects": [{"kind": "launch"}]}).encode())]
        for name in sorted(PUBLIC):
            with self.subTest(script=name, metadata="valid"):
                self.assertEqual(self.invoke(name).returncode, 0)
            for path, bad in cases:
                with self.subTest(script=name, metadata=path.name, value=bad[:80]):
                    self.pointer.write_bytes(self.pointer_bytes)
                    self.journal.write_bytes(self.journal_bytes)
                    path.write_bytes(bad)
                    self.assert_refused(self.invoke(name))
            self.pointer.write_bytes(self.pointer_bytes)
            self.journal.write_bytes(self.journal_bytes)

    def test_missing_backup_directory_blocks_before_import(self) -> None:
        backup_id = json.loads(self.journal_bytes)["backup"]
        backup = self.runtime / "backups" / backup_id
        displaced = self.root / "displaced-backup"
        backup.rename(displaced)
        for name in sorted(PUBLIC):
            with self.subTest(script=name):
                self.assert_refused(self.invoke(name))

    def test_unreadable_generation_directory_is_not_silently_skipped(self) -> None:
        hidden = self.generation / "skills" / "bong-plan" / "unreadable"
        hidden.mkdir()
        hook = self.root / "scandir-hook"
        hook.mkdir()
        (hook / "sitecustomize.py").write_text(
            "import os\n"
            "original = os.scandir\n"
            "def scan(path):\n"
            "    if os.fspath(path) == os.environ['BONG_TEST_UNREADABLE']:\n"
            "        raise PermissionError('fixture directory unreadable')\n"
            "    return original(path)\n"
            "os.scandir = scan\n"
        )
        result = self.invoke("bong_runtime.py", env={"PYTHONPATH": str(hook), "BONG_TEST_UNREADABLE": str(hidden)})
        self.assert_refused(result)

    def test_invalid_metadata_cannot_import_a_component_trap(self) -> None:
        candidate = self.root / "candidate"
        shutil.copytree(SKILLS, candidate / "skills")
        trap = candidate / "skills" / "setup-bong-skills" / "scripts" / "bong_common.py"
        marker = self.root / "imported-marker"
        trap.write_text(f"from pathlib import Path\nPath({str(marker)!r}).write_text('imported')\n")
        project = self.root / "trap-project"
        project.mkdir()
        evidence = {"actor": "fixture", "processes": "settled", "queued_launches": "settled",
                    "worktrees": "settled", "submission_rights_revoked": True, "evidence": "fixture"}
        planned = bong_migrate.preview(project, candidate)
        installed = bong_migrate.activate(project, candidate, planned["fingerprint"], evidence,
                                          installation_authorizer=lambda *_args: True)
        runtime = project / ".bong" / "runtime"
        pointer = runtime / "current.json"
        pointer.write_text(json.dumps({"schema": True, "generation": installed["generation"]}))
        script = runtime / "generations" / installed["generation"] / "skills" / "setup-bong-skills" / "scripts" / "bong_runtime.py"
        result = subprocess.run([sys.executable, str(script), "--help"], cwd=project,
                                capture_output=True, text=True, timeout=30)
        self.assert_refused(result)
        self.assertFalse(marker.exists())

    def test_manifest_is_a_strict_object_with_exact_integer_versions(self) -> None:
        manifest_path = self.generation / ".generation-inventory.json"
        original = manifest_path.read_bytes()
        duplicate = original.replace(b'"schema":1', b'"schema":1,"schema":1')
        for bad in (b"[]", b"null", duplicate):
            manifest_path.write_bytes(bad)
            with self.subTest(manifest=bad[:80]):
                self.assert_refused(self.invoke("bong_runtime.py"))
        manifest_path.write_bytes(original)
        for field, value in (("schema", True), ("version", 10.0)):
            with self.subTest(field=field):
                manifest = json.loads(original)
                manifest[field] = value
                canonical = json.dumps(manifest, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()
                digest = hashlib.sha256(canonical).hexdigest()
                moved = self.generation.with_name(digest)
                self.generation.rename(moved)
                try:
                    (moved / ".generation-inventory.json").write_bytes(canonical + b"\n")
                    self.pointer.write_text(json.dumps({**json.loads(self.pointer_bytes), "generation": digest}))
                    self.journal.write_text(json.dumps({**json.loads(self.journal_bytes), "generation": digest}))
                    self.assert_refused(self.invoke("bong_runtime.py", generation=moved))
                finally:
                    (moved / ".generation-inventory.json").write_bytes(original)
                    moved.rename(self.generation)
                    self.pointer.write_bytes(self.pointer_bytes)
                    self.journal.write_bytes(self.journal_bytes)

    def test_previous_generation_tree_must_remain_complete(self) -> None:
        current = self.install_next_generation()
        previous_file = self.generation / "skills" / "bong-plan" / "SKILL.md"
        original = previous_file.read_bytes()
        self.assertEqual(self.invoke("bong_runtime.py", generation=current).returncode, 0)
        for change in ("modified", "missing"):
            with self.subTest(change=change):
                if change == "modified":
                    previous_file.write_text("# damaged previous generation\n")
                else:
                    previous_file.unlink()
                for name in sorted(PUBLIC):
                    with self.subTest(script=name):
                        self.assert_refused(self.invoke(name, generation=current))
                previous_file.write_bytes(original)

    def test_lock_reread_rechecks_previous_generation_files(self) -> None:
        current = self.install_next_generation()
        old_file = self.generation / "skills" / "bong-plan" / "SKILL.md"
        journal_before = self.journal.read_bytes()
        hook = self.root / "prior-hook"
        hook.mkdir()
        (hook / "sitecustomize.py").write_text(
            "import fcntl, os, pathlib\n"
            "original = fcntl.flock\n"
            "def swap(fd, operation):\n"
            "    if operation == fcntl.LOCK_EX:\n"
            "        pathlib.Path(os.environ['BONG_TEST_PREVIOUS_FILE']).write_text('changed')\n"
            "    return original(fd, operation)\n"
            "fcntl.flock = swap\n"
        )
        args = ["recover-attempt", '{"attempt_id":"a","attempt_key":"k","owner_generation":1}', "null"]
        result = self.invoke("bong_runtime.py", args, generation=current,
                             env={"PYTHONPATH": str(hook), "BONG_TEST_PREVIOUS_FILE": str(old_file)})
        self.assert_refused(result)
        self.assertEqual(self.journal.read_bytes(), journal_before)

    def test_lock_reread_refuses_metadata_changed_after_first_read(self) -> None:
        hook = self.root / "hook"
        hook.mkdir()
        bad_journal = self.root / "bad-journal.json"
        bad_journal.write_text(json.dumps({**json.loads(self.journal_bytes), "schema": True}))
        (hook / "sitecustomize.py").write_text(
            "import fcntl, os, pathlib\n"
            "original = fcntl.flock\n"
            "def swap(fd, operation):\n"
            "    if operation == fcntl.LOCK_EX:\n"
            "        pathlib.Path(os.environ['BONG_TEST_JOURNAL']).write_bytes("
            "pathlib.Path(os.environ['BONG_TEST_PAYLOAD']).read_bytes())\n"
            "    return original(fd, operation)\n"
            "fcntl.flock = swap\n"
        )
        args = ["recover-attempt", '{"attempt_id":"a","attempt_key":"k","owner_generation":1}', "null"]
        result = self.invoke("bong_runtime.py", args, env={"PYTHONPATH": str(hook),
                             "BONG_TEST_JOURNAL": str(self.journal), "BONG_TEST_PAYLOAD": str(bad_journal)})
        self.assert_refused(result)
        self.assertEqual(self.journal.read_bytes(), bad_journal.read_bytes())

    def test_lock_reread_rejects_boolean_manifest_schema(self) -> None:
        manifest = self.generation / ".generation-inventory.json"
        altered = self.root / "altered-manifest.json"
        altered.write_bytes(manifest.read_bytes().replace(b'"schema":1', b'"schema":true'))
        hook = self.root / "manifest-hook"
        hook.mkdir()
        (hook / "sitecustomize.py").write_text(
            "import fcntl, os, pathlib\n"
            "original = fcntl.flock\n"
            "def swap(fd, operation):\n"
            "    if operation == fcntl.LOCK_EX:\n"
            "        pathlib.Path(os.environ['BONG_TEST_MANIFEST']).write_bytes("
            "pathlib.Path(os.environ['BONG_TEST_PAYLOAD']).read_bytes())\n"
            "    return original(fd, operation)\n"
            "fcntl.flock = swap\n"
        )
        args = ["recover-attempt", '{"attempt_id":"a","attempt_key":"k","owner_generation":1}', "null"]
        result = self.invoke("bong_runtime.py", args, env={"PYTHONPATH": str(hook),
                             "BONG_TEST_MANIFEST": str(manifest), "BONG_TEST_PAYLOAD": str(altered)})
        self.assert_refused(result)
        self.assertEqual(self.journal.read_bytes(), self.journal_bytes)

    def test_lock_reread_detects_type_change_in_additional_journal_data(self) -> None:
        journal = {**json.loads(self.journal_bytes), "additional": 1}
        self.journal.write_text(json.dumps(journal))
        altered = self.root / "altered-journal.json"
        altered.write_text(json.dumps({**journal, "additional": True}))
        hook = self.root / "additional-hook"
        hook.mkdir()
        (hook / "sitecustomize.py").write_text(
            "import fcntl, os, pathlib\n"
            "original = fcntl.flock\n"
            "def swap(fd, operation):\n"
            "    if operation == fcntl.LOCK_EX:\n"
            "        pathlib.Path(os.environ['BONG_TEST_JOURNAL']).write_bytes("
            "pathlib.Path(os.environ['BONG_TEST_PAYLOAD']).read_bytes())\n"
            "    return original(fd, operation)\n"
            "fcntl.flock = swap\n"
        )
        args = ["recover-attempt", '{"attempt_id":"a","attempt_key":"k","owner_generation":1}', "null"]
        result = self.invoke("bong_runtime.py", args, env={"PYTHONPATH": str(hook),
                             "BONG_TEST_JOURNAL": str(self.journal), "BONG_TEST_PAYLOAD": str(altered)})
        self.assert_refused(result)
        self.assertEqual(self.journal.read_bytes(), altered.read_bytes())


class ExistingPackagingCoverage(unittest.TestCase):
    def test_frontmatter_and_all_six_skill_names(self) -> None:
        expected = {"setup-bong-skills", "bong-plan", "bong-prototype", "bong-triage", "bong-orchestrate", "bong-review"}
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
