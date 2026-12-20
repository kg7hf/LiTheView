# SPDX-FileCopyrightText: 2026 Paul R. Decker
# SPDX-License-Identifier: GPL-3.0-only

"""Tests for tools/check_countdowns.py. Run: python -m unittest discover -s tests/scripts -v"""

from __future__ import annotations

import importlib.util
import io
import itertools
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

REPOSITORY = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPOSITORY / "tools"))

import check_countdowns as gate  # noqa: E402

ZERO = {name: 0 for name in gate.COUNTER_NAMES}


def remove_tree(path) -> None:
    """Delete a folder, including git's read-only object files, and fail loudly if it cannot."""

    def clear_read_only(function, name, _error) -> None:
        os.chmod(name, stat.S_IWRITE)
        function(name)

    if sys.version_info >= (3, 12):
        shutil.rmtree(path, onexc=clear_read_only)
    else:
        shutil.rmtree(path, onerror=clear_read_only)


def counts(**overrides: int) -> dict:
    result = dict(ZERO)
    for key, value in overrides.items():
        result[key.replace("_", "-")] = value
    return result


class ErrorEnumTests(unittest.TestCase):
    def names(self, text: str, function) -> list:
        return [name for _, name in function(text)]

    def test_enum_class_struct_and_plain_enums_ending_in_error_or_status_count(self) -> None:
        text = (
            "enum class LayoutError : std::uint8_t\n{\n};\n"
            "enum struct FooStatus { a };\n"
            "enum BarError { b };\n"
        )
        self.assertEqual(self.names(text, gate.sites_error_enum_types), ["LayoutError", "FooStatus", "BarError"])

    def test_other_enums_do_not_count(self) -> None:
        text = "enum class Key : std::uint8_t\n{\n};\nenum class ErrorKind { a };\n"
        self.assertEqual(self.names(text, gate.sites_error_enum_types), [])

    def test_a_forward_declaration_is_not_a_definition(self) -> None:
        text = "enum class LayoutError : std::uint8_t;\nenum class LayoutError : std::uint8_t\n{\n};\n"
        self.assertEqual(self.names(text, gate.sites_error_enum_types), ["LayoutError"])

    def test_nodiscard_between_keyword_and_name_is_recognised(self) -> None:
        text = (
            "enum class [[nodiscard]] GoodError : std::uint8_t\n{\n};\n"
            "enum class BadError : std::uint8_t\n{\n};\n"
        )
        self.assertEqual(self.names(text, gate.sites_error_enum_types), ["GoodError", "BadError"])
        self.assertEqual(self.names(text, gate.sites_error_enum_types_without_nodiscard), ["BadError"])

    def test_line_numbers_point_at_the_enum(self) -> None:
        text = "\n\nenum class XError { a };\n"
        self.assertEqual(gate.sites_error_enum_types(text), [(3, "XError")])


class MutatorTests(unittest.TestCase):
    def names(self, text: str) -> list:
        return [name for _, name in gate.sites_bool_mutators(text)]

    def test_a_plain_member_function_counts(self) -> None:
        self.assertEqual(self.names("class A {\n    bool push(int x) noexcept;\n};\n"), ["push"])

    def test_a_const_member_function_does_not_count(self) -> None:
        self.assertEqual(self.names("class A {\n    bool enabled() const noexcept;\n};\n"), [])

    def test_a_const_after_a_multiline_parameter_list_does_not_count(self) -> None:
        text = "class A {\n    bool contains(int a,\n                  int b) const noexcept\n    {\n        return true;\n    }\n};\n"
        self.assertEqual(self.names(text), [])

    def test_const_inside_the_parameters_does_not_make_it_const(self) -> None:
        self.assertEqual(self.names("class A {\n    bool push(const View& v) noexcept;\n};\n"), ["push"])

    def test_a_multiline_non_const_declaration_counts(self) -> None:
        text = "class A {\n    bool pushLayer(Controller& c,\n                   int layer) noexcept;\n};\n"
        self.assertEqual(self.names(text), ["pushLayer"])

    def test_override_and_final_do_not_count(self) -> None:
        text = "class A {\n    bool set(int x) noexcept override;\n    bool put(int x) noexcept final;\n};\n"
        self.assertEqual(self.names(text), [])

    def test_nodiscard_virtual_static_and_constexpr_prefixes_do_not_count(self) -> None:
        text = (
            "class A {\n"
            "    [[nodiscard]] bool set(int x) noexcept;\n"
            "    virtual bool a(int x) noexcept;\n"
            "    static bool b(int x) noexcept;\n"
            "    constexpr bool c(int x) noexcept { return true; }\n"
            "};\n"
        )
        self.assertEqual(self.names(text), [])

    def test_free_functions_at_column_zero_do_not_count(self) -> None:
        self.assertEqual(self.names("bool free(int x) noexcept;\n"), [])

    def test_event_pumps_do_not_count(self) -> None:
        text = (
            "class A {\n    bool handleKey(Key k) noexcept;\n    bool render() noexcept;\n"
            "    bool advanceTime(int ms) noexcept;\n    bool onTick(int ms) noexcept;\n};\n"
        )
        self.assertEqual(self.names(text), [])

    def test_a_name_that_merely_starts_with_on_is_still_counted(self) -> None:
        self.assertEqual(self.names("class A {\n    bool open() noexcept;\n};\n"), ["open"])

    def test_a_comment_mentioning_bool_is_not_a_declaration(self) -> None:
        self.assertEqual(self.names("class A {\n    // bool push(int x);\n};\n"), [])


