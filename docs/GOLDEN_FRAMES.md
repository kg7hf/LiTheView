# Golden frames

> The headless platform stores its goldens as checksum text instead of PNG; see [HEADLESS_PLATFORM.md](HEADLESS_PLATFORM.md). The frames below stay as they are.

A golden frame is a committed reference image of what LiTheView draws. A test renders the same scene
again and fails on any pixel that differs. The images in `tests/golden-frames` cover the widgets the
terminal's first page uses and the designer smoke form, so a change to the painter, the view tree or a
widget that moves one pixel of them shows up in review as a changed image.

## What is covered

| Image | Scene |
| --- | --- |
| `label.*` | left, right and centred text, scale 2 with a border, a disabled label |
| `button.*` | text, icon, icon with text, latched and plain toggles, one held pressed, a disabled button; the first button is focused |
| `progress.*` | 0, 35, 73 with a border, 100 percent, a narrow bar |
| `list.*` | a focused list scrolled to its third row, and a disabled list scrolled to its last row |
| `text_field.*` | a focused field with text, an empty field with its placeholder, a read-only disabled field |
| `smoke_form.*` | `tests/designer-fixtures/document-compiler-smoke/generated/main_form.hpp` at 480 by 272: button, text field bound to `device-name`, softkey bar |

Every scene is drawn twice: as `*.rgb565.png` (RGB565 target) and as `*.xrgb8888.png` (XRGB8888
target). The compact 5 by 7 font is used, so the frames do not depend on a font table that a product
replaces. Base colours are explicit in each scene; the focused, pressed and disabled colours are the
widget defaults on purpose, so a change of a default state colour changes these frames.

Not covered: the generated sans fonts, the other widgets (checkbox, radio, tab, wheel, drop-down,
telemetry views), scene transitions, and the round viewport. The demo scenes keep their CRC-32 goldens
in `tests/test_main.cpp` (see "Rendering goldens" in `CONFORMANCE.md`).

## How the check runs

`ctest` runs two tests.

* `litheview_golden_frames` runs `tools/golden_frames.py`, which starts `litheview_golden_frames_render`
  (source: `tests/golden_frames_test.cpp`). That program draws each scene, requires the tiled renderer
  (73 by 11 tiles) to produce exactly the bytes of the full-frame render, and writes each frame as a
  binary PPM into the build tree. The script decodes the committed PNG and compares it with the frame,
  pixel by pixel. One pixel of difference fails the test.
* `litheview_golden_frames_self_tests` runs `tests/scripts/test_golden_frames.py`: a one-bit change, a
  wrong size, a missing or extra image, an image changed without its manifest row, and an `--approve`
  in CI are all refused.

Both run in the existing host jobs, because those run all of `ctest`. The same image is the reference
on every platform and under the sanitizer job; the frames are integer arithmetic only, so no platform
is allowed its own copy. (Checked locally on MinGW GCC and on GCC 14 with the sanitizers in the runner
image; MSVC is checked by the Windows jobs.)

When a frame differs, the test names the image, the number of differing pixels, the box that holds them
and the first five. It also writes `<name>.actual.png` and `<name>.diff.png` (the reference dimmed, the
differing pixels in red) under `<build>/tests/golden-frames/`.

## What is in the folder

`tests/golden-frames/manifest.json` has one row per image: width, height, the SHA-256 of the decoded
pixels, and the reason the image last changed. The test fails when an image and its row disagree, when a
row has no reason, and when an image has no frame, a frame has no image, or a row has no image. A changed
image therefore always comes with a changed row, in the same diff, with the reason written next to it.

The PNG files are 8-bit RGB without interlacing and are marked binary in `.gitattributes`; the manifest is
fixed to LF line endings. The comparison reads decoded pixels, so a different PNG encoder that stores the
same pixels is not a change, but the manifest hash has to match the pixels.

## How a reviewer approves a real image change

A change is real when the rendering contract changed on purpose: a widget's look, the painter's
anti-aliasing or rounding, a default state colour, the text layout. It is never real because a test is
red for a reason nobody has explained.

1. Read the red test output. The box and the pixel list say where the frame changed; open
   `<name>.diff.png` and `<name>.actual.png` from the build tree.
2. Decide whether that is the change the pull request claims. If it is not, the code is wrong and the
   image stays.
3. If it is, the author regenerates only the images that moved, by hand, from a build with the intended
   change:

   ```
   python tools/golden_frames.py --render <build>/tests/litheview_golden_frames_render \
       --reference tests/golden-frames --work <build>/tests/golden-frames \
       --approve button.rgb565 button.xrgb8888 --reason "toggle latch bar is 4 pixels tall"
   ```

   `--approve` rewrites the named PNGs and their manifest rows. It refuses to run when `CI` or
   `GITHUB_ACTIONS` is set, it refuses an empty reason, and it refuses a name that is not a frame, so
   the CI jobs cannot refresh an image to turn themselves green.
4. The pull request now contains the changed PNGs and the changed manifest rows. GitHub shows each PNG as
   a before and after image. The reviewer checks that every image that changed is explained by the
   reason written in its row, that no image changed that the change does not touch, and that both pixel
   formats moved together unless the change is about quantisation. A pull request that changes an image
   without a reason in the row fails the test; a reason that does not explain the picture is a review
   comment.
5. The reason is the record. Quote the pull request or the finding it belongs to.

Never refresh an image to make a failure disappear. That is also the rule of `CONFORMANCE.md`.

## Adding a scene

Add the XML (or the generated form) to `tests/golden_frames_test.cpp`, build, and run
`tools/golden_frames.py` with `--approve` for the new frames and a reason that names what the scene is
for. Look at every new image before committing it: an approved image is only as good as the look at it.
If the scene needs a state (focus, a press), set it in the scene, not in the comparison. The test count
in the CI lists does not change: the two tests above carry every scene.

## Consumers

A consumer repository that stores LiTheView images and has a content check of its own for binary files
needs a reviewed entry there, per image and per change. The manifest here is for LiTheView's own tree and
does not replace it.
