# SPDX-FileCopyrightText: 2026 Paul R. Decker
# SPDX-License-Identifier: GPL-3.0-only

"""Tests for tools/ci (the workflow rules, the runner-tool check, the logged runner) and for the
workflow files themselves. Run: python -m unittest discover -s tests/scripts -v"""

from __future__ import annotations

import io
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import unittest.mock
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

REPOSITORY = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPOSITORY / "tools" / "ci"))

import check_runner_tools as tools  # noqa: E402
import check_workflows as rules  # noqa: E402
import ctest_gate  # noqa: E402
import ci_logs  # noqa: E402
import coverage_summary  # noqa: E402
import merge_gate  # noqa: E402
import run_designer_tests  # noqa: E402
import run_logged  # noqa: E402
import run_script_tests  # noqa: E402

WORKFLOW = (REPOSITORY / ".github" / "workflows" / "conformance.yml").read_text(encoding="utf-8")
COVERAGE = (REPOSITORY / ".github" / "workflows" / "coverage.yml").read_text(encoding="utf-8")


def without_comments(text: str) -> str:
    return "\n".join(rules.strip_comment(line) for line in text.splitlines())


class RealWorkflowTests(unittest.TestCase):
    """The checked-in workflow files obey every rule."""

    def test_every_workflow_file_is_clean(self) -> None:
        files = sorted((REPOSITORY / ".github" / "workflows").glob("*.y*ml"))
        self.assertTrue(files)
        for path in files:
            self.assertEqual(rules.lint_workflow(path.read_text(encoding="utf-8"), path.name), [], path.name)

    def test_the_command_line_entry_point_passes_on_this_repository(self) -> None:
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(rules.main([str(REPOSITORY)]), 0)
        self.assertIn("0 finding(s)", out.getvalue())

    def test_every_runs_on_in_every_workflow_is_one_of_the_two_exact_label_sets(self) -> None:
        count = 0
        for path in sorted((REPOSITORY / ".github" / "workflows").glob("*.y*ml")):
            for line in without_comments(path.read_text(encoding="utf-8")).splitlines():
                if line.strip().startswith("runs-on:"):
                    count += 1
                    self.assertIn(line.split(":", 1)[1].strip(), (
                        "[self-hosted, Linux, X64, litheview-linux]",
                        "[self-hosted, Windows, X64, litheview-msvc]",
                    ), f"{path.name}: {line.strip()}")
        self.assertGreaterEqual(count, 6)

    def test_the_gate_is_there_under_its_stable_name(self) -> None:
        self.assertIn("name: Merge gate", WORKFLOW)

    def test_the_windows_job_does_not_use_bash_which_on_that_runner_is_the_wsl_launcher(self) -> None:
        start = WORKFLOW.index("  host-windows:")
        block = WORKFLOW[start:WORKFLOW.index("  arm-cross-builds:")]
        self.assertNotIn("shell: bash", block)
        self.assertNotIn("shell: powershell", block)  # the runner's execution policy refuses its .ps1 files
        self.assertIn("shell: cmd", block)

    def test_the_static_analysis_job_bounds_the_script_build_and_the_script_accepts_it(self) -> None:
        self.assertIn("run-static-analysis.ps1 -Generator Ninja -BuildJobs $env:BUILD_JOBS", WORKFLOW)
        self.assertIn('echo "BUILD_JOBS=$("$PY" tools/ci/check_runner_tools.py --jobs)"', WORKFLOW.split("static-analysis:")[1])
        script = (REPOSITORY / "tools" / "run-static-analysis.ps1").read_text(encoding="utf-8")
        self.assertIn("[int] $BuildJobs = 0", script)
        self.assertIn("--clean-first @parallelArguments", script)
        self.assertIn("@('--parallel')", script)  # 0 keeps the old behaviour
        # an `if` expression would unroll the one-element array into a string; two statements do not
        self.assertNotIn("$parallelArguments = if", script)
        self.assertIn("$parallelArguments = @('--parallel')\r\n", script.replace("\n", "\r\n") if "\r\n" not in script else script)

    def test_the_linux_static_analysis_skips_only_the_win32_platform_sources_and_their_test(self) -> None:
        script = (REPOSITORY / "tools" / "run-static-analysis.ps1").read_text(encoding="utf-8")
        self.assertIn("-notmatch '^(src/platform/win32/|tests/platform_win32_test\\.cpp$)'", script)
        self.assertIn("windows.h", script)  # the comment says why
        self.assertIn("/W4 /WX", script)  # and where those sources are compiled instead
        # one named folder and its one test, nothing broader: no other tree or file pattern is excluded for Windows
        exclusions = [line.strip() for line in script.splitlines() if "-notmatch" in line]
        self.assertEqual(
            exclusions,
            [
                "$_.Replace('\\', '/') -notmatch '^(src/platform/win32/|tests/platform_win32_test\\.cpp$)' -and",
                "$_.Replace('\\', '/') -notmatch '^tests/[^/]*consumer/' -and",
                "($_.Replace('\\', '/') -notmatch '^tests/rendering/' -or",
            ],
        )

    @unittest.skipUnless(shutil.which("pwsh"), "needs PowerShell 7 (pwsh)")
    def test_the_default_and_the_bounded_parallel_arguments_are_what_cmake_gets(self) -> None:
        script = (REPOSITORY / "tools" / "run-static-analysis.ps1").read_bytes().decode("utf-8")
        lines = [line for line in script.splitlines() if "$parallelArguments" in line and "cmake" not in line]
        self.assertEqual(len(lines), 2)
        for jobs, expected in ((0, "--parallel"), (6, "--parallel 6")):
            program = "$BuildJobs = %d\n%s\n%s\n($parallelArguments -join ' ')" % (jobs, lines[0].strip(), lines[1].strip())
            result = subprocess.run(["pwsh", "-NoProfile", "-Command", program], capture_output=True, text=True, check=False)
            self.assertEqual(result.stdout.strip(), expected, result.stderr)
            count = subprocess.run(["pwsh", "-NoProfile", "-Command", program.replace("($parallelArguments -join ' ')", "$parallelArguments.Count")], capture_output=True, text=True, check=False)
            self.assertEqual(count.stdout.strip(), "1" if jobs == 0 else "2", count.stderr)

    def test_the_tool_profiles_the_workflow_names_exist(self) -> None:
        for profile in rules.TOOL_PROFILES:
            self.assertIn(profile, tools.PROFILES)
        self.assertEqual(sorted(rules.TOOL_PROFILES), sorted(tools.PROFILES))


