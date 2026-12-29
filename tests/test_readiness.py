"""Disposable, offline v10.2 checks. No agent or provider is contacted."""
import json
from pathlib import Path
import unittest

import test_build as build
import bong_readiness as ready

DRIVER = """import sys, json
from pathlib import Path
name = sys.argv[1]
if name == 'build':
    Path('product.bin').write_bytes(b'product')
elif name == 'performance':
    print(json.dumps({'environment':'test','workload':'A','metrics':{'latency':[9,10,11]}}))
else:
    print(json.dumps({'cases':{'journey':name},'complete':True}))
"""


def config():
    gates = {k: {"command": "python3 driver.py pass", "cases": {"journey": ["AC-1"]}} for k in ready.SUITES}
    gates["performance"] = {"command": "python3 driver.py performance", "budgets": {
        "latency": {"unit": "ms", "limit": 11, "direction": "max", "regression_pct": 5}}}
    gates["release"] = {"command": "python3 driver.py build", "artifact": "product.bin",
                        "operations": {k: "recorded " + k for k in ready.OPS},
                        "steps": {k: "operator " + k for k in ready.STEPS},
                        "signals": {"errors": {"unit": "pct", "limit": 1, "direction": "max"}}}
    return {"risk": "critical", "reason": "customer data", "checks": gates, "omit": {}}


def plan(policy):
    return build.PLAN.format(verification=build.CHECK).replace("## Tickets", "## Readiness\n```json\n"
        + json.dumps(policy) + "\n```\n\n## Tickets")


