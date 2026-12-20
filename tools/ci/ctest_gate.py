# SPDX-FileCopyrightText: 2026 Paul R. Decker
# SPDX-License-Identifier: GPL-3.0-only

"""Hold the Linux ctest run to one exact list, and the memory-error build to its exact flags.

`host-linux` and `memory-errors` both run the Linux ctest graph. They must run the same tests, so
both check the registered tests against `tools/ci/linux-ctest-tests.txt` before they run them: a test
that is registered and not listed, or listed and not registered, fails. Adding or removing a test
means editing that file in the same change.

A test must also be one a sanitizer report can fail: no WILL_FAIL, no PASS_REGULAR_EXPRESSION (a
report that matches would pass), no SKIP_REGULAR_EXPRESSION or SKIP_RETURN_CODE, no DISABLED, and no
test-level ASAN_OPTIONS, UBSAN_OPTIONS or LSAN_OPTIONS.

`sanitized` adds what the memory-error job relies on, so it cannot pass on an uninstrumented build or
with a sanitizer switched off:
- CMakeCache.txt holds the sanitizer flags;
- every translation unit in compile_commands.json and every executable or library link in build.ninja
  carries exactly those flags, so a target-level option cannot add, remove or replace one;
- no test sets ENVIRONMENT or ENVIRONMENT_MODIFICATION of a *SAN_OPTIONS variable, and each test runs a
  binary the build linked, or a known Python script, not a wrapper that could ignore the exit status;
- the environment sets no sanitizer options (no suppression is read);
- no first-party source defines `__asan_default_options` and its relatives, uses `no_sanitize`, or calls a
  leak or poison switch (options compiled into code are invisible to the checks above).

Usage:
  python tools/ci/ctest_gate.py list BUILD_DIR [--expected FILE]
  python tools/ci/ctest_gate.py sanitized BUILD_DIR [--expected FILE] [--repository DIR]
Exit codes: 0 clean, 1 findings, 2 tool problem (ctest cannot be run, a file cannot be read).
"""

from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path
from typing import Dict, List, Mapping, NamedTuple, Sequence, Set, Tuple

DEFAULT_EXPECTED = "tools/ci/linux-ctest-tests.txt"
SANITIZER_FLAGS = "-fsanitize=address,undefined -fno-sanitize=vptr -fno-sanitize-recover=all -fno-omit-frame-pointer"
CACHE_VARIABLES = ("CMAKE_C_FLAGS", "CMAKE_CXX_FLAGS", "CMAKE_EXE_LINKER_FLAGS", "CMAKE_SHARED_LINKER_FLAGS")
SANITIZER_FLAG_TOKENS = tuple(SANITIZER_FLAGS.split())
# Every sanitizer option, on any command line, is one of the four above or it is refused.
SANITIZER_FLAG_PREFIXES = ("-fsanitize", "-fno-sanitize")
# ASAN_OPTIONS, UBSAN_OPTIONS, LSAN_OPTIONS, MSAN_OPTIONS, TSAN_OPTIONS and any other *SAN_OPTIONS.
SANITIZER_OPTIONS_PATTERN = re.compile(r"^[A-Za-z]*SAN_OPTIONS$")
ENVIRONMENT_PROPERTIES = ("ENVIRONMENT", "ENVIRONMENT_MODIFICATION")
LINK_RULE_PATTERN = re.compile(r"^(?:C|CXX)_(?:EXECUTABLE|SHARED_LIBRARY|MODULE_LIBRARY)_LINKER")
EXECUTABLE_RULE_PATTERN = re.compile(r"^(?:C|CXX)_EXECUTABLE_LINKER")
PYTHON_PATTERN = re.compile(r"^python[0-9.]*(?:\.exe)?$")
# The Python scripts a test may run (relative to the repository), besides `-m unittest`.
PYTHON_TEST_SCRIPTS = ("tools/check_casts.py", "tools/golden_frames.py")
SOURCE_SUFFIXES = (".c", ".cc", ".cpp", ".cxx", ".h", ".hh", ".hpp", ".hxx", ".inl", ".ipp")
SOURCE_PATTERN = re.compile(
    r"__(?:asan|ubsan|lsan|msan|tsan)_default_options"
    r"|no_sanitize"
    r"|__lsan_(?:disable|ignore_object|register_root_region)"
    r"|__asan_unpoison_memory_region|ASAN_UNPOISON_MEMORY_REGION"
)
BLIND_PROPERTIES = (
    "WILL_FAIL",
    "PASS_REGULAR_EXPRESSION",
    "SKIP_REGULAR_EXPRESSION",
    "SKIP_RETURN_CODE",
    "DISABLED",
)