class LintTests(unittest.TestCase):
    """The rules catch what they are meant to catch: each variant of the real file must be flagged."""

    def flagged(self, old: str, new: str, expected: str, count: int = 1) -> None:
        self.assertEqual(WORKFLOW.count(old), count, old)
        problems = rules.lint_workflow(WORKFLOW.replace(old, new), "variant")
        self.assertTrue(any(expected in problem for problem in problems), (expected, problems))

    def test_a_hosted_runner_is_flagged(self) -> None:
        self.flagged("runs-on: [self-hosted, Linux, X64, litheview-linux]\n    timeout-minutes: 45\n    strategy:",
                     "runs-on: ubuntu-latest\n    timeout-minutes: 45\n    strategy:", "runs-on is 'ubuntu-latest'")

    def test_a_matrix_expression_is_flagged(self) -> None:
        self.flagged("runs-on: [self-hosted, Windows, X64, litheview-msvc]", "runs-on: ${{ matrix.os }}", "runs-on is '${{ matrix.os }}'", count=3)

    def test_a_label_set_with_a_missing_or_extra_label_is_flagged(self) -> None:
        self.flagged("runs-on: [self-hosted, Windows, X64, litheview-msvc]", "runs-on: [self-hosted, Windows, X64]", "runs-on is '[self-hosted, Windows, X64]'", count=3)
        self.flagged("runs-on: [self-hosted, Windows, X64, litheview-msvc]", "runs-on: [self-hosted, Windows, X64, litheview-msvc, extra]", "runs-on is", count=3)

    def test_a_label_set_in_the_wrong_order_is_flagged(self) -> None:
        self.flagged("runs-on: [self-hosted, Windows, X64, litheview-msvc]", "runs-on: [litheview-msvc, self-hosted, Windows, X64]", "runs-on is", count=3)

    def test_a_block_style_runs_on_is_flagged(self) -> None:
        self.flagged("runs-on: [self-hosted, Windows, X64, litheview-msvc]", "runs-on:\n      - self-hosted\n      - Windows", "runs-on is '(empty)'", count=3)

    def test_an_unpinned_action_is_flagged(self) -> None:
        self.flagged("actions/checkout@11bd71901bbe5b1630ceea73d27597364c9af683 # v4.2.2\n        with:\n          fetch-depth: 0",
                     "actions/checkout@v4\n        with:\n          fetch-depth: 0", "not pinned")

    def test_a_local_action_is_flagged(self) -> None:
        self.flagged("uses: actions/checkout@11bd71901bbe5b1630ceea73d27597364c9af683 # v4.2.2\n        with:\n          fetch-depth: 0",
                     "uses: ./.github/actions/mine\n        with:\n          fetch-depth: 0", "not pinned")

    def test_artifact_actions_are_flagged(self) -> None:
        extra = WORKFLOW + "      - uses: actions/upload-artifact@" + "a" * 40 + "\n"
        self.assertTrue(any("upload-artifact" in p for p in rules.lint_workflow(extra, "v")))

    def test_installing_tools_is_flagged(self) -> None:
        for command in ("sudo apt-get install ninja-build", "choco install cmake", "pip install lizard", "winget install x", "brew install x"):
            variant = WORKFLOW.replace('          "$PY" tools/ci/check_runner_tools.py linux-host',
                                       f'          {command}\n          "$PY" tools/ci/check_runner_tools.py linux-host')
            self.assertNotEqual(variant, WORKFLOW)
            self.assertTrue(rules.lint_workflow(variant, "v"), command)

    def test_a_hosted_runner_name_anywhere_is_flagged(self) -> None:
        self.assertTrue(any("windows-latest" in p for p in rules.lint_workflow(WORKFLOW + "  # x\n    os: windows-latest\n", "v")))

    def test_a_missing_guard_is_flagged(self) -> None:
        guard = "github.event.pull_request.head.repo.full_name == github.repository"
        index = WORKFLOW.index("static-analysis:\n")
        variant = WORKFLOW[:index] + WORKFLOW[index:].replace(guard, "true", 1)
        self.assertTrue(any("must be exactly the same-repository guard" in p for p in rules.lint_workflow(variant, "v")))

    def test_anything_added_to_a_jobs_if_is_flagged(self) -> None:
        guard = "if: ${{ github.event_name != 'pull_request' || github.event.pull_request.head.repo.full_name == github.repository }}"
        self.assertIn(guard, WORKFLOW)
        variant = WORKFLOW.replace(guard, guard.replace(" }}", " ) && github.event_name != 'workflow_dispatch' }}").replace("${{ ", "${{ (", 1), 1)
        self.assertTrue(any("must be exactly the same-repository guard" in p for p in rules.lint_workflow(variant, "v")))

    def test_a_workflow_dispatch_input_is_flagged(self) -> None:
        old = "  workflow_dispatch:\n"
        self.assertEqual(WORKFLOW.count(old), 1)
        variant = WORKFLOW.replace(old, old + "    inputs:\n      scope:\n        default: host\n")
        self.assertTrue(any("no inputs" in p for p in rules.lint_workflow(variant, "v")))

    def test_the_workflow_never_reads_an_input(self) -> None:
        self.assertNotIn("inputs.", without_comments(WORKFLOW))
        self.assertNotIn("inputs:", without_comments(WORKFLOW))

    def test_continue_on_error_is_flagged_on_a_job_and_on_a_step(self) -> None:
        job = WORKFLOW.replace("    timeout-minutes: 30\n", "    timeout-minutes: 30\n    continue-on-error: true\n", 1)
        self.assertNotEqual(job, WORKFLOW)
        self.assertTrue(any("continue-on-error" in p for p in rules.lint_workflow(job, "v")))
        step = WORKFLOW.replace("      - name: Check runner tools\n", "      - name: Check runner tools\n        continue-on-error: true\n", 1)
        self.assertNotEqual(step, WORKFLOW)
        self.assertTrue(any("continue-on-error" in p for p in rules.lint_workflow(step, "v")))
        self.assertNotIn("continue-on-error", without_comments(WORKFLOW))

    def test_every_ctest_call_fails_when_no_test_ran(self) -> None:
        calls = [line for line in without_comments(WORKFLOW).splitlines() if line.strip().startswith("ctest ")]
        self.assertEqual(len(calls), 7)
        for line in calls:
            self.assertIn("--no-tests=error", line)

    def test_a_missing_timeout_is_flagged(self) -> None:
        self.flagged("    timeout-minutes: 30\n", "", "has no timeout-minutes", count=3)

    def test_a_checkout_that_keeps_credentials_is_flagged(self) -> None:
        self.assertTrue(any("persist-credentials" in p for p in rules.lint_workflow(WORKFLOW.replace("persist-credentials: false", "persist-credentials: true", 1), "v")))

    def test_a_job_without_the_tool_check_is_flagged(self) -> None:
        self.flagged('"$PY" tools/ci/check_runner_tools.py checks', '"$PY" tools/ci/check_runner_tools.py everything', "known profile")

    def test_a_tool_check_that_is_not_the_first_step_is_flagged(self) -> None:
        start = WORKFLOW.index("      - name: Check runner tools\n        run: |\n          PY=$(command -v python3")
        end = WORKFLOW.index("      - name: Script tests\n", start)
        step = WORKFLOW[start:end]
        self.assertIn("check_runner_tools.py checks", step)
        moved = WORKFLOW[:start] + WORKFLOW[end:]
        moved = moved.replace("      - name: Choose the base commit\n", step.replace("- name: Check runner tools", "- name: Late check") + "      - name: Choose the base commit\n", 1)
        self.assertTrue(any("first step after the checkout" in p for p in rules.lint_workflow(moved, "v")))

    def test_a_missing_gate_is_flagged(self) -> None:
        self.flagged("name: Merge gate", "name: Final", "no job named 'Merge gate'")

    def test_a_gate_that_is_not_always_run_is_flagged(self) -> None:
        self.flagged("    if: ${{ always() }}\n", "    if: ${{ success() }}\n", "always()")

    def test_a_gate_that_forgets_a_job_is_flagged(self) -> None:
        self.flagged("needs: [host-linux, memory-errors, host-windows, arm-cross-builds, static-analysis, checks, designer-tests, terminal-proof-linux, terminal-proof-windows]",
                     "needs: [host-linux, memory-errors, host-windows, arm-cross-builds, static-analysis, checks, designer-tests]", "must need every other job")

    def test_a_job_added_without_adding_it_to_the_gate_is_flagged(self) -> None:
        extra = WORKFLOW.replace("  # One stable name for branch protection.", "  extra:\n    name: Extra\n    runs-on: [self-hosted, Linux, X64, litheview-linux]\n    timeout-minutes: 5\n    steps: []\n\n  # One stable name for branch protection.", 1)
        self.assertTrue(any("must need every other job" in p for p in rules.lint_workflow(extra, "v")))

    def test_a_gate_that_checks_out_before_refusing_a_fork_is_flagged(self) -> None:
        start = WORKFLOW.index("      - name: Refuse a pull request from a fork\n")
        end = WORKFLOW.index("      - uses: actions/checkout@", start)
        step = WORKFLOW[start:end]
        checkout_end = WORKFLOW.index("      - name: Require every job to have succeeded\n")
        checkout = WORKFLOW[end:checkout_end]
        variant = WORKFLOW[:start] + checkout + step + WORKFLOW[checkout_end:]
        self.assertTrue(any("before any checkout" in p for p in rules.lint_workflow(variant, "v")))

    def test_a_gate_that_does_not_decide_with_the_script_is_flagged(self) -> None:
        old = "tools/ci/merge_gate.py --require"
        self.assertEqual(WORKFLOW.count(old), 1)
        variant = WORKFLOW.replace(old, "tools/ci/other.py --require")
        self.assertTrue(any("does not decide with tools/ci/merge_gate.py" in p for p in rules.lint_workflow(variant, "v")))

    def test_a_gate_script_call_that_forgets_a_job_is_flagged(self) -> None:
        for old, replacement in ((" --require terminal-proof-windows\n", "\n"), (" --require checks --require", " --require")):
            self.assertEqual(WORKFLOW.count(old), 1, old)
            variant = WORKFLOW.replace(old, replacement)
            self.assertTrue(any("must require every other job" in p for p in rules.lint_workflow(variant, "v")), old)

    def test_a_gate_that_lets_a_skipped_job_pass_inline_is_not_what_the_workflow_does(self) -> None:
        gate_block = WORKFLOW[WORKFLOW.index("  merge-gate:"):]
        self.assertNotIn("skipped", without_comments(gate_block))

    def test_a_missing_trigger_is_flagged(self) -> None:
        self.flagged("  pull_request:\n", "", "no pull_request trigger")
        self.flagged("  push:\n    branches:\n      - main\n", "", "no push trigger on main only")
        self.flagged("  workflow_dispatch:\n", "  other:\n", "no workflow_dispatch trigger")

    def test_push_to_every_branch_is_flagged(self) -> None:
        self.flagged("  push:\n    branches:\n      - main\n", "  push:\n    branches:\n      - main\n      - '**'\n", "no push trigger on main only")

    def test_wider_permissions_are_flagged(self) -> None:
        self.flagged("permissions:\n  contents: read\n", "permissions:\n  contents: write\n", "permissions")
        self.flagged("permissions:\n  contents: read\n", "permissions:\n  contents: read\n  pull-requests: write\n", "permissions")

    def test_comments_may_mention_forbidden_words(self) -> None:
        text = WORKFLOW.replace("name: LitheView conformance\n", "name: LitheView conformance\n# not upload-artifact, not apt-get, not ubuntu-latest\n", 1)
        self.assertEqual(rules.lint_workflow(text, "v"), [])

    def test_the_real_file_is_clean_so_the_variants_above_prove_something(self) -> None:
        self.assertEqual(rules.lint_workflow(WORKFLOW, "real"), [])


