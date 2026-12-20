# Contributing to LiTheView

This file is for work in this private repository (`LiTheView-full`). Nothing lands on `main` directly:
a pull request, a green `Merge gate` and the owner's merge (the owner does not merge on red, whether or not
the repository enforces it yet). CI runs on self-hosted runners only; the
account has no hosted minutes, so nothing here may use a GitHub-hosted runner (details and the lint that
enforces it: [docs/CI.md](../docs/CI.md)).

## Definition of done

A pull request is ready (not draft) only when all of this is true at the head you hand over:

1. **One purpose, written down.** The body names the purpose, what changed, and the embedded impact:
   what reaches an Arm build and how much, or that nothing does.
2. **Its own CI is green at that head**, and the body names the run id and what each job ran. A claim names
   what ran: "Windows ran", "Linux compiled", "not run".
3. **Format, complexity and count-downs are clean on what you changed**, run locally first
   (commands below).
4. **New behavior has a test that fails without the change.** Show the failing run and the passing run in
   the body. A fix to a defect starts from a test that reproduces it.
5. **Golden frames change only when the change is meant to change them.** Each changed golden is named in
   the body with the reason.
6. **Arm sizes stay within the ceilings.** Report the delta per object. A ceiling is a tripwire for "did the
   developer think about embedded". It rises only by a named allowance with the measured cost and who pays
   for it, in its own reviewed change ([docs/CONFORMANCE.md](../docs/CONFORMANCE.md) has the existing
   allowances).
