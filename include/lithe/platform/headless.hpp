// SPDX-FileCopyrightText: 2026 Paul R. Decker
// SPDX-License-Identifier: GPL-3.0-only

#pragma once

// The headless platform: a Display over storage the caller owns, and a scripted session that feeds
// an Application keys, text, pointer events and time, so a page is drawn and tested in CI with no
// window and no display. It never reads a clock and never starts a thread: the script is the only
// source of events and of time, so the same script gives the same frames on every machine.
//
// Compare the frames with stored goldens through lithe/platform/golden.hpp.

#include "lithe/application.hpp"
#include "lithe/display.hpp"
#include "lithe/types.hpp"

#include <cstddef>
#include <cstdint>
#include <span>

namespace lithe::platform
{

// A Display whose pixels are the caller's bytes, tightly packed. present() only counts: nothing is
// shown anywhere.
class HeadlessDisplay final : public Display
{
public:
    // Bytes a tightly packed frame needs; zero when the format or the size cannot be stored.
    [[nodiscard]] static std::size_t requiredBytes(PixelFormat format, Size size) noexcept;

    // The storage is zeroed. valid() is false when the storage is too small for the frame.
    HeadlessDisplay(std::span<std::byte> storage, PixelFormat format, Size size) noexcept;

    [[nodiscard]] bool valid() const noexcept
    {
        return mSurface.valid();
    }
    [[nodiscard]] Surface surface() noexcept override
    {
        return mSurface;
    }
    void present(std::span<const Rect> regions) noexcept override;

    // Frames presented, and the damage regions they named, since the last clear().
    [[nodiscard]] std::size_t presentCount() const noexcept
    {
        return mPresents;
    }
    [[nodiscard]] std::size_t regionCount() const noexcept
    {
        return mRegions;
    }
    // Zeroes the pixels and the counters.
    void clear() noexcept;

private:
    Surface mSurface;
    std::size_t mPresents{0U};
    std::size_t mRegions{0U};
};

enum class EventKind : std::uint8_t
{
    key,
    text,
    press,
    move,
    release,
    wheel,
    advance,
    capture
};

// What a step did. The application takes a key, a character or a pointer event or ignores it, and
// time "is taken" when something changed. notRendered is a failure of the session, not of the page.
enum class [[nodiscard]] InputOutcome : std::uint8_t
{
    taken,
    ignored,
    notRendered
};

// One scripted step. Build them with the functions below.
struct ScriptEvent
{
    EventKind kind{EventKind::advance};
    Key key{Key::select};
    char32_t codepoint{0U};
    Point position{};
    std::uint32_t value{0U}; // milliseconds for advance, the label for capture
    std::int32_t delta{0};   // wheel: 120 to a notch, positive away from the user

    [[nodiscard]] static constexpr ScriptEvent keyPress(Key pressed) noexcept
    {
        ScriptEvent event;
        event.kind = EventKind::key;
        event.key = pressed;
        return event;
    }
    [[nodiscard]] static constexpr ScriptEvent typed(char32_t codepoint) noexcept
    {
        ScriptEvent event;
        event.kind = EventKind::text;
        event.codepoint = codepoint;
        return event;
    }
    [[nodiscard]] static constexpr ScriptEvent press(Point at) noexcept
    {
        return pointer(EventKind::press, at);
    }
    [[nodiscard]] static constexpr ScriptEvent move(Point at) noexcept
    {
        return pointer(EventKind::move, at);
    }
    [[nodiscard]] static constexpr ScriptEvent release(Point at) noexcept
    {
        return pointer(EventKind::release, at);
    }
    [[nodiscard]] static constexpr ScriptEvent wheel(Point at, std::int32_t delta) noexcept
    {
        ScriptEvent event = pointer(EventKind::wheel, at);
        event.delta = delta;
        return event;
    }
    [[nodiscard]] static constexpr ScriptEvent advance(std::uint32_t milliseconds) noexcept
    {
        ScriptEvent event;
        event.kind = EventKind::advance;
        event.value = milliseconds;
        return event;
    }
    // Draws the frame as it is now and hands it to the CaptureSink under this label.
    [[nodiscard]] static constexpr ScriptEvent capture(std::uint32_t label) noexcept
    {
        ScriptEvent event;
        event.kind = EventKind::capture;
        event.value = label;
        return event;
    }

private:
    [[nodiscard]] static constexpr ScriptEvent pointer(EventKind kind, Point at) noexcept
    {
        ScriptEvent event;
        event.kind = kind;
        event.position = at;
        return event;
    }
};

class CaptureSink
{
public:
    CaptureSink() = default;
    virtual ~CaptureSink() = default;
    CaptureSink(const CaptureSink&) = delete;
    CaptureSink& operator=(const CaptureSink&) = delete;
    CaptureSink(CaptureSink&&) = delete;
    CaptureSink& operator=(CaptureSink&&) = delete;

    // The frame is valid only during the call. False stops the script.
    virtual bool captured(std::uint32_t label, const Surface& frame) noexcept = 0;
};

struct PlayResult
{
    bool ok{false};
    std::size_t played{0U};    // events run
    std::size_t unhandled{0U}; // input events the application did not take
    std::size_t stoppedAt{0U}; // the index of the event that stopped the script when !ok
};

// Drives one Application over one HeadlessDisplay. Time starts at zero and moves only through
// advance(); pointer events carry it as their timestamp. After every event the frame is rendered,
// as a host does after each step.
class Session
{
public:
    Session(Application& application, HeadlessDisplay& display) noexcept
        : mApplication(application), mDisplay(display)
    {
    }

    [[nodiscard]] std::uint32_t nowMs() const noexcept
    {
        return mNowMs;
    }

    // The scripted steps one at a time. Each delivers the input (or the time), then renders. The
    // result says whether the application took it; notRendered means the frame could not be drawn.
    [[nodiscard]] InputOutcome key(Key pressed) noexcept;
    [[nodiscard]] InputOutcome text(char32_t codepoint) noexcept;
    [[nodiscard]] InputOutcome pointer(PointerPhase phase, Point at) noexcept;
    [[nodiscard]] InputOutcome wheel(Point at, std::int32_t delta) noexcept;
    [[nodiscard]] InputOutcome advance(std::uint32_t milliseconds) noexcept;
    // Draws what is damaged. False when the display is not valid or the application cannot render.
    [[nodiscard]] bool render() noexcept;

    // Runs the script. sink may be null when the script has no capture event.
    [[nodiscard]] PlayResult play(std::span<const ScriptEvent> script, CaptureSink* sink) noexcept;

private:
    [[nodiscard]] InputOutcome outcomeOf(bool taken) noexcept;
    [[nodiscard]] bool
    step(const ScriptEvent& event, CaptureSink* sink, PlayResult& result) noexcept;

    Application& mApplication;
    HeadlessDisplay& mDisplay;
    std::uint32_t mNowMs{0U};
};

} // namespace lithe::platform
