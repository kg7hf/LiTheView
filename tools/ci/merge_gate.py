# SPDX-FileCopyrightText: 2026 Paul R. Decker
# SPDX-License-Identifier: GPL-3.0-only

"""The decision of the "Merge gate" job: every required job must have succeeded.

The workflow passes the `needs` context as JSON in the environment variable NEEDS_JSON and names
every job it requires with --require. The gate passes only when each required job is present and
its result is exactly `success`; a failed, cancelled or skipped job, a job missing from the
context and a job in the context that was not required all fail it. There is no exception for a
manual run: a manual run runs every job.

Usage: NEEDS_JSON='{"job": {"result": "success"}}' python tools/ci/merge_gate.py --require job ...
Exit codes: 0 every job succeeded, 1 the gate fails, 2 a usage or input problem.
"""

from __future__ import annotations

import json
import os
import sys
from typing import Dict, List, Sequence, Tuple


class GateError(Exception):
    """The input is not usable (exit 2)."""


def parse_needs(text: str) -> Dict[str, str]:
    """The result of each job in a `needs` context."""
    try:
        document = json.loads(text)
    except json.JSONDecodeError as error:
        raise GateError(f"NEEDS_JSON is not valid JSON: {error}") from error
    if not isinstance(document, dict):
        raise GateError("NEEDS_JSON must be an object of jobs")
    results: Dict[str, str] = {}
    for job, value in document.items():
        result = value.get("result") if isinstance(value, dict) else None
        if not isinstance(result, str):
            raise GateError(f"NEEDS_JSON: job '{job}' has no 'result'")
        results[job] = result
    return results


def decide(results: Dict[str, str], required: Sequence[str]) -> Tuple[bool, List[str]]:
    """(passed, one line per job saying what it did)."""
    lines: List[str] = []
    passed = True
    for job in required:
        if job not in results:
            lines.append(f"  {job}: MISSING from the needs context")
            passed = False
        elif results[job] != "success":
            lines.append(f"  {job}: {results[job]}")
            passed = False
        else:
            lines.append(f"  {job}: success")
    for job in sorted(set(results) - set(required)):
        lines.append(f"  {job}: {results[job]} (not required by this gate)")
        passed = False
    return passed, lines


def run(argv: Sequence[str], environment: Dict[str, str]) -> int:
    required: List[str] = []
    arguments = list(argv)
    while arguments:
        flag = arguments.pop(0)
        if flag != "--require" or not arguments:
            raise GateError("usage: merge_gate.py --require JOB [--require JOB ...]")
        required.append(arguments.pop(0))
    if not required:
        raise GateError("no job is required: pass --require JOB for every job the gate needs")
    if "NEEDS_JSON" not in environment:
        raise GateError("NEEDS_JSON is not set")
    passed, lines = decide(parse_needs(environment["NEEDS_JSON"]), required)
    print("job results:")
    for line in lines:
        print(line)
    if passed:
        print("Merge gate passed: every job succeeded.")
        return 0
    print("Merge gate FAILED: every job must have succeeded (not failed, skipped, cancelled or missing).")
    return 1


def main(argv: Sequence[str]) -> int:
    try:
        return run(argv, dict(os.environ))
    except GateError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
