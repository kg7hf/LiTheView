# Public release readiness

## October 17, 2026 checkpoint

The portable library and designer have passed their current control increment. The repository is
still private. This audit prepares publication; it does not rewrite history, delete remote branches,
change repository visibility or publish releases. The later starter pass below includes
the application work separately authorized by the owner.

The committed snapshot at the start of this audit contained 694 regular files and 12 example-owned
submodule references, before adding this report and the related documentation fixes.
No vendor submodule is required to build Core, its host tests or the native designer worker.

Verified against an isolated archive of the committed source, in a path containing spaces:

- Release host build with warnings as errors and all 18 CTest cases passed, without vendor
  submodules, untracked application files or an existing build cache.
- Installed-package consumers pass 4/4, including optional fonts and a caller-owned font. The
  designer solution builds from the source export with zero warnings/errors, Core tests pass
  99/99 against the export-built worker, and extension unit tests pass 74/74. A source-only VSIX
  packages from that export without prepared native or managed binaries.
- Gitleaks 8.30.1, downloaded from its official release and checked against its published SHA-256,
  reported no findings in the source export or 126 commits reachable from local refs. This is
  scanner evidence, not a guarantee about every credential format or unscanned GitHub content.
- All 13 upstream license texts match the recorded hashes. The package notice suite passes its
  bundled/source-only success cases and rejection checks for missing/changed attribution and
  mismatched runtimes. GPL-3.0-only remains the first-party license.
- The source audit found no missing relative Markdown file links outside fenced examples, no
  case-colliding tracked filenames and no matches for the retired controller/sensor names checked
  by the audit. It found no user-specific home/source paths in tracked text. The starters still
  have fixed tool-installation paths, as described below.
- Full library conformance, static analysis, designer and packaged-extension results are recorded
  in [CONFORMANCE.md](CONFORMANCE.md) and [AGENT_HANDOFF.md](AGENT_HANDOFF.md). These remain distinct
  from physical-board acceptance. No hardware was used for this audit.

Private audit details, scanner output and the committed source export are under the ignored
`build/public-release-audit/`. Keep those artifacts local; publish only reviewed source and intended
release packages. The local recovery records remain under ignored `.local-retained/`.
A fresh all-local-refs Git bundle was verified, and a separate ZIP was read back byte-for-byte for
the 173 protected starter files plus the progression script. A binary diff and hash manifest accompany
that backup. Refresh it again at cutover if any local source or refs change.

## Starter publication pass (2026-10-17)

The owner authorized inclusion of the previously held-local button work. The guided
starter remains blank in Git, with its complete platform/lesson support included.
Its existing `Tasks/UI/` remains on disk and is now ignored as developer exercise
output. The completed sibling includes the generated button/counter UI and photo
hit-test configuration. No history reset, public visibility change or hardware
operation was performed.

- Both examples pin LiTheView `5e83237afb75ed4bbb8c532ed650e694efbba4d8`. Vendor pins are unchanged.
- CMake Tools, terminal builds and the two existing F5 launchers use common local
  tool discovery. Absolute installation paths and junctions stay in ignored `build/`.
  Explicit overrides fail if invalid; x64 GCC is rejected for the i686 RTOS port.
  Probe serials no longer default to the author's board. The unused Cube Clang
  toolchain file was removed; the supported presets use GCC.
- First-party application/tool files carry Paul R. Decker / GPL-3.0-only notices.
  Each example has a third-party inventory link. ST source headers remain intact;
  this pass does not invent a permissive grant for the unresolved CubeMX templates.
- The isolated progression passes blank Windows/STM32 builds, then generated UI
  builds using the same presets without explicit reconfiguration. Windows CTest is
  2/2 before and after. ON/OFF interaction, photo push-button counter, debounce,
  hold/release/cancel and coordinate transforms pass. Partial UI output, overlapping
  hit regions, an unmapped button and changed photo hash are rejected.
- The progression also builds using a compiler path containing spaces and rejects
  a missing explicit compiler. Separate checks reject an x64 compiler and an
  invalid explicit Arm debugger. Local junction paths resolve GDB, ST-LINK server
  and CubeProgrammer without hardcoded version strings.
