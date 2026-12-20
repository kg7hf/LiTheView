# SPDX-FileCopyrightText: 2026 Paul R. Decker
# SPDX-License-Identifier: GPL-3.0-only

"""First step of every CI job: print the tools the job needs and fail with a clear message.

A job never installs a tool into a runner (no apt-get, no choco, no pip). When something is
missing or has the wrong version this prints every problem at once, so the owner can fix the
runner image in one go, and exits 1.

Usage: python tools/ci/check_runner_tools.py <profile>
Profiles: linux-host, memory-errors, windows-host, arm, static-analysis, checks, designer-windows, coverage.
Exit codes: 0 all present, 1 something missing or wrong, 2 unknown profile.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Tuple

PYTHON = "{python}"


@dataclass(frozen=True)
class Tool:
    """One required tool: how to ask for its version and what version it must have."""

    name: str
    command: Tuple[str, ...]
    pattern: str
    minimum: Optional[str] = None  # dotted version, compared numerically
    prefix: Optional[str] = None  # the version text must start with this
    note: str = ""
    env_var: str = ""  # when this environment variable is set, it names the executable to run


@dataclass(frozen=True)
class FileCheck:
    """A file that must exist, found by asking a tool for its path."""

    name: str
    command: Tuple[str, ...]
    note: str = ""
    env_var: str = ""  # when this environment variable is set, it names the executable to run


Requirement = object

GIT = Tool("git", ("git", "--version"), r"git version (\S+)")
CMAKE = Tool("cmake", ("cmake", "--version"), r"cmake version (\S+)", minimum="3.25")
NINJA = Tool("ninja", ("ninja", "--version"), r"^(\S+)", minimum="1.10")
PYTHON_TOOL = Tool("python", (PYTHON, "--version"), r"Python (\S+)", minimum="3.10")
CLANG_FORMAT = Tool(
    "clang-format", ("clang-format", "--version"), r"clang-format version (\S+)", prefix="19.1.1", env_var="CLANG_FORMAT"
)
LIZARD = Tool("lizard", (PYTHON, "-c", "import lizard; print(lizard.version)"), r"^(\S+)", prefix="1.24.0")

MSVC = Tool("cl (MSVC)", ("cl",), r"Version (\d+\.\d+\.\d+)", prefix="19.44.")

PROFILES: Dict[str, Tuple[Requirement, ...]] = {
    "linux-host": (
        GIT,
        CMAKE,
        NINJA,
        PYTHON_TOOL,
        Tool("g++", ("g++", "--version"), r"\)\s+(\d+\.\d+\.\d+)", prefix="14.", env_var="CXX"),
    ),
    "memory-errors": (
        GIT,
        CMAKE,
        NINJA,
        PYTHON_TOOL,
        Tool("g++", ("g++", "--version"), r"\)\s+(\d+\.\d+\.\d+)", prefix="14.", env_var="CXX"),
        FileCheck(
            "AddressSanitizer runtime (libasan)",
            ("g++", "-print-file-name=libasan.so"),
            note="gcc prints the bare file name when the library is not installed; the memory-errors job builds with -fsanitize=address",
            env_var="CXX",
        ),
        FileCheck(
            "UndefinedBehaviorSanitizer runtime (libubsan)",
            ("g++", "-print-file-name=libubsan.so"),
            note="gcc prints the bare file name when the library is not installed; the memory-errors job builds with -fsanitize=undefined",
            env_var="CXX",
        ),
    ),
    "coverage": (
        GIT,
        CMAKE,
        NINJA,
        PYTHON_TOOL,
        Tool("g++", ("g++", "--version"), r"\)\s+(\d+\.\d+\.\d+)", prefix="14.", env_var="CXX"),
        Tool(
            "gcov",
            ("gcov", "--version"),
            r"\)\s+(\d+\.\d+\.\d+)",
            prefix="14.",
            env_var="GCOV",
            note="the gcov of the compiler that builds: its data files are not read by another version",
        ),
    ),
    "windows-host": (
        GIT,
        CMAKE,
        NINJA,
        PYTHON_TOOL,
        MSVC,
    ),
    "arm": (
        GIT,
        CMAKE,
        NINJA,
        Tool(
            "arm-none-eabi-g++",
            ("arm-none-eabi-g++", "--version"),
            r"\)\s+(\d+\.\d+\.\d+)",
            prefix="14.3.1",
            note="the recorded size budgets are measured with this compiler",
        ),
        FileCheck(
            "newlib libstdc++ for Arm",
            ("arm-none-eabi-g++", "-print-file-name=libstdc++.a"),
            note="gcc prints the bare file name when the library is not installed",
        ),
    ),
    "static-analysis": (
        GIT,
        CMAKE,
        NINJA,
        Tool("pwsh (PowerShell 7)", ("pwsh", "-NoProfile", "-Command", "$PSVersionTable.PSVersion.ToString()"), r"^(\S+)", minimum="7.0"),
        Tool(
            "cppcheck",
            ("cppcheck", "--version"),
            r"Cppcheck (\S+)",
            minimum="2.15",
            note="2.13.0 reports danglingTempReference on correct code in tests/control_events_test.cpp",
        ),
        Tool("clang-tidy", ("clang-tidy", "--version"), r"LLVM version (\S+)", prefix="19.1.1"),
    ),
    "checks": (
        GIT,
        PYTHON_TOOL,
        CLANG_FORMAT,
        LIZARD,
        # The script tests compile and run a small program under gcov (tests/scripts/test_ci_tools.py).
        Tool("g++", ("g++", "--version"), r"\)\s+(\d+\.\d+\.\d+)", prefix="14.", env_var="CXX"),
        Tool("gcov", ("gcov", "--version"), r"\)\s+(\d+\.\d+\.\d+)", prefix="14.", env_var="GCOV"),
    ),
    "designer-windows": (
        GIT,
        CMAKE,
        PYTHON_TOOL,
        Tool(
            "g++ (MinGW)",
            ("g++", "--version"),
            r"\)\s+(\d+\.\d+\.\d+)",
            prefix="14.",
            note="the preview worker is built with the MinGW compiler, as in the first green run (WinLibs 14.2.0)",
        ),
        Tool(
            "mingw32-make",
            ("mingw32-make", "--version"),
            r"GNU Make (\S+)",
            minimum="4.0",
            note="the windows-mingw-debug preset that builds the preview worker names the MinGW Makefiles generator",
        ),
        Tool(
            "dotnet SDK",
            ("dotnet", "--version"),
            r"^(\S+)",
            minimum="10.0.400",
            note="tools/designer/global.json asks for 10.0.400 (latestPatch)",
        ),
        Tool(
            "Windows PowerShell execution policy",
            ("powershell.exe", "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", "Get-ExecutionPolicy"),
            r"^(RemoteSigned|Bypass|Unrestricted)\s*$",
            note="the image and animation converter tests run tools/convert-*.ps1 through powershell.exe",
        ),
    ),
}


def parse_version(text: str) -> Tuple[int, ...]:
    return tuple(int(part) for part in re.findall(r"\d+", text)[:4])


def at_least(version: str, minimum: str) -> bool:
    return parse_version(version) >= parse_version(minimum)


def resolve(command: Sequence[str]) -> List[str]:
    return [sys.executable if part == PYTHON else part for part in command]


def run_command(command: Sequence[str]) -> Tuple[Optional[str], str]:
    """Run a command; return (output, problem). output is None when it could not be started."""
    try:
        result = subprocess.run(resolve(command), capture_output=True, text=True, errors="replace", timeout=60, check=False)
    except FileNotFoundError:
        return None, "not found on PATH"
    except (OSError, subprocess.TimeoutExpired) as error:
        return None, f"could not be run: {error}"
    return result.stdout + result.stderr, ""


def tool_command(tool: Tool) -> Tuple[str, ...]:
    """The tool's command, with the executable replaced by the one its environment variable names."""
    override = os.environ.get(tool.env_var, "").strip() if tool.env_var else ""
    return (override,) + tool.command[1:] if override else tool.command


