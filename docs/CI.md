# Continuous integration (L1)

`.github/workflows/conformance.yml` runs on every pull request, on every push to `main`, and by hand (`coverage.yml` is a nightly report, below).
It runs on **self-hosted runners only** (owner decision 2026-12-17: the account runs out of
GitHub-hosted minutes). `tools/ci/check_workflows.py` and `tests/scripts/test_ci_tools.py` fail the
build of anything that would change that.

## Runners

| label set (exactly, in this order) | machine | used by |
| --- | --- | --- |
| `[self-hosted, Linux, X64, litheview-linux]` | dev-pc-litheview-linux-01 | Linux host builds, Arm cross-builds, static analysis, checks, the gate |
| `[self-hosted, Windows, X64, litheview-msvc]` | backup-dev-litheview-msvc-01 | Windows MSVC host builds |

`runs-on` is written on one line with one of these two values, never an expression, so no job can
land on a hosted runner.

## Jobs

| job | runner | what |
| --- | --- | --- |
| `host-linux` (Debug, Release) | Linux | configure, build, ctest, install, installed-package consumer; G++, warnings as errors |
| `memory-errors` | Linux | the Linux ctest graph again under AddressSanitizer and UndefinedBehaviorSanitizer (below) |
| `host-windows` (Debug, Release) | Windows | the same with MSVC and `LITHEVIEW_BUILD_WIN32=ON`; the runner's launcher loads the Visual Studio environment |
| `arm-cross-builds` | Linux | Cortex-M33 with the size and stack budget gate, Cortex-M7 portable core; prints the M33 metrics |
| `static-analysis` | Linux | `tools/run-static-analysis.ps1`: compiler, Cppcheck and critical Clang-Tidy; needs Cppcheck 2.15 or newer (2.13.0 reports a false `danglingTempReference` at `tests/control_events_test.cpp:269`) |
| `checks` | Linux | script tests (`tools/ci/run_script_tests.py --fail-on-skip`: a skipped test fails the job; this includes the cast audit's own tests in `tests/scripts/test_check_casts.py`), `check_changed_format.py`, `check_complexity.py`, `check_countdowns.py` (full history; base is the previous commit on a push to `main`, `origin/main` otherwise) |
| `designer-tests` | Windows | builds the native preview worker (`cmake --fresh --preset windows-mingw-debug`, then `--target litheview_designer_preview_worker --parallel 2`) and the designer solution (`dotnet build tools/designer/LitheView.Designer.sln -c Release`), then runs the managed tests with `tools/ci/run_designer_tests.py`: Core **108**, App **18**, Service **1116** checks, each an exact count (below) |
| `terminal-proof-linux`, `terminal-proof-windows` (Debug, Release) | Linux, Windows | the terminal compiler proof (below): the installed package, then one program that includes LitheView and one designer-generated form, compiled and linked under the terminal's own compiler options with GCC 14.2.0 and MSVC 19.44.35215.0 |
| `merge-gate` ("Merge gate") | Linux | fails unless every other job succeeded: skipped, cancelled and missing count as failures; the decision is `tools/ci/merge_gate.py` (unit-tested) |

**The memory-error job.** `memory-errors` configures a Debug build with `-fsanitize=address,undefined
-fno-sanitize=vptr -fno-sanitize-recover=all -fno-omit-frame-pointer` in `CMAKE_C_FLAGS`,
`CMAKE_CXX_FLAGS` and both linker flag variables (the set the terminal's memory-error job uses),
builds with warnings as errors and runs `ctest` over the same tests as `host-linux`. A sanitizer report
aborts the program (`-fno-sanitize-recover=all`; a leak makes it exit non-zero), so the test and the
job fail. `-fno-sanitize=vptr` is there because the code is built `-fno-rtti`
(`LITHEVIEW_DISABLE_EXCEPTIONS_RTTI`, which `litheview_core` propagates to every target that uses its
headers) and the vptr check needs RTTI; the one test source built with RTTI has no polymorphic class. There is
no suppression file, no excluded test, no `continue-on-error`, no `|| true`, and no `ASAN_OPTIONS`,
`UBSAN_OPTIONS` or `LSAN_OPTIONS`.

`tools/ci/ctest_gate.py` backs that up. Both Linux jobs run `ctest_gate.py list` against
`tools/ci/linux-ctest-tests.txt` before they run `ctest`, so they run exactly the same tests:
**a new or removed test means editing that file in the same change**, or both jobs fail. It also
refuses a test with `WILL_FAIL`, `PASS_REGULAR_EXPRESSION`, `SKIP_REGULAR_EXPRESSION`,
`SKIP_RETURN_CODE`, `DISABLED` or a sanitizer option in `ENVIRONMENT` or `ENVIRONMENT_MODIFICATION`
(a report could not fail it). In the memory-error job `ctest_gate.py sanitized` also checks that:

* the build's `CMakeCache.txt` holds the exact flags;
* every translation unit in `compile_commands.json` and every executable and library link in
  `build.ninja` carries all four flags and no other `-fsanitize` or `-fno-sanitize` option, so a
  target-level option cannot add, remove or replace one (the job cannot pass on an uninstrumented build);
* every test runs a binary this build linked, or Python with `-m unittest`, `tools/check_casts.py` or `tools/golden_frames.py`
  (a new Python test script is added to `PYTHON_TEST_SCRIPTS` in the gate), never a wrapper that could
  ignore the exit status;
* the environment sets no `*SAN_OPTIONS`;
* no first-party C or C++ source or header defines `__asan_default_options`, `__ubsan_default_options`
  or `__lsan_default_options` (or the `msan`/`tsan` ones), uses `no_sanitize`, or calls
  `__lsan_disable`, `__lsan_ignore_object`, `__lsan_register_root_region` or
  `__asan_unpoison_memory_region`: options compiled into code cannot be seen in any flag.

The gate cannot see a sanitizer option a test program reads from a file it opens itself, or a source
that switches a check off some other way; review a change to a test's own code for that.

**What the memory-error job covers.** It runs the 22 native tests and the 4 Python script tests of the
list (26 in all); the sanitizers see the native ones, and the Python tests check the sources
(`check_casts.py` and its unit tests) and compare the rendered frames with the golden images
(`golden_frames.py` and its unit tests; the render program they run is built with the sanitizers too). It does not run the installed-package consumer that `host-linux`
runs: that checks the install layout and a consumer built with its own flags, not the library under a
sanitizer. Windows has no sanitizer job (MSVC's AddressSanitizer is a different tool) and no exact-list
check: `host-windows` runs whatever `ctest` finds, so a test added or dropped there is not caught by the
list.

`Merge gate` is the one name to require in branch protection. Its first step refuses a pull request
from a fork, before any checkout; it then checks out this repository and runs `tools/ci/merge_gate.py`
with the `needs` results as JSON. A manual run (`workflow_dispatch`) has no inputs and runs every job,
so there is no case in which the gate accepts a skipped job.

`tools/check_countdowns.py` runs in `checks` with the same base. It exits 0 when it only asks for a
review, so the job prints the last 15 lines of its output: a last line that starts `OK, BUT review
needed (...)` is what a reviewer reads (a changed ceiling, a changed counter definition, or a changed
script). `tools/prepare_publication.py` is not part of this workflow.

## Designer tests

`tools/ci/run_designer_tests.py` runs the three managed test programs of `tools/designer/tests`
against the built solution and the native preview worker. For each it fails the job when the program
exits with anything but 0, when a test prints `FAIL` (each failing test is named in the job output),
when the count line is missing, and when the count is **not exactly** the expected one: Core 108
(`RESULT 108/108 passed`), App 18, Service 1116 (`PASS: 1116 service checks`). A lower count fails, for
example a test that vanished or a Service run that found no worker and skipped its native checks;
a higher count fails too, so whoever adds or removes a test changes `SUITES` in that script in the
same change. Nothing is retried and nothing is skipped; the job has no `continue-on-error`.

The expected counts are the ones measured at LiTheView-full `e4c2b6a` on the Windows runner.
The preset is called `windows-mingw-debug` and names the MinGW Makefiles generator. The job pins the
compiler to the MinGW one (`-DCMAKE_C_COMPILER=gcc -DCMAKE_CXX_COMPILER=g++`; on the runner that is
WinLibs GNU 14.2.0), because with only the preset the compiler follows the order of `PATH`, where the
Visual Studio environment also puts `cl`: an earlier hand run built the worker with MSVC and got
102/102, the first CI run used GNU and got 102/102 too, so the pin keeps the measured one. The job
needs `g++` 14, `mingw32-make`, the .NET SDK `tools/designer/global.json` asks for (10.0.400 or
newer) and a Windows PowerShell whose execution policy lets `powershell.exe` run the converter
scripts (`RemoteSigned`, set in the runner's process tree).

**Byte-exact files.** The designer tests compare checked-in files byte for byte with generated output
and with SHA-256 locks. git on the Windows runner converts LF to CRLF when it writes files
(`core.autocrlf`), which broke 20 Core tests on the first run (82/102: `assets/status-icon.svg`
is 126 bytes instead of 123, and so on). The job therefore rewrites every file with
`core.autocrlf=false` before it builds; a plain checkout cannot do that, because it does not rewrite a
file whose content did not change. The same failures occur on any Windows machine with `core.autocrlf=true`
(the Git for Windows default) that runs these tests; the repository has no `.gitattributes` rule for
this, and its files are a mix of LF and CRLF on purpose, so none was added.

**Why Windows only.** At `00ba298` the Linux runner ran Core 101/102 and Service 991. The Core failure was
real and permanent on Linux, not a flaw of the runner: `native conversion matches an independent
packing oracle` runs `tools/convert-image.ps1` through `powershell.exe`, a Windows PowerShell script
that loads `System.Drawing`; neither exists on Linux. App.Tests is a `net10.0-windows` program and
holds two more converter tests. A Linux job would have to skip or tolerate a named failure, which this
gate does not do; it needs the converters ported or the tests made platform-aware first.

**The cancellation race, fixed.** `native preview worker renders and restarts` (Core.Tests `Program.cs`)
cancels a render 1 ms after asking for it and expects a `PreviewWorkerException`. `PreviewWorkerClient`
took its gate with the caller's token outside the code that wraps a cancellation, so when more than 1 ms
passed before the call got there (a loaded machine, two runs at once) a raw `TaskCanceledException`
("A task was canceled.") escaped: Core 101/102 once in a GNU-built worker run, 102/102 alone. The client
now takes the gate through `AcquireGateAsync` in `StartAsync`, `RenderAsync` and `RenderSegmentsAsync`: a
cancellation while the request waits for the gate fails as a cancelled render does (`PreviewWorkerException`,
failed request id kept, isolated worker terminated, the next request starts a clean one), and the
termination waits for any request in flight. Two Core tests make the cases deterministic without a timer: a
token cancelled before the call, and a cancellation while another holder owns the gate. They take Core
from 102 to 104.

The windowed target (N2) takes Core from 104 to 108 with four tests (the window, keyboard and mouse-wheel
catalogue entries; the manifest's namespace and default face; a namespaced project's one target and its checked
input contract; the native preview drawing the default face and a screen of 256 views) and Service from 992 to
1004 checks (catalogue inputs through project creation and `project.input`, and an all-screens export).
Raising the child limit to 128 (the designer, the target-profile capacity and the Service test that fills a panel to it)
takes Service to 1116 checks; the checked target profiles say `maxChildrenPerView` 128, which changes their hashes.

## Terminal compiler proof

`tests/terminal_compiler_proof` is a separate CMake project that consumes the installed LitheView
package the way the terminal will (`find_package(LitheView)`, `LITHEVIEW_DESTINATION_FORMAT=ALL`) and
builds two executables. `litheview_terminal_compiler_proof` is `main.cpp` and the designer's generated
`main_form.cpp` from `tests/designer-fixtures/document-compiler-smoke/generated`: it builds the form,
draws it into a 480 by 272 buffer and sends it the select key. The point is the compile and the link
under the terminal's options, not the run. `litheview_terminal_headless_proof` is `headless_main.cpp`
and the generated 640 by 480 `window_form.cpp` from `tests/designer-fixtures/headless-640x480-smoke/
generated`, linked with the installed `LitheView::PlatformHeadless`: it builds the form, renders it on
the headless platform ([HEADLESS_PLATFORM.md](HEADLESS_PLATFORM.md)) and compares the frame with the
stored golden `tests/headless-goldens/window_form_rgb565_start.json`, so the same compilers that build
the terminal also render a 640 by 480 page without a window. The golden's text is in
`headless_golden.hpp` (a script test keeps it equal to the file), so the program opens no file (`fopen` is a C4996 error under `/W4 /WX`, and
`<fstream>` and `<filesystem>` do not build under `/EHs-c-`).

The options live in `tests/terminal_compiler_proof/terminal_options.cmake`. They are copied from the
terminal and core, which stay the owners, and the file names its sources:

| Option | Copied from |
| --- | --- |
| C++23, no extensions; MSVC `/W4 /WX /permissive-`; GCC `-Wall -Wextra -Wpedantic -Werror -Wdouble-promotion -Wno-error=double-promotion` | `modem-terminal-full` `CMakeLists.txt` (`modem_project_options`), main `bcf0faa` |
| the two compiler pins (MSVC 19.44.35215.0, GCC 14.2.0), the MSVC runtime, `/EHsc` removed, 64-bit only | `modem-terminal-full` `cmake/TerminalToolchain.cmake` |
| MSVC `/GR- /EHs- /EHc-` and `_HAS_EXCEPTIONS=0`; GCC `-fno-exceptions -fno-rtti` | `modem-core-full` `CMakeLists.txt` (`Modem::RuntimeOptions`), main `fd05553` |

`tests/cmake/TerminalTesting.cmake` in the terminal was read too: it holds only the Catch2 setup and
no compiler option, so nothing is taken from it. The terminal's warning set stops short of the core's
`-Wconversion -Wsign-conversion`, so the proof does not use them either. If the terminal changes one of
these files, change `terminal_options.cmake` in the same step; `TerminalCompilerProofTests` in
`tests/scripts/test_ci_tools.py` pins the option text and forbids a suppression or a pragma in the
proof. A compiler that is not the pinned one fails the configure step. Debug links the debug runtime
(`MultiThreadedDebugDLL`, the terminal's development workspace), Release `MultiThreadedDLL`, each against
a LitheView package built in the same configuration. The package is built with the first-party
warning set, as `host-linux` does; only the proof program is built with the terminal's options.

The proof's include directories are not system directories (`NO_SYSTEM_FROM_IMPORTED`), so a warning in a
LitheView header fails the build, and `main.cpp` includes `lithe/lithe.hpp`, which pulls in every public
header. The generated form carries the designer's own `NOLINT` and `clang-format off` comments; the test
pins exactly those, so a new one fails.

**Known limit.** The proof defines `_HAS_EXCEPTIONS=0`, as `Modem::RuntimeOptions` does for every terminal
target, while the package it links is built without it, and LitheView's `CMakeLists.txt` says the two must
not be mixed. The proof links and runs; it does not show the definitions agree. Open question, with the
options: [issue 28](https://github.com/kg7hf/LiTheView-full/issues/28).

## Coverage report (L7)

`.github/workflows/coverage.yml` measures line coverage of the host build on the Linux runner and
prints a summary per directory at the end of its log (`tools/ci/coverage_summary.py`: gcov's JSON
output summed per directory of `include/`, `src/` and the rest of the first-party tree, `build/` and
`tests/` left out; a line of a header that several programs compile counts once, and counts as run when
any of them ran it). There is **no threshold**: the summary script fails only when nothing could be measured; the job also fails when the configure, the build or ctest fails.

It is **not a job of `conformance.yml`**, so `Merge gate` never waits for it. It runs every night
(02:17 UTC), and on a pull request only when that pull request changes `coverage.yml` or a script it runs (`coverage_summary.py`, `check_runner_tools.py`, `ci_logs.py`, `run_logged.py`; `check_workflows.py` pins the list, with no glob), so no other pull request queues behind a Debug build that runs every test. Why not a separate
job in the gate's workflow: the gate must need every job (`tools/ci/check_workflows.py` checks that), so
a coverage job there would lengthen every pull request; why a nightly schedule and not a run on every
push to `main`: the Linux runner is one machine, and a push-triggered run would sit in front of the next
pull request's jobs. There is no manual trigger (owner decision: no workflow dispatch). The
checker allows a `schedule` trigger and the missing gate only for the files in `ADVISORY_WORKFLOWS`;
every other rule (self-hosted label set, pinned actions, no artifact or cache, no tool install, guard,
tool check, timeout, no `continue-on-error`) still holds for them.

The Linux runner needs nothing beyond the host build: `gcov` comes with `g++` (the job uses
`gcov-14` when present, and the `coverage` tool profile checks that it is version 14, the compiler's
own). No tool was installed on a runner for it.

## Rules every job follows

- The first step after the checkout is `tools/ci/check_runner_tools.py <profile>`: it prints the
  tools the job needs with their versions and fails with every missing or wrong one listed. **A job
  never installs a tool** (no apt-get, choco, pip install); what is missing is for the runner image.
- Actions are pinned by commit id. There are no artifact uploads or caches: evidence stays on the
  runner. Each job's full logs go to `<runner workspace>/../ci-logs/<run id>-<attempt>/<job>/`
  (`tools/ci/ci_logs.py`; outside the checkout, because the next job's checkout runs `git clean`),
  the newest 20 runs are kept and older ones removed. The workflow log shows one summary line per
  command (name, exit code, time, output lines, warning lines) plus, on failure, the first error
  lines and a bounded tail (`tools/ci/run_logged.py`; characters the console cannot encode print as
  `?`, the log file keeps them). If a runner has no writable place there, `ci_logs.py` says so and the
  logs stay in `build/ci-logs/`, which the next job deletes.
- No step or job may set `continue-on-error` (`tools/ci/check_workflows.py` fails the workflow
  file), and every `ctest` call passes `--no-tests=error`, so a broken registration cannot pass
  with nothing run.
- Pull requests from a fork do not run the jobs (same-repository guard in each job's `if`), so
  `Merge gate` fails for them. The guard is part of the workflow file, and a pull request can edit
  that file: the repository setting that makes workflow runs of outside pull requests wait for
  approval is what protects a persistent runner; this file cannot do it alone.
- Permissions are `contents: read`; checkouts do not keep credentials.

## Tools each runner needs

Linux: git, cmake 3.25 or newer, ninja, python 3.10 or newer, g++ 14.x; for `memory-errors` also
the compiler's `libasan.so` and `libubsan.so` (gcc's `-print-file-name` finds them; the runner image
`local/ci-litheview-dotnet:10.0.405` has them, so nothing was installed for this job); for `arm-cross-builds`
`arm-none-eabi-g++` 14.3.1 with the newlib libstdc++; for `static-analysis` PowerShell 7 (`pwsh`),
cppcheck 2.15 or newer and clang-tidy 19.1.1; for `coverage-linux` the same g++ and its `gcov` 14.x; for `checks` clang-format 19.1.1, g++ 14 with its `gcov` 14 (a script test compiles and measures a small program) and the Python package
`lizard` 1.24.0 (`tools/requirements-checks.txt`).
Windows: git, cmake 3.25 or newer, ninja, python 3.10 or newer, and MSVC 19.44 (`cl` on `PATH`); for
`designer-tests` also `g++` 14 (MinGW), `mingw32-make` 4.0 or newer, the .NET SDK 10.0.400 or newer and Windows
PowerShell with an execution policy of `RemoteSigned` (or looser) in the runner's process tree.
The Linux jobs use `g++-14` / `gcc-14` when present (the image has no plain `g++`) and `clang-format`
or `clang-format-19`; the Windows job runs single `cmd` commands because `bash` on that runner is the
WSL launcher (no distribution) and Windows PowerShell refuses the runner's script files (execution
policy). The Linux build steps run at most `tools/ci/check_runner_tools.py --jobs` compiles at once
(CPUs, but about 2.5 GiB of free memory per compile): the first run had compilers killed by the system
when the build used every CPU. `tools/run-static-analysis.ps1` built with a bare `--parallel`, which
`CMAKE_BUILD_PARALLEL_LEVEL` does not bound, so it has an optional `-BuildJobs` (default 0: unchanged)
that the static-analysis job sets.
Run `python tools/ci/check_runner_tools.py <profile>` on a runner to see what is there.
