# SPDX-FileCopyrightText: 2026 Paul R. Decker
# SPDX-License-Identifier: GPL-3.0-only

"""Complexity gate: no function over the limits unless it is on the named allow-list, and the list shrinks.

Every function in the library sources (`include`, `src`) must have a cyclomatic complexity of at most
15 and a length of at most 80 lines, measured by lizard. The functions that exceed a limit today are
named in `tools/complexity-allowlist.json`, each with its recorded figures. The check fails when

* a listed function got worse (a figure over its limit rose above the recorded figure);
* a function that is not listed exceeds a limit;
* a listed function no longer exists (renamed, moved or deleted) or is now within both limits;
* a listed function improved but still exceeds a limit, and its recorded figure was not lowered.

The list is also compared with the list at the merge base with `main`, so regenerating it cannot hide
a regression: the number of entries may not rise, and the recorded figure of an entry that also exists
at the base may not rise. Entries are therefore removed or lowered. Re-keying an entry after a signature
change or a file move (one entry out, one in) keeps the count and is a permitted list edit; whether
that exchange is honest is for the reviewer to judge, in a pull request of its own. Lizard is pinned:
the script refuses any other version.

Exit status: 0 pass, 1 a violation, 2 the tool or the allow-list cannot be used.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path

REQUIRED_LIZARD_VERSION = "1.24.0"
CCN_LIMIT = 15
LINE_LIMIT = 80
SCOPE = ("include", "src")
SOURCE_EXTENSIONS = (".cpp", ".hpp", ".h")
DEFAULT_ALLOWLIST = "tools/complexity-allowlist.json"
DEFAULT_BASE = "origin/main"


class ToolError(Exception):
    """The environment or the allow-list file cannot be used."""


@dataclass(frozen=True, order=True)
class Measured:
    """One function as lizard measured it. `occurrence` tells apart equal names in one file."""

    file: str
    function: str
    occurrence: int
    ccn: int
    lines: int

    @property
    def key(self) -> tuple[str, str, int]:
        return (self.file, self.function, self.occurrence)

    def exceeds(self) -> bool:
        return self.ccn > CCN_LIMIT or self.lines > LINE_LIMIT


def describe(key: tuple[str, str, int]) -> str:
    file, function, occurrence = key
    suffix = f" (occurrence {occurrence})" if occurrence > 1 else ""
    return f"{file}: {function}{suffix}"


def require_lizard_version(required: str):
    try:
        import lizard
    except ImportError as error:
        raise ToolError(
            "lizard is not installed. Install the pinned version with: "
            "python -m pip install -r tools/requirements-checks.txt"
        ) from error
    if lizard.version != required:
        raise ToolError(
            f"lizard {required} is required, but {lizard.version} is installed. "
            f"Install the pinned version with: python -m pip install -r tools/requirements-checks.txt"
        )
    return lizard


def source_files(root: Path, scope: Sequence[str]) -> list[str]:
    found: list[str] = []
    for entry in scope:
        for directory, directories, names in os.walk(root / entry):
            directories.sort()
            for name in sorted(names):
                if name.endswith(SOURCE_EXTENSIONS):
                    relative = (Path(directory) / name).relative_to(root)
                    found.append(relative.as_posix())
    return sorted(found)


def measure(root: Path, scope: Sequence[str], lizard_module) -> tuple[list[Measured], int]:
    """Every function in scope, with an occurrence number so equal names stay distinct."""
    functions = []
    count = 0
    for relative in source_files(root, scope):
        info = lizard_module.analyze_files([str(root / relative)])
        for file_info in info:
            ordered = sorted(file_info.function_list, key=lambda item: item.start_line)
            seen: Counter[str] = Counter()
            for function in ordered:
                name = re.sub(r"\s+", " ", function.long_name).strip()
                seen[name] += 1
                functions.append(
                    Measured(
                        file=relative,
                        function=name,
                        occurrence=seen[name],
                        ccn=function.cyclomatic_complexity,
                        lines=function.length,
                    )
                )
                count += 1
    return functions, count


ListEntries = dict[tuple[str, str, int], tuple[int, int]]


def load_allowlist(path: Path) -> ListEntries:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as error:
        raise ToolError(f"cannot read the allow-list {path}: {error}") from error
    return parse_allowlist(text, str(path))


def is_integer(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def parse_allowlist(text: str, origin: str) -> ListEntries:
    try:
        document = json.loads(text)
    except json.JSONDecodeError as error:
        raise ToolError(f"cannot read the allow-list {origin}: {error}") from error
    if not isinstance(document, dict):
        raise ToolError(f"allow-list {origin} is not a JSON object")
    expected = {
        "lizard_version": REQUIRED_LIZARD_VERSION,
        "ccn_limit": CCN_LIMIT,
        "line_limit": LINE_LIMIT,
        "scope": list(SCOPE),
    }
    for field, value in expected.items():
        if document.get(field) != value:
            raise ToolError(
                f"allow-list {field} is {document.get(field)!r}; this script measures {value!r}. "
                f"The allow-list does not set the limits."
            )
    listed = document.get("functions", [])
    if not isinstance(listed, list):
        raise ToolError(f"allow-list {origin}: functions is not a list")
    entries: ListEntries = {}
    for position, entry in enumerate(listed, start=1):
        valid = (
            isinstance(entry, dict)
            and isinstance(entry.get("file"), str)
            and isinstance(entry.get("function"), str)
            and is_integer(entry.get("occurrence", 1))
            and entry.get("occurrence", 1) >= 1
            and is_integer(entry.get("ccn"))
            and is_integer(entry.get("lines"))
        )
        if not valid:
            raise ToolError(
                f"allow-list {origin}: entry {position} needs a file, a function, integer ccn and "
                f"lines, and optionally an occurrence of 1 or more"
            )
        key = (entry["file"], entry["function"], entry.get("occurrence", 1))
        if key in entries:
            raise ToolError(f"allow-list {origin} names {describe(key)} twice")
        entries[key] = (entry["ccn"], entry["lines"])
    return entries


def resolve_merge_base(root: Path, base: str) -> str:
    candidates = [base] + (["main"] if base == DEFAULT_BASE else [])
    for candidate in candidates:
        probe = subprocess.run(
            ["git", "merge-base", candidate, "HEAD"],
            cwd=root,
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


def load_base_allowlist(root: Path, merge_base: str, relative: str) -> ListEntries | None:
    """The list as committed at the merge base, or None when the base has no list yet."""
    present = subprocess.run(
        ["git", "ls-tree", "--name-only", merge_base, "--", relative],
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
    )
    if present.returncode != 0:
        raise ToolError(f"git ls-tree failed at the merge base: {present.stderr.strip()}")
    if not present.stdout.strip():
        return None
    shown = subprocess.run(
        ["git", "show", f"{merge_base}:{relative}"],
        cwd=root,
        capture_output=True,
        check=False,
    )
    if shown.returncode != 0:
        raise ToolError(f"cannot read {relative} at the merge base: {shown.stderr.decode(errors='replace').strip()}")
    return parse_allowlist(shown.stdout.decode("utf-8"), f"{relative} at {merge_base[:12]}")


def compare_with_base(base: ListEntries, head: ListEntries) -> list[str]:
    """Violations when the list grew or an entry's figure rose against the list at the merge base."""
    problems: list[str] = []
    if len(head) > len(base):
        problems.append(
            f"LIST GREW: {len(head)} entries against {len(base)} at the merge base; the list may only "
            f"shrink (exchanging one entry for another, after a signature change or a move, keeps the count)"
        )
    for key, (ccn, lines) in sorted(head.items()):
        recorded = base.get(key)
        if recorded is not None and (ccn > recorded[0] or lines > recorded[1]):
            problems.append(
                f"RAISED: {describe(key)} is recorded as CCN {ccn} and {lines} lines, "
                f"at the merge base CCN {recorded[0]} and {recorded[1]} lines"
            )
    return problems


