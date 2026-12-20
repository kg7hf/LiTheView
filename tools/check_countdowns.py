# SPDX-FileCopyrightText: 2026 Paul R. Decker
# SPDX-License-Identifier: GPL-3.0-only

"""L10 count-down check: counters that may only fall.

Each counter below names its exact pattern and the directories it counts in.
The ceilings are stored in tools/countdown-ceilings.json. The check fails when

* a measured value is above its ceiling (the count rose),
* a measured value is below its ceiling (the count fell and the ceiling was not
  lowered in the same change; lower it so the gain cannot be spent later),
* the ceilings file raises a ceiling or drops a counter, compared with the same file at the
  merge base (git merge-base of --base and HEAD), unless that counter's definition changed in
  this change: patterns get corrected, and then that counter's ceiling may be raised. The
  ceilings file records a fingerprint of each counter's definition (its directories, extensions
  and the code that finds its sites and measures it, comments and layout aside), written by
  ``--measure``. The fingerprint in the file must equal the script's, otherwise the check
  fails and names the fix; a ceiling may be raised, dropped, renamed or retired only when that
  counter's fingerprint differs from the one in the merge base's file (or the counter no longer
  exists). Such a run prints a REVIEWER line per change and ends with a line that says what
  needs review instead of the plain OK line (exit code 0).
* Nothing else gets the plain OK line either when review is needed: a counter whose
  fingerprint differs from the merge base's file (a narrowed pattern with an unchanged
  ceiling), or this script differing from the merge base's copy (a filter added outside the
  fingerprinted code), is named in a REVIEWER line and the last line says review is needed.
  A counter that is new in this change is reported, allowed once and counted as needing
  review. A merge base without the file (the change that adds it) is reported the same way.

Only the files git knows (tracked, or untracked and not ignored) are counted, so
files inside initialised submodules and ignored build output never count. A
scan directory that does not exist is an error. The script only reads: it never
writes the ceilings file. ``--measure`` prints the current figures as a ceilings
file on stdout for review.

Exit codes: 0 pass, 1 finding, 2 tool, repository or ceilings-file problem.
"""

from __future__ import annotations

import argparse
import dis
import hashlib
import inspect
import io
import json
import re
import subprocess
import sys
import textwrap
import tokenize
import types
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence, Tuple

DEFAULT_CEILINGS = "tools/countdown-ceilings.json"
DEFAULT_BASE = "origin/main"
BASELINE_RELATIVE = "tools/bool-mutator-baseline.txt"
BOOL_MUTATOR_COUNTER = "bool-returning-mutators"
SCRIPT_RELATIVE = "tools/check_countdowns.py"
CEILINGS_FORMAT = 2
FINGERPRINT_LENGTH = 16

CPP_EXTENSIONS = (".cpp", ".hpp", ".h", ".cc", ".hh", ".cxx", ".hxx")
HEADER_EXTENSIONS = (".hpp", ".h", ".hh", ".hxx")


class ToolError(Exception):
    """A problem with the tool, the repository or an input file (exit 2)."""


@dataclass(frozen=True)
class Counter:
    """One count-down counter: a name, where it counts and how."""

    name: str
    directories: Tuple[str, ...]
    extensions: Tuple[str, ...]
    description: str
    # Receives the text of one file, returns the sites it counts, as
    # (line number, label) pairs. Pure function of the text.
    sites: Callable[[str], List[Tuple[int, str]]]


# --- text helpers -----------------------------------------------------------


def line_of(text: str, offset: int) -> int:
    return text.count("\n", 0, offset) + 1


# --- counters: error enum types ---------------------------------------------

ENUM_HEAD = re.compile(
    r"^[ \t]*enum(?:[ \t]+(?:class|struct))?[ \t]+(?:\[\[[^\]]*\]\][ \t]*)?(\w+)[ \t]*([^;{\n]*)([;{]?)",
    re.MULTILINE,
)
ERROR_ENUM_NAME = re.compile(r"(?:Error|Status)$")