class ToolError(Exception):
    """ctest cannot be run or a file cannot be read (exit 2)."""


class Test(NamedTuple):
    name: str
    properties: Dict[str, object]
    command: List[str]



def read_expected(text: str) -> List[str]:
    return [line.strip() for line in text.splitlines() if line.strip() and not line.lstrip().startswith("#")]


def parse_tests(document: str) -> List[Test]:
    """The registered tests and their properties from `ctest --show-only=json-v1`."""
    try:
        data = json.loads(document)
        tests = data["tests"]
        return [
            Test(
                str(test["name"]),
                {str(item["name"]): item["value"] for item in test.get("properties", [])},
                [str(part) for part in test.get("command", [])],
            )
            for test in tests
        ]
    except (ValueError, KeyError, TypeError) as error:
        raise ToolError(f"cannot read the ctest test list: {error}") from error


def check_list(tests: Sequence[Test], expected: Sequence[str]) -> List[str]:
    findings: List[str] = []
    names = [test.name for test in tests]
    for name in sorted(set(names) - set(expected)):
        findings.append(f"test '{name}' is registered but not in the expected list; add it to {DEFAULT_EXPECTED}")
    for name in sorted(set(expected) - set(names)):
        findings.append(f"test '{name}' is in the expected list but not registered; remove it from {DEFAULT_EXPECTED} or fix its registration")
    for name in sorted({name for name in names if names.count(name) > 1}):
        findings.append(f"test '{name}' is registered more than once")
    for name in sorted({name for name in expected if list(expected).count(name) > 1}):
        findings.append(f"test '{name}' is listed more than once in {DEFAULT_EXPECTED}")
    return findings


def check_properties(tests: Sequence[Test]) -> List[str]:
    """A property that could hide a failure, or set sanitizer options for one test."""
    findings: List[str] = []
    for name, properties, _ in tests:
        for blind in BLIND_PROPERTIES:
            if blind in properties:
                findings.append(f"test '{name}' sets {blind}: a sanitizer report could not fail it")
        for property_name in ENVIRONMENT_PROPERTIES:
            environment = properties.get(property_name, [])
            values = environment if isinstance(environment, list) else [environment]
            for value in values:
                variable = str(value).split("=", 1)[0]
                if SANITIZER_OPTIONS_PATTERN.match(variable):
                    findings.append(f"test '{name}' sets {variable} in {property_name}: sanitizer options are not allowed")
    return findings


def check_flag_tokens(tokens: Sequence[str], where: str) -> List[str]:
    """`where` carries exactly the sanitizer flags: all present, no other sanitizer option, none repeated."""
    findings = [f"{where}: missing {flag}" for flag in SANITIZER_FLAG_TOKENS if flag not in tokens]
    for token in tokens:
        if token.startswith(SANITIZER_FLAG_PREFIXES) and token not in SANITIZER_FLAG_TOKENS:
            findings.append(f"{where}: sanitizer option '{token}' is not one of the memory-error job's flags")
    for flag in SANITIZER_FLAG_TOKENS:
        if tokens.count(flag) > 1:
            findings.append(f"{where}: {flag} is given more than once")
    return findings


