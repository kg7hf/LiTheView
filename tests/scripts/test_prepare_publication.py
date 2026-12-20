# SPDX-FileCopyrightText: 2026 Paul R. Decker
# SPDX-License-Identifier: GPL-3.0-only

"""Tests for tools/prepare_publication.py. Run: python -m unittest discover -s tests/scripts -v"""

from __future__ import annotations

import ast
import hashlib
import io
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

REPOSITORY = Path(__file__).resolve().parents[2]
TOOL = REPOSITORY / "tools" / "prepare_publication.py"
sys.path.insert(0, str(REPOSITORY / "tools"))

import prepare_publication as gate  # noqa: E402


def remove_tree(path) -> None:
    """Delete a folder, including git's read-only object files, and fail loudly if it cannot."""

    def clear_read_only(function, name, _error) -> None:
        os.chmod(name, stat.S_IWRITE)
        function(name)

    if sys.version_info >= (3, 12):
        shutil.rmtree(path, onexc=clear_read_only)
    else:
        shutil.rmtree(path, onerror=clear_read_only)


def git(directory: Path, *arguments: str) -> str:
    result = subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-C", str(directory), *arguments],
        check=True,
        capture_output=True,
        text=True,
    )
    return result.stdout.strip()


def write(directory: Path, relative: str, text: str) -> None:
    path = directory / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))


def make_repository(directory: Path, files: dict, message: str = "c") -> str:
    directory.mkdir(parents=True, exist_ok=True)
    if not (directory / ".git").exists():
        git(directory, "init", "-q", "-b", "main")
    for relative, text in files.items():
        write(directory, relative, text)
    git(directory, "add", "-A")
    git(directory, "commit", "-q", "-m", message)
    return git(directory, "rev-parse", "HEAD")


def deny_list(*entries: tuple, markers: tuple = ()) -> str:
    return json.dumps(
        {
            "format": 1,
            "withheld": [
                {"path": path, "kind": kind, "status": status, "reason": reason}
                for path, kind, status, reason in entries
            ],
            "markers": [{"text": text, "reason": reason} for text, reason in markers],
        }
    )


def digest_folder(directory: Path) -> dict:
    """Every file under a folder, .git included, by relative path."""
    return {
        path.relative_to(directory).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(directory.rglob("*"))
        if path.is_file()
    }


class PathTests(unittest.TestCase):
    def test_plain_relative_paths_are_accepted(self) -> None:
        for path in ("a", "a/b.txt", "docs/AI/INDEX.md", ".gitignore", "a b/c d"):
            self.assertEqual(gate.validate_relative_path(path, "t"), path)

    def test_unsafe_paths_are_refused(self) -> None:
        for path in ("", "/a", "a/../b", "..", "./a", "a//b", "a/", "a\\b", "C:/a", ".git/config", "x/.GIT/y", "a\0b"):
            with self.assertRaises(gate.ToolError, msg=repr(path)):
                gate.validate_relative_path(path, "t")


class GitGuardTests(unittest.TestCase):
    def setUp(self) -> None:
        self.output = Path(tempfile.mkdtemp())
        self.addCleanup(remove_tree, self.output)
        self.git = gate.Git(self.output)

    def refuse(self, *argv: str) -> None:
        with self.assertRaises(gate.ToolError, msg=repr(argv)):
            self.git.validate(argv)

    def test_the_reads_are_allowed(self) -> None:
        for argv in (
            ["git", "-C", "r", "rev-parse", "HEAD"],
            ["git", "-C", "r", "ls-tree", "-r", "-z", "HEAD"],
            ["git", "-C", "r", "cat-file", "--batch"],
            ["git", "-C", "r", "tag", "--list", "v0.*"],
            ["git", "ls-remote", "--tags", "https://example.invalid/x.git", "v0.*"],
        ):
            self.git.validate(argv)

    def test_writes_to_a_remote_or_to_refs_are_refused(self) -> None:
        for command in ("push", "commit", "remote", "update-ref", "send-pack", "config", "mktree", "write-tree",
                        "hash-object", "checkout", "reset", "gc", "clone", "pull", "add", "branch", "stash"):
            self.refuse("git", "-C", "r", command)
        self.refuse("git", "-C", "r", "push", "--force", "origin", "main")
        self.refuse("git", "push")

    def test_a_tag_may_only_be_listed(self) -> None:
        self.refuse("git", "-C", "r", "tag", "v0.5.0")
        self.refuse("git", "-C", "r", "tag", "-a", "v0.5.0", "-m", "x")
        self.refuse("git", "-C", "r", "tag", "-d", "v0.5.0")
        self.refuse("git", "-C", "r", "tag", "--list")
        self.refuse("git", "-C", "r", "tag", "--list", "a", "b")

    def test_ls_remote_may_only_list_tags(self) -> None:
        self.refuse("git", "ls-remote", "https://example.invalid/x.git")

    def test_init_and_fetch_only_work_inside_the_output_folder(self) -> None:
        inside = str(self.output / "public-scratch")
        self.git.validate(["git", "init", "-q", inside])
        self.git.validate(["git", "-C", inside, "fetch", "--no-tags", "--depth=1", "https://example.invalid/x.git", "main"])
        outside = str(self.output.parent / "elsewhere")
        self.refuse("git", "init", "-q", outside)
        self.refuse("git", "-C", outside, "fetch", "--no-tags", "https://example.invalid/x.git", "main")
        self.refuse("git", "fetch", "https://example.invalid/x.git", "main")
        self.refuse("git", "-C", "r", "init")
        self.refuse("git", "init", outside)
        self.refuse("git", "-C", str(self.output / ".." / "x"), "fetch", "u", "main")

    def test_force_style_options_are_refused_everywhere(self) -> None:
        for option in ("--force", "-f", "--delete", "-d", "--mirror", "--prune", "--force-with-lease", "--receive-pack=x"):
            self.refuse("git", "-C", "r", "rev-parse", option)

    def test_the_runner_refuses_push_and_tag_before_any_process_starts(self) -> None:
        def no_process(*args, **kwargs):
            raise AssertionError(f"a process was started: {args}")

        with mock.patch.object(gate.subprocess, "run", no_process), mock.patch.object(gate.subprocess, "Popen", no_process):
            for argv in (
                ["git", "-C", "r", "push", "origin", "main"],
                ["git", "push", "--force"],
                ["git", "-C", "r", "tag", "v0.5.0"],
                ["git", "-C", "r", "tag", "-a", "v0.5.0", "-m", "x"],
                ["git", "-C", "r", "commit", "-m", "x"],
                ["git", "-C", "r", "remote", "add", "x", "u"],
                ["git", "-C", "r", "show", "HEAD"],
            ):
                with self.assertRaises(gate.ToolError, msg=repr(argv)):
                    self.git.run(argv)
            with self.assertRaises(gate.ToolError):
                self.git.read(Path("r"), "push", "origin", "main")
            with self.assertRaises(gate.ToolError):
                self.git.read(Path("r"), "tag", "v0.5.0")

    def test_the_runner_and_the_blob_reader_check_before_they_start_a_process(self) -> None:
        started = []

        def spy(*args, **kwargs):
            started.append(args)
            raise AssertionError("a process was started")

        with mock.patch.object(gate.Git, "validate", side_effect=gate.ToolError("refused")) as validate:
            with mock.patch.object(gate.subprocess, "run", spy), mock.patch.object(gate.subprocess, "Popen", spy):
                with self.assertRaises(gate.ToolError):
                    self.git.run(["git", "-C", "r", "rev-parse", "HEAD"])
                with self.assertRaises(gate.ToolError):
                    self.git.start_blob_reader(Path("r"))
            self.assertEqual(validate.call_count, 2)
        self.assertEqual(started, [])

    def test_anything_that_is_not_git_is_refused(self) -> None:
        self.refuse("rm", "-rf", "x")
        self.refuse("git")
        self.refuse("git", "-C", "r")


