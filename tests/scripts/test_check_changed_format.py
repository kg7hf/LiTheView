# SPDX-FileCopyrightText: 2026 Paul R. Decker
# SPDX-License-Identifier: GPL-3.0-only

"""Tests for tools/check_changed_format.py. Run: python -m unittest discover -s tests/scripts -v"""

from __future__ import annotations

import io
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

REPOSITORY = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPOSITORY / "tools"))

import check_changed_format as gate  # noqa: E402

CLEAN = "int add(int a, int b)\n{\n    return a + b;\n}\n"
UNCLEAN_OLD = "int   old( int a,int b ){ return a+b; }\n"
BAD_LINE = "int   worse( int a,int b ){ return a+b; }\n"


def git(directory: Path, *arguments: str) -> None:
    subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *arguments],
        cwd=directory,
        check=True,
        capture_output=True,
    )


def run_gate(directory: Path, *extra: str) -> tuple[int, str]:
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        status = gate.run(["--repository", str(directory), "--base", "main", *extra, "src"])
    return status, out.getvalue() + err.getvalue()


class ParseTests(unittest.TestCase):
    def test_version_is_read_from_the_banner(self) -> None:
        banner = "(built by Someone, r2) clang-format version 19.1.1\n"
        self.assertEqual(gate.parse_clang_format_version(banner), "19.1.1")

    def test_a_banner_without_a_version_is_an_error(self) -> None:
        with self.assertRaises(gate.ToolError):
            gate.parse_clang_format_version("not clang\n")

    def test_a_path_with_a_space_keeps_its_name_without_the_trailing_tab(self) -> None:
        diff = "--- a/src/my file.cpp\t\n+++ b/src/my file.cpp\t\n@@ -1 +1 @@\n-a\n+b\n"
        self.assertEqual(gate.parse_changed_ranges(diff, ("src",)), {"src/my file.cpp": [(1, 1)]})

    def test_a_quoted_path_is_an_error_not_a_silent_skip(self) -> None:
        diff = '--- a/src/x.cpp\n+++ "b/src/odd\\tname.cpp"\n@@ -1 +1 @@\n-a\n+b\n'
        with self.assertRaises(gate.ToolError):
            gate.parse_changed_ranges(diff, ("src",))

    def test_hunks_give_added_ranges_and_ignore_pure_deletions(self) -> None:
        diff = (
            "diff --git a/src/a.cpp b/src/a.cpp\n--- a/src/a.cpp\n+++ b/src/a.cpp\n"
            "@@ -3,0 +4,2 @@\n+x\n+y\n"
            "@@ -10 +12 @@\n-a\n+b\n"
            "@@ -20,3 +21,0 @@\n-gone\n"
            "diff --git a/doc.md b/doc.md\n--- a/doc.md\n+++ b/doc.md\n@@ -1 +1 @@\n-a\n+b\n"
        )
        ranges = gate.parse_changed_ranges(diff, ("src",))
        self.assertEqual(ranges, {"src/a.cpp": [(4, 5), (12, 12)]})


# The same executable the gate itself uses by default: $CLANG_FORMAT, else clang-format on PATH.
CLANG_FORMAT_PATH = shutil.which(os.environ.get("CLANG_FORMAT") or "clang-format")