def check_tool(tool: Tool) -> Tuple[bool, str]:
    output, problem = run_command(tool_command(tool))
    if output is None:
        return False, f"{tool.name}: {problem}"
    match = re.search(tool.pattern, output, re.MULTILINE)
    if match is None:
        first = output.strip().splitlines()[:1]
        reason = f"; {tool.note}" if tool.note else ""
        return False, f"{tool.name}: cannot read its version (first line: {first[0] if first else 'empty output'}){reason}"
    version = match.group(1)
    if tool.prefix is not None and not version.startswith(tool.prefix):
        reason = f"; {tool.note}" if tool.note else ""
        return False, f"{tool.name}: found {version}, need {tool.prefix}{reason}"
    if tool.minimum is not None and not at_least(version, tool.minimum):
        reason = f"; {tool.note}" if tool.note else ""
        return False, f"{tool.name}: found {version}, need at least {tool.minimum}{reason}"
    return True, f"{tool.name} {version}"


def check_file(check: FileCheck) -> Tuple[bool, str]:
    override = os.environ.get(check.env_var, "").strip() if check.env_var else ""
    output, problem = run_command((override,) + check.command[1:] if override else check.command)
    if output is None:
        return False, f"{check.name}: {problem}"
    path = output.strip().splitlines()[0] if output.strip() else ""
    if not path or not os.path.isabs(path) or not os.path.exists(path):
        reason = f" ({check.note})" if check.note else ""
        return False, f"{check.name}: not installed{reason}"
    return True, f"{check.name} at {path}"