def error_enum_declarations(text: str) -> List[Tuple[int, str, bool]]:
    """Definitions of enums whose name ends in Error or Status.

    Returns (line, name, has_nodiscard). A forward declaration (a semicolon
    before any brace) is not a definition and is skipped.
    """
    found: List[Tuple[int, str, bool]] = []
    for match in ENUM_HEAD.finditer(text):
        name = match.group(1)
        if not ERROR_ENUM_NAME.search(name):
            continue
        if match.group(3) == ";":
            continue
        found.append((line_of(text, match.start()), name, "[[nodiscard]]" in match.group(0)))
    return found


def sites_error_enum_types(text: str) -> List[Tuple[int, str]]:
    return [(line, name) for line, name, _ in error_enum_declarations(text)]


def sites_error_enum_types_without_nodiscard(text: str) -> List[Tuple[int, str]]:
    return [(line, name) for line, name, nodiscard in error_enum_declarations(text) if not nodiscard]


# --- counter: bool-returning mutators ---------------------------------------

MEMBER_BOOL = re.compile(r"^[ \t]+bool[ \t]+(\w+)[ \t]*\(", re.MULTILINE)
EVENT_PUMP_NAME = re.compile(r"^(?:handle|render|advance|on[A-Z])")
OVERRIDE_OR_FINAL = re.compile(r"\b(?:override|final)\b")
CONST_QUALIFIER = re.compile(r"\bconst\b")


def end_of_parameters(text: str, start: int) -> int:
    """Offset just past the parenthesis that closes the one before ``start``."""
    depth = 1
    index = start
    while index < len(text) and depth:
        character = text[index]
        if character == "(":
            depth += 1
        elif character == ")":
            depth -= 1
        index += 1
    return index


def sites_bool_mutators(text: str) -> List[Tuple[int, str]]:
    """Indented member declarations that start with plain ``bool``, are not
    const, override or final, and are not event pumps.

    Free functions sit at column 0, and ``virtual``, ``static``, ``constexpr``,
    ``inline`` and ``[[nodiscard]]`` all precede ``bool``, so none of those
    match: a declaration with [[nodiscard]] is by construction not counted.
    """
    found: List[Tuple[int, str]] = []
    for match in MEMBER_BOOL.finditer(text):
        name = match.group(1)
        if EVENT_PUMP_NAME.match(name):
            continue
        after = end_of_parameters(text, match.end())
        stop = after
        while stop < len(text) and text[stop] not in ";{=":
            stop += 1
        tail = text[after:stop]
        if CONST_QUALIFIER.search(tail) or OVERRIDE_OR_FINAL.search(tail):
            continue
        found.append((line_of(text, match.start()), name))
    return found


# --- counters: suppression comments -----------------------------------------


def sites_matching(pattern: "re.Pattern[str]") -> Callable[[str], List[Tuple[int, str]]]:
    def sites(text: str) -> List[Tuple[int, str]]:
        return [
            (number, line.strip()[:80])
            for number, line in enumerate(text.splitlines(), start=1)
            if pattern.search(line)
        ]

    return sites


COUNTERS: Tuple[Counter, ...] = (
    Counter(
        name="error-enum-types",
        directories=("include", "src"),
        extensions=CPP_EXTENSIONS,
        description=(
            "enum, enum class or enum struct definitions whose name ends in Error or "
            "Status (forward declarations are not counted)"
        ),
        sites=sites_error_enum_types,
    ),
    Counter(
        name="error-enum-types-without-nodiscard",
        directories=("include", "src"),
        extensions=CPP_EXTENSIONS,
        description=(
            "the same enum definitions that do not carry [[nodiscard]] between the "
            "keyword and the name"
        ),
        sites=sites_error_enum_types_without_nodiscard,
    ),
    Counter(
        name="bool-returning-mutators",
        directories=("include",),
        extensions=HEADER_EXTENSIONS,
        description=(
            "indented member declarations beginning with plain bool, not const, not "
            "override or final, without [[nodiscard]], whose name does not start with "
            "handle, render, advance or on+Capital"
        ),
        sites=sites_bool_mutators,
    ),
    Counter(
        name="nolint",
        directories=("include", "src"),
        extensions=CPP_EXTENSIONS,
        description="lines containing the text NOLINT (NOLINT, NOLINTNEXTLINE, NOLINTBEGIN, NOLINTEND)",
        sites=sites_matching(re.compile(r"NOLINT")),
    ),
    Counter(
        name="cppcheck-suppress",
        directories=("include", "src", "tests", "examples", "resources"),
        extensions=CPP_EXTENSIONS,
        description="lines containing the text cppcheck-suppress",
        sites=sites_matching(re.compile(r"cppcheck-suppress")),
    ),
)