class RunnerToolTests(unittest.TestCase):
    def test_versions_compare_numerically(self) -> None:
        self.assertTrue(tools.at_least("3.30.0", "3.25"))
        self.assertTrue(tools.at_least("3.25", "3.25"))
        self.assertTrue(tools.at_least("10.0", "9.9"))
        self.assertFalse(tools.at_least("3.9.0", "3.25"))
        self.assertTrue(tools.at_least("1.13.2", "1.10"))

    def python_tool(self, text: str, **kwargs) -> tools.Tool:
        return tools.Tool("fake", (tools.PYTHON, "-c", f"print({text!r})"), r"^(\S+)", **kwargs)

    def test_a_tool_with_the_right_version_passes(self) -> None:
        self.assertEqual(tools.check_tool(self.python_tool("19.1.1", prefix="19.1.1")), (True, "fake 19.1.1"))
        self.assertTrue(tools.check_tool(self.python_tool("3.30.0", minimum="3.25"))[0])

    def test_a_tool_with_the_wrong_version_fails_and_says_which(self) -> None:
        ok, text = tools.check_tool(self.python_tool("18.1.3", prefix="19.1.1"))
        self.assertFalse(ok)
        self.assertIn("found 18.1.3, need 19.1.1", text)
        ok, text = tools.check_tool(self.python_tool("3.9.0", minimum="3.25"))
        self.assertFalse(ok)
        self.assertIn("need at least 3.25", text)

    def test_cppcheck_needs_2_15_for_the_static_analysis_profile(self) -> None:
        cppcheck = [item for item in tools.PROFILES["static-analysis"] if isinstance(item, tools.Tool) and item.name == "cppcheck"]
        self.assertEqual(len(cppcheck), 1)
        self.assertEqual(cppcheck[0].minimum, "2.15")
        ok, text = tools.check_tool(tools.Tool("cppcheck", (tools.PYTHON, "-c", "print('Cppcheck 2.13.0')"), r"Cppcheck (\S+)", minimum="2.15", note=cppcheck[0].note))
        self.assertFalse(ok)
        self.assertIn("found 2.13.0, need at least 2.15", text)
        self.assertIn("danglingTempReference", text)
        self.assertTrue(tools.check_tool(tools.Tool("cppcheck", (tools.PYTHON, "-c", "print('Cppcheck 2.15.0')"), r"Cppcheck (\S+)", minimum="2.15"))[0])

    def test_the_note_is_shown_with_a_wrong_version(self) -> None:
        ok, text = tools.check_tool(self.python_tool("14.2.0", prefix="14.3.1", note="budgets depend on it"))
        self.assertFalse(ok)
        self.assertIn("budgets depend on it", text)

    def test_an_environment_variable_can_name_the_executable(self) -> None:
        tool = tools.Tool("cxx", ("g++", "--version"), r"(\S+)", env_var="LITHEVIEW_TEST_CXX")
        self.assertEqual(tools.tool_command(tool), ("g++", "--version"))
        with mock_environment(LITHEVIEW_TEST_CXX="g++-14"):
            self.assertEqual(tools.tool_command(tool), ("g++-14", "--version"))
        with mock_environment(LITHEVIEW_TEST_CXX="  "):
            self.assertEqual(tools.tool_command(tool), ("g++", "--version"))
        plain = tools.Tool("plain", ("g++", "--version"), r"(\S+)")
        with mock_environment(LITHEVIEW_TEST_CXX="g++-14"):
            self.assertEqual(tools.tool_command(plain), ("g++", "--version"))

    def test_the_compiler_and_formatter_checks_honour_the_variables_the_workflow_sets(self) -> None:
        names = {r.name: r for r in tools.PROFILES["linux-host"] + tools.PROFILES["checks"] if isinstance(r, tools.Tool)}
        self.assertEqual(names["g++"].env_var, "CXX")
        self.assertEqual(names["clang-format"].env_var, "CLANG_FORMAT")
        self.assertIn('echo "CXX=$CXX" >> "$GITHUB_ENV"', WORKFLOW)
        self.assertIn('echo "CLANG_FORMAT=$CLANG_FORMAT" >> "$GITHUB_ENV"', WORKFLOW)

    def test_a_missing_tool_fails_with_a_clear_message(self) -> None:
        ok, text = tools.check_tool(tools.Tool("ghost", ("no-such-tool-for-litheview", "--version"), r"(\S+)"))
        self.assertFalse(ok)
        self.assertEqual(text, "ghost: not found on PATH")

    def test_unreadable_output_fails(self) -> None:
        ok, text = tools.check_tool(self.python_tool("nothing useful", prefix="1"))
        self.assertFalse(ok)
        self.assertIn("found nothing", text)

    def test_a_file_check_needs_an_absolute_path_that_exists(self) -> None:
        here = str(Path(__file__).resolve())
        good = tools.FileCheck("exists", (tools.PYTHON, "-c", f"print({here!r})"))
        bad = tools.FileCheck("bare name", (tools.PYTHON, "-c", "print('libstdc++.a')"), note="not installed")
        self.assertTrue(tools.check_file(good)[0])
        ok, text = tools.check_file(bad)
        self.assertFalse(ok)
        self.assertIn("not installed", text)

    def test_every_problem_is_listed_at_once_and_the_exit_code_is_one(self) -> None:
        profile = (self.python_tool("19.1.1", prefix="19.1.1"), self.python_tool("1.0", prefix="2"), tools.Tool("ghost", ("no-such-tool-for-litheview",), r"(\S+)"))
        good, bad = tools.check_profile(profile)
        self.assertEqual(len(good), 1)
        self.assertEqual(len(bad), 2)
        with mock_profiles({"demo": profile}):
            out, err = io.StringIO(), io.StringIO()
            with redirect_stdout(out), redirect_stderr(err):
                self.assertEqual(tools.main(["demo"]), 1)
            self.assertIn("MISSING ghost", out.getvalue())
            self.assertIn("MISSING fake: found 1.0, need 2", out.getvalue())
            self.assertIn("never install tools", err.getvalue())

    def test_an_unknown_profile_is_exit_two(self) -> None:
        err = io.StringIO()
        with redirect_stderr(err):
            self.assertEqual(tools.main(["nope"]), 2)
            self.assertEqual(tools.main([]), 2)

    def test_the_checks_profile_needs_the_pinned_formatter_and_lizard(self) -> None:
        names = {requirement.name: requirement for requirement in tools.PROFILES["checks"]}
        self.assertEqual(names["clang-format"].prefix, "19.1.1")
        self.assertEqual(names["lizard"].prefix, "1.24.0")
        pinned = (REPOSITORY / "tools" / "requirements-checks.txt").read_text(encoding="utf-8")
        self.assertIn("clang-format==19.1.1", pinned)
        self.assertIn("lizard==1.24.0", pinned)

    def test_parallel_compiles_follow_the_memory_that_is_free(self) -> None:
        gib = 1024 ** 3
        self.assertEqual(tools.build_jobs(32, 8 * gib), 3)
        self.assertEqual(tools.build_jobs(2, 64 * gib), 2)
        self.assertEqual(tools.build_jobs(16, 1 * gib), 1)
        self.assertEqual(tools.build_jobs(0, None), 1)
        self.assertEqual(tools.build_jobs(8, None), 8)

    def test_jobs_prints_one_number_and_the_profile_output_shows_the_machine(self) -> None:
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(tools.main(["--jobs"]), 0)
        self.assertRegex(out.getvalue().strip(), r"^[1-9]\d*$")
        with mock_profiles({"demo": ()}):
            out = io.StringIO()
            with redirect_stdout(out):
                self.assertEqual(tools.main(["demo"]), 0)
            self.assertIn("machine:", out.getvalue())

    def test_the_linux_builds_use_the_bound_and_the_jobs_that_check_tools_declare_it(self) -> None:
        for name in ("host-linux", "arm-cross-builds"):
            start = WORKFLOW.index(f"\n  {name}:\n")
            following = re.search(r"\n  [a-z][a-z-]*:\n", WORKFLOW[start + 1:])
            block = WORKFLOW[start:start + 1 + following.start()] if following else WORKFLOW[start:]
            self.assertIn("check_runner_tools.py --jobs", block, name)
            self.assertNotRegex(block, r"--parallel\s*\n", name)
            self.assertIn('--parallel "$BUILD_JOBS"', block, name)

    def test_the_arm_profile_needs_the_compiler_the_budgets_were_measured_with(self) -> None:
        compiler = next(r for r in tools.PROFILES["arm"] if getattr(r, "name", "") == "arm-none-eabi-g++")
        self.assertEqual(compiler.prefix, "14.3.1")


class mock_environment:
    def __init__(self, **values: str) -> None:
        self.values = values

    def __enter__(self) -> None:
        self.saved = {key: os.environ.get(key) for key in self.values}
        os.environ.update(self.values)

    def __exit__(self, *exc) -> None:
        for key, value in self.saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


class mock_profiles:
    def __init__(self, profiles) -> None:
        self.profiles = profiles

    def __enter__(self) -> None:
        self.saved = dict(tools.PROFILES)
        tools.PROFILES.update(self.profiles)

    def __exit__(self, *exc) -> None:
        tools.PROFILES.clear()
        tools.PROFILES.update(self.saved)