class SuppressionTests(unittest.TestCase):
    def test_each_line_with_the_marker_counts_once(self) -> None:
        sites = gate.sites_matching(gate.re.compile("NOLINT"))
        text = "a // NOLINT(x)\nb\n// NOLINTBEGIN(y)\nc // NOLINTEND\n"
        self.assertEqual([line for line, _ in sites(text)], [1, 3, 4])


PRINTS = {name: f"{index:016x}" for index, name in enumerate(gate.COUNTER_NAMES, start=1)}


def ceilings_text(figures: dict, prints: dict = None, version: int = 2) -> str:
    document = {"format": version, "ceilings": figures}
    if version == 2:
        document["fingerprints"] = PRINTS if prints is None else prints
    return json.dumps(document)


class CeilingsFileTests(unittest.TestCase):
    def test_a_valid_file_parses(self) -> None:
        parsed = gate.parse_ceilings(ceilings_text({"nolint": 16}, {"nolint": "abc"}), "x")
        self.assertEqual(parsed.ceilings, {"nolint": 16})
        self.assertEqual(parsed.fingerprints, {"nolint": "abc"})
        self.assertTrue(parsed.has_fingerprints)

    def test_render_round_trips_the_figures_and_the_fingerprints(self) -> None:
        figures = counts(nolint=16, cppcheck_suppress=3)
        parsed = gate.parse_ceilings(gate.render_ceilings(figures, PRINTS), "x")
        self.assertEqual(parsed.ceilings, figures)
        self.assertEqual(parsed.fingerprints, PRINTS)

    def test_render_defaults_to_this_scripts_fingerprints(self) -> None:
        parsed = gate.parse_ceilings(gate.render_ceilings(counts()), "x")
        self.assertEqual(parsed.fingerprints, gate.fingerprints())

    def test_bad_files_are_tool_errors(self) -> None:
        good = {"nolint": 1}
        bad = [
            "not json",
            "[]",
            json.dumps({"format": 3, "ceilings": {}, "fingerprints": {}}),
            json.dumps({"format": 2, "fingerprints": {}}),
            json.dumps({"format": 2, "ceilings": good}),
            json.dumps({"format": 2, "ceilings": good, "fingerprints": []}),
            json.dumps({"format": 2, "ceilings": good, "fingerprints": {"nolint": ""}}),
            json.dumps({"format": 2, "ceilings": good, "fingerprints": {"nolint": 5}}),
            ceilings_text({"nope": 1}),
            ceilings_text({"nolint": -1}),
            ceilings_text({"nolint": "16"}),
            ceilings_text({"nolint": True}),
            ceilings_text({"nolint": 1.5}),
        ]
        for text in bad:
            with self.assertRaises(gate.ToolError, msg=text):
                gate.parse_ceilings(text, "x")

    def test_the_old_format_without_fingerprints_is_refused_for_the_working_file_and_names_the_fix(self) -> None:
        with self.assertRaises(gate.ToolError) as caught:
            gate.parse_ceilings(ceilings_text({"nolint": 1}, version=1), "x")
        self.assertIn("--measure", str(caught.exception))

    def test_the_old_format_is_readable_as_a_merge_base_file(self) -> None:
        parsed = gate.parse_ceilings(ceilings_text({"old-name": 1}, version=1), "x", known_names_only=False, allow_format_1=True)
        self.assertEqual(parsed.ceilings, {"old-name": 1})
        self.assertFalse(parsed.has_fingerprints)