COUNTER_NAMES = tuple(counter.name for counter in COUNTERS)


# --- measuring --------------------------------------------------------------


def known_files(repository: Path, directory: str) -> List[str]:
    """Files under a directory that git knows: tracked, or untracked and not ignored.

    A submodule shows up as one entry (its folder) and its contents are never listed.
    """
    if not (repository / directory).is_dir():
        raise ToolError(f"scan directory not found: {directory} (is {repository} the repository root?)")
    result = run_git(repository, "ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", directory)
    if result.returncode != 0:
        raise ToolError(f"git ls-files failed in {repository}: {result.stderr.strip()}")
    return sorted(set(name for name in result.stdout.split("\0") if name))


def counter_files(repository: Path, counter: Counter) -> List[Path]:
    files: List[Path] = []
    for directory in counter.directories:
        for name in known_files(repository, directory):
            path = repository / name
            if path.suffix.lower() in counter.extensions and path.is_file():
                files.append(path)
    return files


def measure_counter(repository: Path, counter: Counter) -> List[Tuple[str, int, str]]:
    sites: List[Tuple[str, int, str]] = []
    for path in counter_files(repository, counter):
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError as error:
            raise ToolError(f"cannot read {path}: {error}") from error
        relative = path.relative_to(repository).as_posix()
        for line, label in counter.sites(text):
            sites.append((relative, line, label))
    return sites


def measure(repository: Path) -> Dict[str, List[Tuple[str, int, str]]]:
    return {counter.name: measure_counter(repository, counter) for counter in COUNTERS}


# --- fingerprints -----------------------------------------------------------

_IGNORED_TOKENS = frozenset(
    {
        tokenize.COMMENT,
        tokenize.NL,
        tokenize.NEWLINE,
        tokenize.INDENT,
        tokenize.DEDENT,
        tokenize.ENCODING,
        tokenize.ENDMARKER,
    }
)


def source_tokens(function: types.FunctionType) -> str:
    """The code of one function as its tokens: comments and layout do not change it.

    Python 3.12 splits an f-string into several tokens, older versions keep one; an f-string is
    always taken as its source text, so the same code has the same tokens on every version.
    """
    source = textwrap.dedent(inspect.getsource(function))
    lines = source.splitlines(keepends=True)
    offsets = [0]
    for line in lines:
        offsets.append(offsets[-1] + len(line))

    def offset(position: Tuple[int, int]) -> int:
        return offsets[position[0] - 1] + position[1]

    parts: List[str] = []
    depth = 0
    start = 0
    for token in tokenize.generate_tokens(io.StringIO(source).readline):
        name = tokenize.tok_name[token.type]
        if name == "FSTRING_START":
            if depth == 0:
                start = offset(token.start)
            depth += 1
        elif name == "FSTRING_END":
            depth -= 1
            if depth == 0:
                parts.append("STRING:" + source[start : offset(token.end)])
        elif depth == 0 and token.type not in _IGNORED_TOKENS:
            parts.append(f"{name}:{token.string}")
    return " ".join(parts)


def referenced_names(code: types.CodeType) -> List[str]:
    """Global names the code loads (not attribute names, which may merely look like globals)."""
    names = {
        str(instruction.argval)
        for instruction in dis.get_instructions(code)
        if instruction.opname in ("LOAD_GLOBAL", "LOAD_NAME")
    }
    for constant in code.co_consts:
        if isinstance(constant, types.CodeType):
            names.update(referenced_names(constant))
    return sorted(names)


def collect_value(key: str, value: object, owner: types.FunctionType, found: Dict[str, str]) -> None:
    if isinstance(value, types.FunctionType):
        if value.__globals__ is owner.__globals__:
            collect_function(value, found)
    elif isinstance(value, re.Pattern):
        found[key] = f"regex {value.pattern!r} flags {int(value.flags)}"
    elif isinstance(value, (str, int, tuple, frozenset)):
        found[key] = repr(value)


