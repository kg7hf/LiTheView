# Headless platform

`LitheView::PlatformHeadless` runs a LitheView page with no window, display or input device, so a page
is built, driven and checked in CI on any host. It is host-only code (it allocates, and it is for tests
and tools, not for a board); a cross build does not configure it. The window layer, which puts the same
page on a Windows desktop, is a separate platform.

The library and two headers:

| File | Part |
| --- | --- |
| `include/lithe/platform/headless.hpp`, `src/platform/headless/headless.cpp` | The library `LitheView::PlatformHeadless`. `HeadlessDisplay`: a `lithe::Display` over storage the caller owns. `Session`: scripted input and time for an `Application`, a render after every step. It holds no standard container, so it builds under the core's own options (`/EHs-c-`, `-fno-exceptions`) and installs with the package. |
| `include/lithe/platform/golden.hpp` | Header-only. Digest of a frame (CRC-32, FNV-1a 64 and a CRC-32 per band of 16 rows), its text form, comparison, and a PNG writer for failure artifacts. Memory only: no file is opened. It uses `std::vector` and `std::string`, so a program compiled with MSVC's `/EHs-c-` builds it with `_HAS_EXCEPTIONS=0` (the terminal's rule for every target; the tests get it from `litheview_allow_msvc_headers_without_exceptions`). |
| `include/lithe/platform/golden_files.hpp` | File glue for test programs: reads and writes the goldens and the failure files. Header-only and never part of the library, because `<filesystem>` and `<fstream>` need exceptions the library does not have (C4530). |

## The display and the session

```cpp
std::vector<std::byte> storage(lithe::platform::HeadlessDisplay::requiredBytes(PixelFormat::rgb565, {640, 480}));
lithe::platform::HeadlessDisplay display{storage, PixelFormat::rgb565, {640, 480}};
lithe::Application application{display};
application.push(*form.controller());

lithe::platform::Session session{application, display};
const std::array<ScriptEvent, 4> script{{
    ScriptEvent::capture(0U),
    ScriptEvent::keyPress(Key::down),
    ScriptEvent::press({400, 68}),
    ScriptEvent::capture(1U),
}};
session.play(script, &sink); // sink: a CaptureSink that digests or compares each frame
```

The storage is the caller's, zeroed when the display is made, and tightly packed. Time moves only
through `ScriptEvent::advance`; pointer events carry the session clock as their timestamp, so a drag
or a long press is repeatable. Input that nothing takes is counted in `PlayResult::unhandled`, not
treated as an error. A capture hands the finished frame to a `CaptureSink`; a sink that returns false
stops the script, and the result names the event.

## Goldens are checksum text

A golden is one small JSON file per frame in `tests/headless-goldens`:

```json
{
  "schema": "lithe-golden-frame",
  "version": 1,
  "name": "window_form_rgb565_start",
  "pixelFormat": "rgb565",
  "width": 640,
  "height": 480,
  "bandRows": 16,
  "crc32": "a71bc0c5",
  "fnv1a64": "1bd234eac876a4de",
  "bands": ["0838608f", "..."]
}
```

The digest covers the bytes of each pixel row and not the padding between rows, so a stride change
alone does not move it. When a frame differs, the comparison names the first and last differing rows
(`rows 16 to 31`), and the test writes the frame it drew to the build folder
(`<build>/tests/headless-failures`) as `NAME.actual.png`, to look at, and `NAME.actual.json`, a
candidate golden. Neither is committed. To accept a change on purpose, run the test with
`LITHE_UPDATE_GOLDENS=1`: the golden files are rewritten and show up in the change as a text diff.

**Why text and not PNG.** The earlier golden frames (`tests/golden-frames`, [GOLDEN_FRAMES.md](GOLDEN_FRAMES.md))
are PNG files that a Python script compares pixel for pixel. A public export that screens its files
for restricted content (the terminal's `check_public_content.py`) cannot read a PNG and holds it until
a person records a per-file review. A checksum file is plain text that the screen reads like any other
source file, and a changed look is a readable change in review. The digest cannot tell two frames
apart that collide in all of CRC-32, FNV-1a 64 and the band CRCs, which a drawing change does not do
by accident; the PNG artifacts are for the person who has to see why a frame failed.

## Colours and checksums

The same screen reads a run of 6 or 7 hexadecimal characters as a possible station identifier. Its
pattern is a prefix (`AAR`, `AAD`, `AFA` or `AAT`), one digit and one to three letters, so a 6-digit
colour such as `#AAD1BC` matches (720 of the 6-digit colours do) while no token of 8 digits or more
does, and neither does `0x` followed by digits, nor a 16-bit RGB565 literal. LitheView writes:

- a colour in a designer file, a schema or generated code as **8 hexadecimal digits**: `0x00RRGGBB`
  in the XML attributes and the generated C++, `#00RRGGBB` where the designer shows a `#` form. Never
  `#RRGGBB`;
- a checksum in a golden as **8 digits (CRC-32) or 16 (FNV-1a 64)**, in quotes, one per line.

`tests/scripts/test_colour_literals.py` enforces it (run by `tools/ci/run_script_tests.py`): it fails
on a `#RRGGBB` token in the designer fixtures, the schema and the goldens, runs the screen's own
identifier pattern over those folders, and checks every golden checksum's width.

## What is tested, and where

| Test | What it covers |
| --- | --- |
| `litheview_headless_platform_tests` | display sizing and zeroing, the session (input, time, captures, a stopping sink, unhandled input), digest and stride padding, the text form and its refusals, the PNG decoded by code that shares nothing with the writer |
| `litheview_headless_form_tests` | the generated 640x480 form (`tests/designer-fixtures/headless-640x480-smoke`) in RGB565 and XRGB8888: five captured frames of a scripted run against the goldens, and the NEXT button clicked once |
| `litheview_terminal_headless_proof` (`tests/terminal_compiler_proof`) | the same form built against the installed package under the terminal's own options, with MSVC 19.44.35215.0 and GCC 14.2.0 in CI, rendered headless and compared with a golden |

The two `litheview_headless_*` tests are in `tools/ci/linux-ctest-tests.txt`, so the Linux jobs and the
sanitizer job run them.