class RunLoggedTests(unittest.TestCase):
    def setUp(self) -> None:
        self.directory = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.directory, True)
        self.log = self.directory / "logs" / "x.log"
        # the CI job sets CI_LOG_DIR for its own commands; these tests choose where the log goes
        saved = os.environ.pop("CI_LOG_DIR", None)
        if saved is not None:
            self.addCleanup(os.environ.__setitem__, "CI_LOG_DIR", saved)

    def run_it(self, code: str, *flags: str) -> tuple:
        out = io.StringIO()
        with redirect_stdout(out):
            status = run_logged.main(["--name", "demo", "--log", str(self.log), *flags, "--", sys.executable, "-c", code])
        return status, out.getvalue()

    def test_success_prints_one_summary_line_and_keeps_the_whole_log(self) -> None:
        status, text = self.run_it("print('a'); print('warning: w'); print('b')")
        self.assertEqual(status, 0)
        self.assertEqual(text.count("\n"), 1)
        self.assertIn("[demo] exit 0", text)
        self.assertIn("3 output lines, 1 warning lines", text)
        self.assertEqual(self.log.read_text(encoding="utf-8").splitlines(), ["a", "warning: w", "b"])

    def test_ok_tail_prints_the_last_lines_on_success(self) -> None:
        status, text = self.run_it("print('1'); print('2'); print('100% tests passed')", "--ok-tail", "1")
        self.assertEqual(status, 0)
        self.assertIn("  100% tests passed", text)
        self.assertNotIn("  1\n", text)

    def test_failure_prints_a_bounded_tail_and_returns_the_exit_code(self) -> None:
        status, text = self.run_it("import sys\nfor i in range(500): print('line', i)\nsys.exit(3)", "--fail-tail", "5")
        self.assertEqual(status, 3)
        self.assertIn("[demo] exit 3", text)
        self.assertIn("last 5 of 500 lines", text)
        self.assertIn("  line 499", text)
        self.assertNotIn("line 494", text)
        self.assertLess(text.count("\n"), 12)
        self.assertEqual(len(self.log.read_text(encoding="utf-8").splitlines()), 500)

    def test_an_error_that_scrolled_out_of_the_tail_is_still_printed(self) -> None:
        code = "import sys\nprint('start')\nprint('src/a.cpp(12): error C2220: warning treated as an error')\nfor i in range(300): print('note', i)\nsys.exit(2)"
        status, text = self.run_it(code, "--fail-tail", "5")
        self.assertEqual(status, 2)
        self.assertIn("first 1 of 1 error lines before the tail", text)
        self.assertIn("  2: src/a.cpp(12): error C2220", text)
        self.assertIn("  note 299", text)
        self.assertNotIn("note 100", text)

    def test_error_lines_are_bounded_and_not_repeated_from_the_tail(self) -> None:
        code = "import sys\nfor i in range(40): print('error', i)\nsys.exit(1)"
        status, text = self.run_it(code, "--fail-tail", "10", "--first-errors", "3")
        self.assertEqual(status, 1)
        self.assertIn("first 3 of 30 error lines before the tail", text)
        self.assertIn("  1: error 0", text)
        self.assertNotIn("  4: error 3", text)
        self.assertEqual(text.count("error 39"), 1)
        status, text = self.run_it(code, "--fail-tail", "100")
        self.assertNotIn("error lines before the tail", text)

    def test_stderr_is_captured_with_stdout(self) -> None:
        status, text = self.run_it("import sys; print('out'); print('err', file=sys.stderr); sys.exit(1)")
        self.assertEqual(status, 1)
        self.assertIn("  err", text)

    def test_a_missing_command_is_reported(self) -> None:
        out = io.StringIO()
        with redirect_stdout(out):
            status = run_logged.main(["--name", "demo", "--log", str(self.log), "--", "no-such-command-for-litheview"])
        self.assertEqual(status, 127)
        self.assertIn("not found on PATH", out.getvalue())

    def test_no_command_is_a_usage_error(self) -> None:
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as caught:
            run_logged.main(["--name", "demo", "--log", str(self.log), "--"])
        self.assertEqual(caught.exception.code, 2)

    def test_a_character_the_console_cannot_encode_is_printed_with_a_replacement(self) -> None:
        # the Windows runner's console is cp1252; U+2192 is not in it
        child = "import sys; sys.stdout.buffer.write('before \\u2192 after\\n'.encode('utf-8'))"
        environment = dict(os.environ, PYTHONIOENCODING="cp1252:strict")
        result = subprocess.run(
            [sys.executable, str(REPOSITORY / "tools" / "ci" / "run_logged.py"), "--name", "demo", "--log", str(self.log),
             "--ok-tail", "3", "--", sys.executable, "-c", child],
            capture_output=True, env=environment, check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr.decode("utf-8", "replace"))
        self.assertIn(b"before ? after", result.stdout)
        self.assertIn("\u2192", self.log.read_text(encoding="utf-8"))  # the full log keeps it

    def test_the_log_goes_to_the_folder_named_by_ci_log_dir(self) -> None:
        folder = self.directory / "outside"
        folder.mkdir()
        saved = os.environ.get("CI_LOG_DIR")
        os.environ["CI_LOG_DIR"] = str(folder)
        try:
            status, text = self.run_it("print('a')")
        finally:
            if saved is None:
                del os.environ["CI_LOG_DIR"]
            else:
                os.environ["CI_LOG_DIR"] = saved
        self.assertEqual(status, 0)
        self.assertEqual((folder / "x.log").read_text(encoding="utf-8").strip(), "a")
        self.assertFalse(self.log.exists())


class MergeGateTests(unittest.TestCase):
    JOBS = ["host-linux", "memory-errors", "host-windows", "arm-cross-builds", "static-analysis", "checks", "designer-tests", "terminal-proof-linux", "terminal-proof-windows"]

    def results(self, **overrides: str) -> dict:
        results = {job: "success" for job in self.JOBS}
        results.update({key.replace("_", "-"): value for key, value in overrides.items()})
        return results

    def decide(self, results: dict) -> bool:
        return merge_gate.decide(results, self.JOBS)[0]

    def test_every_job_succeeding_passes(self) -> None:
        passed, lines = merge_gate.decide(self.results(), self.JOBS)
        self.assertTrue(passed)
        self.assertEqual(len(lines), 9)

    def test_one_failed_job_fails_the_gate_and_is_named(self) -> None:
        passed, lines = merge_gate.decide(self.results(static_analysis="failure"), self.JOBS)
        self.assertFalse(passed)
        self.assertIn("  static-analysis: failure", lines)

    def test_a_cancelled_job_fails_the_gate(self) -> None:
        self.assertFalse(self.decide(self.results(checks="cancelled")))

    def test_a_skipped_job_fails_the_gate(self) -> None:
        passed, lines = merge_gate.decide(self.results(host_windows="skipped"), self.JOBS)
        self.assertFalse(passed)
        self.assertIn("  host-windows: skipped", lines)

    def test_a_job_missing_from_the_context_fails_the_gate(self) -> None:
        results = self.results()
        del results["arm-cross-builds"]
        passed, lines = merge_gate.decide(results, self.JOBS)
        self.assertFalse(passed)
        self.assertIn("  arm-cross-builds: MISSING from the needs context", lines)

    def test_a_job_that_is_not_required_fails_the_gate_so_the_list_cannot_go_stale(self) -> None:
        results = self.results()
        results["new-job"] = "success"
        self.assertFalse(self.decide(results))

    def test_any_result_other_than_success_fails(self) -> None:
        for odd in ("", "Success", "neutral", "timed_out", "skipped", "cancelled", "failure"):
            self.assertFalse(self.decide(self.results(checks=odd)), odd)

    def run_gate(self, needs: object, *arguments: str, environment: bool = True) -> tuple:
        out, err = io.StringIO(), io.StringIO()
        variables = {"NEEDS_JSON": needs if isinstance(needs, str) else __import__("json").dumps(needs)} if environment else {}
        with redirect_stdout(out), redirect_stderr(err):
            try:
                status = merge_gate.run(list(arguments), variables)
            except merge_gate.GateError as error:
                status = 2
                print(error, file=err)
        return status, out.getvalue() + err.getvalue()

    def arguments(self) -> list:
        return [part for job in self.JOBS for part in ("--require", job)]

    def needs(self, **overrides: str) -> dict:
        return {job: {"result": result} for job, result in self.results(**overrides).items()}

    def test_the_command_passes_exits_0_and_says_so(self) -> None:
        status, text = self.run_gate(self.needs(), *self.arguments())
        self.assertEqual(status, 0, text)
        self.assertIn("Merge gate passed", text)

    def test_the_command_exits_1_for_failure_cancelled_skipped_and_missing(self) -> None:
        for result in ("failure", "cancelled", "skipped"):
            status, text = self.run_gate(self.needs(checks=result), *self.arguments())
            self.assertEqual(status, 1, (result, text))
            self.assertIn("Merge gate FAILED", text)
        needs = self.needs()
        del needs["checks"]
        status, text = self.run_gate(needs, *self.arguments())
        self.assertEqual(status, 1, text)
        self.assertIn("MISSING", text)

    def test_bad_input_is_a_tool_error_not_a_pass(self) -> None:
        self.assertEqual(self.run_gate("not json", *self.arguments())[0], 2)
        self.assertEqual(self.run_gate("[]", *self.arguments())[0], 2)
        self.assertEqual(self.run_gate({"checks": {}}, *self.arguments())[0], 2)
        self.assertEqual(self.run_gate(self.needs())[0], 2)  # no --require
        self.assertEqual(self.run_gate(self.needs(), *self.arguments(), environment=False)[0], 2)
        self.assertEqual(self.run_gate(self.needs(), "--oops")[0], 2)

    def test_a_manual_run_gets_no_exception(self) -> None:
        # the old inline gate tolerated skipped jobs for a manual run; this one never does
        status, _ = self.run_gate(self.needs(host_windows="skipped"), *self.arguments())
        self.assertEqual(status, 1)

    def test_the_real_workflow_names_exactly_the_jobs_it_has(self) -> None:
        names = re.findall(r"--require ([\w-]+)", WORKFLOW)
        self.assertEqual(sorted(names), sorted(self.JOBS))
        for job in self.JOBS:
            self.assertRegex(WORKFLOW, rf"(?m)^  {job}:$")

    def test_the_real_workflow_passes_the_needs_context_as_json(self) -> None:
        self.assertIn("NEEDS_JSON: ${{ toJSON(needs) }}", WORKFLOW)