class SourceTests(unittest.TestCase):
    """The script's own text cannot reach a remote or write outside the output folder."""

    FORBIDDEN_COMMANDS = {
        "push", "send-pack", "remote", "update-ref", "commit", "mktree", "write-tree", "hash-object",
        "config", "gc", "clone", "pull", "checkout", "reset", "branch", "stash", "symbolic-ref",
    }
    WRITER_CALLS = {"write_bytes", "write_text", "mkdir", "unlink", "rename", "replace", "rmdir", "touch",
                    "symlink_to", "hardlink_to", "chmod", "truncate", "open"}
    MUTATING_MODULES = {"shutil", "os", "tempfile"}

    def setUp(self) -> None:
        self.tree = ast.parse(TOOL.read_text(encoding="utf-8"))

    def test_no_string_in_the_script_names_a_git_command_that_writes_to_a_remote_or_to_refs(self) -> None:
        names = {
            node.value
            for node in ast.walk(self.tree)
            if isinstance(node, ast.Constant) and isinstance(node.value, str)
        }
        self.assertEqual(names & self.FORBIDDEN_COMMANDS, set())

    def test_every_git_command_goes_through_the_checked_runner(self) -> None:
        calls = []
        for node in ast.walk(self.tree):
            if isinstance(node, ast.Call):
                function = node.func
                if isinstance(function, ast.Attribute) and isinstance(function.value, ast.Name) and function.value.id == "subprocess":
                    calls.append((function.attr, node.lineno))
        owners = set()
        for klass_or_function in ast.walk(self.tree):
            if isinstance(klass_or_function, (ast.FunctionDef,)):
                for node in ast.walk(klass_or_function):
                    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                        if isinstance(node.func.value, ast.Name) and node.func.value.id == "subprocess":
                            owners.add(klass_or_function.name)
        self.assertEqual(sorted(call for call, _ in calls), ["Popen", "run"])
        self.assertEqual(owners, {"run", "start_blob_reader"})

    def test_files_are_only_written_by_the_two_writer_functions(self) -> None:
        offenders = []
        for function in (node for node in ast.walk(self.tree) if isinstance(node, ast.FunctionDef)):
            for node in ast.walk(function):
                if not isinstance(node, ast.Call):
                    continue
                target = node.func
                if isinstance(target, ast.Name) and target.id == "open":
                    offenders.append((function.name, "open"))
                if isinstance(target, ast.Attribute):
                    if target.attr in self.WRITER_CALLS:
                        offenders.append((function.name, target.attr))
                    if isinstance(target.value, ast.Name) and target.value.id in self.MUTATING_MODULES:
                        offenders.append((function.name, f"{target.value.id}.{target.attr}"))
        allowed = set(gate.WRITER_FUNCTIONS)
        self.assertEqual([item for item in offenders if item[0] not in allowed], [])
        self.assertTrue(offenders, "the scan found no writer at all; the test is not looking")

    def test_the_writer_functions_exist(self) -> None:
        names = {node.name for node in ast.walk(self.tree) if isinstance(node, ast.FunctionDef)}
        self.assertTrue(set(gate.WRITER_FUNCTIONS) <= names)


