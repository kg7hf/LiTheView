# SPDX-FileCopyrightText: 2026 Paul R. Decker
# SPDX-License-Identifier: GPL-3.0-only

"""Tests for tools/check_complexity.py. Run: python -m unittest discover -s tests/scripts -v"""

from __future__ import annotations

import io
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

REPOSITORY = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPOSITORY / "tools"))

import check_complexity as gate  # noqa: E402


def function_source(name: str, branches: int, padding: int = 0) -> str:
    body = "".join(f"    if (value == {index}) {{ value += 1; }}\n" for index in range(branches))
    body += "    value += 1;\n" * padding
    return f"int {name}(int value)\n{{\n{body}    return value;\n}}\n"


def measured(file: str, name: str, ccn: int, lines: int, occurrence: int = 1) -> gate.Measured:
    return gate.Measured(file, name, occurrence, ccn, lines)


class CompareTests(unittest.TestCase):
    key = ("src/a.cpp", "f( int x)", 1)

    def test_agreement_passes(self) -> None:
        self.assertEqual(gate.compare({self.key: (20, 50)}, [measured("src/a.cpp", "f( int x)", 20, 50)]), [])

    def test_a_function_within_limits_needs_no_entry(self) -> None:
        self.assertEqual(gate.compare({}, [measured("src/a.cpp", "f( int x)", 15, 80)]), [])

    def test_a_new_function_over_the_ccn_limit_fails(self) -> None:
        problems = gate.compare({}, [measured("src/a.cpp", "f( int x)", 16, 10)])
        self.assertEqual(len(problems), 1)
        self.assertIn("NEW over limit", problems[0])

    def test_a_new_function_over_the_line_limit_fails(self) -> None:
        self.assertEqual(len(gate.compare({}, [measured("src/a.cpp", "f( int x)", 2, 81)])), 1)

    def test_a_listed_function_that_got_worse_fails(self) -> None:
        for recorded, now in (((20, 50), (21, 50)), ((20, 100), (20, 101))):
            problems = gate.compare({self.key: recorded}, [measured("src/a.cpp", "f( int x)", *now)])
            self.assertEqual(len(problems), 1, (recorded, now))
            self.assertIn("WORSE", problems[0])

    def test_a_figure_inside_its_limit_may_move_up_to_the_limit(self) -> None:
        listed = {self.key: (20, 50)}
        self.assertEqual(gate.compare(listed, [measured("src/a.cpp", "f( int x)", 20, 80)]), [])
        self.assertEqual(len(gate.compare(listed, [measured("src/a.cpp", "f( int x)", 20, 81)])), 1)

    def test_a_listed_function_that_vanished_fails(self) -> None:
        problems = gate.compare({self.key: (20, 50)}, [])
        self.assertEqual(len(problems), 1)
        self.assertIn("GONE", problems[0])

    def test_a_listed_function_now_within_limits_fails(self) -> None:
        problems = gate.compare({self.key: (20, 50)}, [measured("src/a.cpp", "f( int x)", 15, 50)])
        self.assertEqual(len(problems), 1)
        self.assertIn("WITHIN LIMITS", problems[0])

    def test_an_improved_but_still_over_function_must_lower_its_entry(self) -> None:
        problems = gate.compare({self.key: (20, 50)}, [measured("src/a.cpp", "f( int x)", 18, 50)])
        self.assertEqual(len(problems), 1)
        self.assertIn("IMPROVED", problems[0])

    def test_equal_names_in_one_file_are_told_apart(self) -> None:
        listed = {("src/a.cpp", "f()", 2): (20, 50)}
        both = [measured("src/a.cpp", "f()", 3, 5, 1), measured("src/a.cpp", "f()", 20, 50, 2)]
        self.assertEqual(gate.compare(listed, both), [])


class RenderTests(unittest.TestCase):
    def test_the_rendered_list_reads_back_and_agrees_with_what_was_measured(self) -> None:
        functions = [measured("src/a.cpp", "f( int x)", 20, 50), measured("src/a.cpp", "g()", 2, 5)]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "list.json"
            path.write_text(gate.render_allowlist(functions), encoding="utf-8")
            listed = gate.load_allowlist(path)
        self.assertEqual(list(listed), [("src/a.cpp", "f( int x)", 1)])
        self.assertEqual(gate.compare(listed, functions), [])

    def test_a_list_that_changes_the_limits_is_refused(self) -> None:
        document = json.loads(gate.render_allowlist([]))
        document["ccn_limit"] = 99
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "list.json"
            path.write_text(json.dumps(document), encoding="utf-8")
            with self.assertRaises(gate.ToolError):
                gate.load_allowlist(path)