class RunScriptTestsTests(unittest.TestCase):
    def folder(self, body: str) -> Path:
        directory = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, directory, True)
        name = f"test_sample_{directory.name}"  # a module name that is new in every call
        (directory / f"{name}.py").write_text(body, encoding="utf-8")
        self.addCleanup(sys.modules.pop, name, None)
        return directory

    def run_it(self, body: str, *flags: str) -> tuple:
        directory = self.folder(body)
        err = io.StringIO()
        with redirect_stdout(io.StringIO()), redirect_stderr(err):
            status = run_script_tests.run([*flags, str(directory)])
        return status, err.getvalue()

    PASSING = "import unittest\nclass T(unittest.TestCase):\n    def test_a(self):\n        pass\n"
    SKIPPED = "import unittest\nclass T(unittest.TestCase):\n    def test_a(self):\n        pass\n    @unittest.skip('needs a tool')\n    def test_b(self):\n        pass\n"
    FAILING = "import unittest\nclass T(unittest.TestCase):\n    def test_a(self):\n        self.fail('no')\n"

    def test_all_passing_is_0(self) -> None:
        self.assertEqual(self.run_it(self.PASSING, "--fail-on-skip")[0], 0)

    def test_a_skipped_test_fails_with_fail_on_skip_and_is_listed(self) -> None:
        status, text = self.run_it(self.SKIPPED, "--fail-on-skip")
        self.assertEqual(status, 1)
        self.assertIn("test_b: needs a tool", text)

    def test_a_skipped_test_is_listed_but_passes_without_the_flag(self) -> None:
        status, text = self.run_it(self.SKIPPED)
        self.assertEqual(status, 0)
        self.assertIn("test_b", text)

    def test_a_failing_test_fails(self) -> None:
        self.assertEqual(self.run_it(self.FAILING, "--fail-on-skip")[0], 1)

    def test_the_countdown_check_runs_in_the_checks_job_with_the_same_base_and_shows_its_last_line(self) -> None:
        start = WORKFLOW.index("  checks:\n")
        block = WORKFLOW[start:WORKFLOW.index("  merge-gate:")]
        step = block[block.index("      - name: Count-down ceilings"):]
        self.assertIn('tools/check_countdowns.py --base "$BASE"', step)
        self.assertIn("--name countdowns", step)
        tail = re.search(r"--ok-tail (\d+)", step)
        self.assertIsNotNone(tail)
        self.assertGreaterEqual(int(tail.group(1)), 8)  # the REVIEWER lines and the last line fit in the printed tail
        self.assertIn("fetch-depth: 0", block)

    def test_the_workflow_runs_the_script_tests_that_way(self) -> None:
        self.assertIn("run_script_tests.py --fail-on-skip", WORKFLOW)
        self.assertNotIn("unittest discover", without_comments(WORKFLOW))


class CiLogsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(tempfile.mkdtemp()) / "ci-logs"
        self.addCleanup(shutil.rmtree, self.root.parent, True)

    def test_the_folder_is_per_run_and_job_and_outside_the_checkout(self) -> None:
        folder = ci_logs.make_log_folder(self.root, "123-1", "host-linux-Debug", 20)
        self.assertEqual(folder, self.root / "123-1" / "host-linux-Debug")
        self.assertTrue(folder.is_dir())

    def test_names_cannot_escape_the_root(self) -> None:
        folder = ci_logs.make_log_folder(self.root, "../../x", "a/b c", 20)
        self.assertEqual(folder.parent.parent, self.root)

    def test_old_runs_are_pruned_to_the_newest_keep_and_the_current_one_stays(self) -> None:
        for index in range(1, 8):
            run = self.root / f"{index}-1" / "job"
            run.mkdir(parents=True)
            os.utime(run.parent, (1000 + index, 1000 + index))
        removed = ci_logs.prune(self.root, 3, "1-1")
        survivors = sorted(path.name for path in self.root.iterdir())
        self.assertEqual(survivors, ["1-1", "5-1", "6-1", "7-1"])
        self.assertEqual(sorted(removed), ["2-1", "3-1", "4-1"])

    def test_making_a_folder_prunes_the_old_runs(self) -> None:
        for index in range(1, 6):
            (self.root / f"{index}-1" / "job").mkdir(parents=True)
            os.utime(self.root / f"{index}-1", (1000 + index, 1000 + index))
        ci_logs.make_log_folder(self.root, "6-1", "job", 2)
        self.assertEqual(sorted(path.name for path in self.root.iterdir()), ["5-1", "6-1"])  # the newest 2, the current one among them
        self.assertTrue((self.root / "6-1" / "job").is_dir())
        self.assertFalse((self.root / "1-1").exists())

    def test_a_second_job_of_the_same_run_does_not_remove_the_first(self) -> None:
        first = ci_logs.make_log_folder(self.root, "9-1", "one", 1)
        (first / "a.log").write_text("x", encoding="utf-8")
        ci_logs.make_log_folder(self.root, "9-1", "two", 1)
        self.assertTrue((first / "a.log").exists())

    def test_the_command_prints_the_variable_for_github_env(self) -> None:
        out = io.StringIO()
        with redirect_stdout(out):
            status = ci_logs.main(["--root", str(self.root), "--run", "5-1", "--job", "checks"])
        self.assertEqual(status, 0)
        self.assertEqual(out.getvalue().strip(), f"CI_LOG_DIR={self.root.resolve() / '5-1' / 'checks'}")

    def test_no_writable_place_is_a_message_and_not_a_failure(self) -> None:
        blocker = self.root.parent / "file"
        blocker.write_text("x", encoding="utf-8")
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            status = ci_logs.main(["--root", str(blocker / "ci-logs"), "--run", "5-1", "--job", "checks"])
        self.assertEqual(status, 0)
        self.assertEqual(out.getvalue(), "")
        self.assertIn("no writable log place", err.getvalue())

    def test_the_workflow_sets_the_variable_in_every_job_that_logs(self) -> None:
        self.assertEqual(WORKFLOW.count("ci_logs.py --root"), 8)
        for job in ("host-linux", "memory-errors", "host-windows", "arm-cross-builds", "checks", "designer-tests",
                    "terminal-proof-linux", "terminal-proof-windows"):
            start = WORKFLOW.index(f"  {job}:\n")
            self.assertIn("ci_logs.py", WORKFLOW[start:start + 6000], job)


class MemoryErrorJobTests(unittest.TestCase):
    """The ASan + UBSan job: its flags, its gate and its place in the merge gate (docs/CI.md)."""

    def block(self) -> str:
        start = WORKFLOW.index("  memory-errors:\n")
        return WORKFLOW[start:WORKFLOW.index("  host-windows:\n")]

    def test_the_job_builds_with_exactly_the_flags_the_gate_script_requires(self) -> None:
        self.assertIn(f"SANITIZER_FLAGS: {ctest_gate.SANITIZER_FLAGS}\n", self.block())
        for variable in ctest_gate.CACHE_VARIABLES:
            self.assertIn(f'"-D{variable}=$SANITIZER_FLAGS"', self.block())

    def test_the_job_runs_on_the_linux_runner_and_in_the_merge_gate(self) -> None:
        self.assertIn("runs-on: [self-hosted, Linux, X64, litheview-linux]", self.block())
        self.assertIn("needs: [host-linux, memory-errors,", WORKFLOW)
        self.assertIn("--require memory-errors", WORKFLOW)

    def test_the_job_has_no_way_to_ignore_a_report(self) -> None:
        text = without_comments(self.block())
        for word in ("continue-on-error", "|| true", "ASAN_OPTIONS", "UBSAN_OPTIONS", "LSAN_OPTIONS", "suppress", "--exclude", "-E ", "--tests-regex"):
            self.assertNotIn(word, text)

    def test_the_job_checks_the_build_and_the_list_before_it_runs_the_tests(self) -> None:
        text = self.block()
        self.assertLess(text.index("ctest_gate.py sanitized build/sanitized"), text.index("ctest --test-dir build/sanitized"))
        self.assertIn("--no-tests=error", text)

    def test_the_linux_job_checks_the_same_list(self) -> None:
        start = WORKFLOW.index("  host-linux:\n")
        text = WORKFLOW[start:WORKFLOW.index("  memory-errors:\n")]
        self.assertIn("ctest_gate.py list build/host", text)
        self.assertLess(text.index("ctest_gate.py list"), text.index("ctest --test-dir build/host"))

    def test_the_profile_asks_for_both_sanitizer_runtimes(self) -> None:
        names = [getattr(item, "name", "") for item in tools.PROFILES["memory-errors"]]
        self.assertTrue(any("libasan" in name for name in names))
        self.assertTrue(any("libubsan" in name for name in names))

    def test_a_missing_sanitizer_runtime_is_reported_by_name(self) -> None:
        check = next(item for item in tools.PROFILES["memory-errors"] if "libasan" in getattr(item, "name", ""))
        with unittest.mock.patch.object(tools, "run_command", return_value=("libasan.so\n", "")):
            ok, text = tools.check_file(check)
        self.assertFalse(ok)
        self.assertIn("libasan", text)
        self.assertIn("not installed", text)

    def test_a_file_check_uses_the_compiler_the_environment_names(self) -> None:
        check = next(item for item in tools.PROFILES["memory-errors"] if "libubsan" in getattr(item, "name", ""))
        seen = []
        with unittest.mock.patch.object(tools, "run_command", side_effect=lambda command: seen.append(command) or ("", "")):
            with unittest.mock.patch.dict(os.environ, {"CXX": "/usr/bin/g++-14"}):
                tools.check_file(check)
        self.assertEqual(seen[0][0], "/usr/bin/g++-14")

    def test_the_expected_list_is_what_the_real_graph_registers_in_name_and_count(self) -> None:
        expected = ctest_gate.read_expected((REPOSITORY / ctest_gate.DEFAULT_EXPECTED).read_text(encoding="utf-8"))
        self.assertGreaterEqual(len(expected), 20)
        self.assertEqual(len(expected), len(set(expected)))
        self.assertIn("litheview_tests", expected)
        self.assertIn("litheview_cast_audit_self_tests", expected)


