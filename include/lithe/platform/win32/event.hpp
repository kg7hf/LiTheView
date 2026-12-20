// SPDX-FileCopyrightText: 2026 Paul R. Decker
// SPDX-License-Identifier: GPL-3.0-only

#pragma once

#include "lithe/types.hpp"

#include <array>
#include <cstddef>
#include <cstdint>
#include <optional>

namespace lithe::platform::win32
{

// What the window layer reports. These are platform events, not Core input: the window procedure
// only ever creates them and puts them in an EventQueue; the owner of the user interface reads
// them later, on its own call. Nothing here needs <windows.h>.

enum class KeyCode : std::uint8_t
{
    unknown,
    up,
    down,
    left,
    right,
    enter,
    space,
    escape,
    tab,
    backspace,
    deleteKey,
    home,
    end,
    pageUp,
    pageDown,
    // keyValue is the function key number, 1 to 12.
    function,
    // keyValue is the upper-case ASCII letter, 'A' to 'Z'.
    letter,
    // keyValue is the ASCII digit, '0' to '9'.
    digit
};

struct Modifiers
{
    bool shift{false};
    bool control{false};
    bool alt{false};

    friend constexpr bool operator==(const Modifiers&, const Modifiers&) noexcept = default;
};

enum class PointerButton : std::uint8_t
{
    // A move with no button held.
    none,
    left,
    middle,
    right
};

enum class CloseCause : std::uint8_t
{
    // The user closed the window.
    user,
    // The session is ending (log off or shutdown).
    sessionEnd
};

enum class EventKind : std::uint8_t
{
    key,
    text,
    pointer,
    wheel,
    focus,
    closeRequested
};

// One flat record. Only the fields named for its kind are meaningful; the rest stay at their
// defaults. Positions are in logical pixels (the window's size before magnification), and a
// position outside the window is reported as it is, negative included.
struct Event
{
    EventKind kind{EventKind::key};
    // GetTickCount() at the time the platform event was made: monotonic, wrapping, milliseconds.
    std::uint32_t timestampMs{0U};
    Modifiers modifiers{};

    // key
    KeyCode key{KeyCode::unknown};
    std::uint8_t keyValue{0U};
    bool pressed{false};
    bool repeat{false};

    // text: one Unicode scalar value, never a control character and never a lone surrogate.
    char32_t codepoint{U'\0'};

    // pointer and wheel
    Point position{};
    PointerPhase phase{PointerPhase::pressed};
    PointerButton button{PointerButton::none};
    // One wheel notch is 120; a finer wheel reports fractions. Positive is away from the user.
    std::int16_t wheelDelta{0};

    // focus
    bool focused{false};

    // closeRequested
    CloseCause cause{CloseCause::user};
};

enum class [[nodiscard]] PushResult : std::uint8_t
{
    queued,
    // Replaced the newest queued pointer move instead of adding one.
    coalesced,
    // The queue was full: the event was dropped and counted.
    full
};

// A fixed ring of events. The capacity is the only memory it ever uses. A full queue drops the new
// event, never an old one, and counts it, so an owner that falls behind sees the loss.
class EventQueue final
{
public:
    static constexpr std::size_t kCapacity{64U};

    EventQueue() noexcept = default;
    EventQueue(const EventQueue&) = delete;
    EventQueue& operator=(const EventQueue&) = delete;
    EventQueue(EventQueue&&) = delete;
    EventQueue& operator=(EventQueue&&) = delete;
    ~EventQueue() = default;

    // A pointer move with the same button as the newest queued event, which is also a pointer
    // move, replaces it: the owner needs the latest position, not every intermediate one.
    PushResult push(const Event& event) noexcept;
    std::optional<Event> pop() noexcept;
    void clear() noexcept;

    std::size_t size() const noexcept
    {
        return mCount;
    }
    bool empty() const noexcept
    {
        return mCount == 0U;
    }
    // Events dropped because the queue was full, since construction.
    std::size_t droppedCount() const noexcept
    {
        return mDropped;
    }

private:
    static bool isPointerMove(const Event& event) noexcept;
    std::size_t newestIndex() const noexcept;

    std::array<Event, kCapacity> mEvents{};
    std::size_t mHead{0U};
    std::size_t mCount{0U};
    std::size_t mDropped{0U};
};

} // namespace lithe::platform::win32
