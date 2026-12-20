# SPDX-FileCopyrightText: 2026 Paul R. Decker
# SPDX-License-Identifier: GPL-3.0-only

"""Tests for tools/ci/ctest_gate.py: the exact Linux test list and the memory-error build's flags.
Run: python -m unittest discover -s tests/scripts -v"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

REPOSITORY = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPOSITORY / "tools" / "ci"))

import ctest_gate as gate  # noqa: E402

FLAGS = gate.SANITIZER_FLAGS


def document(*tests: tuple) -> str:
    """`ctest --show-only=json-v1` for tests given as (name, {property: value}) or (name, {...}, [command])."""
    return json.dumps(
        {
            "tests": [
                {
                    "name": test[0],
                    "properties": [{"name": key, "value": value} for key, value in test[1].items()],
                    "command": test[2] if len(test) > 2 else [],
                }
                for test in tests
            ]
        }
    )


def cache(**values: str) -> str:
    lines = ["# comment", "//Flags used by the compiler", "OTHER:STRING=x"]
    lines.extend(f"{key}:STRING={value}" for key, value in values.items())
    return "\n".join(lines) + "\n"


FULL_CACHE = dict(CMAKE_C_FLAGS=FLAGS, CMAKE_CXX_FLAGS=FLAGS, CMAKE_EXE_LINKER_FLAGS=FLAGS, CMAKE_SHARED_LINKER_FLAGS=FLAGS)


class ListTests(unittest.TestCase):
    def registered(self, *names: str) -> list:
        return gate.parse_tests(document(*[(name, {}) for name in names]))

    def test_the_exact_list_is_clean(self) -> None:
        self.assertEqual(gate.check_list(self.registered("a", "b"), ["a", "b"]), [])

    def test_the_order_does_not_matter(self) -> None:
        self.assertEqual(gate.check_list(self.registered("b", "a"), ["a", "b"]), [])

    def test_a_registered_test_that_is_not_listed_fails_and_is_named(self) -> None:
        findings = gate.check_list(self.registered("a", "b", "c"), ["a", "b"])
        self.assertEqual(len(findings), 1)
        self.assertIn("'c' is registered but not in the expected list", findings[0])

    def test_a_listed_test_that_is_not_registered_fails_and_is_named(self) -> None:
        findings = gate.check_list(self.registered("a"), ["a", "b"])
        self.assertEqual(len(findings), 1)
        self.assertIn("'b' is in the expected list but not registered", findings[0])

    def test_a_duplicate_in_either_place_fails(self) -> None:
        self.assertTrue(any("more than once" in finding for finding in gate.check_list(self.registered("a", "a"), ["a"])))
        self.assertTrue(any("listed more than once" in finding for finding in gate.check_list(self.registered("a"), ["a", "a"])))

    def test_the_expected_file_ignores_comments_and_blank_lines(self) -> None:
        self.assertEqual(gate.read_expected("# c\n\n  a  \n#b\nb\n"), ["a", "b"])

    def test_an_unreadable_document_is_a_tool_error(self) -> None:
        for text in ("", "not json", "{}", '{"tests": [{"x": 1}]}'):
            with self.subTest(text=text), self.assertRaises(gate.ToolError):
                gate.parse_tests(text)


class PropertyTests(unittest.TestCase):
    def findings(self, **properties: object) -> list:
        return gate.check_properties(gate.parse_tests(document(("t", properties))))

    def test_plain_tests_are_clean(self) -> None:
        self.assertEqual(self.findings(WORKING_DIRECTORY="/x", TIMEOUT=30), [])

    def test_each_property_that_could_hide_a_report_is_refused(self) -> None:
        for name in gate.BLIND_PROPERTIES:
            with self.subTest(name=name):
                findings = self.findings(**{name: "1"})
                self.assertEqual(len(findings), 1)
                self.assertIn(name, findings[0])
                self.assertIn("'t'", findings[0])

    def test_a_fail_regular_expression_only_adds_failures_and_is_allowed(self) -> None:
        self.assertEqual(self.findings(FAIL_REGULAR_EXPRESSION="ERROR"), [])

    def test_test_level_sanitizer_options_are_refused(self) -> None:
        for variable in ("ASAN_OPTIONS", "UBSAN_OPTIONS", "LSAN_OPTIONS"):
            with self.subTest(variable=variable):
                findings = self.findings(ENVIRONMENT=[f"{variable}=detect_leaks=0", "OTHER=1"])
                self.assertEqual(len(findings), 1)
                self.assertIn(variable, findings[0])

    def test_another_environment_variable_is_allowed(self) -> None:
        self.assertEqual(self.findings(ENVIRONMENT=["PATH=/x", "ASAN_OPTIONS_NOT=1"]), [])

    def test_environment_modification_of_sanitizer_options_is_refused_in_every_form(self) -> None:
        for value in ("ASAN_OPTIONS=set:detect_leaks=0", "UBSAN_OPTIONS=string_append:halt_on_error=0", "LSAN_OPTIONS=unset:", "MSAN_OPTIONS=set:x"):
            with self.subTest(value=value):
                findings = self.findings(ENVIRONMENT_MODIFICATION=[value, "PATH=path_list_append:/x"])
                self.assertEqual(len(findings), 1)
                self.assertIn(value.split("=")[0], findings[0])
                self.assertIn("ENVIRONMENT_MODIFICATION", findings[0])

    def test_environment_modification_of_another_variable_is_allowed(self) -> None:
        self.assertEqual(self.findings(ENVIRONMENT_MODIFICATION=["PATH=path_list_append:/x", "ASAN_OPTIONS_NOT=set:1"]), [])


class SanitizedBuildTests(unittest.TestCase):
    def test_a_cache_with_the_exact_flags_is_clean(self) -> None:
        self.assertEqual(gate.check_cache(cache(**FULL_CACHE)), [])

    def test_a_build_without_the_flags_fails_for_each_variable(self) -> None:
        self.assertEqual(len(gate.check_cache(cache())), 4)

    def test_a_missing_flag_in_one_variable_fails_that_variable_only(self) -> None:
        values = dict(FULL_CACHE, CMAKE_CXX_FLAGS=FLAGS.replace(" -fno-sanitize-recover=all", ""))
        findings = gate.check_cache(cache(**values))
        self.assertEqual(len(findings), 1)
        self.assertIn("CMAKE_CXX_FLAGS", findings[0])

    def test_extra_flags_are_not_the_exact_set(self) -> None:
        values = dict(FULL_CACHE, CMAKE_C_FLAGS=FLAGS + " -fsanitize-recover=all")
        self.assertEqual(len(gate.check_cache(cache(**values))), 1)

    def test_only_the_leading_value_of_a_cache_line_counts(self) -> None:
        text = cache(**FULL_CACHE) + "CMAKE_CXX_FLAGS_DEBUG:STRING=-g\n"
        self.assertEqual(gate.check_cache(text), [])

    def test_the_flags_are_the_requested_set(self) -> None:
        self.assertEqual(
            FLAGS.split(),
            ["-fsanitize=address,undefined", "-fno-sanitize=vptr", "-fno-sanitize-recover=all", "-fno-omit-frame-pointer"],
        )

    def test_sanitizer_options_in_the_environment_are_refused(self) -> None:
        self.assertEqual(gate.check_environment({"PATH": "/x"}), [])
        for variable in ("ASAN_OPTIONS", "UBSAN_OPTIONS", "LSAN_OPTIONS"):
            with self.subTest(variable=variable):
                findings = gate.check_environment({variable: "detect_leaks=0"})
                self.assertEqual(len(findings), 1)
                self.assertIn(variable, findings[0])


def tokens(*extra: str) -> list:
    return ["g++", "-c", "x.cpp", *FLAGS.split(), *extra]


class FlagTokenTests(unittest.TestCase):
    def test_the_exact_flags_with_other_options_are_clean(self) -> None:
        self.assertEqual(gate.check_flag_tokens(tokens("-O0", "-Wall", "-fno-rtti"), "u"), [])

    def test_each_missing_flag_is_named(self) -> None:
        for flag in FLAGS.split():
            with self.subTest(flag=flag):
                findings = gate.check_flag_tokens([token for token in tokens() if token != flag], "u")
                self.assertEqual(len(findings), 1)
                self.assertIn(flag, findings[0])

    def test_any_other_sanitizer_option_is_refused(self) -> None:
        for extra in (
            "-fno-sanitize=address",
            "-fno-sanitize=undefined",
            "-fsanitize=address",
            "-fsanitize-recover=all",
            "-fno-sanitize-recover=undefined",
            "-fsanitize-ignorelist=ignore.txt",
            "-fsanitize-address-use-after-scope",
        ):
            with self.subTest(extra=extra):
                findings = gate.check_flag_tokens(tokens(extra), "u")
                self.assertEqual(len(findings), 1)
                self.assertIn(extra, findings[0])

    def test_a_repeated_flag_is_refused(self) -> None:
        self.assertEqual(len(gate.check_flag_tokens(tokens("-fno-sanitize-recover=all"), "u")), 1)


class CompileCommandTests(unittest.TestCase):
    def entries(self, *commands: object) -> str:
        return json.dumps([{"directory": "/b", "file": f"/s/f{index}.cpp", **command} for index, command in enumerate(commands)])

    def test_every_unit_with_the_flags_is_clean_in_both_forms(self) -> None:
        text = self.entries({"command": " ".join(tokens())}, {"arguments": tokens("-O0")})
        self.assertEqual(gate.check_compile_commands(text), [])

    def test_a_unit_without_the_flags_is_named(self) -> None:
        findings = gate.check_compile_commands(self.entries({"command": " ".join(tokens())}, {"command": "g++ -c f1.cpp"}))
        self.assertEqual(len(findings), 4)
        self.assertTrue(all("f1.cpp" in finding for finding in findings))

    def test_a_target_option_that_switches_a_check_off_is_named(self) -> None:
        findings = gate.check_compile_commands(self.entries({"command": " ".join(tokens("-fno-sanitize=undefined"))}))
        self.assertEqual(len(findings), 1)
        self.assertIn("-fno-sanitize=undefined", findings[0])

    def test_quoted_arguments_are_read_as_the_shell_reads_them(self) -> None:
        text = self.entries({"command": " ".join(tokens()) + ' -DNAME="a b"'})
        self.assertEqual(gate.check_compile_commands(text), [])

    def test_no_unit_at_all_fails(self) -> None:
        self.assertEqual(len(gate.check_compile_commands("[]")), 1)

    def test_an_unreadable_file_is_a_tool_error(self) -> None:
        for text in ("", "not json", "{}", '[{"file": "x"}]', "[1]"):
            with self.subTest(text=text), self.assertRaises(gate.ToolError):
                gate.check_compile_commands(text)


def ninja(*statements: str) -> str:
    return "\n".join(["ninja_required_version = 1.5", "", *statements, ""])


def link(output: str, flags: str, rule: str = "CXX_EXECUTABLE_LINKER__t_Debug") -> str:
    return f"build {output}: {rule} a.o b.o | dep\n  FLAGS = -g\n  LINK_FLAGS = {flags}\n  OBJECT_DIR = x\n"


class LinkTests(unittest.TestCase):
    def test_links_with_the_flags_are_clean(self) -> None:
        text = ninja(link("tests/a", FLAGS), link("lib.so", FLAGS, "CXX_SHARED_LIBRARY_LINKER__l_Debug"))
        self.assertEqual(gate.check_links(gate.parse_ninja(text)), [])

    def test_a_link_without_the_flags_is_named(self) -> None:
        findings = gate.check_links(gate.parse_ninja(ninja(link("tests/a", FLAGS), link("tests/b", "-Wl,--as-needed"))))
        self.assertEqual(len(findings), 4)
        self.assertTrue(all("tests/b" in finding for finding in findings))

    def test_a_link_option_that_switches_a_check_off_is_named(self) -> None:
        findings = gate.check_links(gate.parse_ninja(ninja(link("tests/a", FLAGS + " -fno-sanitize=address"))))
        self.assertEqual(len(findings), 1)

    def test_a_static_library_and_a_compile_are_not_links(self) -> None:
        text = ninja(
            link("tests/a", FLAGS),
            "build lib.a: CXX_STATIC_LIBRARY_LINKER__l_Debug x.o\n  LINK_FLAGS =\n",
            "build x.o: CXX_COMPILER__l_Debug /s/x.cpp\n  FLAGS = -g\n",
        )
        self.assertEqual(gate.check_links(gate.parse_ninja(text)), [])

    def test_a_build_file_with_no_link_fails(self) -> None:
        self.assertEqual(len(gate.check_links(gate.parse_ninja(ninja()))), 1)

    def test_a_continued_line_and_an_escaped_colon_are_read(self) -> None:
        text = "build a$:b/t: CXX_EXECUTABLE_LINKER__t_Debug x.o\n  LINK_FLAGS = " + FLAGS.replace(" ", " $\n      ") + "\n"
        builds = gate.parse_ninja(text)
        self.assertEqual(builds[0].outputs, ["a:b/t"])
        self.assertEqual(gate.check_links(builds), [])


class TestCommandTests(unittest.TestCase):
    build = Path("/b")
    repository = Path("/r")

    def findings(self, command: list) -> list:
        executables = {(self.build / "tests/a").resolve()}
        return gate.check_test_commands(gate.parse_tests(document(("t", {}, command))), executables, self.repository)

    def test_a_linked_binary_is_clean(self) -> None:
        self.assertEqual(self.findings([str(self.build / "tests/a"), "--flag"]), [])

    def test_python_unittest_and_the_known_script_are_clean(self) -> None:
        self.assertEqual(self.findings(["/usr/bin/python3", "-m", "unittest", "discover", "-s", "x"]), [])
        self.assertEqual(self.findings(["/usr/bin/python3.12", str(self.repository / "tools/check_casts.py")]), [])

    def test_another_python_script_or_an_inline_program_is_refused(self) -> None:
        self.assertEqual(len(self.findings(["/usr/bin/python3", str(self.repository / "tools/other.py")])), 1)
        self.assertEqual(len(self.findings(["/usr/bin/python3", "-c", "import sys"])), 1)

    def test_a_wrapper_is_refused(self) -> None:
        for command in (["/usr/bin/cmake", "-E", "env", str(self.build / "tests/a")], ["/bin/sh", "-c", "tests/a || true"], ["/bin/true"], [str(self.build / "tests/other")]):
            with self.subTest(command=command):
                findings = self.findings(command)
                self.assertEqual(len(findings), 1)
                self.assertIn("neither a binary this build linked nor Python", findings[0])

    def test_a_test_with_no_command_is_refused(self) -> None:
        self.assertEqual(len(self.findings([])), 1)


class SourceScanTests(unittest.TestCase):
    def scan(self, files: dict) -> list:
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for name, text in files.items():
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text, encoding="utf-8")
            return gate.scan_sources(root)

    def test_clean_sources_are_clean(self) -> None:
        self.assertEqual(self.scan({"src/a.cpp": "int main() { return 0; }\n", "include/a.hpp": "// sanitize\n"}), [])

    def test_each_option_compiled_into_code_is_named_with_its_line(self) -> None:
        for text in (
            'extern "C" const char* __asan_default_options() { return "x"; }',
            'const char* __ubsan_default_options() { return ""; }',
            'const char* __lsan_default_options() { return ""; }',
            "__attribute__((no_sanitize(\"address\"))) void f();",
            "[[gnu::no_sanitize_address]] void f();",
            "void f() { __lsan_ignore_object(p); }",
            "void f() { __asan_unpoison_memory_region(p, 1); }",
        ):
            with self.subTest(text=text):
                findings = self.scan({"src/a.cpp": "int x;\n" + text + "\n"})
                self.assertEqual(len(findings), 1)
                self.assertIn("src/a.cpp:2:", findings[0])

    def test_headers_in_any_folder_are_scanned_and_other_files_are_not(self) -> None:
        self.assertEqual(len(self.scan({"deep/er/x.hpp": "no_sanitize\n"})), 1)
        self.assertEqual(self.scan({"docs/a.md": "no_sanitize\n", "tools/a.py": "no_sanitize\n"}), [])

    def test_the_build_folder_and_git_are_skipped(self) -> None:
        self.assertEqual(self.scan({"build/x.cpp": "no_sanitize\n", ".git/x.cpp": "no_sanitize\n"}), [])
        self.assertEqual(len(self.scan({"src/build/x.cpp": "no_sanitize\n"})), 1)


class CommandLineTests(unittest.TestCase):
    def test_a_bad_command_line_is_a_usage_error(self) -> None:
        for arguments in ([], ["list"], ["other", "dir"], ["list", "dir", "--expected"], ["sanitized", "dir", "--repository"]):
            with self.subTest(arguments=arguments):
                self.assertEqual(gate.main(arguments), 2)

    def test_a_folder_that_is_not_a_build_is_a_tool_error(self) -> None:
        self.assertEqual(gate.main(["list", str(REPOSITORY / "no-such-build-folder")]), 2)


if __name__ == "__main__":
    unittest.main()