def collect_function(function: types.FunctionType, found: Dict[str, str]) -> None:
    """Add the function and everything of this module it uses (functions, patterns, constants)."""
    if function.__qualname__ in found:
        return
    found[function.__qualname__] = source_tokens(function)
    for name in referenced_names(function.__code__):
        collect_value(name, function.__globals__.get(name), function, found)
    for name, cell in zip(function.__code__.co_freevars, function.__closure__ or ()):
        collect_value(f"{function.__qualname__}:{name}", cell.cell_contents, function, found)


def counter_fingerprint(counter: Counter) -> str:
    """A short fingerprint of what decides a counter's figure.

    It covers the directories and extensions, the code that finds the sites, and the code that
    lists and reads the files (so a change to how files are measured changes every counter).
    It does not cover messages, the comparison, the description or comments.
    """
    parts: Dict[str, str] = {}
    collect_function(counter.sites, parts)
    collect_function(measure_counter, parts)
    document = {
        "directories": list(counter.directories),
        "extensions": list(counter.extensions),
        "definition": {key: parts[key] for key in sorted(parts)},
    }
    encoded = json.dumps(document, sort_keys=True).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()[:FINGERPRINT_LENGTH]


def fingerprints() -> Dict[str, str]:
    return {counter.name: counter_fingerprint(counter) for counter in COUNTERS}


# --- the ceilings file ------------------------------------------------------


@dataclass
class CeilingsFile:
    ceilings: Dict[str, int]
    fingerprints: Dict[str, str] = field(default_factory=dict)
    has_fingerprints: bool = True


def parse_ceilings(text: str, origin: str, known_names_only: bool = True, allow_format_1: bool = False) -> CeilingsFile:
    try:
        document = json.loads(text)
    except json.JSONDecodeError as error:
        raise ToolError(f"{origin}: not valid JSON: {error}") from error
    if not isinstance(document, dict):
        raise ToolError(f"{origin}: the top level must be an object")
    version = document.get("format")
    if version == 1 and allow_format_1:
        has_fingerprints = False
    elif version == CEILINGS_FORMAT:
        has_fingerprints = True
    elif version == 1:
        raise ToolError(
            f"{origin}: 'format' 1 has no fingerprints; regenerate the file with: "
            "python tools/check_countdowns.py --measure > tools/countdown-ceilings.json"
        )
    else:
        raise ToolError(f"{origin}: 'format' must be {CEILINGS_FORMAT}")
    ceilings = document.get("ceilings")
    if not isinstance(ceilings, dict):
        raise ToolError(f"{origin}: 'ceilings' must be an object")
    result: Dict[str, int] = {}
    for name, value in ceilings.items():
        if known_names_only and name not in COUNTER_NAMES:
            raise ToolError(f"{origin}: unknown counter '{name}' (known: {', '.join(COUNTER_NAMES)})")
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise ToolError(f"{origin}: counter '{name}' must be a whole number of at least 0")
        result[name] = value
    recorded: Dict[str, str] = {}
    if has_fingerprints:
        prints = document.get("fingerprints")
        if not isinstance(prints, dict):
            raise ToolError(f"{origin}: 'fingerprints' must be an object")
        for name, value in prints.items():
            if not isinstance(value, str) or not value:
                raise ToolError(f"{origin}: fingerprint of '{name}' must be a non-empty string")
            recorded[name] = value
    return CeilingsFile(result, recorded, has_fingerprints)


def load_ceilings(path: Path) -> CeilingsFile:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as error:
        raise ToolError(f"cannot read the ceilings file {path}: {error}") from error
    return parse_ceilings(text, str(path))


def render_ceilings(counts: Dict[str, int], prints: Optional[Dict[str, str]] = None) -> str:
    """The ceilings file for these figures, with the fingerprints of this script's counters."""
    prints = fingerprints() if prints is None else prints
    names = [name for name in COUNTER_NAMES if name in counts]
    lines = ["{", f'  "format": {CEILINGS_FORMAT},', '  "ceilings": {']
    for index, name in enumerate(names):
        comma = "," if index + 1 < len(names) else ""
        lines.append(f'    "{name}": {counts[name]}{comma}')
    lines.append("  },")
    lines.append('  "fingerprints": {')
    for index, name in enumerate(names):
        comma = "," if index + 1 < len(names) else ""
        lines.append(f'    "{name}": "{prints[name]}"{comma}')
    lines.append("  }")
    lines.append("}")
    return "\n".join(lines) + "\n"


