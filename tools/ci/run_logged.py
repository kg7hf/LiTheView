# SPDX-FileCopyrightText: 2026 Paul R. Decker
# SPDX-License-Identifier: GPL-3.0-only

"""Run a command with its whole output kept in a log file on the runner, and print little.

CI evidence stays on the runner (project rule: no artifact uploads). This prints one summary
line per command: its name, exit code, time, number of output lines and of warnings. On
success it also prints the last --ok-tail lines (a ctest or unittest summary). On failure it
prints the first --first-errors lines that look like an error (a compiler prints its first error
long before the end), then the last --fail-tail lines: both are bounded.

When the environment variable CI_LOG_DIR names a folder (tools/ci/ci_logs.py sets it, outside the
checkout so that the next job's `git clean` keeps it), the log goes there under the file name of --log.
Output is printed with replacement for characters the console cannot encode (the Windows runner's
console is cp1252), so a character outside it never stops the job.

Usage: python tools/ci/run_logged.py --name NAME --log PATH [--fail-tail N] [--ok-tail N] -- COMMAND...
The exit code is the command's own exit code; 2 for a usage problem, 127 when the command is not found.
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import List, Sequence

WARNING_PATTERN = re.compile(r"\bwarning\b", re.IGNORECASE)
ERROR_PATTERN = re.compile(r"\berror\b|\bFAILED\b|\bfatal\b|\bexception\b|Traceback", re.IGNORECASE)


def parse_arguments(argv: Sequence[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--name", required=True)
    parser.add_argument("--log", required=True)
    parser.add_argument("--fail-tail", type=int, default=60)
    parser.add_argument("--ok-tail", type=int, default=0)
    parser.add_argument("--first-errors", type=int, default=8)
    parser.add_argument("command", nargs=argparse.REMAINDER)
    arguments = parser.parse_args(argv)
    if arguments.command and arguments.command[0] == "--":
        arguments.command = arguments.command[1:]
    if not arguments.command:
        parser.error("no command given after --")
    return arguments


def summary_line(name: str, code: int, seconds: float, lines: List[str]) -> str:
    warnings = sum(1 for line in lines if WARNING_PATTERN.search(line))
    return f"[{name}] exit {code} in {seconds:.1f}s, {len(lines)} output lines, {warnings} warning lines"


def main(argv: Sequence[str]) -> int:
    arguments = parse_arguments(argv)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    log_path = Path(arguments.log)
    if os.environ.get("CI_LOG_DIR"):
        log_path = Path(os.environ["CI_LOG_DIR"]) / log_path.name
    log_path.parent.mkdir(parents=True, exist_ok=True)
    started = time.monotonic()
    try:
        result = subprocess.run(arguments.command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, check=False)
    except FileNotFoundError:
        print(f"[{arguments.name}] cannot start '{arguments.command[0]}': not found on PATH", flush=True)
        return 127
    seconds = time.monotonic() - started
    output = result.stdout.decode("utf-8", errors="replace")
    log_path.write_text(output, encoding="utf-8", newline="\n")
    lines = output.splitlines()
    print(summary_line(arguments.name, result.returncode, seconds, lines), flush=True)
    if result.returncode != 0:
        tail_start = max(0, len(lines) - arguments.fail_tail)
        # Error lines the tail does not show (long compiler notes can push the first error out of it).
        early = [(number, line) for number, line in enumerate(lines[:tail_start], 1) if ERROR_PATTERN.search(line)]
        if early and arguments.first_errors > 0:
            print(f"[{arguments.name}] first {min(arguments.first_errors, len(early))} of {len(early)} error lines before the tail:")
            for number, line in early[: arguments.first_errors]:
                print(f"  {number}: {line[:400]}")
        print(f"[{arguments.name}] last {min(arguments.fail_tail, len(lines))} of {len(lines)} lines (full log on the runner: {log_path}):")
        for line in lines[-arguments.fail_tail :]:
            print(f"  {line}")
    elif arguments.ok_tail > 0:
        for line in lines[-arguments.ok_tail :]:
            print(f"  {line}")
    sys.stdout.flush()
    return result.returncode


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
