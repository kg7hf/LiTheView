# Tooling standard: designer (C#), VS Code extension (JavaScript), scripts (Python, PowerShell)

One page. The C++ library has its own rules in [style_guide.md](style_guide.md). This page covers the
code around it. "Enforced" names the job that fails; "convention" means a reviewer holds the line
([CONTRIBUTING.md](../.github/CONTRIBUTING.md) has the full table).

## All of it

- **Header.** Every file starts with the two SPDX lines of [style_guide.md](style_guide.md)
  (`GPL-3.0-only`, `2026 Paul R. Decker`; a shebang or `#requires` stays first). Convention.
- **A failing check is never hidden.** No skipped or retried test, no `continue-on-error`, no `|| true`,
  no suppression to pass a check. Enforced for workflows (`tools/ci/check_workflows.py`); convention
  elsewhere.
- **A count is exact.** A test program, a script or a gate that reports how many checks ran is compared
  with the expected number, and a lower number fails. A test that vanished is a failure, not a smaller pass.
- **Exit codes.** `0` ok, `1` a finding (the thing checked is wrong), `2` the tool could not run (a missing
  file, tool or input). A tool never exits `0` having checked nothing.
- **Tools and versions are named.** What a script needs from a runner goes into
  `tools/ci/check_runner_tools.py` and [CI.md](CI.md) with its version.
- **Windows and Linux.** Say which a tool supports. A Windows-only dependency (PowerShell with
  `System.Drawing`, WinForms) keeps that code out of the Linux job and the reason is written down
  ([CI.md](CI.md), "Why Windows only").

## Designer (C#, `tools/designer`)

- **.NET 10 SDK 10.0.400**, C# 14 (`global.json`, `Directory.Build.props`). A newer SDK band needs the file
  changed in its own pull request.
- **Build is the linter.** `Directory.Build.props` sets nullable, warnings as errors, analyzers at
  `latest-recommended`, code style enforced in build. Enforced: `designer-tests` builds the solution in
  Release. Fix the code; do not add `#pragma warning disable` or a `NoWarn`. (An analyzer wants an explicit
  `CancellationToken.None`: write it.)
- **Layout.** File-scoped namespaces, an `Async` suffix on methods that return a task, a
  `CancellationToken` as the last parameter (`Preview/PreviewWorkerClient.cs` is the model). Convention.
- **Tests.** Core, App and Service tests are console programs that print `PASS name` or `FAIL name: reason`,
  then a count line. A new test is registered in the program's list and the expected count in
  `tools/ci/run_designer_tests.py` is raised in the same change. A race or defect gets a deterministic test
  that fails without the fix. Enforced (exact counts).
- **Generated catalog.** `BuiltInWidgetCatalog.g.cs` is generated from `schema/widgets.json`; a change moves
  the SHA-256 the tests hold ([WIDGET_REGISTRY.md](WIDGET_REGISTRY.md)). Never edit a `.g.cs` file by hand.

## VS Code extension (JavaScript, `tools/vscode`)

- **Plain Node, CommonJS, no dependencies.** `package.json` has none; the only imports are `vscode` and
  `node:` modules. Adding a dependency is its own pull request with the reason. Convention.
- **`'use strict';`** at the top of every file (true of all files today). Convention.
- **Logic in `lib/`, wiring in `extension.js`.** Anything testable goes in `lib/` and takes its inputs as
  arguments (a file reader, a clock), so a test passes a fake. The extension host is exercised only by
  `tests/extension-host.test.js` and `tools/test-vscode-designer.ps1`.
- **Tests.** `node --test tests/*.test.js` (`npm test`). Most `lib/` modules have a test file (`new-project-host.js` has none; a new module gets one). **Not run by
  CI today** ([CONTRIBUTING.md](../.github/CONTRIBUTING.md), "Not enforced yet"): run it before you hand
  over a change, and say so in the pull request.
- **Edits are versioned.** A document edit goes through `applyVersionedEdit` in `lib/document-version.js`,
  so a stale edit is refused rather than applied.

## Scripts (Python and PowerShell, `tools`, `tools/ci`)

- **Python 3.10 or newer, standard library only.** The exceptions are the pinned pair in
  `tools/requirements-checks.txt` (clang-format, lizard) and Pillow in `tools/generate_gallop_frames.py`.
  `from __future__ import annotations` first (every script has it today), type hints, and a docstring that
  states what fails and the exit codes (see `tools/ci/merge_gate.py`). Convention.
- **Tests for every CI script** are `unittest` files in `tests/scripts`, run by the `checks` job with
  `--fail-on-skip`. A script that decides a gate has a test that makes it fail on purpose. Enforced.
- **Logic lives in a tested script, not in workflow YAML.** A workflow step runs a command; a loop, a
  condition or a retry belongs in a script with a test. The Windows runner's shell is `cmd`.
- **PowerShell 7.2 or newer, and not on the Windows runner.** The Linux `static-analysis` job runs
  `pwsh ./tools/run-static-analysis.ps1`; on the Windows runner the execution policy refuses scripts and
  `bash` is a launcher with no distribution, so a Windows step is a single `cmd` command. Every script
  sets `$ErrorActionPreference = 'Stop'`; new scripts also set `Set-StrictMode -Version Latest` and
  `#requires -Version 7.2`. Today all 17 set the first, 9 set `Set-StrictMode`, and only 5 set both
  `Set-StrictMode` and `#requires`, so the older scripts are not a model. Convention.
- **Paths.** Resolve from `$PSScriptRoot` or `__file__`, not the current directory. Full logs of a CI job go
  outside the checkout (`tools/ci/ci_logs.py`).
- **No secret, token or machine path** in a script, a log or a message.
