# Review of the code the terminal's first page uses

Recorded review, December 2026, before the first tag. It covers the LiTheView code that the terminal's
first page (migration step N3) draws with: the view tree and its render and invalidate path, the label,
button, list, progress and text-edit widgets, the designer-generated form code, and the tiled renderer.
Each finding is fixed in the pull request that records this review, or is an issue in this repository.
The reference images are described in [GOLDEN_FRAMES.md](GOLDEN_FRAMES.md).

## Method

Every file below was read in full or, where a file is larger than the page needs, in the functions the
page reaches (named in the table). Findings that can be shown were shown: the three marked "reproduced"
were run on the Linux runner image (g++ 14, AddressSanitizer and UndefinedBehaviorSanitizer, `vptr`
check off, as in the `memory-errors` job of pull request 24). Findings that come from reading only say so. The size figures
are from the Cortex-M33 MinSizeRel build that the embedded budget gate uses.

## Files in the review

| Area | Files (lines) | What was read |
| --- | --- | --- |
| View tree, render, invalidate | `include/lithe/view.hpp` (221), `src/view.cpp` (568) | all |
| Scenes and the render entry | `include/lithe/application.hpp` (174), `src/application.cpp` (461) | all |
| Damage and display | `include/lithe/display.hpp` (216), `src/display.cpp` (66) | `Surface`, `PixelBufferView`, `Display`, `DamageTracker` |
| Drawing | `include/lithe/painter.hpp` (199), `src/painter.cpp` (1142) | pixel writes, `fillRect`, `strokeRect`, text decoding, layout and drawing, glyph drawing; not the bitmap, circle and line paths |
| Tiled renderer | `include/lithe/tiled_renderer.hpp` (79), `src/tiled_renderer.cpp` (130) | all |
| Widget base | `include/lithe/control_view.hpp` (88), `src/control_view.cpp` (159) | all |
| Label, button, text field, progress | `include/lithe/widgets.hpp` (799) and `src/widgets.cpp` (2135) | `LabelView`, `ButtonView`, `TextFieldView`, `ProgressView` (lines 102 to 297 and 475 to 822 of the source) |
| List | `include/lithe/list_view.hpp` (316) | all |
| Smoke form | `tests/designer-fixtures/document-compiler-smoke/forms/main.litheview.xml`, `generated/main_form.hpp` (232), `generated/main_form.cpp` (27), `include/lithe/form_instance.hpp` (65) | all |
| Arithmetic used by the above | `include/lithe/types.hpp` (`Rect`), `include/lithe/detail/arithmetic.hpp`, `include/lithe/font.hpp` (`Glyph`) | the helpers and `Glyph::valid()` |

## Left out, and why

* `src/xml_layout.cpp`, `src/xml_writer.cpp`: the parser and the writer serve the designer preview and
  the run-time XML path. The first page ships generated code, not a parsed document. Only the frame and
  entity handling that the findings touch was read. They have their own strict-mode and round-trip tests.
* `include/lithe/layout.hpp` (1214 lines), `widget_types.hpp`, `widget_overrides.hpp`: the layout builder
  and the widget catalogue. Read only where a finding cites them (`StaticLayout::build`, the text buffer
  lookup). A line-by-line review of the builder is its own packet; the generated form reaches it through
  `FormInstance::build`.
* `include/lithe/controller.hpp`, `src/controller.cpp`, `src/gesture.cpp`: focus, key and pointer routing.
  The first page needs them, but they are the input path and the render and invalidate path was the
  question. The `memory-errors` job already runs their tests under the sanitizers.
* The other widgets (checkbox, radio, image, icon, line, scroll, picker, softkey, tabs, wheel, drop-down),
  the telemetry views, scene transitions, the round viewport, bitmap, circle and line drawing: not used
  by the first page. The drop-down is expected at N4.
* Generated fonts and the font converter: the first page's golden frames use the compact font.
* Designer, preview, Windows window layer, native runner: not part of the render path.

## Findings