def compare(
    allowlist: dict[tuple[str, str, int], tuple[int, int]], measured: Iterable[Measured]
) -> list[str]:
    """Violations, one message each; empty when the code and the list agree."""
    problems: list[str] = []
    current = {item.key: item for item in measured}
    for item in sorted(current.values()):
        if item.exceeds() and item.key not in allowlist:
            problems.append(
                f"NEW over limit: {describe(item.key)} has CCN {item.ccn} and {item.lines} lines "
                f"(limits {CCN_LIMIT} and {LINE_LIMIT}); split it. If it is a listed function whose signature "
                f"or file changed, re-key its entry in the list instead (a reviewed list edit)"
            )
    for key, (recorded_ccn, recorded_lines) in sorted(allowlist.items()):
        item = current.get(key)
        if item is None:
            problems.append(
                f"GONE: {describe(key)} is on the list but no longer exists under that name; "
                f"remove its entry (in a reviewed pull request of its own)"
            )
            continue
        if not item.exceeds():
            problems.append(
                f"WITHIN LIMITS: {describe(key)} now has CCN {item.ccn} and {item.lines} lines; "
                f"remove its entry from the list"
            )
            continue
        # A figure may rise only while it is still within its limit; one over its limit may not
        # pass the recorded figure.
        ceiling_ccn = max(recorded_ccn, CCN_LIMIT)
        ceiling_lines = max(recorded_lines, LINE_LIMIT)
        if item.ccn > ceiling_ccn or item.lines > ceiling_lines:
            problems.append(
                f"WORSE: {describe(key)} is now CCN {item.ccn} and {item.lines} lines, "
                f"recorded CCN {recorded_ccn} and {recorded_lines} lines"
            )
        elif (item.ccn < recorded_ccn and recorded_ccn > CCN_LIMIT) or (
            item.lines < recorded_lines and recorded_lines > LINE_LIMIT
        ):
            problems.append(
                f"IMPROVED: {describe(key)} is now CCN {item.ccn} and {item.lines} lines, "
                f"recorded CCN {recorded_ccn} and {recorded_lines} lines; lower the entry"
            )
    return problems