class FingerprintTests(unittest.TestCase):
    """The fingerprint follows the counter's definition and nothing else."""

    SOURCE = (REPOSITORY / "tools" / "check_countdowns.py").read_text(encoding="utf-8")
    numbers = itertools.count()

    def fingerprints_of(self, text: str) -> dict:
        directory = Path(tempfile.mkdtemp())
        self.addCleanup(remove_tree, directory)
        name = f"countdown_variant_{next(self.numbers)}"
        path = directory / f"{name}.py"
        path.write_bytes(text.encode("utf-8"))
        spec = importlib.util.spec_from_file_location(name, path)
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        self.addCleanup(sys.modules.pop, name, None)
        spec.loader.exec_module(module)
        return module.fingerprints()

    def changed_by(self, old: str, new: str) -> list:
        self.assertEqual(self.SOURCE.count(old), 1, old)
        variant = self.fingerprints_of(self.SOURCE.replace(old, new))
        return [name for name, value in gate.fingerprints().items() if variant[name] != value]

    def test_an_unmodified_copy_has_the_same_fingerprints(self) -> None:
        self.assertEqual(self.fingerprints_of(self.SOURCE), gate.fingerprints())

    def test_every_counter_has_its_own_fingerprint(self) -> None:
        prints = gate.fingerprints()
        self.assertEqual(sorted(prints), sorted(gate.COUNTER_NAMES))
        self.assertEqual(len(set(prints.values())), len(prints))

    def test_blank_lines_comments_line_endings_and_messages_change_nothing(self) -> None:
        self.assertEqual(self.changed_by("def line_of", "# a comment\n\n\n\ndef line_of"), [])
        # a comment and blank lines inside the code that decides a figure
        self.assertEqual(self.changed_by('    return text.count("\\n", 0, offset) + 1', '    # one more\n\n    return text.count("\\n", 0, offset) + 1'), [])
        self.assertEqual(self.fingerprints_of(self.SOURCE.replace("\n", "\r\n")), gate.fingerprints())
        self.assertEqual(self.changed_by("lower the ceiling to", "put the ceiling at"), [])
        self.assertEqual(self.changed_by("the same enum definitions that do not carry", "the enums that lack"), [])

    def test_a_changed_pattern_changes_only_the_counters_that_use_it(self) -> None:
        self.assertEqual(self.changed_by('re.compile(r"NOLINT")', 're.compile(r"NOLINT ")'), ["nolint"])
        self.assertEqual(self.changed_by('re.compile(r"cppcheck-suppress")', 're.compile(r"cppcheck-suppress ")'), ["cppcheck-suppress"])
        self.assertEqual(
            self.changed_by('ERROR_ENUM_NAME = re.compile(r"(?:Error|Status)$")', 'ERROR_ENUM_NAME = re.compile(r"(?:Error|Result)$")'),
            ["error-enum-types", "error-enum-types-without-nodiscard"],
        )
        self.assertEqual(self.changed_by("tail = text[after:stop]", "tail = text[after:stop].strip()"), ["bool-returning-mutators"])

    def test_a_changed_directory_or_extension_changes_only_that_counter(self) -> None:
        old = 'directories=("include", "src"),\n        extensions=CPP_EXTENSIONS,\n        description="lines containing the text NOLINT'
        new = 'directories=("include",),\n        extensions=CPP_EXTENSIONS,\n        description="lines containing the text NOLINT'
        self.assertEqual(self.changed_by(old, new), ["nolint"])
        old = 'directories=("include",),\n        extensions=HEADER_EXTENSIONS,'
        self.assertEqual(self.changed_by(old, 'directories=("include",),\n        extensions=CPP_EXTENSIONS,'), ["bool-returning-mutators"])

    def test_a_change_to_how_files_are_found_changes_every_counter(self) -> None:
        self.assertEqual(sorted(self.changed_by("if name))", "if name and name))")), sorted(gate.COUNTER_NAMES))

    def test_the_fingerprints_do_not_depend_on_who_asks(self) -> None:
        # the same script imported under another module name, as the tests above do, gives the same figures
        self.assertEqual(self.fingerprints_of(self.SOURCE), gate.fingerprints())

    def test_a_function_name_that_is_only_an_attribute_elsewhere_does_not_leak_in(self) -> None:
        # run_git calls subprocess.run; the module's own run() must not become part of any counter
        parts: dict = {}
        gate.collect_function(gate.measure_counter, parts)
        self.assertIn("run_git", parts)
        self.assertNotIn("run", parts)
        self.assertNotIn("compare", parts)


class CompareTests(unittest.TestCase):
    def test_equal_passes(self) -> None:
        figures = counts(nolint=16)
        self.assertEqual(gate.compare(figures, dict(figures)), [])

    def test_a_rise_fails(self) -> None:
        problems = gate.compare(counts(nolint=17), counts(nolint=16))
        self.assertEqual(len(problems), 1)
        self.assertIn("ROSE", problems[0])

    def test_a_fall_without_lowering_the_ceiling_fails(self) -> None:
        problems = gate.compare(counts(nolint=15), counts(nolint=16))
        self.assertEqual(len(problems), 1)
        self.assertIn("FELL", problems[0])
        self.assertIn("lower the ceiling to 15", problems[0])

    def test_a_counter_without_a_ceiling_fails(self) -> None:
        ceilings = counts()
        del ceilings["nolint"]
        problems = gate.compare(counts(), ceilings)
        self.assertEqual(len(problems), 1)
        self.assertIn("NO CEILING", problems[0])


class FingerprintComparisonTests(unittest.TestCase):
    def test_matching_fingerprints_pass(self) -> None:
        self.assertEqual(gate.compare_fingerprints(dict(PRINTS), dict(PRINTS)), [])

    def test_a_different_fingerprint_fails_and_names_the_fix(self) -> None:
        recorded = dict(PRINTS, nolint="0" * 16)
        findings = gate.compare_fingerprints(recorded, dict(PRINTS))
        self.assertEqual(len(findings), 1)
        self.assertIn("FINGERPRINT of 'nolint'", findings[0])
        self.assertIn("check_countdowns.py --measure", findings[0])
        self.assertIn("tools/countdown-ceilings.json", findings[0])

    def test_a_missing_fingerprint_fails(self) -> None:
        recorded = dict(PRINTS)
        del recorded["nolint"]
        findings = gate.compare_fingerprints(recorded, dict(PRINTS))
        self.assertEqual(len(findings), 1)
        self.assertIn("NO FINGERPRINT for 'nolint'", findings[0])

    def test_a_fingerprint_for_a_counter_the_script_lacks_fails(self) -> None:
        findings = gate.compare_fingerprints(dict(PRINTS, gone="1" * 16), dict(PRINTS))
        self.assertEqual(len(findings), 1)
        self.assertIn("'gone'", findings[0])


