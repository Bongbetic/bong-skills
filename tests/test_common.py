#!/usr/bin/env python3
"""Tests for bong_common: the Git common directory, fenced text, empty touches, ids and review depth."""

from __future__ import annotations

import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

# helpers puts the scripts directory on sys.path; import it before bong_common.
import helpers  # noqa: F401
import bong_common


class TestGitCommonDir(unittest.TestCase):
    """The controller finds the main checkout from a linked worktree, also with a git older than 2.31."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory(prefix="bong-common-")
        self.addCleanup(tmp.cleanup)
        self.repo = Path(tmp.name).resolve() / "repo"
        self.deep = self.repo / "src" / "deep"
        self.deep.mkdir(parents=True)
        subprocess.run(["git", "init", "-q", "-b", "main", str(self.repo)], check=True)

    def test_a_subdirectory_gives_the_absolute_common_directory(self) -> None:
        self.assertEqual(bong_common._git_common_dir(self.deep), self.repo / ".git")

    def test_git_older_than_2_31_is_read_without_path_format(self) -> None:
        def old_git(cmd, **_):
            if "--path-format=absolute" in cmd:
                return subprocess.CompletedProcess(cmd, 129, "", "error: unknown option `path-format=absolute'")
            return subprocess.CompletedProcess(cmd, 0, "../../.git\n", "")

        with mock.patch.object(bong_common.subprocess, "run", side_effect=old_git):
            self.assertEqual(bong_common._git_common_dir(self.deep), self.repo / ".git")

    def test_a_git_that_echoes_the_flag_is_not_read_as_the_path(self) -> None:
        def echoing_git(cmd, **_):
            if "--path-format=absolute" in cmd:
                return subprocess.CompletedProcess(cmd, 0, "--path-format=absolute\n../../.git\n", "")
            return subprocess.CompletedProcess(cmd, 0, "../../.git\n", "")

        with mock.patch.object(bong_common.subprocess, "run", side_effect=echoing_git):
            self.assertEqual(bong_common._git_common_dir(self.deep), self.repo / ".git")

    def test_without_git_there_is_no_answer(self) -> None:
        with mock.patch.object(bong_common.subprocess, "run", side_effect=OSError("no git")):
            self.assertIsNone(bong_common._git_common_dir(self.deep))


class TestFencedMasking(unittest.TestCase):
    def test_masked_lines_blanks_fenced_blocks_and_keeps_line_count(self) -> None:
        lines = [
            "Outside 1",
            "```markdown",
            "Inside 1",
            "~~~",
            "Inside 2",
            "```",
            "Outside 2",
        ]
        self.assertEqual(bong_common.fenced_lines(lines), [False, True, True, True, True, True, False])
        self.assertEqual(bong_common.masked_lines(lines), ["Outside 1", "", "", "", "", "", "Outside 2"])


class TestEmptyTouchesEntries(unittest.TestCase):
    """An entry that normalises to nothing ('/', './', blank, '.') matches no path; only '**' matches all."""

    EMPTY_ENTRIES = ("/", "./", "", " ", ".", "./.")

    def test_matches_no_path_is_true_for_each_empty_entry_only(self) -> None:
        for pattern in self.EMPTY_ENTRIES:
            with self.subTest(pattern=pattern):
                self.assertTrue(bong_common.matches_no_path(pattern))
        self.assertFalse(bong_common.matches_no_path("**"))
        self.assertFalse(bong_common.matches_no_path("src/**"))


class TestValidateId(unittest.TestCase):
    def test_accepts_int_and_digit_strings(self) -> None:
        self.assertEqual(bong_common.validate_id(7), "7")
        self.assertEqual(bong_common.validate_id("7"), "7")
        self.assertEqual(bong_common.validate_id("#7"), "7")
        self.assertEqual(bong_common.validate_id(" 12 "), "12")

    def test_rejects_everything_else_and_names_the_value(self) -> None:
        for bad in ("../../evil", "1;2", "", "#", "-5", "1.5", "##7", "# 7", True, -5, 1.5, None):
            with self.subTest(value=bad), self.assertRaises(ValueError) as ctx:
                bong_common.validate_id(bad)
            self.assertIn(repr(bad), str(ctx.exception))


class TestReviewDepth(unittest.TestCase):
    """The 'Review depth:' declaration, the review.deep_paths floor and the Lenses line of a deep review."""

    def test_standard_and_deep_values(self) -> None:
        self.assertEqual(bong_common.parse_review_depth_value("standard"), ([], ""))
        self.assertEqual(bong_common.parse_review_depth_value(" `Standard` "), ([], ""))
        self.assertEqual(
            bong_common.parse_review_depth_value("deep (data, security, data)"), (["security", "data"], "")
        )
        self.assertEqual(bong_common.parse_review_depth_value("Deep(API,money)"), (["api", "money"], ""))

    def test_bad_values_are_errors_not_standard(self) -> None:
        for value, fragment in (
            ("deep", "names no lens"),
            ("deep ()", "names no lens"),
            ("deep (security, speed)", "unknown lens(es) speed"),
            ("deeper (security)", "cannot be read"),
            ("high", "cannot be read"),
            ("", "cannot be read"),
        ):
            with self.subTest(value=value):
                lenses, error = bong_common.parse_review_depth_value(value)
                self.assertEqual(lenses, [])
                self.assertIn(fragment, error)

    def test_body_without_the_line_is_standard_and_fenced_lines_are_ignored(self) -> None:
        self.assertEqual(bong_common.parse_review_depth("Touches: src/**\n- [ ] works\n"), ([], ""))
        fenced = "```\nReview depth: deep (data)\n```\n"
        self.assertEqual(bong_common.parse_review_depth(fenced), ([], ""))
        body = "Touches: db/**\n- Review depth: deep (data)\n"
        self.assertEqual(bong_common.parse_review_depth(body), (["data"], ""))

    def test_two_depth_lines_are_an_error(self) -> None:
        lenses, error = bong_common.parse_review_depth("Review depth: standard\nReview depth: deep (data)\n")
        self.assertEqual(lenses, [])
        self.assertIn("more than one", error)


if __name__ == "__main__":
    unittest.main()