class DesignerTestsTests(unittest.TestCase):
    """tools/ci/run_designer_tests.py holds Core, App and Service to exact counts; the job is wired into the gate."""

    CORE, APP, SERVICE = run_designer_tests.SUITES

    @staticmethod
    def result_output(passed: int, total: int, failures: tuple = ()) -> str:
        names = [f"test {number}" for number in range(total)]
        lines = [f"PASS {name}" for name in names[:passed]]
        lines += [f"FAIL {name}: it broke" for name in failures]
        lines.append(f"RESULT {passed}/{total} passed")
        return "\n".join(lines) + "\n"

    @staticmethod
    def service_output(checks: int) -> str:
        return f"PASS: {checks} service checks. Evidence: C:\\somewhere\n"

    def test_the_expected_counts_are_the_ones_the_gate_was_measured_with(self) -> None:
        self.assertEqual([(suite.name, suite.expected) for suite in run_designer_tests.SUITES],
                         [("Core", 108), ("App", 18), ("Service", 1116)])

    def test_the_exact_counts_pass(self) -> None:
        self.assertEqual(run_designer_tests.check_output(self.CORE, self.result_output(108, 108), 0), [])
        self.assertEqual(run_designer_tests.check_output(self.APP, self.result_output(18, 18), 0), [])
        self.assertEqual(run_designer_tests.check_output(self.SERVICE, self.service_output(1116), 0), [])

    def test_one_failed_test_fails_and_is_named(self) -> None:
        output = self.result_output(101, 102, failures=("native preview worker renders and restarts",))
        findings = run_designer_tests.check_output(self.CORE, output, 1)
        self.assertTrue(any("FAIL native preview worker renders and restarts: it broke" in item for item in findings), findings)
        self.assertTrue(any("101 of 102 tests passed" in item for item in findings), findings)
        self.assertTrue(any("exited with code 1" in item for item in findings), findings)

    def test_a_lower_count_fails_even_when_every_test_that_ran_passed(self) -> None:
        findings = run_designer_tests.check_output(self.CORE, self.result_output(107, 107), 0)
        self.assertEqual(len(findings), 1)
        self.assertIn("ran 107 tests, expected exactly 108", findings[0])
        self.assertIn("a lower count is a failure", findings[0])
        findings = run_designer_tests.check_output(self.SERVICE, self.service_output(1115), 0)
        self.assertEqual(len(findings), 1)
        self.assertIn("ran 1115 service checks, expected exactly 1116", findings[0])

    def test_a_higher_count_fails_until_the_expected_count_is_updated(self) -> None:
        findings = run_designer_tests.check_output(self.APP, self.result_output(19, 19), 0)
        self.assertEqual(len(findings), 1)
        self.assertIn("ran 19 tests, expected exactly 18", findings[0])
        self.assertTrue(run_designer_tests.check_output(self.SERVICE, self.service_output(1117), 0))

    def test_a_missing_or_doubled_count_line_fails(self) -> None:
        self.assertTrue(run_designer_tests.check_output(self.CORE, "PASS a\n", 0))
        self.assertTrue(run_designer_tests.check_output(self.CORE, self.result_output(108, 108) * 2, 0))
        self.assertTrue(run_designer_tests.check_output(self.SERVICE, "", 0))
        self.assertTrue(run_designer_tests.check_output(self.SERVICE, self.service_output(1116) * 2, 0))

    def test_a_result_line_that_disagrees_with_the_pass_lines_fails(self) -> None:
        output = self.result_output(100, 102).replace("RESULT 100/102 passed", "RESULT 102/102 passed")
        findings = run_designer_tests.check_output(self.CORE, output, 0)
        self.assertTrue(any("PASS lines were printed" in item for item in findings), findings)

    def test_a_nonzero_exit_fails_even_with_a_clean_count(self) -> None:
        self.assertTrue(run_designer_tests.check_output(self.CORE, self.result_output(108, 108), 3))
        self.assertTrue(run_designer_tests.check_output(self.SERVICE, self.service_output(1116), 1))

    def test_service_gets_the_repository_root_and_the_worker_and_the_others_get_neither(self) -> None:
        root, worker = Path("C:/repo"), Path("C:/repo/build/worker.exe")
        service = run_designer_tests.command_for(self.SERVICE, "dotnet", "Release", root, worker)
        self.assertEqual(service[-3:], ["--", str(root), str(worker)])
        self.assertIn("--no-build", service)
        for suite in (self.CORE, self.APP):
            self.assertNotIn("--", run_designer_tests.command_for(suite, "dotnet", "Release", root, worker))

    def test_the_command_line_stops_with_2_when_the_worker_is_not_built(self) -> None:
        err = io.StringIO()
        with tempfile.TemporaryDirectory() as folder, redirect_stderr(err):
            self.assertEqual(run_designer_tests.main(["--root", folder, "--worker", str(Path(folder) / "none.exe")]), 2)
        self.assertRegex(err.getvalue(), "worker is not built|dotnet is not on PATH")

    def job_block(self) -> str:
        start = WORKFLOW.index("\n  designer-tests:\n")
        return WORKFLOW[start:WORKFLOW.index("\n  terminal-proof-linux:\n")]

    def test_the_job_runs_on_the_windows_runner_with_cmd_and_the_exact_commands(self) -> None:
        block = self.job_block()
        self.assertIn("runs-on: [self-hosted, Windows, X64, litheview-msvc]", block)
        self.assertIn("shell: cmd", block)
        self.assertNotIn("shell: bash", block)
        self.assertNotIn("shell: powershell", block)
        self.assertIn("check_runner_tools.py designer-windows", block)
        self.assertIn("cmake --fresh --preset windows-mingw-debug -DCMAKE_C_COMPILER=gcc -DCMAKE_CXX_COMPILER=g++", block)
        self.assertIn("cmake --build build/windows-mingw-debug --target litheview_designer_preview_worker --parallel 2", block)
        self.assertIn("dotnet build tools/designer/LitheView.Designer.sln -c Release", block)
        self.assertIn("python tools/ci/run_designer_tests.py", block)

    def test_the_job_writes_the_files_without_line_ending_conversion_before_it_builds(self) -> None:
        block = self.job_block()
        step = block.index("git -c core.autocrlf=false rm -r --cached -q .")
        self.assertIn("git -c core.autocrlf=false reset --hard -q", block)
        self.assertLess(block.index("check_runner_tools.py designer-windows"), step)
        self.assertLess(step, block.index("cmake --fresh --preset"))
        self.assertLess(step, block.index("dotnet build"))

    def test_the_job_cannot_hide_a_failure(self) -> None:
        block = self.job_block()
        for text in ("continue-on-error", "|| true", "|| exit /b 0", "|| echo", "retry", "attempt"):
            self.assertNotIn(text, block.replace("GITHUB_RUN_ATTEMPT", ""))

    def test_the_gate_needs_and_requires_the_job(self) -> None:
        gate = WORKFLOW[WORKFLOW.index("\n  merge-gate:\n"):]
        self.assertIn("designer-tests", gate.split("runs-on:")[0])
        self.assertIn("--require designer-tests", gate)

    def test_the_designer_windows_profile_names_what_the_job_needs(self) -> None:
        names = {getattr(item, "name", "") for item in tools.PROFILES["designer-windows"]}
        self.assertTrue({"cmake", "g++ (MinGW)", "mingw32-make", "dotnet SDK", "Windows PowerShell execution policy"} <= names, names)
        sdk = next(item for item in tools.PROFILES["designer-windows"] if getattr(item, "name", "") == "dotnet SDK")
        self.assertEqual(sdk.minimum, "10.0.400")
        ok, text = tools.check_tool(tools.Tool("sdk", (tools.PYTHON, "-c", "print('9.0.304')"), r"^(\S+)", minimum="10.0.400"))
        self.assertFalse(ok)
        self.assertIn("need at least 10.0.400", text)

    def test_an_unreadable_policy_says_why_it_matters(self) -> None:
        policy = next(item for item in tools.PROFILES["designer-windows"] if getattr(item, "name", "").startswith("Windows PowerShell"))
        ok, text = tools.check_tool(tools.Tool(policy.name, (tools.PYTHON, "-c", "print('Restricted')"), policy.pattern, note=policy.note))
        self.assertFalse(ok)
        self.assertIn("first line: Restricted", text)
        self.assertIn("convert-*.ps1", text)
        self.assertTrue(tools.check_tool(tools.Tool(policy.name, (tools.PYTHON, "-c", "print('RemoteSigned')"), policy.pattern))[0])


