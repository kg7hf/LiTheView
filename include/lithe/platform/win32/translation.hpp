// SPDX-FileCopyrightText: 2026 Paul R. Decker
// SPDX-License-Identifier: GPL-3.0-only

#pragma once

#include "lithe/platform/win32/event.hpp"
#include "lithe/types.hpp"

#include <cstdint>
#include <optional>

namespace lithe::platform::win32
{

// The pure part of the window layer: what a Windows message means, with no window involved.
// Nothing here needs <windows.h> in the caller.

struct KeyTranslation
{
    KeyCode code{KeyCode::unknown};
    std::uint8_t value{0U};
};

// Windows virtual-key code to the layer's key. A key the layer does not name is unknown.
KeyTranslation translateVirtualKey(std::uint32_t virtualKey) noexcept;

// The default table of a native product: the keys Core understands today. Every other key is left
// to the owner (a shortcut, a later Core key, or nothing). A product that wants another binding
// translates the platform key itself.
std::optional<Key> defaultKeyBinding(KeyCode code) noexcept;

// A character that may become text: not a control character (below 0x20 or 0x7F). The
// Backspace, Tab, Enter and Escape characters Windows sends with those keys are therefore never
// text; the key event carries them.
bool isTextCodepoint(char32_t codepoint) noexcept;

// Joins the two UTF-16 units of a character outside the Basic Multilingual Plane. A lone
// surrogate is dropped, never passed on.
class Utf16Joiner final
{
public:
    // The scalar value this unit completes, or nothing when it began a pair or was dropped.
    std::optional<char32_t> push(char16_t unit) noexcept;

private:
    char16_t mHigh{0U};
};

// Integer division that rounds toward negative infinity, so a position just outside the window
// stays outside after the division. The divisor must be positive.
std::int32_t floorDivide(std::int32_t value, std::int32_t divisor) noexcept;

// A client-area position in physical pixels to the logical pixel under it.
Point logicalPoint(Point client, std::int32_t magnification) noexcept;

// A logical region as the client rectangle it covers once magnified, clipped to the logical size.
// Empty when the region lies outside the window.
Rect magnifiedRegion(Rect region, Size logical, std::int32_t magnification) noexcept;

// The largest whole magnification, at least 1 and at most kMaximumMagnification, at which a
// window of this logical size plus its frame still fits the work area.
inline constexpr std::int32_t kMaximumMagnification{16};
std::int32_t chooseMagnification(Size logical, Size frame, Size workArea) noexcept;

} // namespace lithe::platform::win32