class OutputFolderTests(unittest.TestCase):
    def setUp(self) -> None:
        self.base = Path(tempfile.mkdtemp())
        self.addCleanup(remove_tree, self.base)

    def test_a_new_or_empty_folder_is_accepted(self) -> None:
        self.assertTrue(gate.prepare_output_folder(self.base / "new").is_dir())
        (self.base / "empty").mkdir()
        gate.prepare_output_folder(self.base / "empty")

    def test_a_folder_with_anything_in_it_is_refused(self) -> None:
        (self.base / "used").mkdir()
        (self.base / "used" / "x").write_text("x")
        with self.assertRaises(gate.ToolError):
            gate.prepare_output_folder(self.base / "used")
        (self.base / "file").write_text("x")
        with self.assertRaises(gate.ToolError):
            gate.prepare_output_folder(self.base / "file")

    def test_writing_outside_the_folder_is_refused(self) -> None:
        output = gate.prepare_output_folder(self.base / "out")
        gate.write_output_file(output, "tree/a/b.txt", b"x")
        self.assertEqual((output / "tree" / "a" / "b.txt").read_bytes(), b"x")
        for relative in ("../escape.txt", "/abs.txt", "..\\escape.txt", "a/../../escape.txt", "C:/x.txt"):
            with self.assertRaises(gate.ToolError, msg=relative):
                gate.write_output_file(output, relative, b"x")
        self.assertFalse((self.base / "escape.txt").exists())

    def test_a_link_inside_the_folder_cannot_lead_outside(self) -> None:
        output = gate.prepare_output_folder(self.base / "out")
        outside = self.base / "outside"
        outside.mkdir()
        try:
            (output / "link").symlink_to(outside, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("symbolic links are not available here")
        with self.assertRaises(gate.ToolError):
            gate.write_output_file(output, "link/escape.txt", b"x")
        self.assertEqual(list(outside.iterdir()), [])


class TreeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.directory = Path(tempfile.mkdtemp())
        self.addCleanup(remove_tree, self.directory)
        self.out = Path(tempfile.mkdtemp())
        self.addCleanup(remove_tree, self.out)
        self.git = gate.Git(self.out)

    def test_tree_id_matches_git_for_names_that_sort_awkwardly(self) -> None:
        # "a.b" sorts before the directory "a/" only because the directory name gets a trailing slash.
        files = {"a.b": "1", "a/x": "2", "a-b": "3", "a/y/z": "4", "b": "5", "Z": "6", "é": "7"}
        make_repository(self.directory, files)
        tree = gate.read_tree(self.git, self.directory, "HEAD")
        self.assertEqual(sorted(tree), sorted(files))
        self.assertEqual(gate.tree_id(tree), git(self.directory, "rev-parse", "HEAD^{tree}"))

    def test_tree_id_handles_a_submodule_pin_and_an_executable(self) -> None:
        make_repository(self.directory, {"a": "1", "script.sh": "#!/bin/sh\n"})
        git(self.directory, "update-index", "--chmod=+x", "script.sh")
        git(self.directory, "update-index", "--add", "--cacheinfo", "160000," + "a" * 40 + ",vendor/sub")
        git(self.directory, "commit", "-q", "-m", "pin")
        tree = gate.read_tree(self.git, self.directory, "HEAD")
        self.assertEqual(tree["vendor/sub"].mode, "160000")
        self.assertEqual(tree["script.sh"].mode, "100755")
        self.assertEqual(gate.tree_id(tree), git(self.directory, "rev-parse", "HEAD^{tree}"))

    def test_compare_trees(self) -> None:
        old = {"keep": gate.Entry("100644", "1" * 40), "gone": gate.Entry("100644", "2" * 40), "edit": gate.Entry("100644", "3" * 40),
               "mode": gate.Entry("100644", "4" * 40)}
        new = {"keep": gate.Entry("100644", "1" * 40), "new": gate.Entry("100644", "5" * 40), "edit": gate.Entry("100644", "6" * 40),
               "mode": gate.Entry("100755", "4" * 40)}
        self.assertEqual(gate.compare_trees(new, old), (["new"], ["gone"], ["edit", "mode"]))

    def test_the_same_trees_compare_equal(self) -> None:
        tree = {"a": gate.Entry("100644", "1" * 40)}
        self.assertEqual(gate.compare_trees(tree, dict(tree)), ([], [], []))


class DenyListTests(unittest.TestCase):
    ENTRY = ("docs/AI", "directory", "proposed", "why")

    def test_a_valid_list_parses(self) -> None:
        withheld, markers = gate.parse_deny_list(deny_list(self.ENTRY, ("a.txt", "file", "confirmed", "r"), markers=(("x", "y"),)), "t")
        self.assertEqual([item.path for item in withheld], ["docs/AI", "a.txt"])
        self.assertEqual(markers, [gate.Marker("x", "y")])

    def test_bad_lists_are_tool_errors(self) -> None:
        good = {"path": "a", "kind": "file", "status": "proposed", "reason": "r"}

        def listing(**changes) -> str:
            entry = dict(good)
            entry.update(changes)
            return json.dumps({"format": 1, "withheld": [entry]})

        bad = [
            "not json",
            "[]",
            json.dumps({"format": 2, "withheld": []}),
            json.dumps({"format": 1}),
            json.dumps({"format": 1, "withheld": [{"path": "a"}]}),
            json.dumps({"format": 1, "withheld": [dict(good, extra=1)]}),
            listing(reason=""),
            listing(reason="   "),
            listing(status="maybe"),
            listing(kind="glob"),
            listing(path="../x"),
            listing(path="/x"),
            listing(path="a/"),
            listing(path=7),
            json.dumps({"format": 1, "withheld": [good, good]}),
            json.dumps({"format": 1, "withheld": [], "markers": [{"text": "", "reason": "r"}]}),
            json.dumps({"format": 1, "withheld": [], "markers": [{"text": "x"}]}),
            json.dumps({"format": 1, "withheld": [], "markers": "x"}),
        ]
        for text in bad:
            with self.assertRaises(gate.ToolError, msg=text):
                gate.parse_deny_list(text, "t")

    def test_a_directory_entry_matches_its_contents_and_not_a_sibling_with_the_same_prefix(self) -> None:
        entry = gate.Withheld("docs/AI", "directory", "r", "proposed")
        self.assertTrue(entry.matches("docs/AI/INDEX.md"))
        self.assertTrue(entry.matches("docs/AI/a/b"))
        self.assertFalse(entry.matches("docs/AI"))
        self.assertFalse(entry.matches("docs/AIX/x"))
        self.assertFalse(entry.matches("docs/ai/INDEX.md"))

    def test_a_file_entry_matches_only_that_file(self) -> None:
        entry = gate.Withheld("a.txt", "file", "r", "proposed")
        self.assertTrue(entry.matches("a.txt"))
        self.assertFalse(entry.matches("a.txt.bak"))
        self.assertFalse(entry.matches("x/a.txt"))

    def test_apply_removes_and_reports(self) -> None:
        tree = {name: gate.Entry("100644", "1" * 40) for name in ("a.txt", "docs/AI/x", "docs/keep", "keep")}
        entries = [gate.Withheld("a.txt", "file", "r", "proposed"), gate.Withheld("docs/AI", "directory", "r", "proposed"),
                   gate.Withheld("nothing", "file", "r", "proposed")]
        kept, removed = gate.apply_deny_list(tree, entries)
        self.assertEqual(sorted(kept), ["docs/keep", "keep"])
        self.assertEqual(removed[entries[0]], ["a.txt"])
        self.assertEqual(removed[entries[1]], ["docs/AI/x"])
        self.assertEqual(removed[entries[2]], [])


class VersionTests(unittest.TestCase):
    def test_parse_version(self) -> None:
        self.assertEqual(gate.parse_version("set(LITHEVIEW_VERSION 0.4.0)\n"), (0, 4, 0))
        self.assertEqual(gate.parse_version("x\n  set( LITHEVIEW_VERSION  12.3.45 )\n"), (12, 3, 45))
        self.assertIsNone(gate.parse_version("set(OTHER 0.4.0)\n"))
        self.assertIsNone(gate.parse_version("# set(LITHEVIEW_VERSION 0.4.0)\n"))

    def test_a_minor_bump_passes(self) -> None:
        findings, notes = gate.check_version((0, 5, 0), ["v0.3.0", "v0.4.0"])
        self.assertEqual(findings, [])
        self.assertIn("minor bump over v0.4.0", notes[0])

    def test_no_bump_fails(self) -> None:
        findings, _ = gate.check_version((0, 4, 0), ["v0.4.0"])
        self.assertEqual(len(findings), 1)
        self.assertIn("not a minor-version bump", findings[0])

    def test_a_lower_version_fails(self) -> None:
        self.assertEqual(len(gate.check_version((0, 3, 0), ["v0.4.0"])[0]), 1)

    def test_skipping_a_minor_fails(self) -> None:
        self.assertEqual(len(gate.check_version((0, 6, 0), ["v0.4.0"])[0]), 1)

    def test_a_patch_release_is_not_a_minor_bump(self) -> None:
        self.assertEqual(len(gate.check_version((0, 4, 1), ["v0.4.0"])[0]), 1)

    def test_a_bump_with_a_patch_number_is_not_accepted(self) -> None:
        self.assertEqual(len(gate.check_version((0, 5, 2), ["v0.4.0"])[0]), 1)

    def test_the_newest_tag_is_found_numerically(self) -> None:
        self.assertEqual(gate.check_version((0, 10, 0), ["v0.9.0", "v0.2.0"])[0], [])
        self.assertEqual(len(gate.check_version((0, 10, 0), ["v0.9.0", "v0.10.0"])[0]), 1)
        self.assertEqual(gate.check_version((0, 6, 0), ["v0.5.1", "v0.5.0"])[0], [])

    def test_tags_that_are_not_v0_x_are_ignored(self) -> None:
        tags = ["library-snapshot-20261017-runtime-fix", "v1.0.0", "v0.4", "0.4.0", "v0.4.0-rc1"]
        findings, notes = gate.check_version((0, 4, 0), tags)
        self.assertEqual(findings, [])
        self.assertIn("no v0.x tag", notes[0])

    def test_a_major_other_than_zero_fails(self) -> None:
        self.assertEqual(len(gate.check_version((1, 0, 0), ["v0.4.0"])[0]), 1)

    def test_a_missing_version_fails(self) -> None:
        self.assertEqual(len(gate.check_version(None, [])[0]), 1)

    def test_tag_names_are_read_from_both_listing_forms(self) -> None:
        self.assertEqual(gate.parse_tag_names("v0.1.0\nv0.2.0\n"), ["v0.1.0", "v0.2.0"])
        listing = "abc\trefs/tags/v0.1.0\nabd\trefs/tags/v0.1.0^{}\nabe\trefs/tags/v0.2.0\n"
        self.assertEqual(gate.parse_tag_names(listing), ["v0.1.0", "v0.2.0"])


class MarkerTests(unittest.TestCase):
    markers = [gate.Marker("secret-name", "r"), gate.Marker("other", "r")]

    def test_lines_are_reported_per_marker(self) -> None:
        data = b"a\nsecret-name here\nb\nother and secret-name\n"
        self.assertEqual(gate.scan_markers(data, self.markers), {"secret-name": [2, 4], "other": [4]})

    def test_binary_and_huge_files_are_skipped(self) -> None:
        self.assertEqual(gate.scan_markers(b"\0secret-name", self.markers), {})
        self.assertEqual(gate.scan_markers(b"secret-name " * 200_000, self.markers), {})

    def test_a_clean_file_reports_nothing(self) -> None:
        self.assertEqual(gate.scan_markers(b"nothing to see", self.markers), {})


class EndToEndTests(unittest.TestCase):
    """The whole script on small repositories, through its entry point."""

    FILES = {
        "CMakeLists.txt": "set(LITHEVIEW_VERSION 0.5.0)\n",
        "README.md": "readme\n",
        "include/a.hpp": "// header\n",
        "docs/AI/INDEX.md": "private index\n",
        "docs/guide.md": "see LiTheView-full for details\n",
        "AGENTS.md": "agents\n",
    }
    LIST = (("docs/AI", "directory", "proposed", "private notes"), ("AGENTS.md", "file", "proposed", "agent file"))

    def setUp(self) -> None:
        self.base = Path(tempfile.mkdtemp())
        self.addCleanup(remove_tree, self.base)
        self.private = self.base / "private"
        self.public = self.base / "public"
        self.sentinel = self.base / "sentinel"
        self.sentinel.mkdir()
        (self.sentinel / "keep.txt").write_text("keep")
        self.output = self.base / "out"
        self.commit = make_repository(self.private, {**self.FILES, "tools/publication-deny-list.json": deny_list(*self.LIST, markers=(("LiTheView-full", "private name"),))})
        public_files = {k: v for k, v in self.FILES.items() if k not in ("docs/AI/INDEX.md", "AGENTS.md")}
        public_files["CMakeLists.txt"] = "set(LITHEVIEW_VERSION 0.4.0)\n"
        public_files["old-article.md"] = "only public\n"
        self.public_commit = make_repository(self.public, public_files)
        git(self.public, "tag", "v0.4.0")
        git(self.public, "tag", "library-snapshot-1")

    def run_tool(self, *extra: str, output: Path = None) -> tuple:
        out, err = io.StringIO(), io.StringIO()
        real = sys.stdout
        buffer = io.BytesIO()
        sys.stdout = io.TextIOWrapper(buffer, encoding="utf-8")
        try:
            with redirect_stderr(err):
                status = gate.main(["--repository", str(self.private), "--output", str(output or self.output), *extra])
            sys.stdout.flush()
            printed = buffer.getvalue().decode("utf-8")
        finally:
            sys.stdout = real
        return status, printed + err.getvalue()

    def public_arguments(self) -> list:
        return ["--public-repo", str(self.public), "--public-commit", self.public_commit]

    def test_the_tree_is_built_without_the_withheld_files(self) -> None:
        status, text = self.run_tool(*self.public_arguments())
        self.assertEqual(status, 0, text)
        tree = self.output / "tree"
        self.assertFalse((tree / "docs" / "AI").exists(), text)
        self.assertFalse((tree / "AGENTS.md").exists())
        self.assertEqual((tree / "include" / "a.hpp").read_text(), "// header\n")
        self.assertEqual((tree / "docs" / "guide.md").read_text(), "see LiTheView-full for details\n")

    def test_a_clean_run_passes_and_reports_the_difference(self) -> None:
        # Every list entry matches a file and the version is a bump over the public v0.4.0 tag.
        status, text = self.run_tool(*self.public_arguments())
        self.assertIn("added 1, removed 1, changed 1", text)
        self.assertIn("  A tools/publication-deny-list.json", text)
        self.assertIn("  D old-article.md", text)
        self.assertIn("  M CMakeLists.txt", text)
        self.assertIn("version 0.5.0 is a minor bump over v0.4.0", text)
        self.assertEqual(status, 0, text)
        self.assertIn("nothing was pushed, tagged or written outside the output folder", text)
        self.assertEqual((self.output / "report.txt").read_text(encoding="utf-8").strip(), text.strip())

    def test_the_published_tree_id_is_the_id_of_the_commit_without_the_withheld_files(self) -> None:
        self.run_tool(*self.public_arguments())
        text = (self.output / "report.txt").read_text(encoding="utf-8")
        line = next(line for line in text.splitlines() if line.startswith("tree id of the published tree:"))
        published_id = line.split(":")[1].strip()
        clone = self.base / "expected"
        make_repository(clone, {k: v for k, v in {**self.FILES, "tools/publication-deny-list.json": (self.private / "tools" / "publication-deny-list.json").read_text()}.items()
                                if k not in ("docs/AI/INDEX.md", "AGENTS.md")})
        self.assertEqual(published_id, git(clone, "rev-parse", "HEAD^{tree}"))

    def test_the_manifest_lists_every_published_file(self) -> None:
        self.run_tool(*self.public_arguments())
        manifest = (self.output / "manifest.txt").read_text(encoding="utf-8").splitlines()
        self.assertEqual(sorted(line.split(" ", 2)[2] for line in manifest),
                         ["CMakeLists.txt", "README.md", "docs/guide.md", "include/a.hpp", "tools/publication-deny-list.json"])

    def test_nothing_outside_the_output_folder_changes(self) -> None:
        before = {name: digest_folder(path) for name, path in (("private", self.private), ("public", self.public), ("sentinel", self.sentinel))}
        before_base = sorted(path.name for path in self.base.iterdir())
        self.run_tool(*self.public_arguments())
        after = {name: digest_folder(path) for name, path in (("private", self.private), ("public", self.public), ("sentinel", self.sentinel))}
        self.assertEqual(before, after)
        self.assertEqual(sorted(path.name for path in self.base.iterdir()), sorted(before_base + ["out"]))

    def test_every_git_command_it_runs_is_on_the_allow_list(self) -> None:
        recorded = []
        real_run, real_popen = subprocess.run, subprocess.Popen

        def spy_run(argv, *args, **kwargs):
            recorded.append(list(argv))
            return real_run(argv, *args, **kwargs)

        def spy_popen(argv, *args, **kwargs):
            recorded.append(list(argv))
            return real_popen(argv, *args, **kwargs)

        with mock.patch.object(gate.subprocess, "run", spy_run), mock.patch.object(gate.subprocess, "Popen", spy_popen):
            status, text = self.run_tool(*self.public_arguments())
        self.assertEqual(status, 0, text)
        self.assertGreater(len(recorded), 5)
        verbs = set()
        for argv in recorded:
            self.assertEqual(argv[0], "git")
            index = 3 if argv[1] == "-C" else 1
            verbs.add(argv[index])
            self.assertIn(argv[index], gate.ALLOWED_COMMANDS, argv)
            self.assertNotIn(argv[index], ("push", "commit", "remote", "update-ref", "send-pack", "config"), argv)
            if argv[index] == "tag":
                self.assertEqual(argv[index + 1], "--list")
        self.assertEqual(verbs, {"rev-parse", "ls-tree", "cat-file", "tag"})

    def test_fetching_the_public_repository_stays_inside_the_output_folder(self) -> None:
        url = self.public.as_uri()
        recorded = []
        real_run = subprocess.run

        def spy(argv, *args, **kwargs):
            recorded.append(list(argv))
            return real_run(argv, *args, **kwargs)

        before = {name: digest_folder(path) for name, path in (("private", self.private), ("public", self.public), ("sentinel", self.sentinel))}
        with mock.patch.object(gate.subprocess, "run", spy):
            status, text = self.run_tool("--fetch-public", url, "--public-ref", "main")
        self.assertEqual(status, 0, text)
        self.assertIn("added 1, removed 1, changed 1", text)
        self.assertIn("minor bump over v0.4.0", text)
        self.assertTrue((self.output / "public-scratch" / ".git").is_dir())
        after = {name: digest_folder(path) for name, path in (("private", self.private), ("public", self.public), ("sentinel", self.sentinel))}
        self.assertEqual(before, after)
        verbs = {argv[3] if argv[1] == "-C" else argv[1] for argv in recorded}
        self.assertEqual(verbs, {"rev-parse", "ls-tree", "cat-file", "init", "fetch", "ls-remote"})
        for argv in recorded:
            if "fetch" in argv or "init" in argv:
                self.assertTrue(any(str(self.output) in part or str(self.output.resolve()) in part for part in argv), argv)

    def test_given_tags_replace_the_ones_in_the_public_repository(self) -> None:
        status, text = self.run_tool(*self.public_arguments(), "--public-tag", "v0.5.0")
        self.assertEqual(status, 1, text)
        self.assertIn("not a minor-version bump over v0.5.0", text)

    def commit_list(self, listing: str) -> str:
        write(self.private, "tools/publication-deny-list.json", listing)
        git(self.private, "add", "-A")
        git(self.private, "commit", "-q", "-m", "list")
        return git(self.private, "rev-parse", "HEAD")

    def test_a_dead_entry_is_a_finding(self) -> None:
        self.commit_list(deny_list(*self.LIST, ("gone.txt", "file", "proposed", "r")))
        status, text = self.run_tool(*self.public_arguments())
        self.assertEqual(status, 1, text)
        self.assertIn("DEAD ENTRY gone.txt", text)

    def test_the_list_comes_from_the_commit_being_published(self) -> None:
        # With that commit checked out, its own list is used and named in the report.
        first = self.commit
        self.commit_list(deny_list(*self.LIST, ("README.md", "file", "proposed", "later list")))
        git(self.private, "checkout", "-q", first)
        status, text = self.run_tool(*self.public_arguments(), "--commit", first)
        self.assertEqual(status, 0, text)
        self.assertTrue((self.output / "tree" / "README.md").exists())
        self.assertIn(f"as committed in {first[:12]}", text)

    LIST_PATH = "tools/publication-deny-list.json"

    def committed_list(self) -> str:
        return deny_list(*self.LIST, markers=(("LiTheView-full", "private name"),))

    def assert_nothing_built(self, output: Path, text: str) -> None:
        self.assertFalse((output / "tree").exists(), text)
        self.assertFalse((output / "manifest.txt").exists(), text)
        self.assertTrue((output / "report.txt").is_file(), text)
        self.assertNotIn("tree id of the published tree", text)
        self.assertIn("tree/ and manifest.txt were not written", text)

    def test_a_list_edited_but_not_committed_is_a_finding_and_builds_nothing(self) -> None:
        # The owner confirmed the entries in the working tree and ran the script before committing.
        confirmed = deny_list(*[(path, kind, "confirmed", reason) for path, kind, _, reason in self.LIST], markers=(("LiTheView-full", "private name"),))
        write(self.private, self.LIST_PATH, confirmed)
        status, text = self.run_tool(*self.public_arguments())
        self.assertEqual(status, 1, text)
        self.assertIn("FINDING: DENY-LIST DIFFERS", text)
        self.assertIn("Commit the list", text)
        self.assertIn("run again with an empty output folder", text)
        self.assert_nothing_built(self.output, text)
        self.assertIn("FINDINGS: 1", text)

    def test_the_other_direction_entries_removed_or_the_file_deleted_is_a_finding_too(self) -> None:
        write(self.private, self.LIST_PATH, deny_list(("AGENTS.md", "file", "proposed", "r")))
        status, text = self.run_tool(*self.public_arguments())
        self.assertEqual(status, 1, text)
        self.assertIn("DENY-LIST DIFFERS", text)
        self.assert_nothing_built(self.output, text)
        (self.private / self.LIST_PATH).unlink()
        status, text = self.run_tool(*self.public_arguments(), output=self.base / "out2")
        self.assertEqual(status, 1, text)
        self.assertIn("DENY-LIST DIFFERS", text)
        self.assert_nothing_built(self.base / "out2", text)

    def test_after_the_list_is_committed_the_finding_goes_away(self) -> None:
        confirmed = deny_list(*[(path, kind, "confirmed", reason) for path, kind, _, reason in self.LIST], markers=(("LiTheView-full", "private name"),))
        write(self.private, self.LIST_PATH, confirmed)
        self.assertEqual(self.run_tool(*self.public_arguments())[0], 1)
        self.commit_list(confirmed)
        status, text = self.run_tool(*self.public_arguments(), output=self.base / "out2", )
        self.assertEqual(status, 0, text)
        self.assertNotIn("DENY-LIST DIFFERS", text)
        self.assertIn("0 still proposed", text)
        self.assertTrue((self.base / "out2" / "tree" / "include" / "a.hpp").exists())

    def test_line_endings_alone_are_not_a_difference(self) -> None:
        # a multi-line list, committed with LF and checked out with CRLF (as on Windows)
        pretty = json.dumps(json.loads(self.committed_list()), indent=2) + "\n"
        self.commit_list(pretty)
        (self.private / self.LIST_PATH).write_bytes(pretty.replace("\n", "\r\n").encode("utf-8"))
        self.assertIn(b"\r\n", (self.private / self.LIST_PATH).read_bytes())
        status, text = self.run_tool(*self.public_arguments())
        self.assertEqual(status, 0, text)
        self.assertNotIn("DENY-LIST DIFFERS", text)

    def test_publishing_an_earlier_commit_from_a_later_checkout_is_a_finding_and_builds_nothing(self) -> None:
        # The checkout's list withholds README.md; the earlier commit's list does not. Building from
        # either list would silently publish something the other would have withheld.
        first = self.commit
        self.commit_list(deny_list(*self.LIST, ("README.md", "file", "proposed", "later list")))
        status, text = self.run_tool(*self.public_arguments(), "--commit", first)
        self.assertEqual(status, 1, text)
        self.assertIn("DENY-LIST DIFFERS", text)
        self.assert_nothing_built(self.output, text)

    def test_checking_out_the_commit_being_published_makes_it_pass_and_uses_its_own_list(self) -> None:
        first = self.commit
        self.commit_list(deny_list(*self.LIST, ("README.md", "file", "proposed", "later list")))
        git(self.private, "checkout", "-q", first)
        status, text = self.run_tool(*self.public_arguments(), "--commit", first, output=self.base / "out2")
        self.assertEqual(status, 0, text)
        self.assertTrue((self.base / "out2" / "tree" / "README.md").exists())
        self.assertFalse((self.base / "out2" / "tree" / "AGENTS.md").exists())
        self.assertIn(f"as committed in {first[:12]}", text)

    def run_from_subfolder(self, output: Path) -> tuple:
        real = sys.stdout
        buffer = io.BytesIO()
        sys.stdout = io.TextIOWrapper(buffer, encoding="utf-8")
        try:
            with redirect_stderr(io.StringIO()):
                status = gate.main(["--repository", str(self.private / "tools"), "--output", str(output), *self.public_arguments()])
            sys.stdout.flush()
            printed = buffer.getvalue().decode("utf-8")
        finally:
            sys.stdout = real
        return status, printed

    def test_run_from_a_subfolder_the_list_is_found_and_an_uncommitted_edit_is_still_a_finding(self) -> None:
        status, printed = self.run_from_subfolder(self.base / "clean-out")
        self.assertEqual(status, 0, printed)  # a clean checkout is not a difference from tools/ either
        self.assertNotIn("DENY-LIST DIFFERS", printed)
        write(self.private, self.LIST_PATH, deny_list(("AGENTS.md", "file", "proposed", "r")))
        status, printed = self.run_from_subfolder(self.output)
        self.assertEqual(status, 1, printed)
        self.assertIn("DENY-LIST DIFFERS", printed)

    def test_a_second_run_into_the_refused_runs_folder_stops_and_a_fresh_folder_works(self) -> None:
        write(self.private, self.LIST_PATH, deny_list(("AGENTS.md", "file", "proposed", "r")))
        self.assertEqual(self.run_tool(*self.public_arguments())[0], 1)
        git(self.private, "checkout", "-q", "--", self.LIST_PATH)
        with self.assertRaises(gate.ToolError):
            gate.run(["--repository", str(self.private), "--output", str(self.output), *self.public_arguments()])
        status, text = self.run_tool(*self.public_arguments(), output=self.base / "fresh")
        self.assertEqual(status, 0, text)

    def test_an_earlier_commit_from_a_checkout_with_an_uncommitted_edit_is_still_a_finding(self) -> None:
        write(self.private, self.LIST_PATH, deny_list(("AGENTS.md", "file", "proposed", "r")))
        status, text = self.run_tool(*self.public_arguments(), "--commit", self.commit)
        self.assertEqual(status, 1, text)
        self.assertIn("DENY-LIST DIFFERS", text)

    def test_a_bare_repository_has_no_working_tree_to_differ(self) -> None:
        bare = self.base / "bare.git"
        git(self.base, "clone", "-q", "--bare", str(self.private), str(bare))
        out, err = io.StringIO(), io.StringIO()
        real = sys.stdout
        buffer = io.BytesIO()
        sys.stdout = io.TextIOWrapper(buffer, encoding="utf-8")
        try:
            with redirect_stderr(err):
                status = gate.main(["--repository", str(bare), "--output", str(self.base / "bare-out"), *self.public_arguments()])
            sys.stdout.flush()
            printed = buffer.getvalue().decode("utf-8")
        finally:
            sys.stdout = real
        self.assertEqual(status, 0, printed + err.getvalue())
        self.assertNotIn("DENY-LIST DIFFERS", printed)

    def test_a_given_list_that_differs_from_the_commits_list_builds_nothing(self) -> None:
        given = self.base / "given.json"
        given.write_text(deny_list(("AGENTS.md", "file", "proposed", "r")), encoding="utf-8")
        status, text = self.run_tool(*self.public_arguments(), "--deny-list", str(given))
        self.assertEqual(status, 1, text)
        self.assertIn("DENY-LIST DIFFERS", text)
        self.assert_nothing_built(self.output, text)

    def test_the_default_list_ignores_nothing_when_working_tree_and_commit_agree(self) -> None:
        status, text = self.run_tool(*self.public_arguments())
        self.assertEqual(status, 0, text)
        self.assertTrue((self.output / "tree").is_dir())
        self.assertTrue((self.output / "manifest.txt").is_file())

    def test_a_given_list_that_equals_the_commits_list_passes(self) -> None:
        given = self.base / "given.json"
        given.write_text(deny_list(*self.LIST, markers=(("LiTheView-full", "private name"),)), encoding="utf-8")
        status, text = self.run_tool(*self.public_arguments(), "--deny-list", str(given))
        self.assertEqual(status, 0, text)
        self.assertIn(f"file {given}", text)

    def test_a_commit_without_a_list_needs_one_to_be_given(self) -> None:
        bare = self.base / "bare"
        make_repository(bare, {"CMakeLists.txt": "set(LITHEVIEW_VERSION 0.5.0)\n"})
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            status = gate.main(["--repository", str(bare), "--output", str(self.base / "bare-out")])
        self.assertEqual(status, 2, err.getvalue())
        self.assertIn("has no tools/publication-deny-list.json", err.getvalue())
        self.assertFalse((self.base / "bare-out").exists())

    def test_proposed_entries_fail_only_when_confirmation_is_required(self) -> None:
        status, text = self.run_tool(*self.public_arguments(), "--require-confirmed")
        self.assertEqual(status, 1, text)
        self.assertIn("UNCONFIRMED docs/AI", text)
        self.assertIn("UNCONFIRMED AGENTS.md", text)

    def test_confirmed_entries_pass_when_confirmation_is_required(self) -> None:
        self.commit_list(deny_list(("docs/AI", "directory", "confirmed", "r"), ("AGENTS.md", "file", "confirmed", "r")))
        status, text = self.run_tool(*self.public_arguments(), "--require-confirmed")
        self.assertEqual(status, 0, text)

    def test_markers_are_listed_for_review_and_fail_only_on_request(self) -> None:
        status, text = self.run_tool(*self.public_arguments())
        self.assertEqual(status, 0, text)
        self.assertIn("REVIEW docs/guide.md:1", text)
        status, text = self.run_tool(*self.public_arguments(), "--fail-on-markers", output=self.base / "out2")
        self.assertEqual(status, 1, text)
        self.assertIn("MARKER 'LiTheView-full'", text)

    def test_no_public_repository_skips_the_difference(self) -> None:
        status, text = self.run_tool()
        self.assertEqual(status, 0, text)
        self.assertIn("Tree difference: not computed", text)
        self.assertIn("no v0.x tag given", text)

    def test_an_identical_public_tree_says_there_is_nothing_to_publish(self) -> None:
        clone = self.base / "same"
        subprocess.run(["git", "clone", "-q", str(self.private), str(clone)], check=True, capture_output=True)
        # The public side of this comparison is the private tree minus its withheld files.
        git(clone, "rm", "-rq", "docs/AI", "AGENTS.md")
        git(clone, "commit", "-q", "-m", "public")
        status, text = self.run_tool("--public-repo", str(clone), "--public-commit", "HEAD", "--public-tag", "v0.4.0")
        self.assertIn("identical: there is nothing to publish", text)
        self.assertEqual(status, 0, text)

    def test_a_commit_that_does_not_exist_is_a_tool_error(self) -> None:
        status, text = self.run_tool("--commit", "no-such-commit")
        self.assertEqual(status, 2, text)

    def test_a_used_output_folder_is_a_tool_error_and_is_left_alone(self) -> None:
        self.output.mkdir()
        (self.output / "mine.txt").write_text("mine")
        status, text = self.run_tool()
        self.assertEqual(status, 2, text)
        self.assertEqual(digest_folder(self.output), {"mine.txt": hashlib.sha256(b"mine").hexdigest()})

    def test_a_broken_deny_list_is_a_tool_error(self) -> None:
        write(self.private, "bad.json", "{")
        status, text = self.run_tool("--deny-list", str(self.private / "bad.json"))
        self.assertEqual(status, 2, text)
        self.assertFalse(self.output.exists())

    def test_bad_argument_combinations_are_tool_errors(self) -> None:
        status, _ = self.run_tool("--public-repo", str(self.public))
        self.assertEqual(status, 2)
        status, _ = self.run_tool("--public-repo", str(self.public), "--public-commit", "HEAD", "--fetch-public", "x", output=self.base / "o2")
        self.assertEqual(status, 2)
        status, _ = self.run_tool("--fetch-public=--evil", output=self.base / "o3")
        self.assertEqual(status, 2)


if __name__ == "__main__":
    unittest.main()