# --- git --------------------------------------------------------------------


def run_git(repository: Path, *arguments: str) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(
            ["git", "-C", str(repository), *arguments],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
    except OSError as error:
        raise ToolError(f"cannot run git: {error}") from error


def resolve_merge_base(repository: Path, base: str) -> str:
    candidates = [base] if base != DEFAULT_BASE else [base, "main"]
    for candidate in candidates:
        result = run_git(repository, "merge-base", candidate, "HEAD")
        if result.returncode == 0 and result.stdout.strip():
            return result.stdout.strip()
    raise ToolError(
        f"cannot find a merge base between '{base}' and HEAD; fetch the base branch "
        "(CI: fetch full history) or pass --base"
    )


def load_base_ceilings(repository: Path, merge_base: str, ceilings_relative: str) -> Optional[CeilingsFile]:
    listing = run_git(repository, "ls-tree", merge_base, "--", ceilings_relative)
    if listing.returncode != 0:
        raise ToolError(f"git ls-tree failed: {listing.stderr.strip()}")
    if not listing.stdout.strip():
        return None
    shown = run_git(repository, "show", f"{merge_base}:{ceilings_relative}")
    if shown.returncode != 0:
        raise ToolError(f"cannot read {ceilings_relative} at {merge_base[:12]}: {shown.stderr.strip()}")
    return parse_ceilings(
        shown.stdout, f"{ceilings_relative} at {merge_base[:12]}", known_names_only=False, allow_format_1=True
    )


def script_changed(repository: Path, merge_base: str) -> bool:
    """True when this script differs from the merge base's copy (or is new), line endings aside."""
    path = repository / SCRIPT_RELATIVE
    if not path.is_file():
        return False
    listing = run_git(repository, "ls-tree", merge_base, "--", SCRIPT_RELATIVE)
    if listing.returncode != 0:
        raise ToolError(f"git ls-tree failed: {listing.stderr.strip()}")
    if not listing.stdout.strip():
        return True
    shown = subprocess.run(
        ["git", "-C", str(repository), "show", f"{merge_base}:{SCRIPT_RELATIVE}"], capture_output=True, check=False
    )
    if shown.returncode != 0:
        raise ToolError(f"cannot read {SCRIPT_RELATIVE} at {merge_base[:12]}: {shown.stderr.decode(errors='replace').strip()}")
    return shown.stdout.replace(b"\r\n", b"\n") != path.read_bytes().replace(b"\r\n", b"\n")


# --- the bool-mutator baseline: one way to fail -------------------------------
#
# A fallible operation returns an error enum, never bool. The counter above only counts; a swap (one
# legacy mutator fixed, a new one added) would keep the count. The baseline lists the legacy
# mutators one by one, and any bool-returning mutator that is not on it is a finding.


def declaration_key(text: str, line: int, relative: str, name: str) -> str:
    """``path | name | declaration`` for the counted mutator that starts on ``line`` (layout collapsed)."""
    lines = text.splitlines(keepends=True)
    start = sum(len(entry) for entry in lines[: line - 1])
    match = MEMBER_BOOL.match(text, start)
    if match is None:
        return f"{relative} | {name} | ?"
    stop = end_of_parameters(text, match.end())
    while stop < len(text) and text[stop] not in ";{=":
        stop += 1
    declaration = " ".join(text[match.start() : stop].split())
    return f"{relative} | {name} | {declaration}"


def bool_mutator_keys(repository: Path, sites: Sequence[Tuple[str, int, str]]) -> List[str]:
    keys: List[str] = []
    for relative, line, name in sites:
        try:
            text = (repository / relative).read_text(encoding="utf-8", errors="replace")
        except OSError as error:
            raise ToolError(f"cannot read {relative}: {error}") from error
        keys.append(declaration_key(text, line, relative, name))
    return sorted(keys)


def parse_baseline(text: str) -> List[str]:
    return sorted(
        " ".join(line.split())
        for line in text.splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    )


def render_baseline(keys: Sequence[str]) -> str:
    header = (
        "# Legacy bool-returning mutators, one per line: path | name | declaration.\n"
        "# A new fallible API returns an error enum, never bool (docs/COUNTDOWNS.md).\n"
        "# Lines may only be removed (fix the mutator, lower the ceiling), never added.\n"
    )
    return header + "".join(f"{key}\n" for key in sorted(keys))


def multiset_difference(left: Sequence[str], right: Sequence[str]) -> List[str]:
    """Entries of ``left`` that are not in ``right``, each ``right`` entry used once."""
    remaining = list(right)
    extra: List[str] = []
    for entry in left:
        if entry in remaining:
            remaining.remove(entry)
        else:
            extra.append(entry)
    return extra


def compare_baseline(keys: Sequence[str], baseline: Sequence[str]) -> List[str]:
    """Every counted mutator must be on the baseline, and every baseline line must still be one."""
    findings = [
        f"NEW bool-returning mutator: {key}; a fallible operation returns an error enum "
        "(with [[nodiscard]] on the enum), never bool; see docs/COUNTDOWNS.md"
        for key in multiset_difference(keys, baseline)
    ]
    findings.extend(
        f"STALE line in {BASELINE_RELATIVE}: {key}; the mutator is gone or changed, so remove the line "
        "(and lower the ceiling); it is not a new mutator unless the declaration changed"
        for key in multiset_difference(baseline, keys)
    )
    return findings


def baseline_identity(entry: str) -> str:
    parts = entry.split(" | ", 2)
    return " | ".join(parts[:2])


def compare_baseline_with_base(baseline: Sequence[str], base: Sequence[str]) -> List[str]:
    """The baseline may only shrink against the merge base: no path and name pair may gain a line."""
    return [
        f"ADDED to {BASELINE_RELATIVE}: {identity}; the baseline lists legacy mutators and may only shrink"
        for identity in multiset_difference([baseline_identity(entry) for entry in baseline], [baseline_identity(entry) for entry in base])
    ]


def load_baseline(repository: Path) -> List[str]:
    path = repository / BASELINE_RELATIVE
    try:
        return parse_baseline(path.read_text(encoding="utf-8"))
    except OSError as error:
        raise ToolError(f"cannot read the baseline {path}: {error}") from error


def load_base_baseline(repository: Path, merge_base: str) -> Optional[List[str]]:
    listing = run_git(repository, "ls-tree", merge_base, "--", BASELINE_RELATIVE)
    if listing.returncode != 0:
        raise ToolError(f"git ls-tree failed: {listing.stderr.strip()}")
    if not listing.stdout.strip():
        return None
    shown = run_git(repository, "show", f"{merge_base}:{BASELINE_RELATIVE}")
    if shown.returncode != 0:
        raise ToolError(f"cannot read {BASELINE_RELATIVE} at {merge_base[:12]}: {shown.stderr.strip()}")
    return parse_baseline(shown.stdout)


# --- comparison -------------------------------------------------------------


def compare(measured: Dict[str, int], ceilings: Dict[str, int]) -> List[str]:
    findings: List[str] = []
    for name in COUNTER_NAMES:
        if name not in ceilings:
            findings.append(f"NO CEILING for '{name}' (measured {measured[name]}); add it to the ceilings file")
        elif measured[name] > ceilings[name]:
            findings.append(
                f"ROSE '{name}': measured {measured[name]}, ceiling {ceilings[name]}; "
                "remove the new site(s) (list them with: python tools/check_countdowns.py --measure) "
                "and do not raise the ceiling in tools/countdown-ceilings.json"
            )
        elif measured[name] < ceilings[name]:
            findings.append(
                f"FELL '{name}': measured {measured[name]}, ceiling {ceilings[name]}; "
                f"lower the ceiling to {measured[name]} in this change"
            )
    return findings


def compare_fingerprints(recorded: Dict[str, str], current: Dict[str, str]) -> List[str]:
    """The fingerprints in the ceilings file must be this script's."""
    findings: List[str] = []
    for name in COUNTER_NAMES:
        if name not in recorded:
            findings.append(
                f"NO FINGERPRINT for '{name}' in the ceilings file; run: "
                "python tools/check_countdowns.py --measure, and copy its fingerprint and figure into tools/countdown-ceilings.json"
            )
        elif recorded[name] != current[name]:
            findings.append(
                f"FINGERPRINT of '{name}' is {recorded[name]} in the ceilings file but {current[name]} for this script: "
                "the counter's definition changed. Run: python tools/check_countdowns.py --measure, check the "
                "figures, and write its output to tools/countdown-ceilings.json"
            )
    for name in recorded:
        if name not in COUNTER_NAMES:
            findings.append(f"FINGERPRINT for '{name}' in the ceilings file, but this script has no such counter; remove it")
    return findings


@dataclass
class BaseComparison:
    findings: List[str] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)
    reviewed: List[str] = field(default_factory=list)  # one per ceiling change that needs review
    counters: List[str] = field(default_factory=list)
    # counters whose fingerprint differs from the merge base's file, whatever happened to their ceiling
    changed_definitions: List[str] = field(default_factory=list)


