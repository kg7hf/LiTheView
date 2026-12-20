// SPDX-FileCopyrightText: 2026 Paul R. Decker
// SPDX-License-Identifier: GPL-3.0-only

#include "lithe/platform/win32/native_runner.hpp"

#include "lithe/detail/number.hpp"

#include <algorithm>
#include <tuple>

namespace lithe::platform::win32
{

namespace
{

constexpr int kLoopFailure{1};

} // namespace

NativeRunner::NativeRunner(Window& window, RunnerClient& client) noexcept
    : mWindow{window}, mClient{client}
{
}

NativeRunner::~NativeRunner()
{
    mWindow.setStepSink(nullptr);
}

RunnerResult NativeRunner::start(const RunnerConfig& config) noexcept
{
    mConfig = config;
    mWindowResult = mWindow.create(config.window);
    if (mWindowResult != WindowResult::ok)
    {
        return RunnerResult::window;
    }
    mWindow.setStepSink(this);
    if (!mClient.renderFrame())
    {
        return RunnerResult::firstFrame;
    }
    mWindow.show(config.showCommand);
    syncTimer();
    return RunnerResult::ok;
}

int NativeRunner::runMessageLoop() noexcept
{
    MSG message{};
    BOOL result{0};
    while ((result = GetMessageW(&message, nullptr, 0U, 0U)) > 0)
    {
        TranslateMessage(&message);
        DispatchMessageW(&message);
    }
    return result < 0 ? kLoopFailure : lithe::detail::saturatingNarrow<int>(message.wParam);
}

RunOutcome NativeRunner::run(const RunnerConfig& config) noexcept
{
    RunOutcome outcome{};
    outcome.result = start(config);
    if (outcome.result == RunnerResult::ok)
    {
        outcome.exitCode = runMessageLoop();
    }
    return outcome;
}

void NativeRunner::onStep(StepReason reason) noexcept
{
    bool changed{false};
    while (const std::optional<Event> event = mWindow.pollEvent())
    {
        changed = dispatch(*event) || changed;
    }
    if (reason == StepReason::timer)
    {
        changed = advanceClock() || changed;
    }
    if (changed)
    {
        // A frame that cannot be drawn leaves the previous one on the screen; the next change
        // tries again.
        std::ignore = mClient.renderFrame();
    }
    syncTimer();
}

bool NativeRunner::dispatch(const Event& event) noexcept
{
    if (mClient.handleEvent(event))
    {
        return true;
    }
    switch (event.kind)
    {
    case EventKind::key:
    {
        const std::optional<Key> key = defaultKeyBinding(event.key);
        return event.pressed && key.has_value() && mClient.handleKey(*key);
    }
    case EventKind::text:
        return mClient.handleTextInput(event.codepoint);
    case EventKind::pointer:
        return dispatchPointer(event);
    case EventKind::closeRequested:
        mWindow.close();
        return false;
    default:
        return false;
    }
}

bool NativeRunner::dispatchPointer(const Event& event) noexcept
{
    // Core has one pointer: the left button. Hover and the other buttons stay platform events.
    if (event.button != PointerButton::left)
    {
        return false;
    }
    return mClient.handlePointer({event.position, event.phase, 0U, event.timestampMs});
}

bool NativeRunner::advanceClock() noexcept
{
    const std::uint32_t now = Window::nowMs();
    const std::uint32_t elapsed = std::min(now - mLastTickMs, mConfig.maxElapsedMs);
    mLastTickMs = now;
    return mClient.advanceTime(elapsed);
}

void NativeRunner::syncTimer() noexcept
{
    const bool needed = mClient.animationsRunning();
    if (needed && !mWindow.timerRunning())
    {
        mLastTickMs = Window::nowMs();
        mWindow.startTimer(mConfig.tickMs);
    }
    else if (!needed && mWindow.timerRunning())
    {
        mWindow.stopTimer();
    }
}

} // namespace lithe::platform::win32
