// SPDX-FileCopyrightText: 2026 Paul R. Decker
// SPDX-License-Identifier: GPL-3.0-only

#pragma once

#include "lithe/platform/win32/window.hpp"
#include "lithe/types.hpp"

#include <cstdint>

namespace lithe::platform::win32
{

// What the native runner calls: the user interface the window shows. Every call is made on the
// window thread, from inside the window procedure, one at a time and never nested: the runner is
// the one owner that makes every Core call, which is what Core's single-threaded contract needs.
class RunnerClient
{
public:
    RunnerClient() = default;
    RunnerClient(const RunnerClient&) = delete;
    RunnerClient& operator=(const RunnerClient&) = delete;
    RunnerClient(RunnerClient&&) = delete;
    RunnerClient& operator=(RunnerClient&&) = delete;
    virtual ~RunnerClient() = default;

    // First look at every platform event, before it becomes Core input: a shortcut, a wheel notch,
    // a key Core has no name for. Return true to consume it. A close request nobody consumes closes
    // the window. The default consumes nothing.
    virtual bool handleEvent(const Event&) noexcept
    {
        return false;
    }

    // Each of the next five returns true when it changed what is on the screen.
    virtual bool handleKey(lithe::Key key) noexcept = 0;
    virtual bool handleTextInput(char32_t codepoint) noexcept = 0;
    virtual bool handlePointer(lithe::PointerEvent event) noexcept = 0;
    virtual bool advanceTime(std::uint32_t elapsedMs) noexcept = 0;
    virtual bool animationsRunning() const noexcept = 0;

    // Draws a frame into the window's display (or into a surface it presents there). Returns false
    // when the frame could not be drawn.
    virtual bool renderFrame() noexcept = 0;
};

struct RunnerConfig
{
    WindowConfig window{};
    // The animation tick, in milliseconds. The timer runs only while animationsRunning().
    std::uint32_t tickMs{40U};
    // A tick reports the time since the previous one, at most this long: a step that was held up
    // (a menu, a drag of the title bar) does not make an animation jump.
    std::uint32_t maxElapsedMs{1000U};
    int showCommand{SW_SHOWNORMAL};
};

enum class [[nodiscard]] RunnerResult : std::uint8_t
{
    ok,
    // The window could not be created: windowResult() says why.
    window,
    // The first frame could not be drawn.
    firstFrame
};

struct RunOutcome
{
    RunnerResult result{RunnerResult::ok};
    // The quit code of the message loop; 0 when the loop never ran.
    int exitCode{0};
};

// The native runner: the real Windows target of a LiTheView application. The window procedure only
// queues events; this class runs the user interface step from the window procedure when events
// arrive and on the animation tick, reads the queue, calls the client, and draws when something
// changed. There is no RTOS and no second thread.
class NativeRunner final : private StepSink
{
public:
    NativeRunner(Window& window, RunnerClient& client) noexcept;
    NativeRunner(const NativeRunner&) = delete;
    NativeRunner& operator=(const NativeRunner&) = delete;
    NativeRunner(NativeRunner&&) = delete;
    NativeRunner& operator=(NativeRunner&&) = delete;
    ~NativeRunner() override;

    // Creates and shows the window and draws the first frame.
    RunnerResult start(const RunnerConfig& config) noexcept;
    // Runs the message loop until the window is destroyed; returns the quit code.
    int runMessageLoop() noexcept;
    // start() and then runMessageLoop(). On a start failure the result says which step failed.
    RunOutcome run(const RunnerConfig& config) noexcept;

    [[nodiscard]] WindowResult windowResult() const noexcept
    {
        return mWindowResult;
    }

private:
    void onStep(StepReason reason) noexcept override;
    [[nodiscard]] bool dispatch(const Event& event) noexcept;
    [[nodiscard]] bool dispatchPointer(const Event& event) noexcept;
    bool advanceClock() noexcept;
    void syncTimer() noexcept;

    Window& mWindow;
    RunnerClient& mClient;
    RunnerConfig mConfig{};
    WindowResult mWindowResult{WindowResult::ok};
    std::uint32_t mLastTickMs{0U};
};

} // namespace lithe::platform::win32