def git(directory: Path, *arguments: str) -> None:
    subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *arguments],
        cwd=directory,
        check=True,
        capture_output=True,
    )


class BaseComparisonTests(unittest.TestCase):
    base = {("src/a.cpp", "f( int x)", 1): (20, 50), ("src/a.cpp", "g()", 1): (30, 90)}

    def test_the_same_list_passes(self) -> None:
        self.assertEqual(gate.compare_with_base(self.base, dict(self.base)), [])

    def test_a_shorter_or_lowered_list_passes(self) -> None:
        shorter = {("src/a.cpp", "f( int x)", 1): (19, 50)}
        self.assertEqual(gate.compare_with_base(self.base, shorter), [])

    def test_a_longer_list_fails(self) -> None:
        longer = dict(self.base)
        longer[("src/b.cpp", "h()", 1)] = (16, 10)
        problems = gate.compare_with_base(self.base, longer)
        self.assertEqual(len(problems), 1)
        self.assertIn("LIST GREW", problems[0])

    def test_a_raised_figure_fails(self) -> None:
        for raised in ((21, 50), (20, 51)):
            changed = dict(self.base)
            changed[("src/a.cpp", "f( int x)", 1)] = raised
            problems = gate.compare_with_base(self.base, changed)
            self.assertEqual(len(problems), 1, raised)
            self.assertIn("RAISED", problems[0])

    def test_exchanging_one_entry_for_another_keeps_the_count_and_passes(self) -> None:
        rekeyed = {("src/a.cpp", "f( const int x)", 1): (20, 50), ("src/a.cpp", "g()", 1): (30, 90)}
        self.assertEqual(gate.compare_with_base(self.base, rekeyed), [])


class ListFileTests(unittest.TestCase):
    def load(self, entries: object) -> None:
        document = json.loads(gate.render_allowlist([]))
        document["functions"] = entries
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "list.json"
            path.write_text(json.dumps(document), encoding="utf-8")
            gate.load_allowlist(path)

    def test_malformed_entries_are_tool_errors_not_tracebacks(self) -> None:
        for entries in (
            [{"file": "a", "function": "f"}],
            [{"file": "a", "function": "f", "ccn": "x", "lines": 1}],
            ["text"],
            {"file": "a"},
            [{"file": 1, "function": "f", "ccn": 1, "lines": 1}],
            [{"file": "a", "function": "f", "occurrence": 0, "ccn": 1, "lines": 1}],
        ):
            with self.assertRaises(gate.ToolError, msg=repr(entries)):
                self.load(entries)

    def test_a_well_formed_entry_loads(self) -> None:
        self.load([{"file": "a", "function": "f", "ccn": 20, "lines": 5}])


