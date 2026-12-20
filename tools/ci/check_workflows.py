# SPDX-FileCopyrightText: 2026 Paul R. Decker
# SPDX-License-Identifier: GPL-3.0-only

"""Check the workflow files against the project's CI rules. Standard library only.

The rules (owner decisions of 2026-12-17 and the project's CI rules):

* `runs-on` is written on one line and is exactly one of the two self-hosted label sets, so no
  job can land on a GitHub-hosted runner;
* every action is pinned by a 40-character commit id, none is a local action;
* no artifact upload or download, no cache action (evidence stays on the runner);
* no job installs a tool into a runner (apt-get, sudo, choco, winget, pip install, brew, ...);
* the workflow runs on pull_request, on push to main, and by hand (a manual run takes no inputs); the
  one advisory workflow (ADVISORY_WORKFLOWS) instead runs on a schedule and on a pull_request limited
  to `paths:`, has no push and no manual trigger, and has no gate;
* permissions are `contents: read` only, every job has a timeout, every checkout sets
  `persist-credentials: false`;
* every job except the gate carries the same-repository guard and starts, after its checkout,
  with the runner-tool check of a known profile;
* the `if` of every job except the gate is exactly that guard, so no job can be skipped by
  anything else (a manual run has no inputs and runs every job);
* nothing is allowed to fail without failing the job: no `continue-on-error`;
* the gate is the job named `Merge gate`, runs `if: ${{ always() }}`, needs every other job, begins
  with a step that refuses a pull request from a fork before any checkout, and decides with
  tools/ci/merge_gate.py, which names every other job with --require.

Usage: python tools/ci/check_workflows.py [repository root]
Exit codes: 0 clean, 1 findings, 2 no workflow found or unreadable.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import Dict, List, Sequence

LINUX_LABELS = "[self-hosted, Linux, X64, litheview-linux]"
WINDOWS_LABELS = "[self-hosted, Windows, X64, litheview-msvc]"
ALLOWED_RUNS_ON = (LINUX_LABELS, WINDOWS_LABELS)
GATE_NAME = "Merge gate"
GUARD = "github.event.pull_request.head.repo.full_name == github.repository"
GUARD_EXPRESSION = "github.event_name != 'pull_request' || " + GUARD
TOOL_PROFILES = ("linux-host", "memory-errors", "windows-host", "arm", "static-analysis", "checks", "designer-windows", "coverage")
# Workflows that report and never gate: scheduled, so no pull request waits for them, and with no `Merge gate`.
# Every other rule below still holds for them. Only these files may carry a `schedule` trigger.
ADVISORY_WORKFLOWS = ("coverage.yml",)
# The only paths an advisory workflow may run a pull request for: itself and the scripts it runs. No glob.
ADVISORY_PATHS = (
    ".github/workflows/coverage.yml",
    "tools/ci/coverage_summary.py",
    "tools/ci/check_runner_tools.py",
    "tools/ci/ci_logs.py",
    "tools/ci/run_logged.py",
)
FORBIDDEN_TEXT = (
    "upload-artifact",
    "download-artifact",
    "actions/cache",
    "apt-get",
    "apt install",
    "sudo ",
    "choco ",
    "winget",
    "pip install",
    "pip3 install",
    "brew ",
    "ilammy/msvc-dev-cmd",
    "ubuntu-",
    "windows-latest",
    "windows-20",
    "macos-",
    "continue-on-error",
    "inputs.",
)
PINNED_USES = re.compile(r"^[\w.-]+/[\w./-]+@[0-9a-f]{40}$")


def strip_comment(line: str) -> str:
    if line.lstrip().startswith("#"):
        return ""
    position = line.find(" #")
    return line if position < 0 else line[:position]


def split_jobs(lines: Sequence[str]) -> Dict[str, List[str]]:
    """The lines of each job under `jobs:`, by job id."""
    jobs: Dict[str, List[str]] = {}
    in_jobs = False
    current: List[str] = []
    for line in lines:
        if re.match(r"^jobs:\s*$", line):
            in_jobs = True
            continue
        if not in_jobs:
            continue
        if line and not line.startswith(" ") and not line.startswith("#"):
            break  # a new top-level key after jobs
        match = re.match(r"^  ([A-Za-z0-9_-]+):\s*$", line)
        if match:
            current = jobs.setdefault(match.group(1), [])
            continue
        if current is not None and line.strip():
            current.append(line)
    return jobs


def job_value(block: Sequence[str], key: str) -> str:
    for line in block:
        match = re.match(rf"^    {re.escape(key)}:\s*(.*)$", line)
        if match:
            return match.group(1).strip()
    return ""


def lint_workflow(text: str, name: str = "workflow") -> List[str]:
    findings: List[str] = []
    raw_lines = text.splitlines()
    lines = [strip_comment(line) for line in raw_lines]
    body = "\n".join(lines)

    for needle in FORBIDDEN_TEXT:
        if needle in body:
            findings.append(f"{name}: forbidden text '{needle}'")

    # Triggers.
    advisory = name in ADVISORY_WORKFLOWS
    if re.search(r"^  schedule:", body, re.MULTILINE) and not advisory:
        findings.append(f"{name}: a schedule trigger is only for the advisory workflows {ADVISORY_WORKFLOWS}")
    if advisory:
        if not re.search(r"^  schedule:", body, re.MULTILINE):
            findings.append(f"{name}: an advisory workflow runs on a schedule")
        if not re.search(r"^  pull_request:\s*\n    paths:", body, re.MULTILINE):
            findings.append(f"{name}: an advisory workflow runs on a pull_request only with a paths: filter")
        else:
            listed = re.search(r"^  pull_request:\s*\n    paths:\s*\n((?:      - .*\n?)+)", body, re.MULTILINE)
            entries = [line.strip()[2:].strip() for line in listed.group(1).splitlines()] if listed else []
            if not entries or any(entry not in ADVISORY_PATHS for entry in entries):
                findings.append(f"{name}: the pull_request paths must be only {ADVISORY_PATHS}, each written out (no glob, no negation); got {entries}")
        if re.search(r"^  push:", body, re.MULTILINE):
            findings.append(f"{name}: an advisory workflow has no push trigger")
        if re.search(r"^  workflow_dispatch:", body, re.MULTILINE):
            findings.append(f"{name}: an advisory workflow has no manual trigger")
    else:
        if not re.search(r"^  pull_request:", body, re.MULTILINE):
            findings.append(f"{name}: no pull_request trigger")
        push = re.search(r"^  push:\s*\n((?:    .*\n?)+)", body, re.MULTILINE)
        push_lines = [line.strip() for line in push.group(1).splitlines() if line.strip()] if push else []
        if push_lines != ["branches:", "- main"]:
            findings.append(f"{name}: no push trigger on main only")
        if not re.search(r"^  workflow_dispatch:", body, re.MULTILINE):
            findings.append(f"{name}: no workflow_dispatch trigger")
        if re.search(r"^  workflow_dispatch:\s*\n(?:\s*\n)*    inputs:", body, re.MULTILINE):
            findings.append(f"{name}: workflow_dispatch must have no inputs: a manual run runs every job")

    # Permissions.
    permissions = re.search(r"^permissions:\s*\n((?:  .*\n?)+)", body, re.MULTILINE)
    if permissions is None or [line.strip() for line in permissions.group(1).splitlines() if line.strip()] != ["contents: read"]:
        findings.append(f"{name}: top-level permissions must be exactly 'contents: read'")

    # Every runs-on line.
    runs_on_lines = [line for line in lines if re.match(r"^\s+runs-on:", line)]
    for line in runs_on_lines:
        value = line.split(":", 1)[1].strip()
        if value not in ALLOWED_RUNS_ON:
            findings.append(f"{name}: runs-on is '{value or '(empty)'}', must be exactly {LINUX_LABELS} or {WINDOWS_LABELS}")

    # Every uses line.
    for line in lines:
        match = re.match(r"^\s+(?:- )?uses:\s*(\S+)\s*$", line)
        if match and not PINNED_USES.match(match.group(1)):
            findings.append(f"{name}: action '{match.group(1)}' is not pinned by a 40-character commit id")

    jobs = split_jobs(lines)
    if not jobs:
        findings.append(f"{name}: no jobs found")
    gate_id = None
    for job_id, block in jobs.items():
        if job_value(block, "name") == GATE_NAME:
            gate_id = job_id
    if gate_id is None and not advisory:
        findings.append(f"{name}: no job named '{GATE_NAME}'")
    if gate_id is not None and advisory:
        findings.append(f"{name}: an advisory workflow has no '{GATE_NAME}'")

    for job_id, block in jobs.items():
        text_block = "\n".join(block)
        if not job_value(block, "runs-on"):
            findings.append(f"{name}: job '{job_id}' has no runs-on on one line")
        if not job_value(block, "timeout-minutes"):
            findings.append(f"{name}: job '{job_id}' has no timeout-minutes")
        if job_id == gate_id:
            if job_value(block, "if") != "${{ always() }}":
                findings.append(f"{name}: '{job_id}' must have 'if: ${{{{ always() }}}}'")
            needs = re.search(r"needs:\s*\[([^\]]*)\]", text_block)
            listed = sorted(item.strip() for item in needs.group(1).split(",")) if needs else []
            others = sorted(other for other in jobs if other != gate_id)
            if listed != others:
                findings.append(f"{name}: '{job_id}' needs {listed}, must need every other job {others}")
            checkout = text_block.find("actions/checkout@")
            fork_step = text_block.find("github.event.pull_request.head.repo.full_name")
            if fork_step < 0 or (checkout >= 0 and fork_step > checkout):
                findings.append(f"{name}: '{job_id}' must refuse a pull request from a fork in a step before any checkout")
            if checkout >= 0 and "persist-credentials: false" not in text_block:
                findings.append(f"{name}: job '{job_id}': checkout must set 'persist-credentials: false'")
            required = re.findall(r"merge_gate\.py((?: +--require +[\w-]+)+)", text_block)
            named = sorted(re.findall(r"--require +([\w-]+)", required[0])) if required else []
            if not required:
                findings.append(f"{name}: '{job_id}' does not decide with tools/ci/merge_gate.py")
            elif named != others:
                findings.append(f"{name}: '{job_id}' requires {named} in merge_gate.py, must require every other job {others}")
            continue
        if job_value(block, "if") != "${{ " + GUARD_EXPRESSION + " }}":
            findings.append(f"{name}: job '{job_id}': its 'if' must be exactly the same-repository guard, nothing else")
        if "actions/checkout@" not in text_block:
            findings.append(f"{name}: job '{job_id}' has no checkout")
        if "persist-credentials: false" not in text_block:
            findings.append(f"{name}: job '{job_id}': checkout must set 'persist-credentials: false'")
        profile = re.search(r"check_runner_tools\.py\s+([a-z][\w-]*)", text_block)
        if profile is None or profile.group(1) not in TOOL_PROFILES:
            findings.append(f"{name}: job '{job_id}' does not start with the runner-tool check of a known profile")
        else:
            first_run = text_block.find("run:")
            checkout = text_block.find("actions/checkout@")
            tools_step = text_block.find("check_runner_tools.py")
            before_tools = text_block[checkout:tools_step]
            if first_run < 0 or before_tools.count("- name:") > 1:
                findings.append(f"{name}: job '{job_id}': the runner-tool check must be the first step after the checkout")
    return findings


def main(argv: Sequence[str]) -> int:
    root = Path(argv[0] if argv else ".").resolve()
    files = sorted((root / ".github" / "workflows").glob("*.y*ml"))
    if not files:
        print(f"error: no workflow files under {root / '.github' / 'workflows'}", file=sys.stderr)
        return 2
    findings: List[str] = []
    for path in files:
        try:
            text = path.read_text(encoding="utf-8")
        except OSError as error:
            print(f"error: cannot read {path}: {error}", file=sys.stderr)
            return 2
        findings.extend(lint_workflow(text, path.name))
    for finding in findings:
        print(f"FAIL: {finding}")
    print(f"{len(files)} workflow file(s) checked, {len(findings)} finding(s)")
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