def base_file(figures: dict, prints: dict = None, has_fingerprints: bool = True) -> "gate.CeilingsFile":
    return gate.CeilingsFile(figures, dict(PRINTS if prints is None else prints) if has_fingerprints else {}, has_fingerprints)


class BaseComparisonTests(unittest.TestCase):
    def compare(self, ceilings: dict, base: "gate.CeilingsFile", current: dict = None) -> "gate.BaseComparison":
        return gate.compare_with_base(ceilings, base, dict(PRINTS if current is None else current))

    def test_the_same_ceilings_pass(self) -> None:
        figures = counts(nolint=16)
        result = self.compare(figures, base_file(dict(figures)))
        self.assertEqual((result.findings, result.notes, result.reviewed), ([], [], []))

    def test_lowered_ceilings_pass(self) -> None:
        result = self.compare(counts(nolint=10), base_file(counts(nolint=16)))
        self.assertEqual((result.findings, result.reviewed), ([], []))

    def test_a_raised_ceiling_fails_when_the_definition_is_unchanged(self) -> None:
        result = self.compare(counts(nolint=17), base_file(counts(nolint=16)))
        self.assertEqual(len(result.findings), 1)
        self.assertIn("RAISED 'nolint'", result.findings[0])
        self.assertIn("definition of 'nolint' is unchanged", result.findings[0])
        self.assertEqual(result.reviewed, [])

    def test_a_dropped_counter_fails_when_the_definition_is_unchanged(self) -> None:
        ceilings = counts()
        del ceilings["nolint"]
        result = self.compare(ceilings, base_file(counts()))
        self.assertEqual(len(result.findings), 1)
        self.assertIn("DROPPED 'nolint'", result.findings[0])

    def test_a_changed_definition_unlocks_only_its_own_counter(self) -> None:
        current = dict(PRINTS, nolint="f" * 16)
        ceilings = counts(nolint=20, cppcheck_suppress=9)
        result = self.compare(ceilings, base_file(counts(nolint=16, cppcheck_suppress=3)), current)
        self.assertEqual(len(result.reviewed), 2)
        self.assertIn("REVIEWER: 'nolint' (its definition changed against the merge base): RAISED 'nolint'", result.reviewed[0])
        self.assertEqual(result.counters, ["nolint"])
        self.assertEqual(result.changed_definitions, ["nolint"])
        self.assertEqual(len(result.findings), 1)
        self.assertIn("RAISED 'cppcheck-suppress'", result.findings[0])

    def test_a_changed_definition_allows_dropping_that_counter_too(self) -> None:
        current = dict(PRINTS, nolint="f" * 16)
        ceilings = counts()
        del ceilings["nolint"]
        result = self.compare(ceilings, base_file(counts(nolint=16)), current)
        self.assertEqual(result.findings, [])
        self.assertIn("DROPPED 'nolint'", result.reviewed[0])

    def test_a_counter_the_script_no_longer_has_needs_review_but_is_not_a_finding(self) -> None:
        base = base_file(dict(counts(), **{"old-name": 7}))
        result = self.compare(counts(), base)
        self.assertEqual(result.findings, [])
        self.assertEqual(len(result.reviewed), 1)
        self.assertIn("RETIRED or RENAMED 'old-name'", result.reviewed[0])
        self.assertEqual(result.counters, ["old-name"])

    def test_a_merge_base_file_without_fingerprints_unlocks_and_says_so(self) -> None:
        result = self.compare(counts(nolint=20), base_file(counts(nolint=16), has_fingerprints=False))
        self.assertEqual(result.findings, [])
        self.assertIn("no fingerprint at the merge base", result.reviewed[0])

    def test_a_merge_base_file_that_lacks_one_counters_fingerprint_unlocks_that_counter(self) -> None:
        prints = dict(PRINTS)
        del prints["nolint"]
        result = self.compare(counts(nolint=20, cppcheck_suppress=9), base_file(counts(nolint=16, cppcheck_suppress=3), prints))
        self.assertEqual(result.counters, ["nolint"])
        self.assertEqual(len(result.findings), 1)

    def test_a_new_counter_is_allowed_noted_and_needs_review(self) -> None:
        base = counts()
        del base["nolint"]
        result = self.compare(counts(nolint=16), base_file(base))
        self.assertEqual(result.findings, [])
        self.assertEqual(len(result.notes), 1)
        self.assertEqual(result.counters, ["nolint"])
        self.assertIn("new counter 'nolint'", result.reviewed[0])


def git(directory: Path, *arguments: str) -> None:
    subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *arguments],
        cwd=directory,
        check=True,
        capture_output=True,
    )


def git_output(directory: Path, *arguments: str) -> str:
    return subprocess.run(
        ["git", "-C", str(directory), *arguments], check=True, capture_output=True, text=True
    ).stdout.strip()