class EndToEndTests(unittest.TestCase):
    """The real lizard on a small git repository, through the command line entry point."""

    def setUp(self) -> None:
        self.directory = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.directory, ignore_errors=True)
        (self.directory / "src").mkdir()
        (self.directory / "include").mkdir()
        (self.directory / "tools").mkdir()
        self.source = self.directory / "src" / "a.cpp"
        self.source.write_text(function_source("small", 2) + function_source("big", 20), encoding="utf-8")
        self.listpath = self.directory / "tools" / "complexity-allowlist.json"
        git(self.directory, "init", "-q", "-b", "main")

    def commit_base(self, with_list: bool) -> None:
        """Commit the tree as main, with or without the recorded list, then start a work branch."""
        if with_list:
            self.record()
        git(self.directory, "add", "-A")
        git(self.directory, "commit", "-q", "-m", "base")
        git(self.directory, "switch", "-q", "-c", "work")

    def run_gate(self, *extra: str) -> tuple[int, str]:
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            status = gate.run(["--repository", str(self.directory), "--base", "main", *extra])
        return status, out.getvalue() + err.getvalue()

    def record(self) -> None:
        lizard_module = gate.require_lizard_version(gate.REQUIRED_LIZARD_VERSION)
        functions, _ = gate.measure(self.directory, gate.SCOPE, lizard_module)
        self.listpath.write_text(gate.render_allowlist(functions), encoding="utf-8")

    def test_fail_first_then_pass(self) -> None:
        self.commit_base(with_list=False)
        status, text = self.run_gate()
        self.assertEqual(status, 2, text)  # no list yet is an error, not a pass
        self.record()
        status, text = self.run_gate()
        self.assertEqual(status, 0, text)
        self.assertIn("no list at the merge base", text)
        self.source.write_text(function_source("small", 2) + function_source("big", 25), encoding="utf-8")
        status, text = self.run_gate()
        self.assertEqual(status, 1, text)
        self.assertIn("WORSE", text)
        self.source.write_text(function_source("small", 2) + function_source("big", 20), encoding="utf-8")
        status, text = self.run_gate()
        self.assertEqual(status, 0, text)

    def test_a_new_complex_function_fails(self) -> None:
        self.commit_base(with_list=True)
        self.source.write_text(self.source.read_text(encoding="utf-8") + function_source("added", 17), encoding="utf-8")
        status, text = self.run_gate()
        self.assertEqual(status, 1, text)
        self.assertIn("NEW over limit", text)

    def test_regenerating_the_list_cannot_hide_a_worse_function(self) -> None:
        self.commit_base(with_list=True)
        self.source.write_text(function_source("small", 2) + function_source("big", 25), encoding="utf-8")
        self.record()  # the list now agrees with the code
        status, text = self.run_gate()
        self.assertEqual(status, 1, text)
        self.assertIn("RAISED", text)

    def test_regenerating_the_list_cannot_hide_a_new_complex_function(self) -> None:
        self.commit_base(with_list=True)
        self.source.write_text(self.source.read_text(encoding="utf-8") + function_source("added", 17), encoding="utf-8")
        self.record()
        status, text = self.run_gate()
        self.assertEqual(status, 1, text)
        self.assertIn("LIST GREW", text)

    def test_re_keying_a_renamed_function_is_a_permitted_list_edit(self) -> None:
        self.commit_base(with_list=True)
        self.source.write_text(function_source("small", 2) + function_source("bigger_name", 20), encoding="utf-8")
        status, text = self.run_gate()
        self.assertEqual(status, 1, text)  # GONE and NEW until the entry is re-keyed
        self.record()
        status, text = self.run_gate()
        self.assertEqual(status, 0, text)

    def test_a_missing_base_is_an_error(self) -> None:
        self.commit_base(with_list=True)
        status, text = self.run_gate("--base", "no-such-ref")
        self.assertEqual(status, 2, text)

    def test_a_removed_function_and_a_fixed_function_fail_until_the_list_shrinks(self) -> None:
        self.commit_base(with_list=True)
        self.source.write_text(function_source("small", 2) + function_source("big", 3), encoding="utf-8")
        status, text = self.run_gate()
        self.assertEqual(status, 1, text)
        self.assertIn("WITHIN LIMITS", text)
        self.source.write_text(function_source("small", 2), encoding="utf-8")
        status, text = self.run_gate()
        self.assertEqual(status, 1, text)
        self.assertIn("GONE", text)
        self.listpath.write_text(gate.render_allowlist([]), encoding="utf-8")
        status, text = self.run_gate()
        self.assertEqual(status, 0, text)

    def test_a_long_function_is_found_by_length(self) -> None:
        self.commit_base(with_list=True)
        self.source.write_text(function_source("small", 2) + function_source("big", 20) + function_source("long", 1, 90), encoding="utf-8")
        status, text = self.run_gate()
        self.assertEqual(status, 1, text)
        self.assertIn("long", text)

    def test_a_malformed_list_is_exit_two(self) -> None:
        self.commit_base(with_list=True)
        document = json.loads(self.listpath.read_text(encoding="utf-8"))
        document["functions"][0].pop("ccn")
        self.listpath.write_text(json.dumps(document), encoding="utf-8")
        status, text = self.run_gate()
        self.assertEqual(status, 2, text)


if __name__ == "__main__":
    unittest.main()
