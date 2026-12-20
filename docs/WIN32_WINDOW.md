# Win32 window layer and native runner

`LitheView::PlatformWin32` is the Windows host layer for a native product. It is a library beside the
core, never part of it: the core links nothing from it, and an Arm build does not configure it
(`LITHEVIEW_BUILD_PLATFORM_WIN32` defaults on for a native Windows build only). It links `user32`
and `gdi32`, and nothing else. Headers are under `lithe/platform/win32/`, sources under
`src/platform/win32/`, and the design is in the workspace's windows-target note (P1 and P2).

## Layers

| Layer | Header | What it does |
| --- | --- | --- |
| Events | `event.hpp` | `Event` (key, text, pointer, wheel, focus, close request), `KeyCode`, and a 64-event ring `EventQueue`. No Windows types. |
| Translation | `translation.hpp` | Virtual key to `KeyCode`, the default key table, the text filter, the UTF-16 joiner, client to logical points, the magnification choice. Pure functions. |
| Window | `window.hpp` | One fixed-size window over a DIB section, blitted by `WM_PAINT` (the dirty rectangle only, whole-number magnification). Messages are translated and queued; nothing else happens in the window procedure. |
| Runner | `native_runner.hpp` | The message loop and the step: events to a `RunnerClient`, the animation timer, one `renderFrame` per step. |

The window layer never sees `Application`. A product implements `RunnerClient` over whatever it
wraps; the fixtures wrap a scene.

## The step

The window procedure only enqueues. The user interface step runs from `WM_APP+1` (posted once per
batch of events) or from the animation `WM_TIMER`, inside the window procedure, and a guard refuses a
step that would start inside another one: a modal service that pumps messages from inside a step
cannot re-enter it, and the events it let in are handled by the next step. A step drains the queue,
offers each event to `RunnerClient::handleEvent` first (shortcuts, wheel and focus: Core input has
none of these yet), then maps what is left:

| Event | Core call |
| --- | --- |
| Key press (arrows, Enter, Space, Escape) | `handleKey` through `defaultKeyBinding`; other keys stay with `handleEvent`. |
| Text | `handleTextInput`. Control characters (below 0x20 and 0x7F) are never text. |
| Pointer, left button | `handlePointer` with the logical position. Hover and the other buttons stay platform events. |
| Close request | `Window::close()` unless `handleEvent` takes it. |

A frame is drawn once per step, and only when something changed. The timer runs only while
`animationsRunning()` is true; elapsed time is the real time between ticks, capped by
`RunnerConfig::maxElapsedMs`.

## Close

Close is a request, not a callback. `WM_CLOSE` queues `closeRequested` and leaves the window
standing; the product decides and calls `close()`. A close request is never lost to a full queue.
`WM_QUERYENDSESSION` answers no while `holdClose(true, reason)` is in force (the reason is shown by
Windows as the shutdown block reason); `WM_ENDSESSION` queues a close request with cause
`sessionEnd`.

## Size

The window has a caption, a close and a minimize button, and no sizing border or maximize button. The
client area is the logical size times a whole magnification: `WindowConfig::magnification`, or when it
is 0 the largest whole number at which the window and its frame fit the monitor's work area (a
640x480 product is 1x on a 1366x768 screen, and 2x only just fits 1920x1080). Pixels are replicated,
never smoothed. DPI virtualization is left to Windows; a manifest and `WM_GETDPISCALEDSIZE` handling
are not part of this layer yet.

## Not here yet

The wheel, Tab, Home and similar keys reach `handleEvent` only: Core's input has no events for them
(they belong with the core and widget work). The RTOS bridge, services, the bezel and the designer's
native entry are separate parts.

## Tests

`tests/platform_win32_test.cpp` (`litheview_platform_win32_tests`, Windows builds only) covers the
queue, the translation functions, and real windows that are never shown: it sends the messages
Windows would send and reads the events, runs the runner against a recording client, and checks the
paint copy against an off-screen device. It does not depend on the window being visible or
foreground.