def check_compile_commands(text: str) -> List[str]:
    """Every translation unit is compiled with the sanitizer flags and no other sanitizer option."""
    try:
        entries = json.loads(text)
        if not isinstance(entries, list):
            raise TypeError("not a list")
    except (ValueError, TypeError) as error:
        raise ToolError(f"cannot read compile_commands.json: {error}") from error
    if not entries:
        return ["compile_commands.json lists no translation unit: the build was not instrumented"]
    findings: List[str] = []
    for entry in entries:
        try:
            tokens = [str(part) for part in entry["arguments"]] if "arguments" in entry else shlex.split(str(entry["command"]))
            where = f"compile command of {entry['file']}"
        except (KeyError, TypeError, ValueError) as error:
            raise ToolError(f"cannot read an entry of compile_commands.json: {error}") from error
        findings.extend(check_flag_tokens(tokens, where))
    return findings


class NinjaBuild(NamedTuple):
    outputs: List[str]
    rule: str
    variables: Dict[str, str]


def parse_ninja(text: str) -> List[NinjaBuild]:
    """The build statements of a build.ninja with their indented variables (no other syntax is read)."""
    lines = re.sub(r"\$\r?\n\s*", "", text).splitlines()
    builds: List[NinjaBuild] = []
    for line in lines:
        if line.startswith("build "):
            separator = re.search(r"(?<!\$): ", line)
            if separator is None:
                continue
            rule = line[separator.end() :].split(" ", 1)[0]
            outputs = line[len("build ") : separator.start()].split(" | ", 1)[0].split()
            builds.append(NinjaBuild([output.replace("$:", ":").replace("$ ", " ") for output in outputs], rule, {}))
        elif line.startswith(" ") and builds and "=" in line:
            key, value = line.strip().split("=", 1)
            builds[-1].variables[key.strip()] = value.strip()
    return builds


def check_links(builds: Sequence[NinjaBuild]) -> List[str]:
    """Every executable and library link carries the sanitizer flags too (target link options included)."""
    linked = [build for build in builds if LINK_RULE_PATTERN.match(build.rule)]
    if not linked:
        return ["build.ninja holds no executable or library link: the build was not read"]
    findings: List[str] = []
    for build in linked:
        findings.extend(check_flag_tokens(shlex.split(build.variables.get("LINK_FLAGS", "")), f"link of {build.outputs[0]}"))
    return findings


def linked_executables(builds: Sequence[NinjaBuild], build_directory: Path) -> Set[Path]:
    return {
        (build_directory / output).resolve()
        for build in builds
        if EXECUTABLE_RULE_PATTERN.match(build.rule)
        for output in build.outputs
    }


def check_test_commands(tests: Sequence[Test], executables: Set[Path], repository: Path) -> List[str]:
    """Each test runs a binary this build linked, or a known Python script: no wrapper that eats the exit status."""
    scripts = {(repository / script).resolve() for script in PYTHON_TEST_SCRIPTS}
    findings: List[str] = []
    for name, _, command in tests:
        if not command:
            findings.append(f"test '{name}' has no command")
        elif Path(command[0]).resolve() in executables:
            continue
        elif PYTHON_PATTERN.match(Path(command[0]).name):
            if command[1:3] != ["-m", "unittest"] and not (len(command) > 1 and Path(command[1]).resolve() in scripts):
                findings.append(f"test '{name}' runs Python with '{' '.join(command[1:3])}': not `-m unittest` or one of {', '.join(PYTHON_TEST_SCRIPTS)}")
        else:
            findings.append(f"test '{name}' runs '{command[0]}', which is neither a binary this build linked nor Python")
    return findings


