// SPDX-FileCopyrightText: 2026 Paul R. Decker
// SPDX-License-Identifier: GPL-3.0-only

#include "lithe/platform/win32/event.hpp"

namespace lithe::platform::win32
{

bool EventQueue::isPointerMove(const Event& event) noexcept
{
    return event.kind == EventKind::pointer && event.phase == PointerPhase::moved;
}

std::size_t EventQueue::newestIndex() const noexcept
{
    return (mHead + mCount - 1U) % kCapacity;
}

PushResult EventQueue::push(const Event& event) noexcept
{
    if (mCount > 0U && isPointerMove(event))
    {
        Event& newest = mEvents[newestIndex()];
        if (isPointerMove(newest) && newest.button == event.button)
        {
            newest = event;
            return PushResult::coalesced;
        }
    }
    if (mCount == kCapacity)
    {
        ++mDropped;
        return PushResult::full;
    }
    mEvents[(mHead + mCount) % kCapacity] = event;
    ++mCount;
    return PushResult::queued;
}

std::optional<Event> EventQueue::pop() noexcept
{
    if (mCount == 0U)
    {
        return std::nullopt;
    }
    const Event event = mEvents[mHead];
    mHead = (mHead + 1U) % kCapacity;
    --mCount;
    return event;
}

void EventQueue::clear() noexcept
{
    mHead = 0U;
    mCount = 0U;
}

} // namespace lithe::platform::win32
