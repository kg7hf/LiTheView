# Library verification

This directory is the library's automated verification suite. It is not a collection of application
templates. Use the [starter examples](../examples/README.md) to learn the development workflow.

| Tests | Purpose |
| --- | --- |
| `control_objects_test.cpp`, `control_events_test.cpp` | Unit tests for typed controls, ownership, callbacks, focus, selection and cancellation |
| `platform_win32_test.cpp` | The Win32 window layer and native runner (`docs/WIN32_WINDOW.md`): event queue, key/text/pointer translation, real hidden windows fed the messages Windows sends, the runner against a recording client; Windows builds only |
| `text_events_test.cpp`, `text_setpoint_test.cpp` | Bounded UTF-8 edits, validation, rollback, generated handlers and actual applied-value/label behavior; no new application starter |
| `terminal_compiler_proof/` | One program with a designer-generated form, built against the installed package under the terminal's compiler options in CI (`docs/CI.md`) |
| `transparent_sibling_test.cpp` | A transparent label and an opaque progress bar changed in one callback repaint exactly what a full repaint draws, in the root, in a panel and in either change order |
| `golden_frames_test.cpp`, `golden-frames/`, `scripts/test_golden_frames.py` | Reference images of the label, button, list, progress and text-field widgets and the designer smoke form in RGB565 and XRGB8888, compared pixel for pixel (`docs/GOLDEN_FRAMES.md`) |
| `headless_platform_test.cpp`, `headless_form_test.cpp`, `headless-goldens/`, `designer-fixtures/headless-640x480-smoke/` | The headless platform (display over caller storage, scripted session, checksum goldens as text) and a generated 640x480 form rendered with it and compared with the stored goldens (`docs/HEADLESS_PLATFORM.md`) |
| `scripts/test_colour_literals.py` | Designer files, generated code and goldens write every colour as 8 hex digits, so the publication check's station-identifier pattern cannot match one (`docs/HEADLESS_PLATFORM.md`) |
| `first_page_robustness_test.cpp` | A font that returns a glyph its data cannot back, widgets at the end of the integer range, and the tiled renderer's sink contract (`docs/TERMINAL_FIRST_PAGE_REVIEW.md`) |
| `drop_down_test.cpp` | Popup rendering/hit testing, bounded item scrolling, tentative selection and commit/cancel, XML round trips and compiled generated backend/label handlers |
| Storage, R2, native-cell and surface tests | Exact byte encoding, bounds, stride, clipping, layout, damage and input validation |
| `test_main.cpp`, `rendering/` | Rendering regression fixtures and comparisons of full-frame and tiled output |
| `designer-fixtures/` and generated-form tests | Designer documents, generated C++ and handwritten handler integration |
| `package_consumer/`, `product_consumer/`, `strategy_consumer/` | Compile/link/run a consuming application, including installed and asset-free packages |
| `display_definition_consumer/`, `native_component_consumer/` | Generated display definitions and components compiled against the selected native format |

Additional managed designer tests live under `tools/designer/tests`; extension unit and packaged
integration tests live under `tools/vscode`. Those exercise editing, saving, configuration, generation,
native preview and handler preservation. A passing host test does not establish physical board behavior.

`tools/test-package-notices.ps1` checks the real VSIX packager in an isolated synthetic checkout:
license bytes, upstream provenance links and attribution survive Windows bundle packaging, including
`-ForRedistribution`. Absent/changed notices and mismatched runtime DLLs reject packaging before an
existing output can be replaced.
Source-only publication works without prepared tools and rejects compiled files. It needs
PowerShell 7.2 or later and does not build or execute the designer or access hardware.

`tools/test-vscode-designer.ps1 -PackagedExtensionPath <source.vsix> -SourceOnlyPackage` exercises
the installed source-only extension with locally prepared tools and no service/worker path overrides.
Use an isolated VS Code installation/profile; the harness writes only temporary application fixtures.

The synthetic packed-display fixtures use invented geometry to exercise reusable storage contracts.
They contain no controller commands, device register maps or physical sensor drivers. Logical encoder
and button events are device-independent inputs; the wheel picker is an on-screen control.

Run the host suite after configuring and building the repository:

```powershell
cmake --preset windows-mingw-debug
cmake --build --preset windows-mingw-debug
ctest --preset windows-mingw-debug
```

`tools/run-conformance.ps1` additionally checks Debug/Release, installed packages, optional fonts,
asset-free Core, all ten installed full-frame/tiled strategy consumers and embedded cross-builds. `tools/run-static-analysis.ps1` checks warning and analysis
policies. Neither script flashes hardware.

`tools/check-render-strategies.ps1` is also available separately when matching single-format Core
packages are already installed. Supply `-Rgb565Prefix`, `-Xrgb8888Prefix`, `-R2Prefix`,
`-Rrrr2222Prefix` and `-Ryry2222Prefix`. It checks native byte oracles, equal full-frame/tiled output,
workspace costs and (when `nm` is available) unused-strategy symbol exclusion. The conformance runner
builds those packages and invokes the script automatically.
