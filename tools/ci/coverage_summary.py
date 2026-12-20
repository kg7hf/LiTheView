# SPDX-FileCopyrightText: 2026 Paul R. Decker
# SPDX-License-Identifier: GPL-3.0-only

"""Line coverage of a build made with --coverage, summed per directory. Standard library only.

It runs gcov (JSON output) on every .gcda file under the build directory and prints how many of
the executable lines of each first-party directory ran. A line of a header that several programs
compile counts once, and counts as run when any of them ran it. There is no threshold: the
report never fails because of a number, only because nothing could be measured.

Usage: python tools/ci/coverage_summary.py --build DIR [--root DIR] [--gcov gcov] [--exclude DIR ...]
Exit codes: 0 report printed, 1 nothing measured or gcov failed.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path, PurePosixPath
from typing import Dict, Iterable, Iterator, List, Sequence, Set, Tuple

BATCH = 200  # .gcda files per gcov call, so a command line never gets too long


def documents(text: str) -> Iterator[dict]:
    """Every JSON document in gcov's output: one per input file, concatenated."""
    decoder = json.JSONDecoder()
    position = 0
    while True:
        while position < len(text) and text[position].isspace():
            position += 1
        if position >= len(text):
            return
        document, position = decoder.raw_decode(text, position)
        yield document


def first_party(path: str, working_directory: str, root: Path, excluded: Sequence[str]) -> str:
    """The path of a source file relative to the repository root, or '' when it is not first-party."""
    candidate = Path(path)
    if not candidate.is_absolute():
        candidate = Path(working_directory) / candidate
    try:
        relative = PurePosixPath(candidate.resolve().relative_to(root.resolve()).as_posix())
    except ValueError:
        return ""  # a system or third-party header
    if not relative.parts or relative.parts[0] in excluded:
        return ""
    return str(relative)


def collect(docs: Iterable[dict], root: Path, excluded: Sequence[str]) -> Dict[str, Dict[int, bool]]:
    """For each first-party file, each executable line and whether any program ran it."""
    files: Dict[str, Dict[int, bool]] = {}
    for document in docs:
        working_directory = document.get("current_working_directory", "")
        for entry in document.get("files", []):
            name = first_party(entry.get("file", ""), working_directory, root, excluded)
            if not name:
                continue
            lines = files.setdefault(name, {})
            for line in entry.get("lines", []):
                number = int(line["line_number"])
                lines[number] = lines.get(number, False) or int(line.get("count", 0)) > 0
    return files


def by_directory(files: Dict[str, Dict[int, bool]]) -> List[Tuple[str, int, int]]:
    """(directory, executable lines, lines that ran), sorted by directory."""
    totals: Dict[str, List[int]] = {}
    for name, lines in files.items():
        directory = str(PurePosixPath(name).parent)
        total = totals.setdefault(directory, [0, 0])
        total[0] += len(lines)
        total[1] += sum(1 for ran in lines.values() if ran)
    return [(directory, found, hit) for directory, (found, hit) in sorted(totals.items())]


def percent(hit: int, found: int) -> str:
    return "n/a" if found == 0 else f"{100.0 * hit / found:5.1f}%"


def render(rows: Sequence[Tuple[str, int, int]]) -> str:
    width = max([len("directory")] + [len(row[0]) for row in rows] + [len("TOTAL")])
    out = [f"{'directory':<{width}}  {'lines':>7}  {'run':>7}  {'covered':>8}"]
    for directory, found, hit in rows:
        out.append(f"{directory:<{width}}  {found:>7}  {hit:>7}  {percent(hit, found):>8}")
    found = sum(row[1] for row in rows)
    hit = sum(row[2] for row in rows)
    out.append(f"{'TOTAL':<{width}}  {found:>7}  {hit:>7}  {percent(hit, found):>8}")
    return "\n".join(out)


def run_gcov(gcov: str, build: Path, data_files: Sequence[Path]) -> List[dict]:
    docs: List[dict] = []
    for start in range(0, len(data_files), BATCH):
        batch = [str(path) for path in data_files[start : start + BATCH]]
        result = subprocess.run(
            [gcov, "--json-format", "--stdout", *batch], cwd=build, capture_output=True, text=True, check=False
        )
        if result.returncode != 0:
            raise RuntimeError(f"{gcov} failed with exit code {result.returncode}: {result.stderr.strip()[-400:]}")
        docs.extend(documents(result.stdout))
    return docs


def main(argv: Sequence[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--build", required=True, type=Path, help="the build directory made with --coverage")
    parser.add_argument("--root", type=Path, default=Path.cwd(), help="the repository root (default: the current directory)")
    parser.add_argument("--gcov", default="gcov", help="the gcov of the compiler that built it (default: gcov)")
    parser.add_argument("--exclude", action="append", default=None, help="a top-level directory to leave out (default: build tests)")
    arguments = parser.parse_args(argv)
    excluded = arguments.exclude if arguments.exclude is not None else ["build", "tests"]
    build = arguments.build.resolve()
    data_files = sorted(build.rglob("*.gcda"))
    if not data_files:
        print(f"coverage_summary: no .gcda files under {build}: the tests did not run or the build has no --coverage", file=sys.stderr)
        return 1
    try:
        docs = run_gcov(arguments.gcov, build, data_files)
    except (OSError, RuntimeError, ValueError) as error:
        print(f"coverage_summary: {error}", file=sys.stderr)
        return 1
    rows = by_directory(collect(docs, arguments.root, excluded))
    if not rows:
        print("coverage_summary: gcov reported no first-party source file", file=sys.stderr)
        return 1
    print(f"Line coverage by directory ({len(data_files)} .gcda files; no threshold; left out: {', '.join(excluded)})")
    print(render(rows))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
