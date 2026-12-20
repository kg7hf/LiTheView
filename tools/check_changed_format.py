# SPDX-FileCopyrightText: 2026 Paul R. Decker
# SPDX-License-Identifier: GPL-3.0-only

"""Fail when a line changed since the merge base with main is not clang-format clean.

Only lines added or modified relative to the merge base are checked, against the repository's own
`.clang-format`. Unchanged lines are never looked at, so files that are not clean today are not
reformatted by this gate. The script requires exactly one clang-format version so that results do not
differ between machines; it refuses to run with any other.

Exit status: 0 clean, 1 a changed line is not clean, 2 the tool or the repository cannot be used.
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

REQUIRED_CLANG_FORMAT_VERSION = "19.1.1"
DEFAULT_BASE = "origin/main"
SOURCE_EXTENSIONS = (".cpp", ".hpp", ".h")
# The library's own sources. Examples carry vendor and board-support code and are not in scope.
DEFAULT_SCOPE = ("include", "src", "tests")

_VERSION_PATTERN = re.compile(r"clang-format version (\d+\.\d+\.\d+)")
_HUNK_PATTERN = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@")

LineRange = tuple[int, int]


class ToolError(Exception):
    """The environment cannot run the check (wrong tool version, missing base, not a repository)."""


def parse_clang_format_version(version_output: str) -> str:
    match = _VERSION_PATTERN.search(version_output)
    if match is None:
        raise ToolError(f"cannot read a clang-format version from: {version_output.strip()!r}")
    return match.group(1)


def require_clang_format_version(executable: str, required: str) -> None:
    try:
        completed = subprocess.run(
            [executable, "--version"], capture_output=True, text=True, check=False
        )
    except OSError as error:
        raise ToolError(f"cannot run {executable!r}: {error}") from error
    found = parse_clang_format_version(completed.stdout + completed.stderr)
    if found != required:
        raise ToolError(
            f"clang-format {required} is required, but {executable!r} is {found}. "
            f"Install the pinned version with: python -m pip install -r tools/requirements-checks.txt"
        )


def run_git(repository: Path, *arguments: str) -> str:
    completed = subprocess.run(
        ["git", "-c", "core.quotepath=off", *arguments],
        cwd=repository,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if completed.returncode != 0:
        raise ToolError(f"git {' '.join(arguments)} failed: {completed.stderr.strip()}")
    return completed.stdout


def resolve_merge_base(repository: Path, base: str) -> str:
    candidates = [base]
    if base == DEFAULT_BASE:
        candidates.append("main")
    for candidate in candidates:
        probe = subprocess.run(
            ["git", "merge-base", candidate, "HEAD"],
            cwd=repository,
            capture_output=True,
            text=True,
            check=False,
        )
        if probe.returncode == 0 and probe.stdout.strip():
            return probe.stdout.strip()
    raise ToolError(
        f"no merge base between HEAD and {base!r}. Fetch it first (in CI use fetch-depth: 0), "
        f"or name another base with --base."
    )


def validate_scope(repository: Path, scope: Sequence[str]) -> None:
    """Every scope entry must be a plain repository-relative directory such as `src` or `include/lithe`."""
    for entry in scope:
        parts = (entry[:-1] if entry.endswith("/") else entry).split("/")
        plain = (
            entry != ""
            and "\\" not in entry
            and not entry.startswith("/")
            and ":" not in entry
            and all(part not in ("", ".", "..") for part in parts)
        )
        if not plain:
            raise ToolError(
                f"scope {entry!r} is not a plain repository-relative directory (use for example src or include/lithe)"
            )
        if not (repository / entry).is_dir():
            raise ToolError(f"scope {entry!r} is not a directory in the repository")


def is_source_file(path: str, scope: Sequence[str]) -> bool:
    if not path.endswith(SOURCE_EXTENSIONS):
        return False
    return any(path == entry or path.startswith(entry.rstrip("/") + "/") for entry in scope)


def parse_changed_ranges(diff_text: str, scope: Sequence[str]) -> dict[str, list[LineRange]]:
    """Added or modified line ranges per new file path, from `git diff -U0` output."""
    ranges: dict[str, list[LineRange]] = {}
    current: str | None = None
    for line in diff_text.splitlines():
        if line.startswith("+++ "):
            target = line[4:]
            if target == "/dev/null":
                current = None
                continue
            if target.startswith('"'):
                raise ToolError(f"cannot read a quoted path from git's diff output: {target}")
            if not target.startswith("b/"):
                raise ToolError(f"unexpected path in git's diff output: {target!r}")
            # git ends the line with a tab when the path contains a space.
            current = target[2:].rstrip("\t")
            if not is_source_file(current, scope):
                current = None
            continue
        if current is None:
            continue
        hunk = _HUNK_PATTERN.match(line)
        if hunk is None:
            continue
        first = int(hunk.group(1))
        count = 1 if hunk.group(2) is None else int(hunk.group(2))
        if count > 0:
            ranges.setdefault(current, []).append((first, first + count - 1))
    return ranges


def count_lines(path: Path) -> int:
    with path.open("rb") as stream:
        return sum(1 for _ in stream)


def collect_changed_ranges(
    repository: Path, merge_base: str, scope: Sequence[str]
) -> dict[str, list[LineRange]]:
    diff_text = run_git(
        repository,
        "diff",
        "-U0",
        "--no-color",
        "--no-ext-diff",
        "--no-textconv",
        "--src-prefix=a/",
        "--dst-prefix=b/",
        "--find-renames",
        "--diff-filter=AMRC",
        merge_base,
        "--",
        *scope,
    )
    ranges = parse_changed_ranges(diff_text, scope)
    untracked = run_git(repository, "ls-files", "--others", "--exclude-standard", "--", *scope)
    for path in untracked.splitlines():
        if is_source_file(path, scope):
            length = count_lines(repository / path)
            if length > 0:
                ranges[path] = [(1, length)]
    return ranges


def check_file(
    repository: Path, executable: str, path: str, ranges: Sequence[LineRange]
) -> str | None:
    """Return clang-format's diagnostics for the changed lines of one file, or None when clean."""
    command = [executable, "--style=file", "--dry-run", "--Werror"]
    command += [f"--lines={first}:{last}" for first, last in ranges]
    command.append(path)
    completed = subprocess.run(
        command,
        cwd=repository,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if completed.returncode == 0:
        return None
    return (completed.stdout + completed.stderr).strip() or "clang-format reported a failure"


def fix_command(path: str, ranges: Sequence[LineRange]) -> str:
    lines = " ".join(f"--lines={first}:{last}" for first, last in ranges)
    return f"clang-format -i {lines} {path}"


def run(arguments: Sequence[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--base", default=DEFAULT_BASE, help="ref to compare with (default: %(default)s)")
    parser.add_argument(
        "--clang-format",
        default=os.environ.get("CLANG_FORMAT", "clang-format"),
        help="clang-format executable (default: $CLANG_FORMAT or clang-format on PATH)",
    )
    parser.add_argument(
        "--required-version",
        default=REQUIRED_CLANG_FORMAT_VERSION,
        help="refuse to run unless clang-format is exactly this version (default: %(default)s)",
    )
    parser.add_argument("--repository", type=Path, default=None, help="repository root (default: from git)")
    parser.add_argument("paths", nargs="*", help=f"directories to check (default: {' '.join(DEFAULT_SCOPE)})")
    options = parser.parse_args(arguments)
    scope = tuple(options.paths) or DEFAULT_SCOPE

    executable = options.clang_format
    if "/" in executable or "\\" in executable:
        # A path is taken relative to where the command was typed, not to the repository.
        executable = str(Path(executable).resolve())
    options.clang_format = executable
    try:
        require_clang_format_version(options.clang_format, options.required_version)
        repository = options.repository
        if repository is None:
            repository = Path(run_git(Path.cwd(), "rev-parse", "--show-toplevel").strip())
        validate_scope(repository, scope)
        merge_base = resolve_merge_base(repository, options.base)
        changed = collect_changed_ranges(repository, merge_base, scope)
        failures: list[tuple[str, Sequence[LineRange], str]] = []
        for path in sorted(changed):
            diagnostics = check_file(repository, options.clang_format, path, changed[path])
            if diagnostics is not None:
                failures.append((path, changed[path], diagnostics))
    except ToolError as error:
        print(f"check_changed_format: {error}", file=sys.stderr)
        return 2

    print(
        f"check_changed_format: clang-format {options.required_version}, merge base "
        f"{merge_base[:12]} ({options.base}), {len(changed)} changed file(s) in {', '.join(scope)}"
    )
    for path, ranges, diagnostics in failures:
        print(f"\nNOT CLEAN: {path}\n{diagnostics}\nfix: {fix_command(path, ranges)}")
    if failures:
        print(f"\ncheck_changed_format: FAILED, {len(failures)} file(s) have changed lines that are not clean")
        return 1
    print("check_changed_format: PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(run(sys.argv[1:]))
