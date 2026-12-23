// SPDX-FileCopyrightText: 2026 Paul R. Decker
// SPDX-License-Identifier: GPL-3.0-only

#include "lithe/platform/headless.hpp"

#include "lithe/detail/index.hpp"
#include "lithe/pixel_format.hpp"

#include <algorithm>
#include <cstddef>
#include <cstdint>
#include <span>

namespace lithe::platform
{

namespace
{

// Bytes in one row of blocks of a tightly packed frame, or zero when the frame cannot be stored.
[[nodiscard]] std::size_t packedRowBytes(PixelFormat format, Size size) noexcept
{
    const StorageBlock block = storageBlock(format);
    if (block.width <= 0 || block.height <= 0 || size.width <= 0 || size.height <= 0)
    {
        return 0U;
    }
    std::size_t rowBytes = 0U;
    return detail::checkedMultiply(
               detail::nonnegativeSize(size.width / block.width), block.bytes, rowBytes)
               ? rowBytes
               : 0U;
}

[[nodiscard]] PointerPhase phaseOf(EventKind kind) noexcept
{
    switch (kind)
    {
    case EventKind::move:
        return PointerPhase::moved;
    case EventKind::release:
        return PointerPhase::released;
    default:
        return PointerPhase::pressed;
    }
}

} // namespace

std::size_t HeadlessDisplay::requiredBytes(PixelFormat format, Size size) noexcept
{
    const std::size_t rowBytes = packedRowBytes(format, size);
    const StorageBlock block = storageBlock(format);
    std::size_t total = 0U;
    if (rowBytes == 0U || !detail::checkedMultiply(
                              rowBytes, detail::nonnegativeSize(size.height / block.height), total))
    {
        return 0U;
    }
    return total;
}

HeadlessDisplay::HeadlessDisplay(std::span<std::byte> storage,
                                 PixelFormat format,
                                 Size size) noexcept
    : mSurface(storage, format, size.width, size.height, packedRowBytes(format, size))
{
    clear();
}

void HeadlessDisplay::present(std::span<const Rect> regions) noexcept
{
    ++mPresents;
    mRegions += regions.size();
}

void HeadlessDisplay::clear() noexcept
{
    std::ranges::fill(mSurface.data, std::byte{0U});
    mPresents = 0U;
    mRegions = 0U;
}

InputOutcome Session::key(Key pressed) noexcept
{
    return outcomeOf(mApplication.handleKey(pressed));
}

InputOutcome Session::text(char32_t codepoint) noexcept
{
    return outcomeOf(mApplication.handleTextInput(codepoint));
}

InputOutcome Session::pointer(PointerPhase phase, Point at) noexcept
{
    return outcomeOf(mApplication.handlePointer(PointerEvent{at, phase, 0U, mNowMs}));
}

InputOutcome Session::wheel(Point at, std::int32_t delta) noexcept
{
    return outcomeOf(mApplication.handleWheel(at, delta));
}

InputOutcome Session::advance(std::uint32_t milliseconds) noexcept
{
    mNowMs += milliseconds;
    return outcomeOf(mApplication.advanceTime(milliseconds));
}

bool Session::render() noexcept
{
    return mDisplay.valid() && mApplication.render(mDisplay);
}

InputOutcome Session::outcomeOf(bool taken) noexcept
{
    if (!render())
    {
        return InputOutcome::notRendered;
    }
    return taken ? InputOutcome::taken : InputOutcome::ignored;
}

bool Session::step(const ScriptEvent& event, CaptureSink* sink, PlayResult& result) noexcept
{
    InputOutcome outcome = InputOutcome::taken;
    switch (event.kind)
    {
    case EventKind::key:
        outcome = key(event.key);
        break;
    case EventKind::text:
        outcome = text(event.codepoint);
        break;
    case EventKind::press:
    case EventKind::move:
    case EventKind::release:
        outcome = pointer(phaseOf(event.kind), event.position);
        break;
    case EventKind::wheel:
        outcome = wheel(event.position, event.delta);
        break;
    case EventKind::advance:
        // Time that changes nothing is not an unhandled input.
        outcome = advance(event.value) == InputOutcome::notRendered ? InputOutcome::notRendered
                                                                    : InputOutcome::taken;
        break;
    case EventKind::capture:
        return sink != nullptr && render() && sink->captured(event.value, mDisplay.surface());
    }
    result.unhandled += outcome == InputOutcome::ignored ? 1U : 0U;
    return outcome != InputOutcome::notRendered;
}

PlayResult Session::play(std::span<const ScriptEvent> script, CaptureSink* sink) noexcept
{
    PlayResult result;
    for (const ScriptEvent& event : script)
    {
        if (!step(event, sink, result))
        {
            result.stoppedAt = result.played;
            return result;
        }
        ++result.played;
    }
    result.ok = true;
    return result;
}

} // namespace lithe::platform
