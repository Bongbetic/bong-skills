"""Usage accounting tests use synthetic per-call records only."""
import importlib.util
import json
from pathlib import Path
import unittest

script = Path(__file__).resolve().parents[1] / "scripts" / "measure_tokens.py"
spec = importlib.util.spec_from_file_location("measure_tokens", script)
measure = importlib.util.module_from_spec(spec)
spec.loader.exec_module(measure)


class UsageTests(unittest.TestCase):
    def row(self, mode, **overrides):
        return json.dumps({"project": "sample", "task": "T1", "scenario": "retry", "pair": 1,
                           "mode": mode, "role": "worker", "model": "model-a", "input": 100,
                           "output": 10, "cached": 20, "file_read": 30, "retries": 0, **overrides})

    def test_cached_input_and_reads_are_subsets_and_retries_count(self):
        data = [self.row("full"), self.row("full", retries=1), self.row("compact", input=80)]
        for role in ("coordinator", "reviewer"):
            data.extend(self.row(mode, role=role) for mode in ("compact", "full"))
        record, = measure.paired_usage(data)
        self.assertEqual(record["saved"], 130)
        worker = record["calls_by_role"]["full"][0]
        self.assertEqual((worker["uncached_input"], worker["file_read"], worker["retries"]), (160, 60, 1))

    def test_rejects_invalid_or_unpaired_measurements(self):
        for change in ({"cached": 101}, {"file_read": -1}, {"role": "other"}, {"task": "another"},
                       {"model": "model-b"}, {"scenario": "success"}, {"pair": 2}, {"output": 1.5}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                measure.paired_usage([self.row("full"), self.row("compact", **change)])

    def test_malformed_rows_are_rejected_with_line_number(self):
        for bad in ("[]", "{}", self.row("compact", pair=True), self.row("compact", model=["model-a"])):
            with self.assertRaisesRegex(ValueError, "line 2"):
                measure.paired_usage([self.row("full"), bad])

    def test_static_pack_sizes_and_l2_single_fixture(self):
        pack = measure.static_pack_sizes()
        for key in ("skills_count", "skills_bytes", "descriptions_chars", "templates_bytes"):
            self.assertGreater(pack[key], 0)
        sizes, outcomes, quad = measure.fixture("l2_single", True, lambda text: len(text.encode("utf-8")))
        self.assertGreater(len(outcomes), 0)
        self.assertGreaterEqual(quad, sizes["coordinator"])
        self.assertEqual(outcomes[-1][1], "ok")
