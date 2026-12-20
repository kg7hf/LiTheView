# Windows rendering inspection fixtures

The standard RGB565/XRGB8888 and round scenes provide visual inspection of library rendering.
Use the root Regression launchers. Application development uses the starter pair instead.

The fixtures run on `LitheView::PlatformWin32` (`docs/WIN32_WINDOW.md`): `main.cpp` holds only the scene and,
for RGB565, the conversion into the window's pixels. The window is fixed-size at 2x and closes with its
close button. `legacy_main.cpp` and the other entries select the scene.