def compare_with_base(
    ceilings: Dict[str, int],
    base: CeilingsFile,
    current: Dict[str, str],
) -> BaseComparison:
    """Compare the ceilings with the merge base's file.

    Raising or dropping a ceiling is a finding, unless that counter's fingerprint differs from the
    one at the merge base (or the merge base's file has none): then it is a REVIEWER line, because
    a corrected pattern explains it. A counter that is gone from the script was retired or renamed
    and needs review as well. Counters whose definition is unchanged are held to the old rule.
    """
    result = BaseComparison()

    def unlocked(name: str) -> bool:
        return not base.has_fingerprints or name not in base.fingerprints or base.fingerprints[name] != current.get(name)

    def problem(name: str, text: str) -> None:
        if unlocked(name):
            reason = "no fingerprint at the merge base" if not base.has_fingerprints else "its definition changed"
            result.reviewed.append(f"REVIEWER: '{name}' ({reason} against the merge base): {text}")
            result.counters.append(name)
        else:
            result.findings.append(
                f"{text}; the definition of '{name}' is unchanged against the merge base, so its ceiling cannot move"
            )

    for name in base.ceilings:
        if name not in COUNTER_NAMES:
            reason = f"RETIRED or RENAMED '{name}' (ceiling {base.ceilings[name]} at the merge base; this script has no such counter)"
            result.reviewed.append(f"REVIEWER: '{name}' (the counter is gone from the script): {reason}")
            result.counters.append(name)
        elif name not in ceilings:
            problem(name, f"DROPPED '{name}': it has a ceiling at the merge base ({base.ceilings[name]}) and none now")
        elif ceilings[name] > base.ceilings[name]:
            problem(name, f"RAISED '{name}': ceiling {ceilings[name]}, {base.ceilings[name]} at the merge base; ceilings only fall")
    for name in COUNTER_NAMES:
        if base.has_fingerprints and name in base.fingerprints and base.fingerprints[name] != current.get(name):
            result.changed_definitions.append(name)
            result.reviewed.append(
                f"REVIEWER: the definition of '{name}' changed against the merge base "
                f"(fingerprint {base.fingerprints[name]} -> {current.get(name)}); check that it still counts what it should"
            )
    for name in COUNTER_NAMES:
        if name in ceilings and name not in base.ceilings:
            result.notes.append(f"new counter '{name}' with ceiling {ceilings[name]} (not at the merge base)")
            result.reviewed.append(f"REVIEWER: new counter '{name}' with ceiling {ceilings[name]}")
            result.counters.append(name)
    return result