@unittest.skipUnless(CLANG_FORMAT_PATH and shutil.which("git"), "needs clang-format ($CLANG_FORMAT or on PATH) and git")
class RepositoryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.directory = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.directory, ignore_errors=True)
        (self.directory / "src").mkdir()
        shutil.copy(REPOSITORY / ".clang-format", self.directory / ".clang-format")
        (self.directory / "src" / "old.cpp").write_text(UNCLEAN_OLD, encoding="utf-8")
        (self.directory / "src" / "good.cpp").write_text(CLEAN, encoding="utf-8")
        git(self.directory, "init", "-q", "-b", "main")
        git(self.directory, "add", "-A")
        git(self.directory, "commit", "-q", "-m", "base")
        git(self.directory, "switch", "-q", "-c", "work")
        self.version = gate.REQUIRED_CLANG_FORMAT_VERSION

    def test_no_change_passes_even_though_a_file_is_not_clean(self) -> None:
        status, text = run_gate(self.directory)
        self.assertEqual(status, 0, text)

    def test_untouched_unclean_lines_in_a_changed_file_are_ignored(self) -> None:
        path = self.directory / "src" / "old.cpp"
        path.write_text(UNCLEAN_OLD + "\n" + CLEAN, encoding="utf-8")
        git(self.directory, "commit", "-q", "-am", "add a clean function")
        status, text = run_gate(self.directory)
        self.assertEqual(status, 0, text)

    def test_a_badly_formatted_changed_line_fails_and_the_fix_passes(self) -> None:
        path = self.directory / "src" / "good.cpp"
        path.write_text(CLEAN + BAD_LINE, encoding="utf-8")
        git(self.directory, "commit", "-q", "-am", "bad line")
        status, text = run_gate(self.directory)
        self.assertEqual(status, 1, text)
        self.assertIn("NOT CLEAN: src/good.cpp", text)
        path.write_text(CLEAN + "int worse(int a, int b)\n{\n    return a + b;\n}\n", encoding="utf-8")
        git(self.directory, "commit", "-q", "-am", "fixed")
        status, text = run_gate(self.directory)
        self.assertEqual(status, 0, text)

    def test_an_uncommitted_edit_is_checked(self) -> None:
        (self.directory / "src" / "good.cpp").write_text(CLEAN + BAD_LINE, encoding="utf-8")
        status, text = run_gate(self.directory)
        self.assertEqual(status, 1, text)

    def test_a_new_untracked_file_is_checked_whole(self) -> None:
        (self.directory / "src" / "new.cpp").write_text(UNCLEAN_OLD, encoding="utf-8")
        status, text = run_gate(self.directory)
        self.assertEqual(status, 1, text)
        self.assertIn("src/new.cpp", text)

    def test_a_path_with_a_space_is_checked(self) -> None:
        (self.directory / "src" / "my file.cpp").write_text(CLEAN, encoding="utf-8")
        git(self.directory, "add", "-A")
        git(self.directory, "commit", "-q", "-m", "spaced")
        (self.directory / "src" / "my file.cpp").write_text(CLEAN + BAD_LINE, encoding="utf-8")
        git(self.directory, "commit", "-q", "-am", "bad line")
        status, text = run_gate(self.directory)
        self.assertEqual(status, 1, text)
        self.assertIn("src/my file.cpp", text)

    def test_git_configuration_cannot_empty_the_check(self) -> None:
        git(self.directory, "config", "diff.noprefix", "true")
        git(self.directory, "config", "diff.mnemonicPrefix", "true")
        git(self.directory, "config", "diff.renames", "copies")
        (self.directory / "src" / "good.cpp").write_text(CLEAN + BAD_LINE, encoding="utf-8")
        git(self.directory, "commit", "-q", "-am", "bad line")
        status, text = run_gate(self.directory)
        self.assertEqual(status, 1, text)

    def test_a_renamed_unchanged_file_is_not_checked_even_with_renames_off(self) -> None:
        git(self.directory, "config", "diff.renames", "false")
        git(self.directory, "mv", "src/old.cpp", "src/moved.cpp")
        git(self.directory, "commit", "-q", "-m", "move")
        status, text = run_gate(self.directory)
        self.assertEqual(status, 0, text)

    def test_a_scope_that_is_not_a_plain_repository_directory_is_an_error(self) -> None:
        (self.directory / "src" / "good.cpp").write_text(CLEAN + BAD_LINE, encoding="utf-8")
        for argument in ("./src", "src\\", str(self.directory / "src"), "../src", "src//", "nowhere", ""):
            out, err = io.StringIO(), io.StringIO()
            with redirect_stdout(out), redirect_stderr(err):
                status = gate.run(["--repository", str(self.directory), "--base", "main", argument])
            self.assertEqual(status, 2, (argument, out.getvalue() + err.getvalue()))

    def test_a_relative_clang_format_path_works_from_another_directory(self) -> None:
        executable = Path(CLANG_FORMAT_PATH or "")
        (self.directory / "src" / "good.cpp").write_text(CLEAN + BAD_LINE, encoding="utf-8")
        previous = Path.cwd()
        try:
            os.chdir(executable.parent)
            status, text = run_gate(self.directory, "--clang-format", "./" + executable.name)
        finally:
            os.chdir(previous)
        self.assertEqual(status, 1, text)

    def test_a_trailing_slash_is_accepted(self) -> None:
        (self.directory / "src" / "good.cpp").write_text(CLEAN + BAD_LINE, encoding="utf-8")
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            status = gate.run(["--repository", str(self.directory), "--base", "main", "src/"])
        self.assertEqual(status, 1, out.getvalue())

    def test_other_clang_format_versions_are_refused(self) -> None:
        status, text = run_gate(self.directory, "--required-version", "0.0.1")
        self.assertEqual(status, 2, text)
        self.assertIn("0.0.1 is required", text)

    def test_a_missing_base_is_an_error_not_a_pass(self) -> None:
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            status = gate.run(["--repository", str(self.directory), "--base", "no-such-ref", "src"])
        self.assertEqual(status, 2)


if __name__ == "__main__":
    unittest.main()
