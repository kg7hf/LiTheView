# SPDX-FileCopyrightText: 2026 Paul R. Decker
# SPDX-License-Identifier: GPL-3.0-only

"""Cast audit: every explicit conversion in first-party C++ is a reviewed boundary or a failure.

The audit reads each first-party source file, blanks its comments, string literals and character
literals (keeping every newline, so line numbers stay true), and looks for these forms in the
code that remains:

* named casts: ``static_cast``, ``reinterpret_cast``, ``const_cast``, ``dynamic_cast``,
  ``bit_cast``, ``launder`` (also ``std::launder(p)`` with a deduced argument) and
  ``start_lifetime_as``, also when the ``<`` is on the next line.
  A named cast must carry a ``LITHEVIEW_CAST_BOUNDARY`` tag on its own line or one of the two
  lines above it, and the number of cast-bearing lines in each area must stay at or under that
  area's ceiling (the ceilings below are the reviewed footprints and may only fall).
* C-style casts: ``(std::uint8_t)x``, ``(const char*)p``, ``(void)result;``, and a cast to a type
  the tree declares itself (an enumeration, a class, or a ``using`` alias), also when the cast is
  split over several lines.
* functional casts of a scalar or an enumeration: ``std::int32_t(x)``, ``int(x)``, ``ViewKind(x)``,
  with any qualification (``lithe::ViewKind(x)``, ``::std::int32_t(x)``). ``T()`` (a zero value)
  is not a conversion.
* brace conversion of an enumeration from a runtime value: ``ViewKind{raw}``. It is the same
  unchecked integer-to-enumeration conversion as ``ViewKind(raw)`` and every compiler accepts it
  (``tests/narrowing_gate.cmake``, ``enum_brace_runtime``). A literal, an empty brace and a
  qualified enumerator (``ViewKind{ViewKind::button}``) are fine.

C-style and functional casts have no tag and no ceiling: any one is a failure. A conversion that
cannot be written without one is fixed at its source: a typed value, a ``lithe::detail`` helper
(``saturatingNarrow``, ``nonnegativeSize``, ``lowByte``), or ``std::ignore =`` for a result that is
deliberately unused.

Brace conversions of integers (``std::uint16_t{0U}``, ``std::int64_t{width}``) are not casts: the
language rejects a narrowing one. The build proves that with a compile-fail sample for each
narrowing form (``tests/narrowing_gate.cmake``). A cast written as a function-pointer, template
or macro parameter's C-style cast is not looked for: ``-Wold-style-cast -Werror`` rejects those in
every first-party target.

Scope: ``.cc .cpp .cxx .h .hh .hpp .hxx .inl .ipp .tpp`` and the ``.in`` templates of those
(``render_config.hpp.in`` becomes a generated header) in every folder except version control,
build output, dotnet output, node modules and the vendor submodule folders ``Drivers`` and
``Middlewares``, and the files named in ``tools/cast_audit_skip.txt``: vendor-written or
vendor-generated headers copied into an example. That list is committed, every run prints how many
files it skipped, a path in it that no longer exists is a failure, and no file is skipped by what
its header says. ``.c`` files are not audited at all: C has no named cast and the audit reads C++
(first-party C files with C-style casts: the efm32tg ``Platform/EFM32/board.c`` files, the L4R9
``display_hal.c`` and the newlib glue). The type names the skipped headers and the vendor folders
declare (``typedef enum { ... } HAL_StatusTypeDef;``) are collected, so a cast *into* a vendor type
is still seen in first-party code.

Usage: python tools/check_casts.py [--root DIR] [--list] [--list-skipped]
Exit codes: 0 pass, 1 finding, 2 tool problem.
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Set, Tuple

TAG = "LITHEVIEW_CAST_BOUNDARY"

SOURCE_EXTENSIONS = frozenset({".cc", ".cpp", ".cxx", ".h", ".hh", ".hpp", ".hxx", ".inl", ".ipp", ".tpp"})
SKIPPED_DIRECTORIES = frozenset(
    {".git", ".vs", ".vscode", "node_modules", "bin", "obj", "dotnet-home", "Drivers", "Middlewares"}
)
SKIP_LIST = "tools/cast_audit_skip.txt"
VENDOR_HEADER_EXTENSIONS = frozenset({".h", ".hh", ".hpp", ".hxx"})
# Vendor type names of the HAL, CMSIS and FreeRTOS families, for a checkout whose vendor submodules
# are not populated. Names the vendor headers declare are collected on top of these.
VENDOR_TYPE_NAMES = (
    r"\w+TypeDef|IRQn_Type|(?:U)?BaseType_t|TickType_t|StackType_t|EventBits_t"
    r"|GPIO_PinState|FunctionalState|FlagStatus|ITStatus|ErrorStatus|osStatus_t|osPriority_t"
)

# Reviewed ceilings for named casts, by area ("core" is every file no other area claims).
CEILINGS_AT_MOST = {
    "core": 15,
    "starter": 9,
    "completed-starter": 10,
    "h750-menu": 11,
    "l4r9-menu": 15,
    "h750-sdr": 8,
    "tiny-gecko": 10,
    "tiny-gecko-sensor": 1,
    "tiny-gecko-complete": 10,
    "tiny-gecko-complete-sensor": 1,
}
# These two are exact: adding or removing a conversion site means reviewing the whole boundary.
CEILINGS_EXACT = {"preview": 71, "simulator": 1}

NAMED_CAST = re.compile(
    r"\b(static_cast|reinterpret_cast|const_cast|dynamic_cast|bit_cast|start_lifetime_as(?:_array)?)\s*<"
    r"|\b(launder)\s*[<(]"
)

BUILTIN_TYPE = (
    r"(?:unsigned\s+(?:long\s+long|long|short|int|char)|signed\s+(?:long\s+long|long|short|int|char)"
    r"|long\s+long|long\s+double|long|short|int|char|bool|float|double|wchar_t|char8_t|char16_t"
    r"|char32_t|unsigned|signed|void)"
)
FIXED_TYPE = (
    r"(?:std::)?(?:u?int(?:8|16|32|64|max|ptr)_t|u?int_(?:fast|least)(?:8|16|32|64)_t"
    r"|size_t|ptrdiff_t|ssize_t|intptr_t|uintptr_t|float_t|double_t)"
)
QUALIFIED_NAME = r"[A-Za-z_]\w*(?:::[A-Za-z_]\w*)*"
# Words that follow "(Type*)" in a declaration, so what was read as a cast is a parameter list.
DECLARATION_WORDS = frozenset(
    {
        "const", "noexcept", "override", "final", "volatile", "requires", "throw", "mutable", "try",
        "__attribute__", "alignas", "decltype", "typename", "template", "constexpr", "consteval",
        "constinit", "static", "inline", "extern", "operator", "and", "or", "not", "bitand", "bitor",
        "xor", "compl", "struct", "class", "union", "enum",
    }
)
# Words after which a "(" starts an expression, so "(T)x" there can be a cast.
EXPRESSION_KEYWORDS = frozenset(
    {"return", "case", "throw", "else", "do", "co_return", "co_yield", "co_await", "new", "delete", "and", "or", "not"}
)


@dataclass(frozen=True)
class Finding:
    """One cast the audit refuses."""

    path: str
    line: int
    kind: str
    text: str

    def describe(self) -> str:
        return f"{self.path}:{self.line}: {self.kind}: {self.text}"


@dataclass
class SourceFile:
    """A first-party file: its path under the root, its raw lines and its code with literals blanked."""

    relative: str
    raw_lines: List[str]
    code: str
    newline_offsets: List[int] = field(default_factory=list)

    def line_of(self, offset: int) -> int:
        """The 1-based line holding ``offset`` of ``code``."""
        low, high = 0, len(self.newline_offsets)
        while low < high:
            middle = (low + high) // 2
            if self.newline_offsets[middle] < offset:
                low = middle + 1
            else:
                high = middle
        return low + 1

    def line_text(self, line: int) -> str:
        return " ".join(self.raw_lines[line - 1].split()) if 1 <= line <= len(self.raw_lines) else ""


@dataclass
class Report:
    """What one audit run found."""

    findings: List[Finding] = field(default_factory=list)
    counts: Dict[str, int] = field(default_factory=dict)
    skipped_vendor: List[str] = field(default_factory=list)
    scanned: int = 0
    boundary_lines: List[Tuple[str, int, str]] = field(default_factory=list)


def blank_literals(text: str) -> str:
    """Return ``text`` with comments and the insides of string and character literals made spaces.

    Newlines are kept. A raw string, a line comment continued by a backslash and a digit separator
    (``1'000``) are handled; the rest of the language is not needed to find a cast.
    """
    out: List[str] = []
    index = 0
    length = len(text)
    while index < length:
        char = text[index]
        if text.startswith("//", index):
            end = index
            while end < length and not (text[end] == "\n" and text[end - 1] != "\\"):
                end += 1
            out.append(re.sub(r"[^\n]", " ", text[index:end]))
            index = end
        elif text.startswith("/*", index):
            close = text.find("*/", index + 2)
            end = length if close < 0 else close + 2
            out.append(re.sub(r"[^\n]", " ", text[index:end]))
            index = end
        elif char == '"':
            raw = None
            if index > 0 and text[index - 1] == "R":
                raw = re.match(r'"([^()\\\s]{0,16})\(', text[index : index + 20])
            if raw:
                terminator = ")" + raw.group(1) + '"'
                close = text.find(terminator, index)
                end = length if close < 0 else close + len(terminator)
                out.append('"' + re.sub(r"[^\n]", " ", text[index + 1 : max(index + 1, end - 1)]) + '"')
                index = end
                continue
            end = index + 1
            while end < length and text[end] != '"' and text[end] != "\n":
                if text[end] == "\\":
                    end += 1
                end += 1
            out.append('"' + " " * max(0, end - index - 1) + '"')
            index = end + 1
        elif char == "'":
            start = index
            while start > 0 and (text[start - 1].isalnum() or text[start - 1] in "_.'"):
                start -= 1
            if start < index and text[start].isdigit():
                out.append("'")  # a digit separator, not a character literal
                index += 1
                continue
            end = index + 1
            while end < length and text[end] != "'" and text[end] != "\n":
                if text[end] == "\\":
                    end += 1
                end += 1
            out.append("'" + " " * max(0, end - index - 1) + "'")
            index = end + 1
        else:
            out.append(char)
            index += 1
    return "".join(out)


def read_skip_list(root: Path, report: "Report") -> List[str]:
    """The committed list of skipped paths (``path | reason`` per line). A missing list is an empty one;
    a listed path that does not exist is a finding, so the list cannot go stale."""
    listing = root / SKIP_LIST
    paths: List[str] = []
    if not listing.is_file():
        return paths
    for number, line in enumerate(listing.read_text(encoding="utf-8").splitlines(), start=1):
        entry = line.split("|", 1)[0].strip()
        if not entry or entry.startswith("#"):
            continue
        if not (root / entry).is_file():
            report.findings.append(Finding(SKIP_LIST, number, "skipped path does not exist", entry))
            continue
        paths.append(entry)
    return paths


def source_extension(name: str) -> str:
    """The C++ extension of a file, looking through a ``.in`` template suffix, or an empty string."""
    base = name[:-3] if name.endswith(".in") else name
    extension = os.path.splitext(base)[1]
    return extension if extension in SOURCE_EXTENSIONS else ""


def discover(root: Path) -> Iterable[Path]:
    """Every candidate file under ``root``, in a stable order."""
    for directory, names, files in os.walk(root):
        here = Path(directory)
        names[:] = sorted(
            name
            for name in names
            if name not in SKIPPED_DIRECTORIES
            and not (here == root and name.startswith("build"))
            and not (here != root and name == "build")
        )
        for name in sorted(files):
            if source_extension(name):
                yield here / name


def vendor_headers(root: Path, skipped: Sequence[str]) -> Iterable[Path]:
    """The headers whose type names are collected without being audited: the skip list and every
    header under a vendor submodule folder."""
    for relative in skipped:
        yield root / relative
    for directory, names, files in os.walk(root):
        names[:] = sorted(name for name in names if name not in (".git", "node_modules"))
        if not any(part in ("Drivers", "Middlewares") for part in Path(directory).relative_to(root).parts):
            names[:] = [name for name in names if not name.startswith("build")]
            continue
        for name in sorted(files):
            if os.path.splitext(name)[1] in VENDOR_HEADER_EXTENSIONS:
                yield Path(directory) / name


def load(root: Path, report: Report) -> Tuple[List[SourceFile], List[str]]:
    """The first-party files, and the blanked text of the vendor headers (for their type names)."""
    files: List[SourceFile] = []
    skipped = set(read_skip_list(root, report))
    for path in discover(root):
        relative = path.relative_to(root).as_posix()
        if relative in skipped:
            report.skipped_vendor.append(relative)
            continue
        raw = path.read_text(encoding="utf-8", errors="replace")
        offsets = [match.start() for match in re.finditer("\n", raw)]
        files.append(SourceFile(relative, raw.splitlines(), blank_literals(raw), offsets))
    report.scanned = len(files)
    vendor_text = [
        blank_literals(path.read_text(encoding="utf-8", errors="replace"))
        for path in vendor_headers(root, sorted(skipped))
    ]
    return files, vendor_text


class TypeNames:
    """The scalar aliases, enumerations and classes the tree declares, so ``(Name)x`` is seen as a cast."""

    def __init__(self, files: Sequence[SourceFile], vendor_text: Sequence[str] = ()) -> None:
        scalar = rf"(?:const\s+)?(?:{BUILTIN_TYPE}|{FIXED_TYPE})"
        self.scalars: Set[str] = set()
        self.enums: Set[str] = set()
        self.classes: Set[str] = set()
        self.pointers: Set[str] = set()  # aliases of a pointer or reference type
        self.enumerators: Dict[str, Set[str]] = {}
        self.scoped: Set[str] = set()
        self.members: Dict[str, Set[str]] = {}  # variable or member name -> the enumerations it is declared as
        aliases: List[Tuple[str, str]] = []
        for text in vendor_text:
            # A vendor header is read for its type names only: typedef enum { ... } Name; typedef
            # uint32_t Name; and enum Name. A struct typedef is a class, not a conversion target.
            for match in re.finditer(r"\btypedef\s+enum\b[^{;]*\{[^}]*\}\s*(\w+)\s*;", text):
                self.enums.add(match.group(1))
            for match in re.finditer(r"\btypedef\s+(?!struct\b|union\b|enum\b)([\w\s]+?)\s+(\w+)\s*;", text):
                aliases.append((match.group(2), " ".join(match.group(1).split())))
            for match in re.finditer(r"\benum\s+(\w+)", text):
                self.enums.add(match.group(1))
            self.read_enumerators(text)
        for source in files:
            for match in re.finditer(r"\busing\s+(\w+)\s*=\s*([^;{]+);", source.code):
                aliases.append((match.group(1), " ".join(match.group(2).split())))
            for match in re.finditer(r"\btypedef\s+([^;{}()]*?[*&](?:\s*(?:const|volatile))*)\s*(\w+)\s*;", source.code):
                aliases.append((match.group(2), " ".join(match.group(1).split())))
            for match in re.finditer(rf"\btypedef\s+({scalar})\s+(\w+)\s*;", source.code):
                self.scalars.add(match.group(2))
            for match in re.finditer(r"\benum\s+(?:class\s+|struct\s+)?(?:\[\[[^\]]*\]\]\s*)*(\w+)", source.code):
                self.enums.add(match.group(1))
            self.read_enumerators(source.code)
            for match in re.finditer(r"\b(?:class|struct|union)\s+(\w+)\s*(?:final\s*)?[:{;]", source.code):
                self.classes.add(match.group(1))
        self.enums -= {"class", "struct"}
        self.classes.update(name for name, _target in aliases)
        self.pointers.update(
            name for name, target in aliases if re.search(r"[*&]\s*(?:\b(?:const|volatile)\b\s*)*$", target)
        )
        if self.enums:
            declaration = re.compile(rf"\b(?:{self.alternation(self.enums)})\s+(\w+)\s*[;={{\[]")
            for source in files:
                for match in declaration.finditer(source.code):
                    enum_name = re.findall(r"\w+", match.group(0))[0]
                    self.members.setdefault(match.group(1), set()).add(enum_name)
        changed = True
        while changed:
            changed = False
            for name, target in aliases:
                if name not in self.scalars and (
                    re.fullmatch(scalar, target) or target in self.scalars or target in self.enums
                ):
                    self.scalars.add(name)
                    changed = True

    def read_enumerators(self, text: str) -> None:
        """Record the enumerators of every ``enum [class] Name [: T] { ... }`` and ``typedef enum { ... } Name;``."""
        bodies = [
            (match.group(1), match.group(2), re.match(r"\benum\s+(?:class|struct)\b", match.group(0)) is not None)
            for match in re.finditer(
                r"\benum\s+(?:class\s+|struct\s+)?(?:\[\[[^\]]*\]\]\s*)*(\w+)\s*(?::[^{;]*)?\{([^}]*)\}", text
            )
        ]
        bodies += [
            (match.group(2), match.group(1), False)
            for match in re.finditer(r"\btypedef\s+enum\b[^{;]*\{([^}]*)\}\s*(\w+)\s*;", text)
        ]
        for name, body, scoped in bodies:
            found = self.enumerators.setdefault(name, set())
            for entry in body.split(","):
                word = re.match(r"\s*(\w+)", entry)
                if word:
                    found.add(word.group(1))
            if scoped:
                self.scoped.add(name)

    @staticmethod
    def alternation(names: Iterable[str]) -> str:
        ordered = sorted(set(names), key=lambda name: (-len(name), name))
        return "|".join(re.escape(name) for name in ordered) if ordered else r"(?!)"

    def for_c_style(self) -> str:
        """Names a C-style cast may convert to: scalars, enumerations, classes and every alias."""
        return self.alternation(self.scalars | self.enums | self.classes) + "|" + VENDOR_TYPE_NAMES

    def for_functional(self) -> str:
        """Names whose ``Name(x)`` is a conversion and not a constructor call: scalars and enumerations."""
        return self.alternation(self.scalars | self.enums | self.pointers) + "|" + VENDOR_TYPE_NAMES

    def for_enum_brace(self) -> str:
        """Enumeration names whose ``Name{x}`` is an unchecked integer-to-enumeration conversion."""
        return self.alternation(self.enums)


def previous_significant(code: str, offset: int) -> Tuple[str, str]:
    """The character before ``offset`` ignoring spaces, and the whole word it ends when it is a word."""
    index = offset - 1
    while index >= 0 and code[index].isspace():
        index -= 1
    if index < 0:
        return "", ""
    char = code[index]
    word = ""
    if char.isalnum() or char == "_":
        end = index
        while index >= 0 and (code[index].isalnum() or code[index] == "_"):
            index -= 1
        word = code[index + 1 : end + 1]
    return char, word


def find_named_casts(source: SourceFile) -> List[Tuple[int, str]]:
    return [(match.start(), match.group(1) or match.group(2)) for match in NAMED_CAST.finditer(source.code)]


def c_style_pattern(names: TypeNames) -> "re.Pattern[str]":
    qualifier = r"(?:(?:const|volatile|struct|enum|class)\s+)*"
    indirection = r"(?:\s*(?:\*|&|\bconst\b|\bvolatile\b))*"
    known = rf"(?:{BUILTIN_TYPE}|{FIXED_TYPE}|(?:{QUALIFIED_NAME}::)?(?:{names.for_c_style()}))"
    pointer = rf"{QUALIFIED_NAME}(?:\s*\bconst\b|\s*\bvolatile\b)*\s*[*&](?:\s*(?:[*&]|\bconst\b|\bvolatile\b))*"
    return re.compile(rf"\(\s*{qualifier}(?:{known}\b{indirection}|{pointer})\s*\)")


def find_c_style_casts(source: SourceFile, names: TypeNames) -> List[int]:
    found: List[int] = []
    for match in c_style_pattern(names).finditer(source.code):
        start = match.start()
        before_char, before_word = previous_significant(source.code, start)
        if before_word and before_word not in EXPRESSION_KEYWORDS:
            continue  # a call, a declarator or sizeof(...): the parenthesis is not an expression's
        if before_char == "]" or (before_char == ">" and start > 0 and source.code[start - 1] == ">"):
            continue  # a lambda parameter list or a template call
        if before_char == ")" and re.search(r"operator\s*\(\s*\)\s*$", source.code[max(0, start - 24) : start]):
            continue
        rest = source.code[match.end() : match.end() + 60]
        if not re.match(r"\s*(?:[A-Za-z0-9_(~!+*&'\"]|-(?!>)|::)", rest):
            continue  # nothing follows that a cast could convert
        word = re.match(r"\s*([A-Za-z_]\w*)", rest)
        if word and word.group(1) in DECLARATION_WORDS:
            continue
        found.append(start)
    return found


def functional_pattern(names: TypeNames) -> "re.Pattern[str]":
    builtin = BUILTIN_TYPE.replace("|void", "")
    qualification = r"(?:::)?(?:[A-Za-z_]\w*::)*"
    return re.compile(
        rf"(?<![\w.>~]){qualification}(?:{builtin}|{FIXED_TYPE}|{names.for_functional()})[ \t]*\("
    )


def find_functional_casts(source: SourceFile, names: TypeNames) -> List[int]:
    found: List[int] = []
    for match in functional_pattern(names).finditer(source.code):
        start = match.start()
        tail = source.code[match.end() : match.end() + 40]
        if re.match(r"\s*\)", tail) or re.match(r"\s*[*&^]", tail):
            continue  # T() is a zero value; T(*f)(...) and T(&r) are declarators
        _before_char, before_word = previous_significant(source.code, start)
        if before_word and before_word not in EXPRESSION_KEYWORDS:
            continue  # "Type name(" declares an object, "Type name(" in a parameter list too
        if re.search(r"\boperator\s*$", source.code[max(0, start - 24) : start]):
            continue
        statement = re.split(r"[;{}]", source.code[max(0, start - 160) : start])[-1]
        if re.search(r"\benum\b", statement):
            continue  # an enumeration's underlying type
        found.append(start)
    return found


def brace_content(code: str, open_offset: int) -> str:
    """The text between the brace at ``open_offset`` and its match."""
    depth = 0
    for index in range(open_offset, len(code)):
        if code[index] == "{":
            depth += 1
        elif code[index] == "}":
            depth -= 1
            if depth == 0:
                return code[open_offset + 1 : index]
    return code[open_offset + 1 :]


def is_constant_enum_brace(content: str, enum_names: Set[str], names: TypeNames) -> bool:
    """True when the braced value is fixed at compile time and belongs to the enumeration: empty, a
    numeric literal, or an enumerator of that enumeration (``Key::up``, or a bare ``up`` of an unscoped
    one). A bare variable, a member, a call, an index, or a qualified name that is not an enumerator
    (``config::gRuntime``) is a runtime value."""
    text = content.strip()
    if not text or re.fullmatch(r"[0-9][0-9A-Za-z_']*", text):
        return True
    match = re.fullmatch(r"(?:::)?((?:[A-Za-z_]\w*::)*)([A-Za-z_]\w*)", text)
    if match is None:
        return False
    qualifier = [part for part in match.group(1).split("::") if part]
    last = match.group(2)
    for enum_name in enum_names:
        if last not in names.enumerators.get(enum_name, set()):
            continue
        if qualifier and qualifier[-1] == enum_name:
            return True
        if not qualifier and enum_name not in names.scoped:
            return True
    return False


def is_plain_name(content: str) -> bool:
    """A bare or qualified identifier: the shape of ``raw`` and ``config::gRuntime``, not of ``a.b`` or ``f()``."""
    return re.fullmatch(r"\s*(?:::)?[A-Za-z_]\w*(?:::[A-Za-z_]\w*)*\s*", content) is not None


def in_enum_definition(code: str, start: int, before_word: str) -> bool:
    statement = re.split(r"[;{}]", code[max(0, start - 160) : start])[-1]
    return before_word in ("enum", "class", "struct") or re.search(r"\benum\b", statement) is not None


def find_enum_brace_casts(source: SourceFile, names: TypeNames) -> List[int]:
    """A brace conversion of an enumeration from a runtime value, in its three spellings: an expression
    (``Key{raw}``), a declaration (``const Key key{raw};``) and a member initializer (``: mKey{raw}``)."""
    found: List[int] = []
    if not names.enums:
        return found
    enum_alternation = names.for_enum_brace()
    expression = re.compile(rf"(?<![\w.>~])(?:::)?(?:[A-Za-z_]\w*::)*({enum_alternation})\s*\{{")
    declaration = re.compile(rf"(?<![\w.>~])(?:::)?(?:[A-Za-z_]\w*::)*({enum_alternation})\s+(\w+)\s*\{{")
    initializer = re.compile(r"[:,]\s*(\w+)\s*\{")
    for pattern, kind in ((expression, "expression"), (declaration, "declaration")):
        for match in pattern.finditer(source.code):
            start = match.start()
            _before_char, before_word = previous_significant(source.code, start)
            if in_enum_definition(source.code, start, before_word):
                continue
            content = brace_content(source.code, match.end() - 1)
            if kind == "declaration" and not is_plain_name(content):
                continue  # a member or a call may be a same-type copy; the audit cannot see types
            if not is_constant_enum_brace(content, {match.group(1)}, names):
                found.append(start)
    for match in initializer.finditer(source.code):
        member = match.group(1)
        content = brace_content(source.code, match.end() - 1)
        if (
            member in names.members
            and is_plain_name(content)
            and not is_constant_enum_brace(content, names.members[member], names)
        ):
            found.append(match.start(1))
    return found


def template_type_parameters(code: str, head_start: int) -> Tuple[Set[str], int]:
    """The type parameter names of the ``template <...>`` whose ``<`` is at ``head_start``, and the offset
    just after its ``>``. A parameter counts when it is introduced by ``typename`` or ``class``, or is
    constrained by a standard concept (``std::integral T``)."""
    depth = parens = 0
    end = head_start
    for end in range(head_start, len(code)):
        char = code[end]
        if char == "(":
            parens += 1
        elif char == ")":
            parens -= 1
        elif parens == 0 and char == "<":
            depth += 1
        elif parens == 0 and char == ">":
            depth -= 1
            if depth == 0:
                break
    text = code[head_start + 1 : end]
    parts: List[str] = []
    depth = parens = 0
    current: List[str] = []
    for char in text:
        if char in "(<{":
            depth += 1
        elif char in ")>}":
            depth -= 1
        if char == "," and depth == 0:
            parts.append("".join(current))
            current = []
        else:
            current.append(char)
    parts.append("".join(current))
    parameters: Set[str] = set()
    for part in parts:
        declaration = part.split("=", 1)[0].replace("...", " ")
        words = re.findall(r"[A-Za-z_][\w:]*", declaration)
        if len(words) < 2:
            continue
        introducer = words[0]
        if introducer in ("typename", "class") or (
            introducer.startswith("std::") and not introducer.endswith("_t") and not introducer.endswith("::byte")
        ):
            if "<" in declaration.split(words[-1])[0] and introducer not in ("typename", "class"):
                continue
            parameters.add(words[-1])
    return parameters, end + 1


def template_scope_end(code: str, start: int) -> int:
    """The offset where the declaration that begins at ``start`` ends: its ``;``, or the ``}`` closing its body."""
    depth = 0
    seen_body = False
    for index in range(start, len(code)):
        char = code[index]
        if char in "({[":
            depth += 1
            seen_body = seen_body or char == "{"
        elif char in ")}]":
            depth -= 1
            if depth == 0 and char == "}":
                return index
        elif char == ";" and depth == 0:
            return index
    return len(code)


def find_template_parameter_casts(source: SourceFile) -> List[int]:
    """``To(v)`` where ``To`` is a type parameter of the enclosing template: a functional cast whose
    target the compiler only learns at instantiation."""
    found: List[int] = []
    for head in re.finditer(r"\btemplate\s*<", source.code):
        parameters, after = template_type_parameters(source.code, head.end() - 1)
        if not parameters:
            continue
        scope = source.code[after : template_scope_end(source.code, after)]
        call = re.compile(rf"(?<![\w.>~])(?<!::)(?:{'|'.join(re.escape(name) for name in sorted(parameters))})[ \t]*\(")
        for match in call.finditer(scope):
            offset = after + match.start()
            tail = scope[match.end() : match.end() + 40]
            if re.match(r"\s*\)", tail) or re.match(r"\s*[*&^]", tail):
                continue  # T() is a zero value; T(*f)(...) and T(&r) are declarators
            _before_char, before_word = previous_significant(source.code, offset)
            if before_word and before_word not in EXPRESSION_KEYWORDS:
                continue
            if re.search(r"\boperator\s*$", source.code[max(0, offset - 24) : offset]):
                continue
            found.append(offset)
    return sorted(set(found))


MACRO_CAST = re.compile(
    r"^[ \t]*#[ \t]*define\b(?:[^\n]|\\\n)*?\b(static_cast|reinterpret_cast|const_cast|dynamic_cast|bit_cast|"
    r"launder|start_lifetime_as(?:_array)?)\b",
    re.MULTILINE,
)


def find_macro_casts(source: SourceFile) -> List[Tuple[int, str]]:
    """A ``#define`` whose body spells a named-cast keyword, so the cast can be written without it
    (``#define LITHE_AS static_cast``)."""
    return [(match.start(1), match.group(1)) for match in MACRO_CAST.finditer(source.code)]


def area_of(relative: str) -> str:
    """The reviewed area a file's named casts count against."""
    if relative.startswith("src/designer_preview/"):
        return "preview"
    if relative == "examples/efm32tg-stk3300-menu-1-complete/Devices/capacitive_position.hpp":
        return "tiny-gecko-complete-sensor"
    if relative.startswith("examples/efm32tg-stk3300-menu-1-complete/Platform/Win32/"):
        return "tiny-gecko-complete"
    if relative == "examples/efm32tg-stk3300-menu-1/Devices/capacitive_position.hpp":
        return "tiny-gecko-sensor"
    if relative.startswith("examples/efm32tg-stk3300-menu-1/Platform/Win32/"):
        return "tiny-gecko"
    if relative.startswith("examples/stm32h750b-dk-menu-1-complete/"):
        return "h750-menu"
    if relative.startswith("examples/stm32h750b-dk-sdr/"):
        return "h750-sdr"
    if relative.startswith("examples/stm32l4r9i-disco-menu-1/"):
        return "l4r9-menu"
    if relative.startswith("examples/stm32h750b-dk-starter-1-complete/"):
        return "completed-starter"
    if relative.startswith("examples/stm32h750b-dk-starter-1/"):
        return "starter"
    if relative.startswith("tools/designer/templates/simulator/"):
        return "simulator"
    return "core"


def tagged(source: SourceFile, line: int) -> bool:
    """True when the cast on ``line`` has the boundary tag on that line or on one of the two above."""
    return any(
        1 <= number <= len(source.raw_lines) and TAG in source.raw_lines[number - 1]
        for number in (line, line - 1, line - 2)
    )


def audit(
    root: Path,
    at_most: Optional[Dict[str, int]] = None,
    exact: Optional[Dict[str, int]] = None,
) -> Report:
    """Run every check over the tree under ``root``; the ceilings are parameters so the audit's own
    tests can run it on a small tree."""
    at_most = CEILINGS_AT_MOST if at_most is None else at_most
    exact = CEILINGS_EXACT if exact is None else exact
    report = Report()
    files, vendor_text = load(root, report)
    names = TypeNames(files, vendor_text)
    counts: Dict[str, int] = {area: 0 for area in list(CEILINGS_AT_MOST) + list(CEILINGS_EXACT)}
    seen: Set[Tuple[str, int, str]] = set()

    def refuse(source: SourceFile, line: int, kind: str) -> None:
        if (source.relative, line, kind) not in seen:
            seen.add((source.relative, line, kind))
            report.findings.append(Finding(source.relative, line, kind, source.line_text(line)))

    for source in files:
        area = area_of(source.relative)
        named_lines: Dict[int, str] = {}
        for offset, spelling in find_named_casts(source) + find_macro_casts(source):
            named_lines.setdefault(source.line_of(offset), spelling)
        for line, spelling in sorted(named_lines.items()):
            counts[area] += 1
            report.boundary_lines.append((source.relative, line, spelling))
            if area != "preview" and not tagged(source, line):
                refuse(source, line, "unreviewed explicit cast")
        for offset in find_c_style_casts(source, names):
            refuse(source, source.line_of(offset), "C-style cast")
        for offset in find_functional_casts(source, names):
            refuse(source, source.line_of(offset), "functional cast")
        for offset in find_template_parameter_casts(source):
            refuse(source, source.line_of(offset), "functional cast")
        for offset in find_enum_brace_casts(source, names):
            refuse(source, source.line_of(offset), "enumeration brace conversion of a runtime value")
    report.counts = counts
    for area, ceiling in at_most.items():
        if counts[area] > ceiling:
            report.findings.append(
                Finding("(ceiling)", 0, "cast footprint grew", f"{area}: {counts[area]} lines, reviewed ceiling is {ceiling}")
            )
    for area, boundary in exact.items():
        if counts[area] != boundary:
            report.findings.append(
                Finding(
                    "(ceiling)", 0, "cast boundary changed",
                    f"{area}: {counts[area]} lines, reviewed boundary is exactly {boundary}; review the whole boundary",
                )
            )
    report.findings.sort(key=lambda finding: (finding.path, finding.line, finding.kind))
    return report


def main(argv: Sequence[str]) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    parser.add_argument("--root", default=str(Path(__file__).resolve().parent.parent))
    parser.add_argument("--list", action="store_true", help="print every reviewed named-cast line")
    parser.add_argument("--list-skipped", action="store_true", help=f"print the files named in {SKIP_LIST}")
    arguments = parser.parse_args(argv)
    root = Path(arguments.root).resolve()
    if not root.is_dir():
        print(f"check_casts: not a folder: {root}", file=sys.stderr)
        return 2
    report = audit(root)
    if arguments.list_skipped:
        for relative in report.skipped_vendor:
            print(relative)
        return 0
    if arguments.list:
        for relative, line, spelling in report.boundary_lines:
            print(f"{relative}:{line}: {spelling}")
    for finding in report.findings:
        print(finding.describe(), file=sys.stderr)
    summary = ", ".join(f"{area} {count}" for area, count in sorted(report.counts.items()) if count)
    print(
        f"LitheView cast audit: {report.scanned} files scanned, {len(report.skipped_vendor)} files skipped "
        f"by {SKIP_LIST}, named-cast lines: {summary}"
    )
    if report.findings:
        print(f"LitheView cast audit FAILED: {len(report.findings)} finding(s)", file=sys.stderr)
        return 1
    print("LitheView cast audit passed")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
