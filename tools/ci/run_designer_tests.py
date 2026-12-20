# SPDX-FileCopyrightText: 2026 Paul R. Decker
# SPDX-License-Identifier: GPL-3.0-only

"""Run the designer's managed tests (Core, App, Service) and hold each to an exact count.

The three test programs live under tools/designer/tests. Core and App print one `PASS name` or
`FAIL name: reason` line per test and end with `RESULT passed/total passed`; Service prints
`PASS: N service checks` when every check held and exits 1 with the exception otherwise. This script runs
them against an already built solution (`dotnet build tools/designer/LitheView.Designer.sln -c Release`)
and the native preview worker, and fails the job when, for any of the three:

* the program exited with anything but 0, or a test printed `FAIL` (each named, with its reason);
* the count line is missing or appears twice;
* fewer tests ran than expected: a test that vanished, a build that dropped one, or a native check the
  program skipped because it found no worker. A lower count is a failure, never a pass with a note;
* more tests ran than expected: the counts below are exact, so whoever adds a test updates them in the
  same change (the same rule as the other exact lists in this repository).

Windows only, on purpose: App.Tests is a `net10.0-windows` program, and the image and animation
converters that Core and App test are Windows PowerShell scripts that load System.Drawing. docs/CI.md has the
reason in full. A test is never retried and never skipped here.

Usage: python tools/ci/run_designer_tests.py [--root REPO] [--worker PATH] [--configuration Release]
Exit codes: 0 every program passed with its exact count, 1 a finding, 2 a usage problem or a missing tool.
"""

from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional, Sequence

DEFAULT_WORKER = Path("build") / "windows-mingw-debug" / "litheview_designer_preview_worker.exe"
SUITE_TIMEOUT_SECONDS = 25 * 60

RESULT_LINE = re.compile(r"^RESULT (\d+)/(\d+) passed\s*$", re.MULTILINE)
SERVICE_LINE = re.compile(r"^PASS: (\d+) service checks\.", re.MULTILINE)
PASS_LINE = re.compile(r"^PASS (?!:)", re.MULTILINE)
FAIL_LINE = re.compile(r"^FAIL (.+)$", re.MULTILINE)


@dataclass(frozen=True)
class Suite:
    """One test program: where it is, what it prints, and exactly how many tests it must run."""

    name: str
    project: str
    kind: str  # "result": a RESULT line per run and a PASS or FAIL line per test; "service": one PASS line
    expected: int
    takes_worker: bool = False


# Measured at LiTheView-full e4c2b6a (Windows, 2026-12-18): Core 102/102, App 18/18, Service 992 checks;
# Core is 104 since the two cancellation tests that make the gate-wait race deterministic, and 108 since the
# window-target tests (catalogue entries, manifest identity, a namespaced project, the default face and 256 views);
# Service is 1004 since the window-target checks, and 1116 since a panel fills to the raised child limit of 128.
SUITES = (
    Suite("Core", "tests/LitheView.Designer.Core.Tests", "result", 108),
    Suite("App", "tests/LitheView.Designer.App.Tests", "result", 18),
    Suite("Service", "tests/LitheView.Designer.Service.Tests", "service", 1116, takes_worker=True),
)


def check_output(suite: Suite, text: str, exit_code: int) -> List[str]:
    """The findings for one program's output and exit code; an empty list means it passed exactly."""
    findings: List[str] = []
    if exit_code != 0:
        findings.append(f"{suite.name}: exited with code {exit_code}")
    for failure in FAIL_LINE.findall(text):
        findings.append(f"{suite.name}: FAIL {failure.strip()}")
    if suite.kind == "service":
        counts = SERVICE_LINE.findall(text)
        if len(counts) != 1:
            findings.append(f"{suite.name}: expected one 'PASS: N service checks' line, found {len(counts)}")
            return findings
        ran = int(counts[0])
        if ran != suite.expected:
            findings.append(f"{suite.name}: ran {ran} service checks, expected exactly {suite.expected}{_update_hint()}")
        return findings
    results = RESULT_LINE.findall(text)
    if len(results) != 1:
        findings.append(f"{suite.name}: expected one 'RESULT passed/total passed' line, found {len(results)}")
        return findings
    passed, total = int(results[0][0]), int(results[0][1])
    if passed != total:
        findings.append(f"{suite.name}: {passed} of {total} tests passed")
    if total != suite.expected:
        findings.append(f"{suite.name}: ran {total} tests, expected exactly {suite.expected}{_update_hint()}")
    if len(PASS_LINE.findall(text)) != passed:
        findings.append(f"{suite.name}: the RESULT line says {passed} passed but {len(PASS_LINE.findall(text))} PASS lines were printed")
    return findings


def _update_hint() -> str:
    return " (a lower count is a failure; when a test is added or removed, update SUITES in tools/ci/run_designer_tests.py in the same change)"


def command_for(suite: Suite, dotnet: str, configuration: str, root: Path, worker: Path) -> List[str]:
    command = [dotnet, "run", "--project", suite.project, "-c", configuration, "--no-build"]
    if suite.takes_worker:
        command += ["--", str(root), str(worker)]
    return command


def run_suite(suite: Suite, dotnet: str, configuration: str, root: Path, worker: Path) -> Optional[tuple]:
    """Run one program; return (output, exit code), or None when it timed out."""
    try:
        completed = subprocess.run(
            command_for(suite, dotnet, configuration, root, worker),
            cwd=root / "tools" / "designer",
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            errors="replace",
            timeout=SUITE_TIMEOUT_SECONDS,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return None
    return completed.stdout, completed.returncode


def main(argv: Sequence[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--root", default=str(Path(__file__).resolve().parents[2]))
    parser.add_argument("--worker", default=None, help="the native preview worker (default: the windows-mingw-debug build)")
    parser.add_argument("--configuration", default="Release")
    arguments = parser.parse_args(argv)
    root = Path(arguments.root).resolve()
    worker = Path(arguments.worker).resolve() if arguments.worker else root / DEFAULT_WORKER
    dotnet = shutil.which("dotnet")
    if dotnet is None:
        print("error: dotnet is not on PATH on this runner", file=sys.stderr)
        return 2
    if not worker.is_file():
        print(f"error: the native preview worker is not built: {worker}", file=sys.stderr)
        return 2

    findings: List[str] = []
    summary: List[str] = []
    for suite in SUITES:
        print(f"===== {suite.name} tests ({suite.project})", flush=True)
        outcome = run_suite(suite, dotnet, arguments.configuration, root, worker)
        if outcome is None:
            findings.append(f"{suite.name}: no result after {SUITE_TIMEOUT_SECONDS // 60} minutes")
            summary.append(f"{suite.name}: TIMED OUT")
            continue
        text, exit_code = outcome
        print(text, end="" if text.endswith("\n") else "\n")
        own = check_output(suite, text, exit_code)
        findings.extend(own)
        result = RESULT_LINE.findall(text)
        service = SERVICE_LINE.findall(text)
        ran = service[0] if service else (f"{result[0][0]}/{result[0][1]}" if result else "no count line")
        summary.append(f"{suite.name}: {ran} (expected {suite.expected}) {'ok' if not own else 'FAILED'}")

    print("===== designer tests summary")
    for line in summary:
        print(f"  {line}")
    for finding in findings:
        print(f"FAIL: {finding}")
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
