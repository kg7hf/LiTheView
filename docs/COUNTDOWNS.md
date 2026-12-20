# Count-downs (L10)

`tools/check_countdowns.py` holds counters that may only fall. Each counter's exact pattern and
directories are written in the script (`COUNTERS`); the ceilings are in
`tools/countdown-ceilings.json`. Run `python tools/check_countdowns.py` from the repository root.

| counter | counts | directories |
| --- | --- | --- |
| `error-enum-types` | `enum`, `enum class` and `enum struct` definitions whose name ends in `Error` or `Status` | `include`, `src` |
| `error-enum-types-without-nodiscard` | the same definitions without `[[nodiscard]]` between keyword and name | `include`, `src` |
| `bool-returning-mutators` | indented member declarations beginning with plain `bool`, not `const`, not `override`/`final`, not `[[nodiscard]]`, name not starting `handle`, `render`, `advance` or `on` + capital | `include` (headers) |
| `nolint` | lines containing `NOLINT` (also `NOLINTNEXTLINE`, `NOLINTBEGIN`, `NOLINTEND`) | `include`, `src` |
| `cppcheck-suppress` | lines containing `cppcheck-suppress` | `include`, `src`, `tests`, `examples`, `resources` |

Only files that git knows are counted (tracked, or untracked and not ignored), so the files inside
an initialised submodule under `examples/` and ignored build output never count, and the figures do
not depend on which submodules a checkout has. A scan directory that does not exist, or a folder
that is not the repository root, is an error (exit 2), never a count of zero.

It fails when a count is above its ceiling (it rose), when a count is below its ceiling (it fell:
lower the ceiling in the same change, so the gain cannot be spent later), and when a ceiling is
higher than in the same file at the merge base (`--base`, default `origin/main`, falling back to
`main`) or a counter lost its ceiling. A counter of the merge base's file that is not in the script
any more (renamed or retired), a counter that is new in a change, and a merge base without the file
are reported, allowed once, and counted as needing review. Exit 1 is a finding, exit 2 a tool or
file problem.

**Fingerprints: patterns get corrected, one counter at a time.** The ceilings file
(`tools/countdown-ceilings.json`, format 2) records, next to each ceiling, a fingerprint of that
counter's definition: its directories and extensions, the code that finds its sites, and the code that
lists and reads the files, all as tokens, so comments, blank lines, line endings, messages outside
that code and the descriptions do not change it. `--measure` writes the file with the fingerprints.
The check fails when a fingerprint in the file is not the script's (the message names the fix: run
`--measure` and write its output to the file). A ceiling may be raised, dropped, renamed or retired
only when **that counter's** fingerprint differs from the one in the merge base's file; every other
counter stays under the old rule, however much the script changed. A change to the code that lists
and reads the files changes every fingerprint.

Each such change is printed as a line that starts with `!! REVIEWER:`, and the run does not end in
the plain `OK:` line: its last line is `OK, BUT review needed (...)`, still with exit code 0. The
same happens, with no ceiling change at all, when a counter's fingerprint differs from the merge
base's file (a narrowed pattern with an unchanged ceiling) and when `tools/check_countdowns.py`
itself differs from the merge base's copy (line endings aside: a filter added to the measuring code
outside the fingerprint would change a figure without changing a fingerprint). The reviewer's job is
to read those lines and the diff of the script. A merge base file in the old format (no
fingerprints) unlocks every counter the same way.

`--measure` prints the current figures as a ceilings file on stdout and every counted site on
stderr, for review; the check itself never writes the file.

Not counted, on purpose or because the pattern does not see them:

- C `typedef enum` (for example `LitheViewPreviewStatus` in `include/lithe/designer/preview_abi.h`):
  `error-enum-types` looks for `enum`, `enum class` and `enum struct` only.
- The `NOLINT` lines outside `include` and `src`. At 81a2977 there were 62: most are in generated
  form headers (`examples`, `tests/designer-fixtures`) and in the C# designer's code generators, and
  9 are hand-written C++ in `resources/fonts`, `tests/native_component_consumer`, `tests/rendering`
  and `tools/designer/templates`. Those 9 are simply outside this counter, not exempted by it.

Adding `[[nodiscard]]` or removing a site is a separate change that lowers the ceiling.

## One way to fail

A new operation that can fail returns an error enum (`enum class [[nodiscard]] FooError`), never
`bool`. A `bool` cannot say why, and a caller can drop it without a compiler warning; a
`[[nodiscard]]` enum cannot be dropped. Every error enum type carries `[[nodiscard]]`
(`error-enum-types-without-nodiscard` is 0, and stays 0). A caller that discards a result on purpose
writes `std::ignore = ...` and says why in a comment.

The `bool-returning-mutators` counter counts the 28 legacy mutators; the count alone would let a new
one in when an old one is fixed in the same change. So the legacy ones are listed one by one in
`tools/bool-mutator-baseline.txt` (`path | name | declaration`), and the check fails when

- a bool-returning mutator is not on the list (`NEW bool-returning mutator`): return an error enum
  instead; do not add it to the list;
- a line of the list is not a mutator any more (`STALE line`): remove the line and lower the ceiling
  in the same change;
- the list gained a line against the merge base (`ADDED to ...`): it may only shrink. A line may be
  edited in place (a parameter renamed in a legacy mutator) when the path and name stay.

`python tools/check_countdowns.py --print-baseline` prints the current list. The 28 are not rewritten
now; each one that is fixed comes off the list and off the ceiling.