def check_profile(requirements: Sequence[Requirement]) -> Tuple[List[str], List[str]]:
    """The 'ok' lines and the problem lines for a list of requirements."""
    good: List[str] = []
    bad: List[str] = []
    for requirement in requirements:
        if isinstance(requirement, Tool):
            ok, text = check_tool(requirement)
        else:
            ok, text = check_file(requirement)  # type: ignore[arg-type]
        (good if ok else bad).append(text)
    return good, bad


GIGABYTES_PER_COMPILE = 2.5  # one cc1plus on the largest test files; a runner killed compilers below this


def available_memory_bytes() -> Optional[int]:
    """Memory available to new processes right now, or None when it cannot be read."""
    try:
        with open("/proc/meminfo", encoding="ascii") as meminfo:
            for line in meminfo:
                if line.startswith("MemAvailable:"):
                    return int(line.split()[1]) * 1024
    except (OSError, ValueError, IndexError):
        pass
    if os.name == "nt":
        try:
            import ctypes

            class MemoryStatus(ctypes.Structure):
                _fields_ = [
                    ("length", ctypes.c_ulong), ("load", ctypes.c_ulong), ("total", ctypes.c_ulonglong),
                    ("available", ctypes.c_ulonglong), ("page_total", ctypes.c_ulonglong), ("page_available", ctypes.c_ulonglong),
                    ("virtual_total", ctypes.c_ulonglong), ("virtual_available", ctypes.c_ulonglong), ("extended", ctypes.c_ulonglong),
                ]

            status = MemoryStatus()
            status.length = ctypes.sizeof(MemoryStatus)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):  # type: ignore[attr-defined]
                return int(status.available)
        except (OSError, AttributeError):
            pass
    return None


def build_jobs(cpus: int, available: Optional[int]) -> int:
    """How many compiles to run at once: all CPUs, but no more than the free memory can hold."""
    if available is None:
        return max(1, cpus)
    return max(1, min(cpus, int(available / (GIGABYTES_PER_COMPILE * 1024 ** 3))))


def machine_summary() -> str:
    cpus = os.cpu_count() or 1
    available = available_memory_bytes()
    memory = "unknown" if available is None else f"{available / 1024 ** 3:.1f} GiB"
    return f"machine: {cpus} cpus, {memory} memory available, {build_jobs(cpus, available)} parallel compiles"


def main(argv: Sequence[str]) -> int:
    if argv == ["--jobs"]:
        print(build_jobs(os.cpu_count() or 1, available_memory_bytes()))
        return 0
    if len(argv) != 1 or argv[0] not in PROFILES:
        print(f"usage: check_runner_tools.py <{'|'.join(PROFILES)}> | --jobs", file=sys.stderr)
        return 2
    good, bad = check_profile(PROFILES[argv[0]])
    print(f"runner tools for '{argv[0]}':")
    print(f"  {machine_summary()}")
    for line in good:
        print(f"  ok      {line}")
    for line in bad:
        print(f"  MISSING {line}")
    if bad:
        print(
            f"\n{len(bad)} tool(s) missing or wrong on this runner. CI jobs never install tools; "
            "the runner image needs them (see docs/CI.md).",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