| # | Where | Finding | Status |
| --- | --- | --- | --- |
| F1 | `src/painter.cpp` | The painter trusted every glyph a `Font` returned: a glyph whose rows did not fit its data was read past the end, a row mask wider than eight pixels shifted by more than the word width. Reproduced: heap-buffer-overflow. | Fixed here |
| F2 | `src/widgets.cpp`, `include/lithe/list_view.hpp` | Label, button, text field, progress and list draw with plain `int` arithmetic on the frame (`x + 4`, `width - 16`). A frame placed at the end of the integer range overflowed. Reproduced: signed-integer-overflow in four widgets. | Fixed here |
| F3 | `include/lithe/tiled_renderer.hpp` | The `TileSink::endFrame(false)` return value was undocumented. A sink that returns `false` turns the real failure into `sinkEndFailed`. | Fixed here (contract written, test added) |
| F4 | `include/lithe/tiled_renderer.hpp` | A tiled render is a forced render and clears every view's dirty state; a later `Application::render()` then draws nothing. Not stated anywhere. | Fixed here (stated, test added) |
| F5 | `src/painter.cpp` | The painter decodes XML character entities in every string, including text a program supplies at run time. Reproduced: `&amp;` measures and draws as `&`. | [Issue 29](https://github.com/kg7hf/LiTheView-full/issues/29) |
| F6 | `src/widgets.cpp`, `docs/WIDGET_PROPERTY_REFERENCE.md` | The progress widget lists `text-alignment-flags`, `text-scale` and a text foreground that it never uses. | [Issue 30](https://github.com/kg7hf/LiTheView-full/issues/30) |
| F7 | `include/lithe/list_view.hpp` | Disabled background, fixed arrow offsets, frames shorter than one or two rows, quadratic item lookup in the draw loop. From reading. | [Issue 31](https://github.com/kg7hf/LiTheView-full/issues/31) |
| F8 | `include/lithe/view.hpp`, `include/lithe/form_instance.hpp` | No unlink at destruction, no depth limit in `addSubview`, and the root scene cannot be removed from the `Application`. From reading. | [Issue 32](https://github.com/kg7hf/LiTheView-full/issues/32) |
| F9 | `include/lithe/application.hpp`, `widgets.hpp` | Bool-returning mutators whose result can be dropped (`push`, `pop`, `setText`, `setSelected`, `setSelectedIndex`, `selectNext`). | Already counted: `tools/bool-mutator-baseline.txt`, a ceiling that can only fall |

### F1 The painter trusted the font

`Font` is an open interface and `Painter::drawGlyph` indexed `glyph.data` by row and column without a
check. `Glyph::valid()` exists and `GeneratedFont` uses it, but a font that returns a glyph straight from a
table of its own (the compact font, an application's font) was never checked by the painter. A glyph with
`alpha8` coverage, width 5, height 7 and two bytes of data made the painter read past the end of the
heap block (AddressSanitizer: heap-buffer-overflow in `glyphCoverage`). A row mask wider than eight
pixels tests bits a one-byte row does not have, and above 32 pixels the shift itself is undefined.

Fix: `usableGlyph()` in `src/painter.cpp` accepts a glyph only when the font returns it and `valid()` is
true, at the three places the painter asks a font for a glyph (advance, draw, ellipsis). An unusable
glyph is treated as missing: it has no advance and draws nothing. Fonts that already return valid glyphs
draw exactly as before: the golden frames and every existing test are unchanged. A glyph with an advance
of zero is also treated as missing; `Glyph::valid()` has always required a nonzero advance and the
generated fonts already return `false` for it.

Test: `tests/first_page_robustness_test.cpp`, five cases (data too short for alpha8, for alpha1, a row mask
of width 16, a row mask without its seven rows, a zero advance). Without the fix the test dies under
AddressSanitizer in the `memory-errors` job; with it, nothing is drawn.

### F2 Widget drawing arithmetic at the end of the integer range

`View::render` called `drawSelf` for every redrawn view, even when the view's clipped area was empty,
and the widgets' `drawSelf` code adds small constants to the frame. A label at x = 2147483645, or a
button, a text field or a progress bar at that x, overflowed `int` (UBSan: `2147483645 + 4`, `+ 12`,
`+ 8`, `+ 3`). The XML parser and `setFrame` accept any `int32` frame, so a designer file or a program
can place a view there, and the library otherwise saturates every such sum (`Rect::translated`,
`Rect::right()`, the painter).

Fix: `View::render` does not run `drawSelf` when the clipped area is empty. Nothing can be drawn there,
so no pixel changes, and a view that is off the surface now costs no layout or drawing work, which also
helps the tiled renderer (every tile renders every view). One condition in `View::render` covers every
widget, including those outside this review, and costs ten bytes on Arm. Saturating each widget's sums
instead would have touched about thirty sites in six files (not measured). The remaining arithmetic is reached only for a frame that meets the
surface, so its operands are small.

Test: the same file draws each of the five widgets at x and y of 2147483645, 2147483647, -2147483648 and
-2147483646, and with a width of 2147483647, and requires that nothing is drawn. Without the fix the
test dies under UndefinedBehaviorSanitizer.

### F3 and F4 The tiled renderer's contract

`TiledRenderer::render` calls `endFrame(false)` once when it abandons a frame and reports
`sinkEndFailed` when that call returns `false`. A sink that cleans up and then returns `false` from
`endFrame(false)` (the natural thing to return for "the frame is not complete") therefore hid the real
error. `ComparingTileSink` in `tests/test_main.cpp` does exactly that. The contract is now written in
`tiled_renderer.hpp`: the return value of `endFrame(false)` says only whether the sink could close the
frame. No behaviour changed.

Every tile is rendered with `force = true`, which clears each view's dirty flag, so the application's own
`render()` has nothing left to draw afterwards. Now stated on `TiledRenderer`. A product that uses both
paths per frame must pick one.

Test: the same file pins both: a failing sink gets `sinkWriteFailed` when it returns `true` from
`endFrame(false)` and `sinkEndFailed` when it returns `false`; `application.render()` after a tiled
render presents nothing.

### F5 to F8

See the issues. F5 is the one to decide before the terminal shows received text: the text a page stores
and the text it draws can differ. F8's first two parts do not touch a generated form, because
`StaticLayout` creates and destroys all views together and the XML parser caps nesting at 32.

### F9 Dropped results

`tools/bool-mutator-baseline.txt` already lists these (28 entries, a ceiling that can only fall) and
`[[nodiscard]]` is on every error enum; `FormInstance::build` returns a `[[nodiscard]]` `LayoutResult`.
Nothing new to file.

## Observations that need no change

* `DamageTracker::add` (from reading) merges in one pass and does not re-test earlier regions against a grown union, so
  touching regions can remain separate. The cost is a redundant transfer, never a missing pixel.
* `TextFieldView` copies at most `length() + 1` bytes into the edit buffer after proving the buffer holds
  `maxLength() + 1`, rejects overlapping buffers with `std::less`, and keeps the last byte `'\0'`; the UTF-8
  encoder bounds its output against `maxLength()` before writing. Reviewed with no defect.
* `Painter::decodeNext` rejects overlong forms, surrogates and values above U+10FFFF, and never reads past
  the string.
* `View::invalidateRegion` and `render` keep a dirty region and a dirty flag consistently; `setVisible`
  repaints the parent, so an invisible view leaves no stale pixels on an opaque parent. (A transparent
  parent is the case fixed by the transparent-sibling test, pull request 22.)
* A frame width at or below 16 pixels gives the text field a negative text rectangle; the painter's
  rectangle and text code return before drawing, so nothing is drawn and nothing overflows.
* `kMaxChildren` is 16 per view. A first page with more than 16 controls in one panel gets
  `LayoutError::tooManyChildren` from the build; the page designs have to nest panels. Not a defect, but
  the N3 page layout must be drawn with it in mind.

## Size on Arm

Cortex-M33, `MinSizeRel`, RGB565, the embedded budget gate's configuration, before and after this change:

| Object | Before | After | Change |
| --- | ---: | ---: | ---: |
| `painter.cpp.obj` | 8033 | 8111 | +78 |
| `view.cpp.obj` | 4046 | 4056 | +10 |
| `widgets.cpp.obj` | 15226 | 15226 | 0 |
| `application.cpp.obj`, `tiled_renderer.cpp.obj`, `control_view.cpp.obj`, `display.cpp.obj` | 3116, 1064, 764, 680 | same | 0 |
| Standard profile text (ceiling 93700) | 93034 | 93122 | +88 |
| Round profile text (ceiling 74200) | 70890 | 70978 | +88 |
| Largest stack frame (limit 4096) | 840 | 840 | 0 |

The change costs 88 bytes of the 666 that were left under the standard ceiling. The ceiling is not
raised.

What the first page pays for, from the symbol sizes of the build: `ButtonView::drawSelf` 402 bytes,
`TextFieldView::drawSelf` 296, `TextFieldView::handleTextInput` 380, `ProgressView::drawSelf` 176,
`Painter::drawTextLayout` 848, `decodeNext` 636, `View::render` 394, `TiledRenderer::render` 654. The
largest single object is `Painter::drawBitmap` at 1922 bytes, reached by a button with an icon. Text
drawing makes several passes over a string (UTF-8 validation, two layout passes while measuring, then a
layout pass and a decoding pass while drawing); that is a speed cost, not a size cost, and short strings
keep it small.

## Tests added

* `litheview_golden_frames`, `litheview_golden_frames_self_tests`: [GOLDEN_FRAMES.md](GOLDEN_FRAMES.md).
* `litheview_first_page_robustness_tests`: F1 to F4. The overflow case fails only under UBSan, so a
  second case counts the calls to a view's `drawSelf` (a `CountingView`) and requires none for a frame
  that does not meet the surface, or for a child of such a view; it fails in a plain build with the old
  `view.cpp`.