class TerminalCompilerProofTests(unittest.TestCase):
    """tests/terminal_compiler_proof compiles LitheView under the terminal's options on both runners, inside the gate."""

    OPTIONS = (REPOSITORY / "tests" / "terminal_compiler_proof" / "terminal_options.cmake").read_text(encoding="utf-8")
    PROJECT = (REPOSITORY / "tests" / "terminal_compiler_proof" / "CMakeLists.txt").read_text(encoding="utf-8")

    def job(self, name: str) -> str:
        start = WORKFLOW.index(f"\n  {name}:\n")
        end = WORKFLOW.index("\n  # One stable name for branch protection.") if name == "terminal-proof-windows" else WORKFLOW.index("\n  terminal-proof-windows:\n")
        return WORKFLOW[start:end]

    def test_both_runners_build_debug_and_release_with_the_terminal_options(self) -> None:
        for name, runner in (("terminal-proof-linux", "[self-hosted, Linux, X64, litheview-linux]"),
                             ("terminal-proof-windows", "[self-hosted, Windows, X64, litheview-msvc]")):
            block = self.job(name)
            self.assertIn(f"runs-on: {runner}", block, name)
            self.assertIn("configuration: [Debug, Release]", block, name)
            self.assertIn("-S tests/terminal_compiler_proof", block, name)
            self.assertIn("-DLITHEVIEW_DESTINATION_FORMAT=ALL", block, name)
            self.assertIn("CMAKE_PREFIX_PATH", block, name)
            self.assertIn("--no-tests=error", block, name)

    def test_the_gate_needs_and_requires_both_jobs(self) -> None:
        gate = WORKFLOW[WORKFLOW.index("\n  merge-gate:\n"):]
        for name in ("terminal-proof-linux", "terminal-proof-windows"):
            self.assertIn(name, gate.split("runs-on:")[0], name)
            self.assertIn(f"--require {name}", gate, name)

    def test_the_options_are_the_terminals(self) -> None:
        for text in ("/W4", "/WX", "/permissive-", "/GR-", "/EHs-", "/EHc-", "_HAS_EXCEPTIONS=0", "VERSION_EQUAL \"19.44.35215.0\"",
                     "-Wall", "-Wextra", "-Wpedantic", "-Werror", "-Wdouble-promotion", "-Wno-error=double-promotion",
                     "-fno-exceptions", "-fno-rtti", "VERSION_EQUAL \"14.2.0\"", "CMAKE_CXX_STANDARD 23", "CMAKE_CXX_EXTENSIONS OFF",
                     "MultiThreaded$<$<CONFIG:Debug>:Debug>DLL", "/EHsc"):
            self.assertIn(text, self.OPTIONS, text)

    PROOF = REPOSITORY / "tests" / "terminal_compiler_proof"
    GENERATED = REPOSITORY / "tests" / "designer-fixtures" / "document-compiler-smoke" / "generated"

    def proof_text(self) -> str:
        """Everything the proof compiles or configures: its own files and the generated form."""
        window = REPOSITORY / "tests" / "designer-fixtures" / "headless-640x480-smoke" / "generated"
        paths = [self.PROOF / "CMakeLists.txt", self.PROOF / "terminal_options.cmake", self.PROOF / "main.cpp",
                 self.PROOF / "headless_main.cpp", self.PROOF / "headless_golden.hpp", self.GENERATED / "main_form.hpp", self.GENERATED / "main_form.cpp",
                 window / "window_form.hpp", window / "window_form.cpp"]
        return "\n".join(path.read_text(encoding="utf-8") for path in paths)

    def test_the_headless_proof_embeds_its_golden_unchanged(self) -> None:
        header = (self.PROOF / "headless_golden.hpp").read_text(encoding="utf-8").replace("\r\n", "\n")
        golden = (REPOSITORY / "tests" / "headless-goldens" / "window_form_rgb565_start.json").read_text(encoding="utf-8").replace("\r\n", "\n")
        embedded = header.split('R"GOLDEN(', 1)[1].split(')GOLDEN"', 1)[0]
        self.assertEqual(embedded, golden)

    def test_no_warning_is_switched_off_and_no_pragma_is_used(self) -> None:
        sources = self.proof_text()
        self.assertNotIn("NOLINT", self.OPTIONS + self.PROJECT + (self.PROOF / "main.cpp").read_text(encoding="utf-8"))
        self.assertNotIn("cppcheck-suppress", sources)
        for text in ("/wd", "/W0", "/external:W0", "-isystem", "-Wno-error"):
            expected = 1 if text == "-Wno-error" else 0
            self.assertEqual(sources.count(text), expected, text)
        self.assertEqual(re.findall(r"(?<![\w-])-w(?![\w-])", sources), [])
        self.assertEqual([word for word in sources.replace("(", " ").replace(")", " ").split() if word.startswith("-Wno-")],
                         ["-Wno-error=double-promotion"])
        self.assertEqual(re.findall(r"(?m)^\s*#\s*pragma\s+(.*)$", sources), ["once", "once", "once"])

    def test_the_generated_forms_only_lint_comments_are_the_designers_known_ones(self) -> None:
        # The designer writes these around its constant tables. They are clang-tidy and clang-format
        # comments, not compiler suppressions; a new one in the generated form fails here.
        generated = (self.GENERATED / "main_form.hpp").read_text(encoding="utf-8") + (self.GENERATED / "main_form.cpp").read_text(encoding="utf-8")
        self.assertEqual(re.findall(r"//\s*(NOLINT\w*(?:\([^)]*\))?|clang-format (?:off|on))", generated),
                         ["NOLINTBEGIN(readability-magic-numbers)", "clang-format off", "NOLINTNEXTLINE(performance-enum-size)",
                          "clang-format on", "NOLINTEND(readability-magic-numbers)"])

    def test_the_gate_comment_sits_directly_above_the_gate(self) -> None:
        marker = "  # One stable name for branch protection."
        start = WORKFLOW.index(marker)
        self.assertEqual(WORKFLOW.count(marker), 1)
        between = WORKFLOW[start:WORKFLOW.index("\n  merge-gate:\n")]
        self.assertNotIn("terminal-proof", between)
        self.assertTrue(between.rstrip().endswith("pull request from this repository."))

    def test_the_known_limit_links_its_issue(self) -> None:
        text = (REPOSITORY / "docs" / "CI.md").read_text(encoding="utf-8")
        self.assertIn("issues/28", text)

    def test_the_headers_are_checked_with_the_terminals_warnings(self) -> None:
        self.assertIn("NO_SYSTEM_FROM_IMPORTED ON", self.PROJECT)
        self.assertIn("lithe/lithe.hpp", (self.PROOF / "main.cpp").read_text(encoding="utf-8"))

    def test_ehsc_is_really_removed_after_project(self) -> None:
        line = re.search(r'string\(REGEX REPLACE "([^"]+)" "([^"]*)" CMAKE_CXX_FLAGS "\$\{CMAKE_CXX_FLAGS\}"\)', self.OPTIONS)
        self.assertIsNotNone(line)
        pattern, replacement = line.group(1), line.group(2)
        for flags in ("/EHsc", "/DWIN32 /EHsc /W3", "/EHsc /W3", "/W3 /EHsc"):
            result = re.sub(pattern, replacement, flags)
            self.assertNotIn("/EHsc", result, flags)
            self.assertEqual(result.split(), [word for word in flags.split() if word != "/EHsc"], flags)
        self.assertEqual(re.sub(pattern, replacement, "/EHscx /W3"), "/EHscx /W3")
        # The removal must follow project(), which is where CMake puts /EHsc into the flags.
        self.assertLess(self.PROJECT.index("project("), self.PROJECT.index("include(terminal_options.cmake)"))

    def test_the_files_the_options_were_copied_from_are_named(self) -> None:
        for name in ("CMakeLists.txt", "cmake/TerminalToolchain.cmake", "TerminalTesting.cmake", "modem-terminal-full", "modem-core-full"):
            self.assertIn(name, self.OPTIONS, name)

    def test_a_failing_proof_is_not_hidden(self) -> None:
        for name in ("terminal-proof-linux", "terminal-proof-windows"):
            self.assertNotIn("continue-on-error", self.job(name))
            self.assertNotIn("exit 0", self.job(name))
            self.assertNotIn("|| true", self.job(name))


