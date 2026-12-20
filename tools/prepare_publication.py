# SPDX-FileCopyrightText: 2026 Paul R. Decker
# SPDX-License-Identifier: GPL-3.0-only

"""L9: prepare a publication of this repository to the public LiTheView. It never performs one.

Given a commit of this repository the script

1. builds the tree that would be published: the commit's tree minus the withheld files named in
   tools/publication-deny-list.json (one reason per entry),
2. writes that tree, a manifest and the report into the output folder, and nowhere else,
3. prints the tree difference against a public commit: files added, removed and changed,
4. checks that the version in the tree (LITHEVIEW_VERSION in CMakeLists.txt) is a minor-version
   bump over the newest v0.x tag it is given,
5. lists the files the published tree would still carry that mention a private marker, for review.

What it cannot do, by construction: the only git commands it can run are reads of the repository
(rev-parse, ls-tree, cat-file), a read of the public repository's tag names (tag --list, or
ls-remote --tags), and, for --fetch-public only, an init and a fetch that run inside the output
folder. Nothing here sends anything to a remote, creates a tag or a commit, or writes outside
the output folder. tests/scripts/test_prepare_publication.py asserts that.

The public repository is read in one of two ways, both for comparison only:
  --public-repo PATH --public-commit REV   a local clone that you already have;
  --fetch-public [URL] [--public-ref REF]  a fetch into <output>/public-scratch (default URL
                                           https://github.com/kg7hf/LiTheView.git, ref main).

Exit codes: 0 prepared, no findings; 1 a finding (see the report); 2 a tool, repository or
deny-list problem.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

DEFAULT_DENY_LIST = "tools/publication-deny-list.json"
DEFAULT_PUBLIC_URL = "https://github.com/kg7hf/LiTheView.git"
DEFAULT_PUBLIC_REF = "main"
DENY_LIST_FORMAT = 1
STATUSES = ("proposed", "confirmed")
KINDS = ("file", "directory")
VERSION_FILE = "CMakeLists.txt"
VERSION_PATTERN = re.compile(r"^\s*set\(\s*LITHEVIEW_VERSION\s+(\d+)\.(\d+)\.(\d+)\s*\)", re.MULTILINE)
PUBLIC_TAG_PATTERN = re.compile(r"^v0\.(\d+)\.(\d+)$")
GITLINK_MODE = "160000"
SYMLINK_MODE = "120000"
FILE_MODES = ("100644", "100755", SYMLINK_MODE, GITLINK_MODE)
MARKER_TEXT_LIMIT = 1_000_000
MARKER_LINES_SHOWN = 3


class ToolError(Exception):
    """A problem with the tool, a repository or an input file (exit 2)."""


# --- the only way to run git ------------------------------------------------

# Reads only. "tag" is allowed as `tag --list <pattern>`, "init" and "fetch" only inside the output
# folder; see Git.validate. Nothing else can be run: there is no entry for anything that writes to
# a remote, to refs or to the object store of a repository outside the output folder.
READ_ONLY_COMMANDS = ("rev-parse", "ls-tree", "cat-file", "ls-remote")
OUTPUT_ONLY_COMMANDS = ("init", "fetch")
ALLOWED_COMMANDS = READ_ONLY_COMMANDS + ("tag",) + OUTPUT_ONLY_COMMANDS
FORBIDDEN_OPTIONS = ("--force", "-f", "--delete", "-d", "--mirror", "--prune", "--receive-pack", "--upload-pack")


class Git:
    """Runs git. Every command is checked against the allow-list before it starts."""

    def __init__(self, output: Path) -> None:
        self.output = output.resolve()

    def validate(self, argv: Sequence[str]) -> None:
        if len(argv) < 2 or argv[0] != "git":
            raise ToolError(f"refusing to run: {list(argv)}")
        index = 1
        directory: Optional[str] = None
        if argv[index] == "-C":
            if len(argv) < index + 3:
                raise ToolError(f"refusing to run: {list(argv)}")
            directory = argv[index + 1]
            index += 2
        command = argv[index]
        rest = list(argv[index + 1 :])
        if command not in ALLOWED_COMMANDS:
            raise ToolError(f"refusing to run 'git {command}': not an allowed command")
        for option in rest:
            if option in FORBIDDEN_OPTIONS or option.startswith("--force") or option.startswith("--receive-pack"):
                raise ToolError(f"refusing to run 'git {command} {option}'")
        if command == "tag" and (rest[:1] != ["--list"] or len(rest) != 2):
            raise ToolError("refusing to run 'git tag' other than 'git tag --list <pattern>'")
        if command == "ls-remote" and rest[:1] != ["--tags"]:
            raise ToolError("refusing to run 'git ls-remote' other than 'git ls-remote --tags <url> <pattern>'")
        if command == "init":
            if directory is not None or len(rest) != 2 or rest[0] != "-q":
                raise ToolError("refusing to run 'git init' other than 'git init -q <folder inside the output>'")
            self.require_inside_output(Path(rest[1]), "git init")
        if command == "fetch":
            if directory is None:
                raise ToolError("refusing to run 'git fetch' without -C <folder inside the output>")
            self.require_inside_output(Path(directory), "git fetch")

    def require_inside_output(self, path: Path, what: str) -> None:
        resolved = path.resolve()
        try:
            resolved.relative_to(self.output)
        except ValueError as error:
            raise ToolError(f"refusing {what}: {resolved} is outside the output folder {self.output}") from error

    def run(self, argv: Sequence[str]) -> bytes:
        self.validate(argv)
        try:
            result = subprocess.run(list(argv), capture_output=True, check=False)
        except OSError as error:
            raise ToolError(f"cannot run git: {error}") from error
        if result.returncode != 0:
            message = result.stderr.decode("utf-8", errors="replace").strip()
            raise ToolError(f"{' '.join(argv)} failed: {message}")
        return result.stdout

    def read(self, repository: Path, *arguments: str) -> bytes:
        return self.run(["git", "-C", str(repository), *arguments])

    def start_blob_reader(self, repository: Path) -> "BlobReader":
        argv = ["git", "-C", str(repository), "cat-file", "--batch"]
        self.validate(argv)
        try:
            process = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        except OSError as error:
            raise ToolError(f"cannot run git: {error}") from error
        return BlobReader(process)


class BlobReader:
    """Reads blobs one at a time through a single `git cat-file --batch` process."""

    def __init__(self, process: "subprocess.Popen[bytes]") -> None:
        self.process = process

    def read(self, sha: str) -> bytes:
        assert self.process.stdin is not None and self.process.stdout is not None
        self.process.stdin.write(sha.encode("ascii") + b"\n")
        self.process.stdin.flush()
        header = self.process.stdout.readline().decode("ascii", errors="replace").split()
        if len(header) != 3 or header[1] != "blob":
            raise ToolError(f"cannot read blob {sha}: {' '.join(header)}")
        size = int(header[2])
        data = self.process.stdout.read(size)
        self.process.stdout.read(1)
        if len(data) != size:
            raise ToolError(f"short read of blob {sha}")
        return data

    def close(self) -> None:
        if self.process.stdin is not None:
            self.process.stdin.close()
        self.process.wait()
        if self.process.stdout is not None:
            self.process.stdout.close()
        if self.process.stderr is not None:
            self.process.stderr.close()


# --- paths ------------------------------------------------------------------


def validate_relative_path(path: str, what: str) -> str:
    if not path or path.startswith("/") or "\\" in path or ":" in path or "\0" in path:
        raise ToolError(f"{what}: not a plain relative path: {path!r}")
    parts = path.split("/")
    for part in parts:
        if part in ("", ".", "..") or part.lower() == ".git":
            raise ToolError(f"{what}: unsafe path component in {path!r}")
    return path


# --- trees ------------------------------------------------------------------


@dataclass(frozen=True)
class Entry:
    mode: str
    sha: str


Tree = Dict[str, Entry]


def read_tree(git: Git, repository: Path, revision: str) -> Tree:
    """All files of a commit (and its gitlinks), by path."""
    raw = git.read(repository, "ls-tree", "-r", "-z", "--full-tree", revision)
    tree: Tree = {}
    for record in raw.split(b"\0"):
        if not record:
            continue
        try:
            header, path_bytes = record.split(b"\t", 1)
            mode, kind, sha = header.decode("ascii").split()
            path = path_bytes.decode("utf-8")
        except (ValueError, UnicodeDecodeError) as error:
            raise ToolError(f"cannot read a tree entry of {revision}: {record!r}") from error
        if mode not in FILE_MODES:
            raise ToolError(f"unexpected tree entry mode {mode} ({kind}) for {path}")
        tree[path] = Entry(mode, sha)
    return tree


def tree_id(tree: Tree) -> str:
    """The git tree object id of a set of files, computed without writing anything."""

    def build(items: Dict[str, Entry]) -> str:
        files: Dict[str, Entry] = {}
        folders: Dict[str, Dict[str, Entry]] = {}
        for path, entry in items.items():
            head, separator, tail = path.partition("/")
            if separator:
                folders.setdefault(head, {})[tail] = entry
            else:
                files[head] = entry
        records: List[Tuple[bytes, bytes]] = []
        for name, entry in files.items():
            mode = entry.mode.lstrip("0").encode("ascii")
            records.append((name.encode("utf-8"), mode + b" " + name.encode("utf-8") + b"\0" + bytes.fromhex(entry.sha)))
        for name, children in folders.items():
            records.append(
                (name.encode("utf-8") + b"/", b"40000 " + name.encode("utf-8") + b"\0" + bytes.fromhex(build(children)))
            )
        records.sort(key=lambda record: record[0])
        body = b"".join(record[1] for record in records)
        return hashlib.sha1(b"tree %d\0" % len(body) + body).hexdigest()

    return build(tree)


def compare_trees(published: Tree, public: Tree) -> Tuple[List[str], List[str], List[str]]:
    added = sorted(path for path in published if path not in public)
    removed = sorted(path for path in public if path not in published)
    changed = sorted(path for path in published if path in public and published[path] != public[path])
    return added, removed, changed


def same_lines(data: bytes) -> bytes:
    """The bytes with CRLF and LF line endings made alike, for comparing two copies of a file."""
    return b"\n".join(data.splitlines())


# --- the deny-list ----------------------------------------------------------


@dataclass(frozen=True)
class Withheld:
    path: str
    kind: str
    reason: str
    status: str

    def matches(self, path: str) -> bool:
        return path == self.path if self.kind == "file" else path.startswith(self.path + "/")


@dataclass(frozen=True)
class Marker:
    text: str
    reason: str


def parse_deny_list(text: str, origin: str) -> Tuple[List[Withheld], List[Marker]]:
    try:
        document = json.loads(text)
    except json.JSONDecodeError as error:
        raise ToolError(f"{origin}: not valid JSON: {error}") from error
    if not isinstance(document, dict) or document.get("format") != DENY_LIST_FORMAT:
        raise ToolError(f"{origin}: expected an object with 'format': {DENY_LIST_FORMAT}")
    withheld: List[Withheld] = []
    seen = set()
    entries = document.get("withheld")
    if not isinstance(entries, list):
        raise ToolError(f"{origin}: 'withheld' must be a list")
    for number, item in enumerate(entries, start=1):
        where = f"{origin}: withheld entry {number}"
        if not isinstance(item, dict) or set(item) != {"path", "kind", "reason", "status"}:
            raise ToolError(f"{where}: needs exactly path, kind, reason and status")
        path, kind, reason, status = item["path"], item["kind"], item["reason"], item["status"]
        if not all(isinstance(value, str) for value in (path, kind, reason, status)):
            raise ToolError(f"{where}: every field must be a string")
        validate_relative_path(path, where)
        if kind not in KINDS:
            raise ToolError(f"{where}: kind must be one of {', '.join(KINDS)}")
        if status not in STATUSES:
            raise ToolError(f"{where}: status must be one of {', '.join(STATUSES)}")
        if not reason.strip():
            raise ToolError(f"{where}: the reason is empty")
        if (path, kind) in seen:
            raise ToolError(f"{where}: {path} is listed twice")
        seen.add((path, kind))
        withheld.append(Withheld(path, kind, reason.strip(), status))
    markers: List[Marker] = []
    marker_items = document.get("markers", [])
    if not isinstance(marker_items, list):
        raise ToolError(f"{origin}: 'markers' must be a list")
    for number, item in enumerate(marker_items, start=1):
        where = f"{origin}: marker {number}"
        if not isinstance(item, dict) or set(item) != {"text", "reason"}:
            raise ToolError(f"{where}: needs exactly text and reason")
        if not all(isinstance(item[key], str) and item[key].strip() for key in ("text", "reason")):
            raise ToolError(f"{where}: text and reason must be non-empty strings")
        markers.append(Marker(item["text"], item["reason"].strip()))
    return withheld, markers


def apply_deny_list(tree: Tree, withheld: Iterable[Withheld]) -> Tuple[Tree, Dict[Withheld, List[str]]]:
    removed: Dict[Withheld, List[str]] = {entry: [] for entry in withheld}
    kept: Tree = {}
    for path, entry in tree.items():
        hits = [item for item in removed if item.matches(path)]
        if hits:
            for item in hits:
                removed[item].append(path)
        else:
            kept[path] = entry
    return kept, removed


# --- the version ------------------------------------------------------------


def parse_version(cmake_text: str) -> Optional[Tuple[int, int, int]]:
    match = VERSION_PATTERN.search(cmake_text)
    return None if match is None else (int(match.group(1)), int(match.group(2)), int(match.group(3)))


def check_version(version: Optional[Tuple[int, int, int]], tags: Sequence[str]) -> Tuple[List[str], List[str]]:
    """Findings and notes: the version must be a minor-version bump over the newest v0.x tag."""
    findings: List[str] = []
    notes: List[str] = []
    if version is None:
        return [f"VERSION not found: no 'set(LITHEVIEW_VERSION x.y.z)' in {VERSION_FILE}"], notes
    major, minor, patch = version
    text = f"{major}.{minor}.{patch}"
    known = sorted(
        (int(match.group(1)), int(match.group(2)))
        for match in (PUBLIC_TAG_PATTERN.match(tag) for tag in tags)
        if match is not None
    )
    if major != 0:
        findings.append(f"VERSION {text}: the public tags are v0.x; the major version must be 0")
    elif not known:
        notes.append(f"no v0.x tag given: nothing to bump from; this publication would be v{text}")
    else:
        newest_minor, newest_patch = known[-1]
        newest = f"v0.{newest_minor}.{newest_patch}"
        if minor == newest_minor + 1 and patch == 0:
            notes.append(f"version {text} is a minor bump over {newest}; the tag would be v{text}")
        else:
            findings.append(
                f"VERSION {text} is not a minor-version bump over {newest}; expected 0.{newest_minor + 1}.0"
            )
    return findings, notes


# --- markers ----------------------------------------------------------------


def scan_markers(data: bytes, markers: Sequence[Marker]) -> Dict[str, List[int]]:
    """Line numbers of each marker in one file; binary and very large files are skipped."""
    if len(data) > MARKER_TEXT_LIMIT or b"\0" in data[:8000]:
        return {}
    text = data.decode("utf-8", errors="replace")
    found: Dict[str, List[int]] = {}
    for number, line in enumerate(text.splitlines(), start=1):
        for marker in markers:
            if marker.text in line:
                found.setdefault(marker.text, []).append(number)
    return found


# --- the output folder ------------------------------------------------------

WRITER_FUNCTIONS = ("prepare_output_folder", "write_output_file")


def prepare_output_folder(output: Path) -> Path:
    """The output folder must not exist or must be empty; it is created if needed."""
    if output.exists():
        if not output.is_dir() or any(output.iterdir()):
            raise ToolError(f"the output folder must not exist or must be empty: {output}")
    else:
        output.mkdir(parents=True)
    return output.resolve()


def write_output_file(output: Path, relative: str, data: bytes) -> None:
    """The single place a file is written. It refuses anything that would land outside the folder."""
    validate_relative_path(relative, "output path")
    target = (output / relative).resolve()
    try:
        target.relative_to(output.resolve())
    except ValueError as error:
        raise ToolError(f"refusing to write outside the output folder: {relative}") from error
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)


# --- the public repository --------------------------------------------------


def parse_tag_names(listing: str) -> List[str]:
    names = []
    for line in listing.splitlines():
        name = line.split("\t")[-1].strip()
        if name.startswith("refs/tags/"):
            name = name[len("refs/tags/") :]
        if name and not name.endswith("^{}"):
            names.append(name)
    return names


def fetch_public(git: Git, output: Path, url: str, ref: str) -> Tuple[Path, str, List[str]]:
    if url.startswith("-") or ref.startswith("-"):
        raise ToolError("the public URL and ref must not start with '-'")
    scratch = output / "public-scratch"
    git.run(["git", "init", "-q", str(scratch)])
    git.run(["git", "-C", str(scratch), "fetch", "--no-tags", "--depth=1", url, ref])
    commit = git.read(scratch, "rev-parse", "--verify", "FETCH_HEAD^{commit}").decode("ascii").strip()
    listing = git.run(["git", "ls-remote", "--tags", url, "v0.*"]).decode("utf-8", errors="replace")
    return scratch, commit, parse_tag_names(listing)


# --- the report -------------------------------------------------------------


@dataclass
class Report:
    lines: List[str]
    findings: List[str]

    def say(self, line: str = "") -> None:
        self.lines.append(line)

    def finding(self, text: str) -> None:
        self.findings.append(text)
        self.lines.append(f"FINDING: {text}")


def list_in_working_tree(git: Git, repository: Path) -> Tuple[bool, Optional[bytes]]:
    """(has a working tree, the deny-list file in it or None when it is not there).

    The working tree's root comes from git, so running from a subfolder of the repository (tools/,
    say) looks at the same file as running from the root.
    """
    if git.read(repository, "rev-parse", "--is-bare-repository").strip() == b"true":
        return False, None
    root = Path(git.read(repository, "rev-parse", "--show-toplevel").decode("utf-8", errors="replace").strip())
    path = root / DEFAULT_DENY_LIST
    try:
        return True, path.read_bytes()
    except FileNotFoundError:
        return True, None
    except OSError as error:
        raise ToolError(f"cannot read the deny-list {path}: {error}") from error


def emit_report(report: Report, output: Path, manifest: Optional[List[str]]) -> int:
    """Write report.txt (and manifest.txt when there is one), print the report, return the exit code."""
    if manifest is not None:
        write_output_file(output, "manifest.txt", ("\n".join(manifest) + "\n").encode("utf-8"))
    text = "\n".join(report.lines) + "\n"
    write_output_file(output, "report.txt", text.encode("utf-8"))
    sys.stdout.flush()
    sys.stdout.buffer.write(text.encode("utf-8", errors="replace"))
    sys.stdout.buffer.flush()
    return 1 if report.findings else 0


def parse_arguments(argv: Sequence[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Prepare a publication of this repository; never performs one.")
    parser.add_argument("--repository", default=".", help="this repository (default: current directory)")
    parser.add_argument("--commit", default="HEAD", help="the commit to publish (default: HEAD)")
    parser.add_argument("--output", required=True, help="output folder: must not exist or be empty; the only place written")
    parser.add_argument(
        "--deny-list",
        help=f"a deny-list file to use instead of {DEFAULT_DENY_LIST} as it is in the commit; "
        "the run fails when it differs from the commit's copy",
    )
    parser.add_argument("--public-repo", help="a local clone of the public repository, read for comparison only")
    parser.add_argument("--public-commit", help="the public commit to compare with (with --public-repo)")
    parser.add_argument(
        "--fetch-public",
        nargs="?",
        const=DEFAULT_PUBLIC_URL,
        metavar="URL",
        help=f"fetch the public repository into <output>/public-scratch (default URL {DEFAULT_PUBLIC_URL})",
    )
    parser.add_argument("--public-ref", default=DEFAULT_PUBLIC_REF, help=f"the ref to fetch (default: {DEFAULT_PUBLIC_REF})")
    parser.add_argument(
        "--public-tag",
        action="append",
        default=[],
        help="a public tag name, repeatable; replaces reading the tag names from the public repository",
    )
    parser.add_argument("--require-confirmed", action="store_true", help="fail while any deny-list entry is still 'proposed'")
    parser.add_argument("--fail-on-markers", action="store_true", help="fail when a marker is found in the published tree")
    return parser.parse_args(argv)


def run(argv: Sequence[str]) -> int:
    arguments = parse_arguments(argv)
    if arguments.fetch_public is not None and arguments.public_repo:
        raise ToolError("give --public-repo or --fetch-public, not both")
    if arguments.public_repo and not arguments.public_commit:
        raise ToolError("--public-repo needs --public-commit")

    repository = Path(arguments.repository).resolve()
    if not repository.is_dir():
        raise ToolError(f"repository folder not found: {repository}")
    git = Git(Path(arguments.output))
    report = Report([], [])

    object_format = git.read(repository, "rev-parse", "--show-object-format").decode("ascii").strip()
    if object_format != "sha1":
        raise ToolError(f"only sha1 repositories are supported, not {object_format}")
    commit = git.read(repository, "rev-parse", "--verify", f"{arguments.commit}^{{commit}}").decode("ascii").strip()
    full_tree = read_tree(git, repository, commit)
    for path in full_tree:
        validate_relative_path(path, "tree entry")

    # The deny-list is read from the commit being published, so that a checkout on another branch
    # cannot publish with a different list. A file given with --deny-list must match the commit's copy.
    committed_list = full_tree.get(DEFAULT_DENY_LIST)
    committed_bytes = None if committed_list is None else git.read(repository, "cat-file", "blob", committed_list.sha)
    list_differs = False
    if arguments.deny_list is None:
        if committed_bytes is None:
            raise ToolError(f"commit {commit[:12]} has no {DEFAULT_DENY_LIST}; pass --deny-list to use a file")
        deny_bytes, deny_source = committed_bytes, f"{DEFAULT_DENY_LIST} as committed in {commit[:12]}"
        has_working_tree, working_bytes = list_in_working_tree(git, repository)
        if has_working_tree and (working_bytes is None or same_lines(working_bytes) != same_lines(committed_bytes)):
            list_differs = True
            report.finding(
                f"DENY-LIST DIFFERS: {DEFAULT_DENY_LIST} in the checkout is not the one committed in {commit[:12]} "
                "(edited and not committed, deleted, or a different commit is checked out). Commit the list, or "
                "check out the commit being published, then run again with an empty output folder "
                f"(this refused run wrote only report.txt into {arguments.output})"
            )
    else:
        deny_path = Path(arguments.deny_list)
        if not deny_path.is_absolute():
            deny_path = repository / deny_path
        try:
            deny_bytes = deny_path.read_bytes()
        except OSError as error:
            raise ToolError(f"cannot read the deny-list {deny_path}: {error}") from error
        deny_source = f"file {deny_path}"
        if committed_bytes is not None and same_lines(committed_bytes) != same_lines(deny_bytes):
            list_differs = True
            report.finding(
                f"DENY-LIST DIFFERS: {deny_path} is not the {DEFAULT_DENY_LIST} committed in {commit[:12]}; "
                f"use the committed list, then run again with an empty output folder (this refused run wrote only report.txt into {arguments.output})"
            )
    withheld, markers = parse_deny_list(deny_bytes.decode("utf-8", errors="replace"), deny_source)

    output = prepare_output_folder(Path(arguments.output))
    if list_differs:
        # What would be published depends on which list is meant, so nothing is built from either.
        report.say(f"Publication NOT prepared from commit {commit}: the deny-list is not the committed one")
        report.say("tree/ and manifest.txt were not written; no tree id or comparison is reported")
        report.say("nothing was pushed, tagged or written outside the output folder")
        report.say("FINDINGS: " + str(len(report.findings)))
        return emit_report(report, output, None)

    published, removed = apply_deny_list(full_tree, withheld)
    report.say(f"Publication prepared from commit {commit}")
    deny_digest = hashlib.sha256(deny_bytes).hexdigest()[:16]
    report.say(f"deny-list: {deny_source} (sha256 {deny_digest}), {len(withheld)} entries, "
               f"{sum(1 for item in withheld if item.status == 'proposed')} still proposed")
    report.say(f"files in the commit: {len(full_tree)}; withheld: {len(full_tree) - len(published)}; to publish: {len(published)}")
    report.say(f"tree id of the published tree: {tree_id(published)}")
    report.say(f"tree id of the commit:         {git.read(repository, 'rev-parse', commit + '^{tree}').decode('ascii').strip()}")
    report.say()
    report.say("Withheld:")
    for item in withheld:
        paths = removed[item]
        report.say(f"  [{item.status}] {item.path}{'/' if item.kind == 'directory' else ''}: {len(paths)} file(s): {item.reason}")
        if not paths:
            report.finding(f"DEAD ENTRY {item.path}: matches nothing in {commit[:12]}; remove it, or find where the file went")
        if item.status == "proposed" and arguments.require_confirmed:
            report.finding(f"UNCONFIRMED {item.path}: still 'proposed'; the owner has to confirm it")

    # Version.
    cmake = published.get(VERSION_FILE)
    version = None
    reader = git.start_blob_reader(repository)
    try:
        if cmake is not None:
            version = parse_version(reader.read(cmake.sha).decode("utf-8", errors="replace"))

        # The public repository, for comparison only.
        tags: List[str] = list(arguments.public_tag)
        public_repo: Optional[Path] = None
        public_commit = ""
        if arguments.fetch_public is not None:
            public_repo, public_commit, fetched_tags = fetch_public(git, output, arguments.fetch_public, arguments.public_ref)
            tags = tags or fetched_tags
        elif arguments.public_repo:
            public_repo = Path(arguments.public_repo).resolve()
            public_commit = git.read(public_repo, "rev-parse", "--verify", f"{arguments.public_commit}^{{commit}}").decode("ascii").strip()
            if not tags:
                tags = parse_tag_names(git.read(public_repo, "tag", "--list", "v0.*").decode("utf-8", errors="replace"))

        report.say()
        if public_repo is None:
            report.say("Tree difference: not computed (no public repository given)")
        else:
            public_tree = read_tree(git, public_repo, public_commit)
            added, removed_paths, changed = compare_trees(published, public_tree)
            report.say(f"Tree difference against public commit {public_commit}:")
            report.say(f"  public tree id: {git.read(public_repo, 'rev-parse', public_commit + '^{tree}').decode('ascii').strip()}")
            report.say(f"  added {len(added)}, removed {len(removed_paths)}, changed {len(changed)}")
            for label, paths in (("A", added), ("D", removed_paths), ("M", changed)):
                for path in paths:
                    report.say(f"  {label} {path}")
            if not (added or removed_paths or changed):
                report.say("  identical: there is nothing to publish")

        report.say()
        version_findings, version_notes = check_version(version, tags)
        shown = ", ".join(sorted(tags)) if tags else "none"
        report.say(f"Version check (public v0.x tags given: {shown}):")
        for note in version_notes:
            report.say(f"  {note}")
        for text in version_findings:
            report.finding(text)

        # The tree itself, and the marker scan, in one pass over the blobs.
        report.say()
        manifest: List[str] = []
        marker_hits: Dict[str, Dict[str, List[int]]] = {}
        for path in sorted(published):
            entry = published[path]
            manifest.append(f"{entry.mode} {entry.sha} {path}")
            if entry.mode == GITLINK_MODE:
                continue
            data = reader.read(entry.sha)
            write_output_file(output, "tree/" + path, data)
            if markers:
                for text, lines in scan_markers(data, markers).items():
                    marker_hits.setdefault(text, {})[path] = lines
    finally:
        reader.close()

    report.say(f"Markers in the published tree ({len(markers)} configured):")
    for marker in markers:
        files = marker_hits.get(marker.text, {})
        report.say(f"  '{marker.text}': {len(files)} file(s) [{marker.reason}]")
        for path in sorted(files):
            shown_lines = ",".join(str(number) for number in files[path][:MARKER_LINES_SHOWN])
            report.say(f"    REVIEW {path}:{shown_lines}")
        if files and arguments.fail_on_markers:
            report.finding(f"MARKER '{marker.text}' in {len(files)} file(s) of the published tree")

    gitlinks = sum(1 for entry in published.values() if entry.mode == GITLINK_MODE)
    symlinks = sum(1 for entry in published.values() if entry.mode == SYMLINK_MODE)
    report.say()
    report.say(f"written to {output}: tree/ ({len(published) - gitlinks} files), manifest.txt ({len(published)} entries, "
               f"{gitlinks} submodule pins not materialised, {symlinks} symlinks written as plain files), report.txt")
    report.say("nothing was pushed, tagged or written outside the output folder")
    report.say("FINDINGS: " + (str(len(report.findings)) if report.findings else "none"))

    return emit_report(report, output, manifest)


def main(argv: Sequence[str]) -> int:
    try:
        return run(argv)
    except ToolError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
