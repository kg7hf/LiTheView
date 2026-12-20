// SPDX-FileCopyrightText: 2026 Paul R. Decker
// SPDX-License-Identifier: GPL-3.0-only

#pragma once

#include "lithe/display.hpp"
#include "lithe/platform/win32/event.hpp"
#include "lithe/platform/win32/translation.hpp"

#include <array>
#include <cstddef>
#include <cstdint>
#include <optional>
#include <span>
#include <string_view>
#include <windows.h>

namespace lithe::platform::win32
{

// The window layer: one fixed-size top-level window whose client area shows a 32-bit DIB section
// at a whole magnification. It never sees an Application. The window procedure only turns Windows
// messages into Events in a bounded queue; the owner of the user interface reads them with
// pollEvent() when it chooses, and draws into the DIB through display().
//
// Every member must be called on the thread that created the window, which is also the thread that
// runs its message loop. The window owns no thread and allocates nothing of its own.

enum class [[nodiscard]] WindowResult : std::uint8_t
{
    ok,
    alreadyCreated,
    invalidSize,
    classRegistration,
    creation,
    bitmap
};

struct WindowConfig
{
    // Required: the Windows window class this window registers (once per process and name).
    const wchar_t* className{nullptr};
    const wchar_t* title{L""};
    // The logical size: the size of the display surface, before magnification.
    Size logicalSize{};
    // A whole magnification from 1 to kMaximumMagnification, or 0 for the largest one at which the
    // window, frame included, fits the primary monitor's work area.
    std::int32_t magnification{0};
    // nullptr is this program's module.
    HINSTANCE instance{nullptr};
    // Post a quit message to the thread's message loop when the window is destroyed.
    bool quitWhenDestroyed{true};
};

enum class StepReason : std::uint8_t
{
    // Events were queued.
    events,
    // The tick timer fired.
    timer
};

// The one callee of the window procedure besides the queue: the owner of the user interface step.
// The window calls onStep() from its window procedure after events were queued and on every tick of
// its timer, never from inside another onStep(): a step that pumps messages sees the next step
// arrive only after it returns.
class StepSink
{
public:
    StepSink() = default;
    StepSink(const StepSink&) = delete;
    StepSink& operator=(const StepSink&) = delete;
    StepSink(StepSink&&) = delete;
    StepSink& operator=(StepSink&&) = delete;
    virtual ~StepSink() = default;

    virtual void onStep(StepReason reason) noexcept = 0;
};

class Window final
{
public:
    static constexpr std::size_t kCloseReasonCapacity{128U};

    Window() noexcept;
    Window(const Window&) = delete;
    Window& operator=(const Window&) = delete;
    Window(Window&&) = delete;
    Window& operator=(Window&&) = delete;
    ~Window();

    WindowResult create(const WindowConfig& config) noexcept;
    void show(int showCommand) noexcept;
    // The close command: destroys the window. A close the user asked for arrives as an event and
    // is carried out only by this call.
    void close() noexcept;

    // nullptr removes the sink. The sink must outlive the window or be removed first.
    void setStepSink(StepSink* sink) noexcept;
    void startTimer(std::uint32_t intervalMs) noexcept;
    void stopTimer() noexcept;
    [[nodiscard]] bool timerRunning() const noexcept
    {
        return mTimerRunning;
    }

    // While held, the session may not end: Windows is told to wait and shown the reason (cut to
    // kCloseReasonCapacity - 1 characters). A held close does not stop the user closing the window.
    void holdClose(bool held, std::wstring_view reason) noexcept;

    std::optional<Event> pollEvent() noexcept;
    [[nodiscard]] std::size_t droppedEventCount() const noexcept
    {
        return mEvents.droppedCount();
    }

    // The display surface: the DIB section. present() invalidates the damaged client area.
    lithe::Display& display() noexcept
    {
        return mDisplay;
    }
    // The same pixels, for a caller that converts into them (a surface of another format).
    std::span<Xrgb8888Pixel> pixels() noexcept
    {
        return mPixels;
    }
    // Copies the part of the DIB under `dirty` (client coordinates) to `target`, magnified.
    // WM_PAINT calls this with the update rectangle; a caller may use any device context.
    void paint(HDC target, const RECT& dirty) noexcept;

    [[nodiscard]] Size logicalSize() const noexcept
    {
        return mLogicalSize;
    }
    [[nodiscard]] std::int32_t magnification() const noexcept
    {
        return mMagnification;
    }
    [[nodiscard]] HWND handle() const noexcept
    {
        return mWindow;
    }
    [[nodiscard]] static std::uint32_t nowMs() noexcept;

private:
    class DibDisplay final : public lithe::Display
    {
    public:
        explicit DibDisplay(Window& window) noexcept : mOwner{window}
        {
        }

        lithe::Surface surface() noexcept override;
        void present(std::span<const lithe::Rect> regions) noexcept override;

    private:
        Window& mOwner;
    };

    static LRESULT CALLBACK procedure(HWND window, UINT message, WPARAM wParam, LPARAM lParam);

    LRESULT handleMessage(UINT message, WPARAM wParam, LPARAM lParam) noexcept;
    std::optional<LRESULT> onKeyboardMessage(UINT message, WPARAM wParam, LPARAM lParam) noexcept;
    std::optional<LRESULT> onMouseMessage(UINT message, WPARAM wParam, LPARAM lParam) noexcept;
    std::optional<LRESULT> onLifecycleMessage(UINT message, WPARAM wParam) noexcept;
    std::optional<LRESULT> onStepMessage(UINT message, WPARAM wParam) noexcept;
    std::optional<LRESULT> onPaintMessage(UINT message) noexcept;

    void onKey(WPARAM wParam, LPARAM lParam, bool pressed) noexcept;
    void onChar(WPARAM wParam) noexcept;
    void onButton(UINT message, LPARAM lParam) noexcept;
    void onMove(LPARAM lParam) noexcept;
    void onWheel(WPARAM wParam, LPARAM lParam) noexcept;
    void onCaptureLost() noexcept;
    void onClose(CloseCause cause) noexcept;
    void onDestroy() noexcept;

    Event makeEvent(EventKind kind) const noexcept;
    void post(const Event& event) noexcept;
    void requestStep() noexcept;
    void runStep(StepReason reason) noexcept;
    WindowResult createBitmap() noexcept;
    void release() noexcept;
    PointerButton heldButton() const noexcept;

    HWND mWindow{nullptr};
    HDC mMemory{nullptr};
    HBITMAP mBitmap{nullptr};
    HGDIOBJ mPreviousBitmap{nullptr};
    std::span<Xrgb8888Pixel> mPixels{};
    Size mLogicalSize{};
    std::int32_t mMagnification{1};
    bool mQuitWhenDestroyed{true};
    bool mReleasing{false};

    EventQueue mEvents{};
    std::optional<Event> mLostClose{};
    Utf16Joiner mJoiner{};
    std::uint8_t mHeldButtons{0U};

    StepSink* mSink{nullptr};
    bool mTimerRunning{false};
    bool mStepPosted{false};
    bool mInStep{false};
    bool mStepAgain{false};

    bool mCloseHeld{false};
    std::array<wchar_t, kCloseReasonCapacity> mCloseReason{};

    DibDisplay mDisplay{*this};
};

} // namespace lithe::platform::win32