class AdvisoryWorkflowTests(unittest.TestCase):
    """The coverage report is scheduled and outside the gate; every other rule still holds for it."""

    def flagged(self, old: str, new: str, expected: str, name: str = "coverage.yml") -> None:
        self.assertEqual(COVERAGE.count(old), 1, old)
        problems = rules.lint_workflow(COVERAGE.replace(old, new), name)
        self.assertTrue(any(expected in problem for problem in problems), (expected, problems))

    def test_the_real_file_is_clean_and_is_not_a_job_of_the_gate(self) -> None:
        self.assertEqual(rules.lint_workflow(COVERAGE, "coverage.yml"), [])
        self.assertNotIn("coverage", WORKFLOW.split("merge-gate:")[1].split("runs-on:")[0])

    def test_a_schedule_is_only_for_the_advisory_workflow(self) -> None:
        problems = rules.lint_workflow(WORKFLOW.replace("on:\n", "on:\n  schedule:\n    - cron: '0 0 * * *'\n", 1), "conformance.yml")
        self.assertTrue(any("schedule trigger is only for" in problem for problem in problems), problems)
        self.assertTrue(any("schedule trigger is only for" in problem for problem in rules.lint_workflow(COVERAGE, "other.yml")))

    def test_the_advisory_workflow_keeps_its_shape(self) -> None:
        self.flagged("  schedule:\n    - cron: \"17 2 * * *\"\n", "", "runs on a schedule")
        self.flagged("    paths:\n", "    branches:\n", "paths: filter")
        self.flagged("on:\n", "on:\n  push:\n    branches:\n      - main\n", "no push trigger")
        self.flagged("on:\n", "on:\n  workflow_dispatch:\n", "no manual trigger")

    def test_the_advisory_workflow_keeps_every_other_rule(self) -> None:
        self.flagged("runs-on: [self-hosted, Linux, X64, litheview-linux]", "runs-on: ubuntu-latest", "runs-on is 'ubuntu-latest'")
        self.flagged("    timeout-minutes: 60\n", "", "no timeout-minutes")
        self.flagged("          persist-credentials: false\n", "          persist-credentials: true\n", "persist-credentials")
        self.flagged("    if: ${{ github.event_name != 'pull_request' || github.event.pull_request.head.repo.full_name == github.repository }}\n", "", "same-repository guard")
        self.flagged("check_runner_tools.py coverage", "check_runner_tools.py nonsense", "known profile")
        self.flagged("  contents: read\n", "  contents: write\n", "permissions")

    def test_the_pull_request_paths_are_only_the_workflow_and_its_scripts(self) -> None:
        for widened in ("      - tools/ci/*.py\n", "      - '**'\n", "      - src/**\n", "      - '!docs/**'\n", "      - tools/ci/other.py\n"):
            self.flagged("      - tools/ci/run_logged.py\n", "      - tools/ci/run_logged.py\n" + widened, "pull_request paths must be only")
        self.flagged("    paths:\n      - .github/workflows/coverage.yml\n      - tools/ci/coverage_summary.py\n      - tools/ci/check_runner_tools.py\n      - tools/ci/ci_logs.py\n      - tools/ci/run_logged.py\n",
                     "    paths:\n", "pull_request paths must be only")
        for path in rules.ADVISORY_PATHS:
            self.assertTrue((REPOSITORY / path).is_file(), path)
            self.assertIn("      - " + path + "\n", COVERAGE)

    def test_the_forbidden_text_rules_hold_for_the_advisory_workflow(self) -> None:
        self.flagged("      - name: Build\n", "      - name: Build\n        continue-on-error: true\n", "continue-on-error")
        self.flagged("      - name: Build\n", "      - name: Build\n        uses: actions/upload-artifact@" + "0" * 40 + "\n", "upload-artifact")
        self.flagged("      - name: Test\n", "      - name: Test\n        run: sudo apt-get install lcov\n", "apt-get")

    def test_a_failure_hidden_with_or_true_is_not_allowed_to_pass_the_real_file(self) -> None:
        # The checker has no rule for `|| true`; the real file must simply not contain it.
        self.assertNotIn("|| true\n", without_comments(COVERAGE).replace("command -v g++ || true", "").replace("command -v gcc || true", "").replace("command -v gcov || true", ""))

    def test_an_advisory_workflow_with_a_merge_gate_is_flagged(self) -> None:
        gate = "\n  merge-gate:\n    name: Merge gate\n    if: ${{ always() }}\n    needs: [coverage-linux]\n    runs-on: [self-hosted, Linux, X64, litheview-linux]\n    timeout-minutes: 5\n    steps: []\n"
        problems = rules.lint_workflow(COVERAGE.rstrip("\n") + "\n" + gate, "coverage.yml")
        self.assertTrue(any("advisory workflow has no 'Merge gate'" in problem for problem in problems), problems)

    def test_the_workflow_has_no_threshold_and_never_fails_on_a_number(self) -> None:
        self.assertNotIn("fail-under", COVERAGE)
        self.assertNotIn("threshold:", without_comments(COVERAGE))

    def test_the_checks_profile_names_the_compiler_and_gcov_its_script_test_uses(self) -> None:
        names = {getattr(item, "name", ""): item for item in tools.PROFILES["checks"]}
        self.assertTrue({"g++", "gcov"} <= set(names), names)
        self.assertEqual((names["g++"].env_var, names["gcov"].env_var), ("CXX", "GCOV"))
        checks_step = WORKFLOW[WORKFLOW.index("  checks:\n"):WORKFLOW.index("  designer-tests:\n")]
        self.assertIn('echo "GCOV=$GCOV" >> "$GITHUB_ENV"', checks_step)

    def test_the_coverage_profile_asks_for_the_compilers_own_gcov(self) -> None:
        names = {getattr(item, "name", ""): item for item in tools.PROFILES["coverage"]}
        self.assertTrue({"cmake", "ninja", "g++", "gcov"} <= set(names), names)
        self.assertEqual(names["gcov"].prefix, "14.")
        self.assertEqual(names["gcov"].env_var, "GCOV")


class CoverageSummaryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()

    def document(self, *files: dict) -> dict:
        return {"current_working_directory": str(self.root / "build"), "files": list(files)}

    def lines(self, *pairs: tuple) -> list:
        return [{"line_number": number, "count": count} for number, count in pairs]

    def test_documents_reads_concatenated_json(self) -> None:
        text = '{"a": 1}\n{"b": [2, 3]}\n  {"c": 4}'
        self.assertEqual(list(coverage_summary.documents(text)), [{"a": 1}, {"b": [2, 3]}, {"c": 4}])
        self.assertEqual(list(coverage_summary.documents("  \n")), [])

    def test_a_line_counts_once_and_runs_when_any_program_ran_it(self) -> None:
        header = {"file": str(self.root / "include" / "x" / "a.hpp"), "lines": self.lines((1, 0), (2, 0), (3, 4))}
        again = {"file": str(self.root / "include" / "x" / "a.hpp"), "lines": self.lines((1, 7), (2, 0), (3, 0))}
        files = coverage_summary.collect([self.document(header), self.document(again)], self.root, ["build", "tests"])
        self.assertEqual(files, {"include/x/a.hpp": {1: True, 2: False, 3: True}})

    def test_relative_names_follow_the_compile_directory_and_outsiders_are_left_out(self) -> None:
        inside = {"file": "../src/b.cpp", "lines": self.lines((5, 1), (6, 0))}
        system = {"file": "/usr/include/c++/14/vector", "lines": self.lines((1, 1))}
        test = {"file": str(self.root / "tests" / "t.cpp"), "lines": self.lines((1, 1))}
        files = coverage_summary.collect([self.document(inside, system, test)], self.root, ["build", "tests"])
        self.assertEqual(files, {"src/b.cpp": {5: True, 6: False}})

    def test_the_report_has_one_row_per_directory_and_a_total_and_no_verdict(self) -> None:
        rows = coverage_summary.by_directory({"src/a.cpp": {1: True, 2: False}, "src/b.cpp": {1: True}, "include/x/c.hpp": {1: False}})
        self.assertEqual(rows, [("include/x", 1, 0), ("src", 3, 2)])
        text = coverage_summary.render(rows)
        self.assertIn("include/x", text)
        self.assertRegex(text, r"src\s+3\s+2\s+66\.7%")
        self.assertRegex(text, r"TOTAL\s+4\s+2\s+50\.0%")

    def test_nothing_measured_is_a_failure_not_a_zero(self) -> None:
        err = io.StringIO()
        with redirect_stderr(err):
            self.assertEqual(coverage_summary.main(["--build", str(self.root), "--root", str(self.root)]), 1)
        self.assertIn("no .gcda files", err.getvalue())

    @staticmethod
    def compiler_and_gcov() -> tuple:
        """A g++ with the gcov of the same version: the image names them g++-14 and gcov-14."""
        for compiler, gcov in (("g++-14", "gcov-14"), ("g++", "gcov")):
            if shutil.which(compiler) and shutil.which(gcov):
                return compiler, gcov
        return "", ""

    @unittest.skipUnless(compiler_and_gcov.__func__()[0], "needs g++ and gcov")
    def test_a_real_gcov_run_reports_the_lines_that_ran(self) -> None:
        compiler, gcov = self.compiler_and_gcov()
        source = self.root / "src"
        source.mkdir()
        (source / "m.cpp").write_text("int f(int x) {\n    if (x > 0) {\n        return 1;\n    }\n    return 2;\n}\nint main() { return f(1) - 1; }\n", encoding="utf-8")
        build = self.root / "build"
        build.mkdir()
        compiled = subprocess.run([compiler, "--coverage", "-O0", "-o", "m", "../src/m.cpp"], cwd=build, capture_output=True, text=True, check=False)
        self.assertEqual(compiled.returncode, 0, compiled.stderr)
        subprocess.run([str(build / "m")], check=False)
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(coverage_summary.main(["--build", str(build), "--root", str(self.root), "--gcov", gcov]), 0)
        self.assertRegex(out.getvalue(), r"src\s+5\s+4\s+80\.0%")


if __name__ == "__main__":
    unittest.main()