- The actual completed starter separately passes fresh Windows configure/build and
  CTest 2/2, both interaction modes, and a fresh STM32 cross-build. Flash: 61,192 B;
  DTCM: 14,576 B; framebuffer SDRAM: 522,240 B. Windows GDB stops at WinMain,
  continues the RTOS self-test and exits normally; Arm GDB reads the ELF's main
  symbol. This is debugger-path evidence, not a new VS Code UI or physical-board test.

Evidence: `build/starter-progression/ed227388d36e40e2a8ad95e9655f42ba/` and
`build/starter-publication-20261017/`. Test-only vendor junctions reused initialized
checkouts at the pinned commits; this was not an anonymous fresh GitHub clone.
The initial local recovery bundle/ZIP remains under
`.local-retained/publication-preflight-20261017T122141Z/`.

Before a public cutover, resolve or replace the remaining CubeMX template grant
for linked firmware distribution, replace the self-submodule pins with a reviewed
bootstrap commit in the new history, and test anonymous initialization from that
history. The private remote and its old history remain unchanged by this pass.

## Owner decision: CubeMX installation

CubeMX remains an external developer tool. Users download
[STM32CubeMX from STMicroelectronics](https://www.st.com/en/development-tools/stm32cubemx.html) directly; LiTheView does not redistribute its installer or tool package.
The starter READMEs and build guide now document this. Existing generated ST code
and its vendor notices remain unchanged. The source-provenance inventory is retained
for accuracy; this documentation decision is not a new license grant.

## Resetting history is more than replacing main

Read-only GitHub inspection found 15 remote branches (main plus 14 old branches), no tags, no releases,
no open PRs or standalone issues, and no retained Actions artifacts. There are 13 closed PRs and
16 historical workflow runs. Pages is disabled. Wiki support is enabled, but the wiki Git endpoint
returned not found; that is not an inspection of wiki contents. Closed PR descriptions include
retired material, and their diffs can retain references to old commits.

GitHub explains that force-pushing rewritten history can leave old content reachable through PR
references and cached views; its PR refs are read-only to normal pushes. See
[GitHub's history-removal documentation](https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/removing-sensitive-data-from-a-repository).
Deleting ordinary branches alone does not establish that those other surfaces are gone.

The recommended cutover is a **new, empty public repository populated from a reviewed source
snapshot**, retaining the existing repository privately for recovery. If the public name must remain
the same, choose and approve the private archive name before renaming/creating repositories. This
avoids carrying the old PRs, workflow logs and Git object history into the new public repository.
An in-place reset requires a separate plan for all those surfaces and must not be described as
erasing old material merely because main has one new root commit.

The example self-submodules need a staged bootstrap even in the fresh repository: create a clean
library/designer root commit first, then add the reviewed examples in a second commit pinned to that
root. The dependency root should omit the self-referential example submodules so recursive example
initialization cannot traverse back into the old repository or recursively copy example trees.
No public bootstrap commit or new remote has been created yet.

## Cutover checklist

1. Select the public source scope and finish or defer the starter work above.
2. Freeze the exact source snapshot. Save and verify a fresh local Git bundle plus the tracked and
   untracked held-local application files; Git bundles do not contain uncommitted files.
3. Approve the destination and history operation. Build the clean history in a separate staging
   repository, without resetting this working checkout or carrying over old refs.
4. Check every submodule URL and pinned commit for unauthenticated public availability. Verify the
   dependency bootstrap and version/license notices from the new history.
5. Clone that candidate into an empty folder, run the documented Core/designer/package checks and
   whichever application lessons are included. Scan the final candidate tree and history again.
6. Make only the validated destination public. Verify anonymous clone/submodule initialization and
   inspect the visible branches, tags, PRs, releases, logs and artifacts. Keep recovery snapshots
   private and never push the old refs back into the clean repository.

The manual conformance workflow remains manual. Its Cortex-M7 step now describes an offline Core
cross-build and no longer tries to read a U545-only budget report that the M7 preset does not emit.
No GitHub workflow was dispatched during this audit.