7. **Every list the change touches is updated in the same pull request** ([Same-PR lists](#same-pr-lists)).
8. **No suppression.** No `NOLINT`, no `cppcheck-suppress`, no `#pragma` that silences a warning, no
   `clang-format off`, no `continue-on-error` or `|| true` on a gate, no skipped or retried test, no
   allow-list entry, ceiling or count raised to make a check pass. Count-downs, ceilings and the complexity
   allow-list only move down, in the pull request whose change moves them.
9. **No Actions artifacts and no hosted runner.** Nothing is uploaded; logs stay on the runner.
10. **A second session has reviewed it**, and the review is written into the pull request.
11. **Documentation is current**: a changed widget updates the [widget registry](../docs/WIDGET_REGISTRY.md)
    and its page; a changed CI job updates [docs/CI.md](../docs/CI.md).

A pull request stays draft until the reviewing session has checked it. The owner merges; no session merges,
and none pushes to `main`.

## What enforces what

"Hard" means a red job turns `Merge gate` red. "Review" means only a reviewer checks it. `Merge gate` is
the check to require: it fails unless every other job of `conformance.yml` succeeded (skipped, cancelled
and missing count as failures). **`main` has no required status checks yet; the owner still has to set
`Merge gate` as one. Until then the rule is the owner's: do not merge on red.** Names are the real job and
script names; the job table is in [docs/CI.md](../docs/CI.md).

| Rule | Enforced by | Threshold | When | Strength |
| --- | --- | --- | --- | --- |
| C++ builds clean | `host-linux` (GCC) and `host-windows` (MSVC), Debug and Release, `LITHEVIEW_WARNINGS_AS_ERRORS=ON` | the first-party warning set, no warning; `tests/narrowing_gate.cmake` fails configure when a removed flag stops catching a narrowing | every pull request | Hard |
| C++ tests pass | `ctest` in `host-linux` and `host-windows`, then again in the installed-package consumer | every registered test passes; `--no-tests=error` fails a run that found none | every pull request | Hard |
| Explicit casts | the cast audit (`tools/check_casts.py`, a build target when tests are on, and its own tests in `checks`) | no C-style, functional or unreviewed named cast; the reviewed boundaries are in [docs/CAST_AUDIT.md](../docs/CAST_AUDIT.md) | every pull request | Hard |
| Format on changed lines | `checks`: `tools/check_changed_format.py`, clang-format 19.1.1 | every added or changed line in `include`, `src`, `tests` is clean; old code is never reformatted | every pull request | Hard |
| Complexity | `checks`: `tools/check_complexity.py`, lizard 1.24.0, `tools/complexity-allowlist.json` | a new function at most CCN 15 and 80 lines; a listed function may not grow; a fixed one leaves the list in the same change | every pull request | Hard |
| Count-downs | `checks`: `tools/check_countdowns.py`, `tools/countdown-ceilings.json` | each counter at or below its ceiling, and the ceiling lowered when the count falls ([docs/COUNTDOWNS.md](../docs/COUNTDOWNS.md)). When a counter's own definition changed it exits 0 with "OK, BUT review needed": that path is review-only, so a reviewer reads that change | every pull request | Hard, except a changed definition (Review) |
| Script tests | `checks`: `tools/ci/run_script_tests.py --fail-on-skip` over `tests/scripts` | every test passes and none is skipped | every pull request | Hard |
| Memory errors | `memory-errors`: a Debug build of the Linux ctest graph with `-fsanitize=address,undefined`, no recovery, then `tools/ci/ctest_gate.py sanitized` | no sanitizer report and no leak; every compile and link carries the exact flags; no suppression, option or excluded test | every pull request | Hard |
| The same tests on both Linux jobs | `tools/ci/ctest_gate.py list` against `tools/ci/linux-ctest-tests.txt` in `host-linux` and `memory-errors` | the registered test list equals the committed one; no test with `WILL_FAIL`, a regular-expression pass or skip, `DISABLED` or a sanitizer option | every pull request | Hard |
| Terminal compiler proof | `terminal-proof-linux` (GCC 14.2.0) and `terminal-proof-windows` (MSVC 19.44.35215.0), Debug and Release: `tests/terminal_compiler_proof` consumes the installed package and builds one program plus the designer's generated form under the terminal's own options (`tests/terminal_compiler_proof/terminal_options.cmake`) | no warning under `/W4 /WX /permissive-` or `-Wall -Wextra -Wpedantic -Werror`; no suppression or pragma in the proof; the compiler is the pinned one. A compile and link proof, not a run. Known limit: the proof defines `_HAS_EXCEPTIONS=0` while the package does not ([issue 28](https://github.com/kg7hf/LiTheView-full/issues/28)) | every pull request | Hard |
| Static analysis | `static-analysis`: `tools/run-static-analysis.ps1` (compiler, Cppcheck, critical Clang-Tidy) | no finding of the critical profile | every pull request | Hard |
| Arm size and stack | `arm-cross-builds`: Cortex-M33 with `tools/check_embedded_budget.cmake`, Cortex-M7 portable core | archive, RAM and stack-frame ceilings | every pull request | Hard |
| Designer (C#) builds and passes | `designer-tests` (Windows): `dotnet build` with warnings as errors, then `tools/ci/run_designer_tests.py` | Core, App and Service each print their exact expected count; a lower or higher count fails | every pull request | Hard |
| Workflow rules | `tools/ci/check_workflows.py` inside the script tests | self-hosted label sets only, pinned actions, no artifacts, no `continue-on-error`; every job of `conformance.yml` is in the gate's `needs` and `--require` (`coverage.yml` is the one advisory workflow and is exempt, by name) | every pull request | Hard |
| Runner tools | `tools/ci/check_runner_tools.py <profile>` as the first step after the checkout of every job except the gate | the named tools at the named versions | every job but the gate | Hard |
| Line coverage | `.github/workflows/coverage.yml` (`coverage-linux`): gcov over the host build, summed per directory (`tools/ci/coverage_summary.py`) | **none**: a report only. The job fails on a build or test failure or when nothing could be measured, never on a number; it is not in `Merge gate` | nightly, and on a pull request that changes the workflow or its scripts | Report only |
| Generated widget metadata matches the catalog | `tests/generated_widget_metadata_test.cpp` (C++) and the designer Core tests (C#) | widget count, property count and the catalog's SHA-256 equal the generated header and `BuiltInWidgetCatalog.g.cs` | every pull request | Hard |
| Widget registry matches the catalog | `tests/scripts/test_widget_registry.py` | one registry row per widget in `schema/widgets.json`, in catalog order, and one per `ViewKind` (any order); the named files exist and the class is defined in its header | every pull request | Hard |
| VS Code extension tests | `node --test` in `tools/vscode` (`npm test`) and `tools/test-vscode-designer.ps1` | all pass | run by hand | **Not in CI** |
| PowerShell script quality, JavaScript lint | nothing automated | [docs/TOOLING_STANDARD.md](../docs/TOOLING_STANDARD.md) | review | Review only |
| Purpose, embedded impact, golden reasons, size deltas, second-session review | the pull request template and a reviewer | the definition of done above | every pull request | Review only |

## Not enforced yet

These are decided or visible but no job fails when they are broken:

- the VS Code extension's unit tests are not run by CI (the job list has no Node step)
- the Linux designer tests: the Core converter test needs `powershell.exe` and `System.Drawing`
  ([docs/CI.md](../docs/CI.md), "Why Windows only")
- a lint or format check for C#, JavaScript and PowerShell beyond what `dotnet build` reports
- a clang check-only build; the sanitizers cover the Linux ctest graph only (no Windows or Arm run)
- any threshold on line coverage (the nightly report has none)

## Same-PR lists

A change that touches one of these updates the rest of its list in the same pull request.

| You change | Also change |
| --- | --- |
| a workflow job | `Merge gate` `needs` and `--require`; the job counts and lists in `tests/scripts/test_ci_tools.py`; the job table in `docs/CI.md`; the profile in `tools/ci/check_runner_tools.py` and `check_workflows.py` if the job needs a tool |
| a tool on a runner | `tools/ci/check_runner_tools.py` and the runner section of `docs/CI.md`: tool, version, runner, why (agents may install build and test tools themselves; a security setting, account, service or execution policy goes to the owner first) |
| a designer test | the expected count in `tools/ci/run_designer_tests.py` (`SUITES`) and `docs/CI.md` |
| a C++ test | `tests/CMakeLists.txt` (executable and `add_test`), the table in `tests/README.md` and `tools/ci/linux-ctest-tests.txt` (`host-linux` and `memory-errors` fail on a test that is not in it, or one that is missing) |
| a widget | the checklist in [docs/WIDGET_REGISTRY.md](../docs/WIDGET_REGISTRY.md) |
| a count-down, complexity or cast-audit entry | the file that holds it (`tools/countdown-ceilings.json`, `tools/complexity-allowlist.json`, `tools/cast_audit_skip.txt`), lowered, never raised |
| a size ceiling | `CMakeLists.txt` and `docs/CONFORMANCE.md`, as a named allowance, in its own pull request |
| a file that ships in the public tree | `tools/publication-deny-list.json` and `docs/PUBLICATION.md` |

## Before you ask for review

Run these from the repository root on your branch. clang-format 19.1.1 and lizard 1.24.0 are in
`tools/requirements-checks.txt`; the script tests also need `g++` and `gcov` 14 (one test compiles and
measures a small program):

```
python tools/check_changed_format.py --base origin/main
python tools/check_complexity.py --base origin/main
python tools/check_countdowns.py --base origin/main
python tools/ci/run_script_tests.py --fail-on-skip
python tools/check_casts.py --root .
```

Then fill in the pull request template, and mark the pull request ready only when the definition of done
holds.