# --- command line -----------------------------------------------------------


def parse_arguments(argv: Sequence[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Check the L10 count-down counters.")
    parser.add_argument("--repository", default=".", help="repository root (default: current directory)")
    parser.add_argument("--ceilings", default=DEFAULT_CEILINGS, help=f"ceilings file (default: {DEFAULT_CEILINGS})")
    parser.add_argument("--base", default=DEFAULT_BASE, help=f"base ref for the merge base (default: {DEFAULT_BASE})")
    parser.add_argument(
        "--print-baseline",
        action="store_true",
        help=f"print the current bool-returning mutators as a {BASELINE_RELATIVE} file on stdout",
    )
    parser.add_argument(
        "--measure",
        action="store_true",
        help="print the measured figures as a ceilings file on stdout and list every counted site on stderr",
    )
    return parser.parse_args(argv)


def run(argv: Sequence[str]) -> int:
    arguments = parse_arguments(argv)
    repository = Path(arguments.repository).resolve()
    if not repository.is_dir():
        raise ToolError(f"repository folder not found: {repository}")

    sites = measure(repository)
    measured = {name: len(found) for name, found in sites.items()}

    keys = bool_mutator_keys(repository, sites[BOOL_MUTATOR_COUNTER])
    if arguments.print_baseline:
        sys.stdout.buffer.write(render_baseline(keys).encode("utf-8"))
        sys.stdout.buffer.flush()
        return 0

    if arguments.measure:
        for name in COUNTER_NAMES:
            print(f"{name}: {measured[name]}", file=sys.stderr)
            for relative, line, label in sites[name]:
                print(f"  {relative}:{line}: {label}", file=sys.stderr)
        sys.stdout.flush()
        sys.stdout.buffer.write(render_ceilings(measured).encode("utf-8"))
        sys.stdout.buffer.flush()
        return 0

    ceilings_path = Path(arguments.ceilings)
    if not ceilings_path.is_absolute():
        ceilings_path = repository / ceilings_path
    recorded = load_ceilings(ceilings_path)
    try:
        ceilings_relative = ceilings_path.resolve().relative_to(repository).as_posix()
    except ValueError as error:
        raise ToolError(f"the ceilings file must be inside the repository: {ceilings_path}") from error

    current = fingerprints()
    findings = compare_fingerprints(recorded.fingerprints, current)
    findings.extend(compare(measured, recorded.ceilings))
    baseline = load_baseline(repository)
    findings.extend(compare_baseline(keys, baseline))

    merge_base = resolve_merge_base(repository, arguments.base)
    base_file = load_base_ceilings(repository, merge_base, ceilings_relative)
    notes: List[str] = []
    reviewed: List[str] = []
    reasons: List[str] = []  # what the last line says needs review
    if base_file is None:
        notes.append(f"no ceilings file at the merge base {merge_base[:12]}; nothing to compare it with")
        reasons.append(f"no ceilings file at the merge base: {len(recorded.ceilings)} ceilings")
    else:
        comparison = compare_with_base(recorded.ceilings, base_file, current)
        findings.extend(comparison.findings)
        notes.extend(comparison.notes)
        reviewed = comparison.reviewed
        if comparison.counters:
            reasons.append(f"{len(comparison.counters)} ceiling change(s): {', '.join(comparison.counters)}")
        if comparison.changed_definitions:
            reasons.append(f"definition changed: {', '.join(comparison.changed_definitions)}")
    base_baseline = load_base_baseline(repository, merge_base)
    if base_baseline is None:
        notes.append(f"no {BASELINE_RELATIVE} at the merge base; nothing to compare it with")
        reasons.append(f"{BASELINE_RELATIVE} is new: {len(baseline)} legacy mutators")
    else:
        findings.extend(compare_baseline_with_base(baseline, base_baseline))
    if script_changed(repository, merge_base):
        reviewed.append(
            f"REVIEWER: {SCRIPT_RELATIVE} differs from the merge base's copy; read that diff, a filter outside "
            "the fingerprinted code would change a figure without changing a fingerprint"
        )
        reasons.append(f"{SCRIPT_RELATIVE} differs from the merge base")

    for name in COUNTER_NAMES:
        print(f"{name}: measured {measured[name]}, ceiling {recorded.ceilings.get(name, '-')}")
    for note in notes:
        print(f"note: {note}")
    for line in reviewed:
        print(f"!! {line}")
    if findings:
        for finding in findings:
            print(f"FAIL: {finding}")
        return 1
    if reasons:
        print(f"OK, BUT review needed ({'; '.join(reasons)}); merge base {merge_base[:12]}")
        return 0
    print(f"OK: {len(COUNTERS)} counters within their ceilings, merge base {merge_base[:12]}")
    return 0


def main(argv: Sequence[str]) -> int:
    try:
        return run(argv)
    except ToolError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
