#!/usr/bin/env python3
"""Tests for bong_common: remote URL normalization and path conflicts."""

from __future__ import annotations

import unittest

# helpers puts the scripts directory on sys.path; import it before bong_common.
import helpers  # noqa: F401
import bong_common


class TestCommonAndConflicts(unittest.TestCase):
    def test_normalize_remote_url_variants(self) -> None:
        expected = "github.com/bongbetic/bong-skills"
        self.assertEqual(
            bong_common.normalize_remote_url("https://github.com/Bongbetic/bong-skills.git"),
            expected,
        )
        self.assertEqual(
            bong_common.normalize_remote_url("git@github.com:Bongbetic/bong-skills.git"),
            expected,
        )
        self.assertEqual(
            bong_common.normalize_remote_url("ssh://git@github.com/Bongbetic/bong-skills/"),
            expected,
        )

    def test_paths_conflict_matrix(self) -> None:
        self.assertFalse(bong_common.paths_conflict(["src/auth/**"], ["src/billing/**"]))
        self.assertFalse(bong_common.paths_conflict(["src/a.py"], ["src/b.py"]))
        self.assertTrue(bong_common.paths_conflict(["src/auth/**"], ["src/auth/login.py"]))
        self.assertTrue(bong_common.paths_conflict(["src/**/*.ts"], ["src/api/user.ts"]))
        self.assertTrue(bong_common.paths_conflict(["package.json"], ["package-lock.json"]))
        self.assertTrue(bong_common.paths_conflict(["migrations/001.sql"], ["migrations/002.sql"]))
        self.assertFalse(bong_common.paths_conflict(["package.json"], ["pyproject.toml"]))
        self.assertTrue(bong_common.paths_conflict([], ["src/a.py"]))


if __name__ == "__main__":
    unittest.main()