class EndToEndTests(unittest.TestCase):
    """The real scan on a small git repository, through the command line entry point."""

    HEADER = "class A {\n    bool push(int x) noexcept;\n};\nenum class FooError : int { a };\n"

    def setUp(self) -> None:
        self.directory = Path(tempfile.mkdtemp())
        self.addCleanup(remove_tree, self.directory)
        for name in ("include", "src", "tools", "tests", "examples", "resources"):
            (self.directory / name).mkdir()
        self.header = self.directory / "include" / "a.hpp"
        self.header.write_text(self.HEADER, encoding="utf-8")
        self.source = self.directory / "src" / "a.cpp"
        self.source.write_text("int f() { return 1; } // NOLINT(x)\n", encoding="utf-8")
        self.ceilings = self.directory / "tools" / "countdown-ceilings.json"
        self.baseline = self.directory / "tools" / "bool-mutator-baseline.txt"
        git(self.directory, "init", "-q", "-b", "main")

    def record(self, prints: dict = None, **overrides: int) -> None:
        figures = gate.measure(self.directory)
        recorded = {name: len(found) for name, found in figures.items()}
        recorded.update({key.replace("_", "-"): value for key, value in overrides.items()})
        text = gate.render_ceilings(recorded, None if prints is None else dict(gate.fingerprints(), **prints))
        self.ceilings.write_text(text, encoding="utf-8")
        if not self.baseline.exists():
            self.write_baseline()

    def write_baseline(self) -> None:
        keys = gate.bool_mutator_keys(self.directory, gate.measure(self.directory)[gate.BOOL_MUTATOR_COUNTER])
        self.baseline.write_text(gate.render_baseline(keys), encoding="utf-8")

    def commit_base(self, with_ceilings: bool) -> None:
        if with_ceilings:
            self.record()
        git(self.directory, "add", "-A")
        git(self.directory, "commit", "-q", "-m", "base")
        git(self.directory, "switch", "-q", "-c", "work")

    def run_gate(self, *extra: str) -> tuple[int, str]:
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            status = gate.main(["--repository", str(self.directory), "--base", "main", *extra])
        return status, out.getvalue() + err.getvalue()

    def test_fail_first_then_pass(self) -> None:
        self.commit_base(with_ceilings=False)
        status, text = self.run_gate()
        self.assertEqual(status, 2, text)  # no ceilings file yet is an error, not a pass
        self.record()
        status, text = self.run_gate()
        self.assertEqual(status, 0, text)
        self.assertIn("no ceilings file at the merge base", text)

    def test_a_new_site_fails_and_removing_it_passes(self) -> None:
        self.commit_base(with_ceilings=True)
        self.source.write_text("int f() { return 1; } // NOLINT(x)\nint g() { return 2; } // NOLINT(y)\n", encoding="utf-8")
        status, text = self.run_gate()
        self.assertEqual(status, 1, text)
        self.assertIn("ROSE 'nolint'", text)
        self.assertIn("--measure", text)
        self.assertIn("tools/countdown-ceilings.json", text)
        self.source.write_text("int f() { return 1; } // NOLINT(x)\n", encoding="utf-8")
        status, text = self.run_gate()
        self.assertEqual(status, 0, text)

    def test_a_new_error_enum_and_a_new_mutator_fail(self) -> None:
        self.commit_base(with_ceilings=True)
        self.header.write_text(self.HEADER + "enum class BarStatus : int { b };\n", encoding="utf-8")
        status, text = self.run_gate()
        self.assertEqual(status, 1, text)
        self.assertIn("ROSE 'error-enum-types'", text)
        self.assertIn("ROSE 'error-enum-types-without-nodiscard'", text)
        self.header.write_text(self.HEADER.replace("bool push", "bool push(int y) noexcept;\n    bool pop"), encoding="utf-8")
        status, text = self.run_gate()
        self.assertEqual(status, 1, text)
        self.assertIn("ROSE 'bool-returning-mutators'", text)

    def test_a_new_mutator_that_swaps_with_a_fixed_one_still_fails_on_the_baseline(self) -> None:
        self.commit_base(with_ceilings=True)
        self.header.write_text(self.HEADER.replace("bool push(int x)", "bool pull(int x)"), encoding="utf-8")
        status, text = self.run_gate()  # same count, so the ceiling alone is satisfied
        self.assertEqual(status, 1, text)
        self.assertIn("NEW bool-returning mutator: include/a.hpp | pull | bool pull(int x) noexcept", text)
        self.assertIn("STALE line in tools/bool-mutator-baseline.txt: include/a.hpp | push", text)
        self.assertNotIn("ROSE", text)

    def test_a_new_mutator_in_a_new_class_with_a_legacy_name_fails(self) -> None:
        self.commit_base(with_ceilings=True)
        self.header.write_text(self.HEADER + "class B {\n    bool push(int x) noexcept;\n};\n", encoding="utf-8")
        status, text = self.run_gate()
        self.assertEqual(status, 1, text)
        self.assertIn("ROSE 'bool-returning-mutators'", text)
        self.assertIn("NEW bool-returning mutator: include/a.hpp | push", text)

    def test_the_message_names_the_rule(self) -> None:
        self.commit_base(with_ceilings=True)
        self.header.write_text(self.HEADER.replace("bool push", "bool push(int y) noexcept;\n    bool pop"), encoding="utf-8")
        _status, text = self.run_gate()
        self.assertIn("returns an error enum", text)
        self.assertIn("never bool", text)

    def test_fixing_a_legacy_mutator_passes_when_the_line_and_the_ceiling_go(self) -> None:
        self.commit_base(with_ceilings=True)
        self.header.write_text(self.HEADER.replace("    bool push(int x) noexcept;\n", ""), encoding="utf-8")
        status, text = self.run_gate()
        self.assertEqual(status, 1, text)  # the count fell: the ceiling and the baseline line must go too
        self.assertIn("FELL 'bool-returning-mutators'", text)
        self.assertIn("STALE line", text)
        self.write_baseline()
        self.record(bool_returning_mutators=0)
        status, text = self.run_gate()
        self.assertEqual(status, 0, text)

    def test_adding_a_line_to_the_baseline_to_admit_a_new_mutator_is_caught_against_the_merge_base(self) -> None:
        self.commit_base(with_ceilings=True)
        self.header.write_text(self.HEADER.replace("bool push(int x)", "bool pull(int x)"), encoding="utf-8")
        self.write_baseline()  # the baseline now admits pull and drops push
        status, text = self.run_gate()
        self.assertEqual(status, 1, text)
        self.assertIn("ADDED to tools/bool-mutator-baseline.txt: include/a.hpp | pull", text)

    def test_editing_a_legacy_declaration_in_place_needs_a_baseline_edit_but_not_a_new_line(self) -> None:
        self.commit_base(with_ceilings=True)
        self.header.write_text(self.HEADER.replace("bool push(int x)", "bool push(long x)"), encoding="utf-8")
        status, text = self.run_gate()
        self.assertEqual(status, 1, text)
        self.assertIn("STALE line", text)
        self.write_baseline()
        status, text = self.run_gate()
        self.assertEqual(status, 0, text)

    def test_a_missing_baseline_is_a_tool_error(self) -> None:
        self.commit_base(with_ceilings=True)
        self.baseline.unlink()
        status, text = self.run_gate()
        self.assertEqual(status, 2, text)
        self.assertIn("baseline", text)

    def test_the_first_baseline_is_noted_and_needs_review(self) -> None:
        self.commit_base(with_ceilings=False)
        self.record()
        status, text = self.run_gate()
        self.assertEqual(status, 0, text)
        self.assertIn("no tools/bool-mutator-baseline.txt at the merge base", text)
        self.assertNotIn("OK: ", text.splitlines()[-1])

    def test_a_site_in_a_directory_the_counter_does_not_cover_is_ignored(self) -> None:
        self.commit_base(with_ceilings=True)
        (self.directory / "tests" / "t.cpp").write_text("// NOLINT\n// cppcheck-suppress x\n", encoding="utf-8")
        status, text = self.run_gate()
        self.assertEqual(status, 1, text)  # cppcheck-suppress covers tests, nolint does not
        self.assertIn("ROSE 'cppcheck-suppress'", text)
        self.assertNotIn("ROSE 'nolint'", text)

    def test_raising_the_ceiling_to_hide_a_new_site_is_caught_by_the_base_comparison(self) -> None:
        self.commit_base(with_ceilings=True)
        self.source.write_text("int f() { return 1; } // NOLINT(x)\nint g() { return 2; } // NOLINT(y)\n", encoding="utf-8")
        self.record()  # ceiling now 2 and in step with the tree
        status, text = self.run_gate()
        self.assertEqual(status, 1, text)
        self.assertIn("RAISED 'nolint'", text)

    def test_lowering_the_ceiling_with_the_fall_passes(self) -> None:
        self.commit_base(with_ceilings=True)
        self.source.write_text("int f() { return 1; }\n", encoding="utf-8")
        status, text = self.run_gate()
        self.assertEqual(status, 1, text)
        self.assertIn("FELL 'nolint'", text)
        self.record()
        status, text = self.run_gate()
        self.assertEqual(status, 0, text)

    def test_a_file_inside_a_submodule_is_not_counted(self) -> None:
        inner = self.directory / "examples" / "vendor"
        inner.mkdir()
        git(inner, "init", "-q", "-b", "main")
        (inner / "x.cpp").write_text("// cppcheck-suppress a\n// NOLINT\n", encoding="utf-8")
        git(inner, "add", "-A")
        git(inner, "commit", "-q", "-m", "inner")
        self.commit_base(with_ceilings=False)  # "git add -A" records examples/vendor as a gitlink: a submodule pin
        self.record()
        status, text = self.run_gate()
        self.assertEqual(status, 0, text)
        self.assertIn("cppcheck-suppress: measured 0", text)

    def test_an_ignored_file_is_not_counted(self) -> None:
        (self.directory / ".gitignore").write_text("src/generated.cpp\n", encoding="utf-8")
        (self.directory / "src" / "generated.cpp").write_text("// NOLINT\n", encoding="utf-8")
        self.commit_base(with_ceilings=True)
        status, text = self.run_gate()
        self.assertEqual(status, 0, text)
        self.assertIn("nolint: measured 1,", text)

    def test_a_missing_scan_directory_is_a_tool_error(self) -> None:
        shutil.rmtree(self.directory / "resources")
        status, text = self.run_gate("--measure")
        self.assertEqual(status, 2, text)
        self.assertIn("resources", text)

    def test_a_folder_that_is_not_a_repository_is_a_tool_error(self) -> None:
        plain = Path(tempfile.mkdtemp())
        self.addCleanup(remove_tree, plain)
        for name in ("include", "src", "tests", "examples", "resources"):
            (plain / name).mkdir()
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            status = gate.main(["--repository", str(plain), "--measure"])
        self.assertEqual(status, 2, err.getvalue())

    def commit_script(self, text: str) -> None:
        (self.directory / "tools" / "check_countdowns.py").write_text(text, encoding="utf-8")

    def add_site(self, nolint: bool = False, suppress: bool = False) -> None:
        text = self.source.read_text(encoding="utf-8")
        if nolint:
            text += "int g() { return 2; } // NOLINT(y)\n"
        if suppress:
            text += "// cppcheck-suppress unusedFunction\n"
        self.source.write_text(text, encoding="utf-8")

    def last_line(self, text: str) -> str:
        return text.strip().splitlines()[-1]

    def test_a_clean_run_ends_in_the_plain_ok_line(self) -> None:
        self.commit_base(with_ceilings=True)
        status, text = self.run_gate()
        self.assertEqual(status, 0, text)
        self.assertTrue(self.last_line(text).startswith("OK: 5 counters within their ceilings"), text)
        self.assertNotIn("REVIEWER", text)

    def test_a_changed_counter_definition_unlocks_its_own_ceiling_and_the_last_line_says_so(self) -> None:
        # The merge base's file was written by a script whose NOLINT counter was defined differently.
        self.record(prints={"nolint": "0" * 16})
        self.commit_base(with_ceilings=False)
        self.add_site(nolint=True)
        self.record(nolint=2)
        status, text = self.run_gate()
        self.assertEqual(status, 0, text)
        self.assertIn("!! REVIEWER: 'nolint' (its definition changed against the merge base): RAISED 'nolint'", text)
        last = self.last_line(text)
        self.assertTrue(last.startswith("OK, BUT review needed (1 ceiling change(s): nolint; definition changed: nolint)"), last)
        self.assertNotIn("OK: 5 counters", text)

    def test_the_unlock_does_not_reach_the_other_counters(self) -> None:
        self.record(prints={"nolint": "0" * 16})
        self.commit_base(with_ceilings=False)
        self.add_site(nolint=True, suppress=True)
        self.record(nolint=2, cppcheck_suppress=1)
        status, text = self.run_gate()
        self.assertEqual(status, 1, text)
        self.assertIn("RAISED 'cppcheck-suppress'", text)
        self.assertIn("definition of 'cppcheck-suppress' is unchanged", text)
        self.assertIn("!! REVIEWER: 'nolint'", text)
        self.assertFalse(self.last_line(text).startswith("OK"), text)

    def test_changing_the_script_by_one_byte_unlocks_no_ceiling_but_needs_review(self) -> None:
        self.commit_script("# version 1\n")
        self.commit_base(with_ceilings=True)
        self.commit_script("# version 1\n\n")
        self.add_site(nolint=True)
        self.record(nolint=2)
        status, text = self.run_gate()
        self.assertEqual(status, 1, text)  # the raise is still refused: the counter's fingerprint is the base's
        self.assertIn("RAISED 'nolint'", text)
        self.assertIn("!! REVIEWER: tools/check_countdowns.py differs from the merge base's copy", text)

    def test_a_changed_script_with_no_ceiling_change_passes_but_never_with_the_plain_ok_line(self) -> None:
        # a filter added to measuring code outside the fingerprint would look like this
        self.commit_script("# version 1\n")
        self.commit_base(with_ceilings=True)
        self.commit_script("# version 2\n")
        status, text = self.run_gate()
        self.assertEqual(status, 0, text)
        self.assertIn("!! REVIEWER: tools/check_countdowns.py differs from the merge base's copy", text)
        self.assertTrue(self.last_line(text).startswith("OK, BUT review needed (tools/check_countdowns.py differs from the merge base)"), text)
        self.assertNotIn("OK: 5 counters", text)

    def test_a_narrowed_counter_with_an_unchanged_ceiling_needs_review(self) -> None:
        # the base file was written by a script that defined NOLINT differently; the ceiling is the same
        self.record(prints={"nolint": "0" * 16})
        self.commit_base(with_ceilings=False)
        self.record()
        status, text = self.run_gate()
        self.assertEqual(status, 0, text)
        self.assertIn("!! REVIEWER: the definition of 'nolint' changed against the merge base", text)
        self.assertTrue(self.last_line(text).startswith("OK, BUT review needed (definition changed: nolint)"), text)

    def test_an_unchanged_script_and_definitions_end_in_the_plain_ok_line(self) -> None:
        self.commit_script("# version 1\n")
        self.commit_base(with_ceilings=True)
        status, text = self.run_gate()
        self.assertEqual(status, 0, text)
        self.assertTrue(self.last_line(text).startswith("OK: 5 counters within their ceilings"), text)

    def test_a_script_new_in_this_change_counts_as_changed(self) -> None:
        self.commit_base(with_ceilings=True)
        self.commit_script("# new in this change\n")
        self.assertTrue(gate.script_changed(self.directory, git_output(self.directory, "rev-parse", "main")))

    def test_the_script_compares_equal_across_line_endings(self) -> None:
        git(self.directory, "config", "core.autocrlf", "false")
        script = self.directory / "tools" / "check_countdowns.py"
        script.write_bytes(b"a\nb\n")  # explicit bytes: the same on every system
        self.commit_base(with_ceilings=True)
        script.write_bytes(b"a\r\nb\r\n")
        self.assertFalse(gate.script_changed(self.directory, git_output(self.directory, "rev-parse", "main")))
        script.write_bytes(b"a\r\nc\r\n")
        self.assertTrue(gate.script_changed(self.directory, git_output(self.directory, "rev-parse", "main")))

    def test_a_fingerprint_that_is_not_the_scripts_is_a_finding_that_names_the_fix(self) -> None:
        self.commit_base(with_ceilings=True)
        self.record(prints={"nolint": "0" * 16})
        status, text = self.run_gate()
        self.assertEqual(status, 1, text)
        self.assertIn("FAIL: FINGERPRINT of 'nolint' is " + "0" * 16, text)
        self.assertIn("python tools/check_countdowns.py --measure", text)

    def test_a_missing_fingerprint_is_a_finding(self) -> None:
        self.commit_base(with_ceilings=True)
        document = json.loads(self.ceilings.read_text(encoding="utf-8"))
        del document["fingerprints"]["nolint"]
        self.ceilings.write_text(json.dumps(document), encoding="utf-8")
        status, text = self.run_gate()
        self.assertEqual(status, 1, text)
        self.assertIn("NO FINGERPRINT for 'nolint'", text)

    def test_a_renamed_counter_in_the_base_file_needs_review_and_is_not_a_tool_error(self) -> None:
        self.record()
        document = json.loads(self.ceilings.read_text(encoding="utf-8"))
        document["ceilings"]["old-counter"] = 5
        self.ceilings.write_text(json.dumps(document), encoding="utf-8")
        git(self.directory, "add", "-A")
        git(self.directory, "commit", "-q", "-m", "base")
        git(self.directory, "switch", "-q", "-c", "work")
        self.record()  # the work branch has the current counter names only
        status, text = self.run_gate()
        self.assertEqual(status, 0, text)
        self.assertIn("!! REVIEWER: 'old-counter' (the counter is gone from the script): RETIRED or RENAMED 'old-counter'", text)
        self.assertTrue(self.last_line(text).startswith("OK, BUT review needed (1 ceiling change(s): old-counter)"), text)

    def test_a_merge_base_file_in_the_old_format_unlocks_with_a_review_line(self) -> None:
        self.ceilings.write_text(json.dumps({"format": 1, "ceilings": counts(nolint=1, **{"error_enum_types": 1})}), encoding="utf-8")
        git(self.directory, "add", "-A")
        git(self.directory, "commit", "-q", "-m", "base")
        git(self.directory, "switch", "-q", "-c", "work")
        self.record()
        status, text = self.run_gate()
        self.assertEqual(status, 0, text)
        self.assertTrue(self.last_line(text).startswith("OK, BUT"), text)

    def test_the_first_ceilings_file_needs_review_and_does_not_end_in_the_plain_ok_line(self) -> None:
        self.commit_base(with_ceilings=False)
        self.record()
        status, text = self.run_gate()
        self.assertEqual(status, 0, text)
        self.assertTrue(self.last_line(text).startswith("OK, BUT review needed (no ceilings file at the merge base: 5 ceilings;"), text)

    def test_a_missing_base_is_a_tool_error(self) -> None:
        self.commit_base(with_ceilings=True)
        status, text = self.run_gate("--base", "no-such-branch")
        self.assertEqual(status, 2, text)

    def test_a_malformed_ceilings_file_is_a_tool_error(self) -> None:
        self.commit_base(with_ceilings=True)
        self.ceilings.write_text("{", encoding="utf-8")
        status, text = self.run_gate()
        self.assertEqual(status, 2, text)

    def test_measure_prints_a_ceilings_file_and_changes_nothing(self) -> None:
        self.commit_base(with_ceilings=True)
        before = self.ceilings.read_bytes()
        err = io.StringIO()
        real = sys.stdout
        buffer = io.BytesIO()
        sys.stdout = io.TextIOWrapper(buffer, encoding="utf-8")
        try:
            with redirect_stderr(err):
                status = gate.main(["--repository", str(self.directory), "--measure"])
            sys.stdout.flush()
            printed = buffer.getvalue()
        finally:
            sys.stdout = real
        self.assertEqual(status, 0)
        self.assertEqual(self.ceilings.read_bytes(), before)
        measured = gate.parse_ceilings(printed.decode("utf-8"), "measure")
        self.assertEqual(measured.ceilings["nolint"], 1)
        self.assertEqual(measured.fingerprints, gate.fingerprints())
        self.assertIn("nolint: 1", err.getvalue())


class RealTreeTests(unittest.TestCase):
    """The checked-in ceilings agree with this checkout (the same check CI will run)."""

    def test_this_checkout_is_within_its_ceilings(self) -> None:
        recorded = gate.load_ceilings(REPOSITORY / gate.DEFAULT_CEILINGS)
        measured = {name: len(found) for name, found in gate.measure(REPOSITORY).items()}
        self.assertEqual(gate.compare(measured, recorded.ceilings), [])
        self.assertEqual(gate.compare_fingerprints(recorded.fingerprints, gate.fingerprints()), [])


if __name__ == "__main__":
    unittest.main()
