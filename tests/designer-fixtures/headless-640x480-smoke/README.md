# headless-640x480-smoke

A 640 by 480 form for the headless platform ([docs/HEADLESS_PLATFORM.md](../../../docs/HEADLESS_PLATFORM.md)):
a title label, a bound text field, two buttons and a soft key bar. `forms/main.litheview.xml` is the
designer document; `generated/window_form.{hpp,cpp}` is what the designer's `form export-cpp` writes
for it, run through the repository's `clang-format` (the format gate checks every new line, and the
designer does not format its output):

```
dotnet tools/designer/src/LitheView.Designer.Cli/bin/.../LitheView.Designer.Cli.dll form validate  forms/main.litheview.xml schema/widgets.json
dotnet ...LitheView.Designer.Cli.dll form export-cpp forms/main.litheview.xml schema/widgets.json generated/window_form.hpp generated/window_form.cpp
clang-format --style=file -i generated/window_form.hpp generated/window_form.cpp
```

The surface profile is the only one the designer ships today (the STM32H750B-DK 480 by 272 panel).
The form places its widgets at 640 by 480 in the document itself, so the generated code does not
depend on the profile's size. The designer's own 640 by 480 profile will replace it when it lands.

The checksum goldens for this form are in `tests/headless-goldens`. Colours here are 8 hexadecimal
digits (`0x00RRGGBB`); see "Colours and checksums" in the platform document.