class ReadinessTests(unittest.TestCase):
    def setUp(self):
        self.case = build.BuildTests()
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)
        self.case.commit_doc("driver.py", DRIVER)

    def test_required_profile_and_invalid_gates(self):
        case = self.case
        plain = case.write_plan(build.PLAN.format(verification=build.CHECK))
        self.assertTrue(case.ok("accept", str(plain), "--require-readiness")["open"])
        for mutation in ("missing", "unmapped", "empty", "command", "nan"):
            spec = config()
            if mutation == "missing":
                spec["checks"].pop("e2e")
                spec["omit"]["e2e"] = "too much work"
            elif mutation == "unmapped":
                spec["checks"]["regression"]["cases"]["journey"] = ["wrong"]
            elif mutation == "empty":
                spec["checks"]["integration"]["cases"] = {}
            elif mutation == "command":
                spec["checks"]["security"]["command"] = "echo OK && exit 0"
            else:
                spec["checks"]["performance"]["budgets"]["latency"]["limit"] = float("nan")
            with self.subTest(mutation=mutation):
                self.assertEqual(case.accept(text=plan(spec))["status"], "refused")

    def test_security_review_cannot_omit_security_suite(self):
        spec = config()
        spec["risk"] = "standard"
        for gate in ("security", "release"):
            del spec["checks"][gate]
            spec["omit"][gate] = "local only"
        text = plan(spec).replace("Review depth: standard", "Review depth: deep (security)")
        self.assertIn("security review requires", self.case.accept(text=text)["error"])
        label = plan(spec).replace("ready-for-agent", "ready-for-agent, review-security")
        self.assertIn("review-label", self.case.accept(text=label)["error"])

    def test_full_release_and_rollback(self):
        c = self.case
        self.assertEqual(c.accept(text=plan(config()))["readiness"], "PLANNED")
        c.build("1-T1", {"tests/test_calc.py": build.TEST}, {"src/calc.py": build.GOOD})
        self.assertEqual(c.ok("status", "--compact")["readiness"], "IMPLEMENTED")
        brief = c.ok("finish", "1", "--compact")
        self.assertEqual(brief["readiness"], "VERIFIED")
        self.assertIn('"assurance": {"risk":', Path(brief["brief_file"]).read_text())
        answer = Path(c.answer_file("pass", brief["commit"]))
        c.refused("finish", "1", "--result", str(answer), contains="assurance")
        answer.write_text(json.dumps({**json.loads(answer.read_text()), "assurance":
                                      {k: "checked driver.py" for k in ready.GATES | {"risk"}}}))
        done = c.ok("finish", "1", "--result", str(answer))
        self.assertEqual(done["readiness"], "RELEASE_READY")
        self.assertIn(brief["commit"], Path(done["runbook"]).read_text())
        artifact = Path(c.ok("release", "1")["artifact_file"])
        self.assertEqual(artifact.read_bytes(), b"product")
        artifact.chmod(0o600)
        artifact.write_bytes(b"other")
        c.refused("release", "1", "--step", "staging", contains="artifact")
        artifact.write_bytes(b"product")
        c.refused("release", "1", "--step", "promote", contains="staging")
        for step in ready.STEPS:
            first = c.ok("release", "1", "--step", step)
            proposal = c.ok("release", "1", "--step", step)
            c.refused("release", "1", "--step", step, "--approve", first["token"], contains="stale")
            c.refused("release", "1", "--step", step, "--approve", "wrong", contains="mismatched")
            args = ("release", "1", "--step", step, "--approve", proposal["token"])
            request = c.ok(*args)["pending"]
            c.refused(*args, contains="pending")
            if step == "staging":
                artifact.write_bytes(b"changed")
                self.assertEqual(c.run_cmd("release", "1")["status"], "blocked")
                artifact.write_bytes(b"product")
            data = {k: request[k] for k in ("step", "commit", "artifact", "request")}
            data.update(passed=True, evidence="run-123", metrics={"errors": 2 if step == "monitor" else 0},
                        checks={k: True for k in ready.PROOFS[step]})
            answer.write_text(json.dumps({**data, "commit": "stale"}))
            c.refused("release", "1", "--result", str(answer), contains="pending request")
            answer.write_text(json.dumps(data))
            result = c.run_cmd("release", "1", "--result", str(answer))
            self.assertEqual(result["label"], "reported")
            self.assertEqual(result["status"], "blocked" if step == "monitor" else "ok")
            if step == "verify":
                self.assertEqual(result["state"], "PRODUCTION_VERIFIED")
            c.refused("release", "1", "--result", str(answer), contains="pending")
        self.assertEqual(result["state"], "ROLLED_BACK")
        history = c.state()["plans"]["1"]["rollout"]["history"]
        self.assertEqual(history[-2]["metrics"], {"errors": 2})

    def test_skipped_e2e_blocks_and_no_override(self):
        c = self.case
        spec = config()
        spec["checks"]["e2e"]["command"] = "python3 driver.py skipped"
        c.accept(text=plan(spec))
        c.build("1-T1", {"tests/test_calc.py": build.TEST}, {"src/calc.py": build.GOOD})
        c.refused("finish", "1", contains="skipped")
        c.refused("finish", "1", "--deliver-with-findings", contains="passing final review")
        self.assertIn("gate_failure", c.ok("status", "--compact"))
        self.assertNotIn("verification", c.state()["plans"]["1"])
        self.assertEqual(c.accept(text=plan(config()))["readiness"], "IMPLEMENTED")
        self.assertEqual(c.ok("finish", "3")["readiness"], "VERIFIED")

    def test_bad_integration_leaves_branch_unchanged(self):
        c = self.case
        spec = config()
        spec["checks"]["integration"]["command"] = "python3 driver.py skip"
        c.accept(text=plan(spec))
        before = build.git(c.repo, "rev-parse", "bong/spec-1")
        c.ok("begin", "1-T1")
        c.write("tests/test_calc.py", build.TEST)
        c.ok("red", "1-T1")
        c.write("src/calc.py", build.GOOD)
        c.ok("green", "1-T1")
        c.pass_review("1-T1")
        c.refused("merge", "1-T1", contains="Integration blocked")
        self.assertEqual(build.git(c.repo, "rev-parse", "bong/spec-1"), before)

    def test_no_unmapped_legacy_e2e_or_silent_downgrade(self):
        c = self.case
        text = build.PLAN.format(verification=build.CHECK)
        self.assertIn("e2e suite", c.accept(text=text.replace("## Tickets",
            "## End-to-End Verification\ntrue\n\n## Tickets"))["error"])
        c.accept(text=plan(config()))
        self.assertIn("legacy", c.accept(text=text)["error"])

    def test_clean_build_requires_reproducibility_and_reports_are_complete(self):
        c = self.case
        c.commit_doc("driver.py", DRIVER.replace("b'product'", "str(Path.cwd()).encode()"))
        head = build.git(c.repo, "rev-parse", "HEAD")
        candidate = {"readiness": config(), "revision": "fixture", "base": head, "setup": None}
        with self.assertRaisesRegex(ValueError, "builds differ"):
            ready.verify(c.repo, candidate, head, c.top)
        self.assertFalse(list(c.top.glob("artifact-*")))
        for report in ('{}', '{"complete":true,"cases":{}}', '{"complete":false,"cases":{"journey":"pass"}}',
                       '{"complete":true,"cases":{"journey":"pass","journey":"pass"}}',
                       '{"complete":true,"cases":{"journey":"pass","extra":"skipped"}}'):
            with self.subTest(report=report), unittest.mock.patch.object(ready, "execute",
                    side_effect=lambda *a: ready.decode(report)), self.assertRaises(ValueError):
                ready.suite(c.repo, head, None, config()["checks"]["regression"])

    def test_benchmark_workload_must_match(self):
        gate = config()["checks"]["performance"]
        base = {"environment": "A", "workload": "one", "metrics": {"latency": [8, 9, 10]}}
        candidate = {"readiness": {"checks": {"performance": gate}}, "base": "base", "setup": None}
        with unittest.mock.patch.object(ready, "execute", side_effect=[base, {**base, "workload": "two"}]), \
                self.assertRaisesRegex(ValueError, "workload"):
            ready.verify(self.case.repo, candidate, "head", self.case.top)

    def test_budget_direction_regression_and_nonfinite_numbers(self):
        budgets = config()["checks"]["performance"]["budgets"]
        for values in ([10.6] * 3, [float("inf")] * 3, [1, 2], [True] * 3):
            with self.assertRaises(ValueError):
                ready.compare(budgets, {"latency": values}, {"latency": [10] * 3})
        for samples in ([1.05] * 3, [1, 1, 1.1, 1.1]):
            ready.compare(budgets, {"latency": samples}, {"latency": [1] * len(samples)})
        with self.assertRaises(ValueError):
            ready.compare(budgets, {"latency": [1.050001] * 3}, {"latency": [1] * 3})
        budgets["latency"].update(direction="min", limit=8)
        with self.assertRaises(ValueError):
            ready.compare(budgets, {"latency": [9] * 3}, {"latency": [10] * 3})

    def test_branch_drift_before_begin_is_not_absorbed(self):
        c = self.case
        accepted = c.accept(text=plan(config()))
        tip = accepted["commit"]
        moved = build.git(c.repo, "commit-tree", f"{tip}^{{tree}}", "-p", tip, "-m", "another commit")
        build.git(c.repo, "update-ref", "refs/heads/bong/spec-1", moved)
        status = c.ok("status", "--compact")
        self.assertEqual(status["readiness"], "STALE")
        self.assertFalse(status.get("ready", []))
        c.refused("begin", "1-T1", contains="Stale")
        self.assertFalse(c.state()["attempts"])

    def test_blocked_final_cannot_restart_and_lose_findings(self):
        c = self.case
        c.accept(text=plan(config()))
        c.build("1-T1", {"tests/test_calc.py": build.TEST}, {"src/calc.py": build.GOOD})
        brief = c.ok("finish", "1")
        self.assertEqual(c.ok("finish", "1")["brief_file"], brief["brief_file"])
        findings = [{"file": "driver.py", "problem": "insufficient coverage"}]
        result = c.answer_file("blocked", brief["commit"], findings)
        c.refused("finish", "1", "--result", result, "--push-approved", contains="separate")
        self.assertEqual(c.run_cmd("finish", "1", "--result", result)["status"], "blocked")
        again = c.run_cmd("finish", "1")
        self.assertEqual(again["status"], "blocked")
        self.assertEqual(again["findings"], findings)
        self.assertEqual(c.state()["plans"]["1"]["finish"]["reviews"], 1)

    def test_second_plan_cannot_switch_first_delivery_and_status_follows_active_attempt(self):
        c = self.case
        c.accept(text=plan(config()))
        text = build.PLAN.format(verification=build.CHECK)
        other = c.write_plan(text, "second.md")
        c.ok("accept", str(other), "--revision", build.bong_tracker.plan_revision(text), "--delivery", "pr")
        c.ok("begin", "3-T1")
        status = c.ok("status", "--compact")
        self.assertEqual(status["spec"], "3")
        self.assertNotIn("readiness", status)
        tip = build.git(c.repo, "rev-parse", "bong/spec-1")
        build.git(c.repo, "update-ref", "refs/heads/bong/spec-1", "HEAD")
        stale = c.ok("status", "--compact")
        self.assertNotIn("1-T1", stale.get("ready", []))
        self.assertEqual(stale["spec"], "3")
        self.assertIn("bong/spec-1", str(stale["warnings"]))
        self.assertEqual(c.ok("status", "--ticket", "1-T1")["readiness"], "STALE")
        build.git(c.repo, "update-ref", "refs/heads/bong/spec-1", tip)
        c.ok("abandon", "3-T1", "--confirm")
        c.build("1-T1", {"tests/test_calc.py": build.TEST}, {"src/calc.py": build.GOOD})
        brief = c.ok("finish", "1")
        answer = Path(c.answer_file("pass", brief["commit"]))
        answer.write_text(json.dumps({**json.loads(answer.read_text()), "assurance":
                                      {k: "checked driver.py" for k in ready.GATES | {"risk"}}}))
        self.assertEqual(c.ok("finish", "1", "--result", str(answer))["delivered"], "branch")

    def test_readiness_heading_must_not_silently_use_legacy_mode(self):
        c = self.case
        for title in ("  ## Readiness", "**Readiness**", "## Readiness\n**Readiness**"):
            with self.subTest(title=title):
                self.assertEqual(c.accept(text=plan(config()).replace("## Readiness", title))["status"], "refused")

    def test_duplicate_review_keys_are_ambiguous(self):
        c = self.case
        result = c.top / "review.json"
        result.write_text('{"commit":"x","verdict":"blocked","verdict":"pass","findings":[]}')
        with self.assertRaises(build.bong_build.Refusal):
            build.bong_build.read_answer(str(result), "x", "retry")

    def test_critical_can_omit_release_while_requiring_all_five_verification_gates(self):
        c = self.case
        spec = config()
        del spec["checks"]["release"]
        spec["omit"]["release"] = "handled by external pipeline"
        preview = c.ok("accept", str(c.write_plan(plan(spec))))
        self.assertEqual(preview["release_pipeline"], "omitted")
        self.assertEqual(c.accept(text=plan(spec))["readiness"], "PLANNED")
        c.build("1-T1", {"tests/test_calc.py": build.TEST}, {"src/calc.py": build.GOOD})
        brief = c.ok("finish", "1", "--compact")
        self.assertEqual(brief["readiness"], "VERIFIED")
        answer = Path(c.answer_file("pass", brief["commit"]))
        answer.write_text(json.dumps({**json.loads(answer.read_text()), "assurance":
                                      {k: "checked driver.py" for k in ready.VERIFICATION_GATES | {"risk"}}}))
        done = c.ok("finish", "1", "--result", str(answer))
        self.assertEqual(done["readiness"], "REVIEWED")
        self.assertNotIn("runbook", done)
        for gate in sorted(ready.VERIFICATION_GATES):
            bad = config()
            del bad["checks"][gate]
            bad["omit"][gate] = "too slow"
            with self.subTest(gate=gate):
                self.assertEqual(c.accept(text=plan(bad))["status"], "refused")

    def test_release_succeeds_after_merged_branch_deleted_and_validates_url_evidence(self):
        c = self.case
        c.accept(text=plan(config()))
        c.build("1-T1", {"tests/test_calc.py": build.TEST}, {"src/calc.py": build.GOOD})
        brief = c.ok("finish", "1", "--compact")
        answer = Path(c.answer_file("pass", brief["commit"]))
        answer.write_text(json.dumps({**json.loads(answer.read_text()), "assurance":
                                      {k: "checked driver.py" for k in ready.GATES | {"risk"}}}))
        done = c.ok("finish", "1", "--result", str(answer))
        self.assertEqual(done["readiness"], "RELEASE_READY")
        (c.repo / "docs" / "plans" / "sub.md").unlink(missing_ok=True)
        build.git(c.repo, "merge", "--ff-only", "bong/spec-1")
        build.git(c.repo, "branch", "-d", "bong/spec-1")
        proposal = c.ok("release", "1", "--step", "staging")
        request = c.ok("release", "1", "--step", "staging", "--approve", proposal["token"])["pending"]
        base = {k: request[k] for k in ("step", "commit", "artifact", "request")}
        base.update(passed=True, metrics={"errors": 0}, checks={k: True for k in ready.PROOFS["staging"]})
        answer.write_text(json.dumps({**base, "evidence": "ghp_secret12345678901234567890"}))
        c.refused("release", "1", "--result", str(answer), contains="evidence")
        answer.write_text(json.dumps({**base, "evidence": "https://ci.example.com/runs?id=42#staging"}))
        res = c.ok("release", "1", "--result", str(answer))
        self.assertEqual(res["state"], "STAGED")