def render_allowlist(measured: Iterable[Measured]) -> str:
    """The allow-list file for the functions over a limit, one entry per line, stable order."""
    over = sorted(item for item in measured if item.exceeds())
    lines = [
        "{",
        f'  "lizard_version": "{REQUIRED_LIZARD_VERSION}",',
        f'  "ccn_limit": {CCN_LIMIT},',
        f'  "line_limit": {LINE_LIMIT},',
        f'  "scope": {json.dumps(list(SCOPE))},',
        '  "functions": [',
    ]
    for index, item in enumerate(over):
        fields = [f'"file": {json.dumps(item.file)}', f'"function": {json.dumps(item.function)}']
        if item.occurrence > 1:
            fields.append(f'"occurrence": {item.occurrence}')
        fields += [f'"ccn": {item.ccn}', f'"lines": {item.lines}']
        comma = "," if index + 1 < len(over) else ""
        lines.append("    {" + ", ".join(fields) + "}" + comma)
    lines += ["  ]", "}"]
    return "\n".join(lines) + "\n"


def run(arguments: Sequence[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--repository", type=Path, default=Path(__file__).resolve().parent.parent)
    parser.add_argument("--allowlist", type=Path, default=None, help=f"default: {DEFAULT_ALLOWLIST}")
    parser.add_argument(
        "--base",
        default=DEFAULT_BASE,
        help="ref whose merge base holds the list to compare with (default: %(default)s, then main)",
    )
    parser.add_argument(
        "--measure",
        action="store_true",
        help="print an allow-list for the code as it is now and exit; for review, never run by CI",
    )
    options = parser.parse_args(arguments)
    root = options.repository
    allowlist_path = options.allowlist or root / DEFAULT_ALLOWLIST

    try:
        lizard_module = require_lizard_version(REQUIRED_LIZARD_VERSION)
        measured, total = measure(root, SCOPE, lizard_module)
        if options.measure:
            sys.stdout.buffer.write(render_allowlist(measured).encode("utf-8"))
            return 0
        listed = load_allowlist(allowlist_path)
        problems = compare(listed, measured)
        merge_base = resolve_merge_base(root, options.base)
        base_listed = load_base_allowlist(root, merge_base, DEFAULT_ALLOWLIST)
        if base_listed is None:
            base_note = f"no list at the merge base {merge_base[:12]}, so there is nothing to compare it with"
        else:
            base_note = f"list compared with the one at the merge base {merge_base[:12]} ({len(base_listed)} entries)"
            problems += compare_with_base(base_listed, listed)
    except ToolError as error:
        print(f"check_complexity: {error}", file=sys.stderr)
        return 2

    over = sum(1 for item in measured if item.exceeds())
    print(
        f"check_complexity: lizard {REQUIRED_LIZARD_VERSION}, {total} functions in {', '.join(SCOPE)}, "
        f"{over} over a limit (CCN over {CCN_LIMIT} or more than {LINE_LIMIT} lines)"
    )
    print(f"check_complexity: {base_note}")
    for problem in problems:
        print(problem)
    if problems:
        print(f"check_complexity: FAILED, {len(problems)} problem(s)")
        return 1
    print("check_complexity: PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(run(sys.argv[1:]))
