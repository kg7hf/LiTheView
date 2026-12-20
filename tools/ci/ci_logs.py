# SPDX-FileCopyrightText: 2026 Paul R. Decker
# SPDX-License-Identifier: GPL-3.0-only

"""Make the folder where a CI job keeps its full logs, outside the checkout, and prune old runs.

The checkout of the next job runs `git clean`, which would delete anything inside it, so logs go
beside the workspace: <root>/<run id>-<attempt>/<job>. Only the newest --keep run folders stay.
When the folder cannot be made nothing is set and the logs stay in the checkout (build/ci-logs),
which the next job deletes: the job says so.

Usage: python tools/ci/ci_logs.py --root DIR --run RUN --job JOB [--keep 20]
Prints CI_LOG_DIR=<folder> on success (the workflow adds it to GITHUB_ENV). Exit 0 always, so a
runner without a writable place never fails a job.
"""

from __future__ import annotations

import argparse
import re
import shutil
import sys
from pathlib import Path
from typing import List, Sequence


def safe(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "-", name).strip("-") or "job"


def prune(root: Path, keep: int, current: str) -> List[str]:
    """Remove the oldest run folders so that `keep` remain, never the current one."""
    runs = [path for path in root.iterdir() if path.is_dir()]
    runs.sort(key=lambda path: (path.stat().st_mtime, path.name), reverse=True)
    survivors = {path.name for path in runs[:keep]} | {current}
    removed: List[str] = []
    for path in runs:
        if path.name not in survivors:
            shutil.rmtree(path, ignore_errors=True)
            removed.append(path.name)
    return removed


def make_log_folder(root: Path, run: str, job: str, keep: int) -> Path:
    run_folder = safe(run)
    folder = root / run_folder / safe(job)
    folder.mkdir(parents=True, exist_ok=True)
    prune(root, keep, run_folder)
    return folder


def main(argv: Sequence[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True)
    parser.add_argument("--run", required=True)
    parser.add_argument("--job", required=True)
    parser.add_argument("--keep", type=int, default=20)
    arguments = parser.parse_args(argv)
    try:
        folder = make_log_folder(Path(arguments.root).resolve(), arguments.run, arguments.job, arguments.keep)
    except OSError as error:
        print(f"no writable log place at {arguments.root} ({error}); full logs stay in build/ci-logs and are lost at the next job", file=sys.stderr)
        return 0
    print(f"CI_LOG_DIR={folder}")
    print(f"full logs of this job go to {folder}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
