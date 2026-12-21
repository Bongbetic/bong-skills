"""Offline rehearsal checks. The six fixture files are inert and no harness is launched."""
import copy
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from scripts import qualification as q


def runs():
    records = []
    for scenario in q.SCENARIOS:
        for pair in range(1, 4):
            for mode in ("full", "compact"):
                records.append(dict(id=f"{scenario}-{pair}-{mode}", project="test@abc", task="fixture",
                                    scenario=scenario, pair=pair, mode=mode, started_at="2025-01-02T12:00:00Z",
                                    quality={k: "same observed outcome" for k in q.QUALITY},
                                    calls=[dict(input=90 if mode == "full" else 80, cached=20, file_read=5,
                                                output=10, retries=0, role=role, model="fixture")
                                           for role in ("coordinator", "worker", "reviewer")]))
    return records


class QualificationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name) / "candidate"
        cls.root.mkdir()
        for name in q.PROTOCOL:
            target = cls.root / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(q.ROOT / name, target)
        for i in range(7):
            folder = cls.root / "skills" / f"fixture{i}"
            folder.mkdir(parents=True)
            (folder / "SKILL.md").write_text(f"fixture {i}")
        for args in (["init", "-q"], ["add", "."],
                     ["-c", "user.name=Fixture", "-c", "user.email=test@example.invalid",
                      "-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null", "commit", "-qm", "fixture"]):
            subprocess.run(["git", *args], cwd=cls.root, check=True)
        cls.manifest = q.inventory(cls.root)
        cls.plan = q.plan_for(cls.manifest, 10, "fixture owner", "2025-01-01T00:00:00Z")

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)

    def note(self, case):
        note = {k: self.plan[k] for k in ("revision", "package", "protocol", "plan_id")}
        harness = {"Copilot delegation": "Copilot CLI", "pi delegation": "pi"}.get(case, "fixture")
        note.update(case=case, outcome="pass", harness=harness, version="1", discovery="automatic",
                    observations="Observed fixture result", recorded_at="2025-01-03T00:00:00Z")
        if case in q.INSTALL:
            note["installed_package"] = self.plan["package"]
        if case == q.COMPACT:
            note["runs"] = runs()
        return note

    def save(self, note, name="note.json"):
        raw = json.dumps(note).encode()
        (self.folder / name).write_bytes(raw)
        return {"evidence": name, "sha256": q.digest(raw)}

    def assess(self, rows):
        return q.assess(self.manifest, self.plan, rows, self.folder)

    def test_independent_cases_and_exact_boundary(self):
        cases = self.manifest["cases"]
        required = {"Requirements conflict", "Requirement change after merge", "Legacy resume",
                    "Readiness migration", "Branch delivery", "Draft PR delivery", "Integration", "End-to-end",
                    "Security", "Performance", "Regression", "Reproducible build", "Final assurance", "Staging",
                    "Recovery rehearsal", "Canary", "Promotion", "Production verification", "Monitoring",
                    "Rollback", "Interrupted handoff", *q.INSTALL, *q.HARNESSES, q.COMPACT}
        self.assertTrue(required <= set(cases))
        rows = [self.save(self.note(case), f"case{i}.json") for i, case in enumerate(cases)]
        result = self.assess(rows)
        self.assertTrue(result["complete"])
        self.assertEqual(result["tokens"]["readiness"], {"full": 900, "compact": 810})
        for i, case in enumerate(cases):
            self.assertEqual(self.assess(rows[:i] + rows[i+1:])["missing"], [case])
        with self.assertRaisesRegex(ValueError, "duplicate case"):
            self.assess([rows[0], rows[0]])

    def test_checks_real_git_content_permissions_and_head(self):
        root = self.folder / "copy"
        shutil.copytree(self.root, root)
        self.assertEqual(q.inventory(root), self.manifest)
        for path in ("skills/fixture0/SKILL.md", "tests/evals/smoke.md", "scripts/qualification.py"):
            file = root / path
            original = file.read_bytes()
            file.write_bytes(original + b"\n")
            self.assertFalse(q.inventory(root)["frozen"])
            file.write_bytes(original)
        file = root / "skills/fixture0/SKILL.md"
        file.chmod(0o755)
        self.assertFalse(q.inventory(root)["frozen"])
        file.chmod(0o644)
        extra = root / "skills/fixture0/extra"
        extra.write_text("untracked")
        with self.assertRaisesRegex(ValueError, "HEAD"):
            q.validate_plan(q.inventory(root), self.plan)
        extra.unlink()
        extra.symlink_to(file)
        with self.assertRaisesRegex(ValueError, "regular"):
            q.inventory(root)
        extra.unlink()
        subprocess.run(["git", "-c", "user.name=Fixture", "-c", "user.email=test@example.invalid",
                        "-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null",
                        "commit", "--allow-empty", "-qm", "other"], cwd=root, check=True)
        with self.assertRaisesRegex(ValueError, "candidate"):
            q.validate_plan(q.inventory(root), self.plan)

    def test_missing_linked_modified_and_external_evidence(self):
        row = self.save(self.note("Security"))
        path = self.folder / "note.json"
        path.write_text("{}")
        with self.assertRaisesRegex(ValueError, "digest"):
            self.assess([row])
        path.unlink()
        with self.assertRaisesRegex(ValueError, "missing"):
            self.assess([row])
        path.symlink_to(self.root / q.PROTOCOL[0])
        with self.assertRaisesRegex(ValueError, "linked"):
            self.assess([row])
        for name in ("../note.json", "/tmp/note.json", "https://example.invalid/note.json"):
            with self.assertRaises(ValueError):
                self.assess([{**row, "evidence": name}])

    def test_rejects_stale_failed_or_explicit_only_evidence(self):
        for key, value in (("revision", "other"), ("plan_id", "old"), ("protocol", "old"),
                           ("package", "other"), ("installed_package", "old"), ("observations", "<todo>"),
                           ("discovery", "explicit"), ("discovery", "isolated"), ("outcome", "fail"),
                           ("recorded_at", "2024-12-31T00:00:00Z"), ("recorded_at", "2025-01-01")):
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.assess([self.save({**self.note("Clean install"), key: value})])
        for case in q.HARNESSES:
            with self.assertRaisesRegex(ValueError, "harness"):
                self.assess([self.save({**self.note(case), "harness": "other"})])

    def test_conflicting_outcomes_and_nonfinite_input_are_invalid(self):
        for raw in ('{"outcome":"fail","outcome":"pass"}', '{"input":NaN}', '{"cached":Infinity}'):
            with self.assertRaises(ValueError):
                q.decode(raw)

    def test_target_must_be_supplied_and_bound_before_measurement(self):
        for value in (None, True, 0, -1, 100, 2.5, "10"):
            with self.assertRaises(ValueError):
                q.plan_for(self.manifest, value, "owner", self.plan["approved_at"])
        with self.assertRaises(ValueError):
            q.validate_plan(self.manifest, {**self.plan, "min_saving_pct": 1})
        revised = q.plan_for(self.manifest, 5, "owner", self.plan["approved_at"])
        with self.assertRaisesRegex(ValueError, "another candidate"):
            q.assess(self.manifest, revised, [self.save(self.note(q.COMPACT))], self.folder)

    def test_rejects_incomplete_pairs_and_quality_regressions(self):
        original = runs()
        for change in ({"quality": {}}, {"quality": {**original[0]["quality"], "warnings": "lost warning"}},
                       {"calls": original[0]["calls"][:2]}, {"id": original[1]["id"]}, {"pair": 2},
                       {"started_at": "2024-01-01T00:00:00Z"}, {"project": "different"},
                       {"calls": [{**c, "model": "other"} for c in original[0]["calls"]]}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                q.usage([{**original[0], **change}, *original[1:]], self.plan, q.timestamp("2025-01-03T00:00:00Z"))
        with self.assertRaisesRegex(ValueError, "24"):
            self.assess([self.save({**self.note(q.COMPACT), "runs": original[:-1]})])

    def test_one_token_over_budget_in_one_scenario_blocks_even_with_other_savings(self):
        note = self.note(q.COMPACT)
        note["runs"][1]["calls"][2]["output"] += 1
        note["runs"][-1]["calls"][0]["input"] -= 10
        with self.assertRaisesRegex(ValueError, "success misses"):
            self.assess([self.save(note)])
        bad = copy.deepcopy(note)
        bad["runs"][0]["calls"][0]["cached"] = 1000
        with self.assertRaisesRegex(ValueError, "Invalid token"):
            self.assess([self.save(bad)])

    def test_cli_checks_install_and_incomplete_results(self):
        def cli(*args):
            return subprocess.run([sys.executable, self.root / "scripts/qualification.py", *args],
                                  capture_output=True, text=True, cwd=self.root)
        self.assertEqual(cli("--min-saving-pct", "10").returncode, 2)
        approved = cli("--min-saving-pct", "10", "--approved-by", "fixture")
        self.assertEqual(approved.returncode, 0, approved.stderr)
        plan = self.folder / "plan.json"
        plan.write_text(approved.stdout)
        folder = self.folder / "installed"
        shutil.copytree(self.root / "skills", folder)
        args = ("--plan", plan, "--installed-skills", folder)
        self.assertEqual(cli(*args).returncode, 0)
        (folder / "fixture0/SKILL.md").write_text("stale")
        self.assertEqual(cli(*args).returncode, 2)
        results = self.folder / "results.json"
        results.write_text("[]")
        self.assertEqual(cli("--plan", plan, "--results", results).returncode, 1)
        self.assertEqual(cli("--results", results).returncode, 2)

    def test_complete_cli_bundle_then_evidence_drift(self):
        plan = self.folder / "plan.json"
        plan.write_text(json.dumps(self.plan))
        index = self.folder / "results.json"
        rows = [self.save(self.note(case), f"case{i}.json") for i, case in enumerate(self.manifest["cases"])]
        index.write_text(json.dumps(rows))
        args = [sys.executable, self.root / "scripts/qualification.py", "--plan", plan, "--results", index]
        result = subprocess.run(args, cwd=self.root, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertTrue(report["complete"])
        self.assertEqual(report["label"], "reported")
        (self.folder / rows[-1]["evidence"]).write_text("{}")
        result = subprocess.run(args, cwd=self.root, capture_output=True, text=True)
        self.assertEqual(result.returncode, 2)
        self.assertIn("digest mismatch", result.stderr)