def scan_sources(root: Path) -> List[str]:
    """Sanitizer options and switches compiled into first-party code, which no flag check can see."""
    findings: List[str] = []
    for directory, subdirectories, files in os.walk(root):
        subdirectories[:] = [
            name for name in subdirectories if name != ".git" and not (Path(directory) == root and name == "build")
        ]
        for file_name in sorted(files):
            if not file_name.endswith(SOURCE_SUFFIXES):
                continue
            path = Path(directory) / file_name
            try:
                lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
            except OSError as error:
                raise ToolError(f"cannot read {path}: {error}") from error
            for number, line in enumerate(lines, 1):
                match = SOURCE_PATTERN.search(line)
                if match:
                    findings.append(f"{path.relative_to(root).as_posix()}:{number}: '{match.group(0)}' compiled into first-party code")
    return findings


def cache_values(text: str) -> Dict[str, str]:
    values: Dict[str, str] = {}
    for line in text.splitlines():
        if line.startswith(("//", "#")) or "=" not in line or ":" not in line.split("=", 1)[0]:
            continue
        key, value = line.split("=", 1)
        values[key.split(":", 1)[0]] = value
    return values


def check_cache(text: str) -> List[str]:
    values = cache_values(text)
    return [
        f"{variable} is '{values.get(variable, '')}' in CMakeCache.txt, must be exactly '{SANITIZER_FLAGS}'"
        for variable in CACHE_VARIABLES
        if values.get(variable, "").strip() != SANITIZER_FLAGS
    ]


def check_environment(environment: Mapping[str, str]) -> List[str]:
    return [
        f"{variable} is set in the environment: the memory-error job runs with no sanitizer options and no suppressions"
        for variable in sorted(environment)
        if SANITIZER_OPTIONS_PATTERN.match(variable)
    ]


def registered_tests(build_directory: Path) -> List[Test]:
    try:
        result = subprocess.run(
            ["ctest", "--test-dir", str(build_directory), "--show-only=json-v1"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
    except OSError as error:
        raise ToolError(f"cannot run ctest: {error}") from error
    if result.returncode != 0:
        raise ToolError(f"ctest --show-only failed in {build_directory}: {result.stderr.strip() or result.stdout.strip()}")
    return parse_tests(result.stdout)


def read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except OSError as error:
        raise ToolError(f"cannot read {path}: {error}") from error


def run(mode: str, build_directory: Path, expected_path: Path, repository: Path) -> int:
    tests = registered_tests(build_directory)
    findings = check_list(tests, read_expected(read_text(expected_path)))
    findings.extend(check_properties(tests))
    if mode == "sanitized":
        findings.extend(check_cache(read_text(build_directory / "CMakeCache.txt")))
        findings.extend(check_environment(os.environ))
        findings.extend(check_compile_commands(read_text(build_directory / "compile_commands.json")))
        builds = parse_ninja(read_text(build_directory / "build.ninja"))
        findings.extend(check_links(builds))
        findings.extend(check_test_commands(tests, linked_executables(builds, build_directory), repository))
        findings.extend(scan_sources(repository))
    for finding in findings:
        print(f"FAIL: {finding}")
    if findings:
        return 1
    print(
        f"ctest gate ({mode}): {len(tests)} tests, exactly the expected list"
        + ("; every compile and link carries the sanitizer flags, no sanitizer options anywhere" if mode == "sanitized" else "")
    )
    return 0


def main(argv: Sequence[str]) -> int:
    arguments = list(argv)
    usage = "usage: ctest_gate.py <list|sanitized> BUILD_DIR [--expected FILE] [--repository DIR]"
    options = {"--expected": DEFAULT_EXPECTED, "--repository": "."}
    for option in options:
        if option in arguments:
            index = arguments.index(option)
            if index + 1 >= len(arguments):
                print(usage, file=sys.stderr)
                return 2
            options[option] = arguments[index + 1]
            del arguments[index : index + 2]
    if len(arguments) != 2 or arguments[0] not in ("list", "sanitized"):
        print(usage, file=sys.stderr)
        return 2
    try:
        return run(arguments[0], Path(arguments[1]), Path(options["--expected"]), Path(options["--repository"]))
    except ToolError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
