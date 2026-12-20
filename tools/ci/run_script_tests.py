# SPDX-FileCopyrightText: 2026 Paul R. Decker
# SPDX-License-Identifier: GPL-3.0-only

"""Run the script tests (tests/scripts) and fail when any test was skipped.

A skipped test is a test that did not run because a tool was missing on the runner. In CI that
is a failure of the runner image, not a pass: the job lists every skipped test and fails.

Usage: python tools/ci/run_script_tests.py [--fail-on-skip] [test folder (default tests/scripts)]
Exit codes: 0 all ran and passed, 1 a test failed or (with --fail-on-skip) was skipped.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from typing import Sequence


def run(argv: Sequence[str]) -> int:
    arguments = list(argv)
    fail_on_skip = "--fail-on-skip" in arguments
    arguments = [argument for argument in arguments if argument != "--fail-on-skip"]
    folder = Path(arguments[0] if arguments else "tests/scripts").resolve()
    suite = unittest.defaultTestLoader.discover(str(folder), top_level_dir=str(folder))
    result = unittest.TextTestRunner(verbosity=1).run(suite)
    if not result.wasSuccessful():
        return 1
    if result.skipped:
        print(f"\n{len(result.skipped)} test(s) were skipped:", file=sys.stderr)
        for test, reason in result.skipped:
            print(f"  {test.id()}: {reason}", file=sys.stderr)
        if fail_on_skip:
            print("FAIL: a skipped test means a tool is missing on this runner (docs/CI.md).", file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(run(sys.argv[1:]))
