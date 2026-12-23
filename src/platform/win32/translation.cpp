// SPDX-FileCopyrightText: 2026 Paul R. Decker
// SPDX-License-Identifier: GPL-3.0-only

#include "lithe/platform/win32/translation.hpp"

#include "lithe/detail/number.hpp"

#include <windows.h>

namespace lithe::platform::win32
{

namespace
{

constexpr std::uint32_t kFirstLetter{'A'};
constexpr std::uint32_t kLastLetter{'Z'};
constexpr std::uint32_t kFirstDigit{'0'};
constexpr std::uint32_t kLastDigit{'9'};
constexpr std::uint32_t kFunctionKeyCount{12U};
constexpr std::uint32_t kFirstNumpadDigit{VK_NUMPAD0};
constexpr std::uint32_t kLastNumpadDigit{VK_NUMPAD9};
constexpr std::uint32_t kFirstFunctionKey{VK_F1};
constexpr std::uint32_t kHighSurrogateFirst{0xd800U};
constexpr std::uint32_t kHighSurrogateLast{0xdbffU};
constexpr std::uint32_t kLowSurrogateFirst{0xdc00U};
constexpr std::uint32_t kLowSurrogateLast{0xdfffU};
constexpr std::uint32_t kSupplementaryBase{0x10000U};
constexpr std::uint32_t kSurrogateShift{10U};
constexpr char32_t kFirstTextCodepoint{0x20U};
constexpr char32_t kDelete{0x7fU};

constexpr KeyTranslation named(KeyCode code) noexcept
{
    return {code, 0U};
}

KeyTranslation translateValueKey(std::uint32_t virtualKey) noexcept
{
    if (virtualKey >= kFirstLetter && virtualKey <= kLastLetter)
    {
        return {KeyCode::letter, lithe::detail::saturatingNarrow<std::uint8_t>(virtualKey)};
    }
    if (virtualKey >= kFirstDigit && virtualKey <= kLastDigit)
    {
        return {KeyCode::digit, lithe::detail::saturatingNarrow<std::uint8_t>(virtualKey)};
    }
    if (virtualKey >= kFirstNumpadDigit && virtualKey <= kLastNumpadDigit)
    {
        const std::uint32_t digit = kFirstDigit + (virtualKey - kFirstNumpadDigit);
        return {KeyCode::digit, lithe::detail::saturatingNarrow<std::uint8_t>(digit)};
    }
    if (virtualKey >= kFirstFunctionKey && virtualKey < kFirstFunctionKey + kFunctionKeyCount)
    {
        const std::uint32_t number = 1U + (virtualKey - kFirstFunctionKey);
        return {KeyCode::function, lithe::detail::saturatingNarrow<std::uint8_t>(number)};
    }
    return named(KeyCode::unknown);
}

} // namespace

KeyTranslation translateVirtualKey(std::uint32_t virtualKey) noexcept
{
    switch (virtualKey)
    {
    case VK_UP:
        return named(KeyCode::up);
    case VK_DOWN:
        return named(KeyCode::down);
    case VK_LEFT:
        return named(KeyCode::left);
    case VK_RIGHT:
        return named(KeyCode::right);
    case VK_RETURN:
        return named(KeyCode::enter);
    case VK_SPACE:
        return named(KeyCode::space);
    case VK_ESCAPE:
        return named(KeyCode::escape);
    case VK_TAB:
        return named(KeyCode::tab);
    case VK_BACK:
        return named(KeyCode::backspace);
    case VK_DELETE:
        return named(KeyCode::deleteKey);
    case VK_HOME:
        return named(KeyCode::home);
    case VK_END:
        return named(KeyCode::end);
    case VK_PRIOR:
        return named(KeyCode::pageUp);
    case VK_NEXT:
        return named(KeyCode::pageDown);
    default:
        return translateValueKey(virtualKey);
    }
}

std::optional<Key> defaultKeyBinding(KeyCode code) noexcept
{
    switch (code)
    {
    case KeyCode::up:
        return Key::up;
    case KeyCode::down:
        return Key::down;
    case KeyCode::left:
        return Key::left;
    case KeyCode::right:
        return Key::right;
    case KeyCode::enter:
    case KeyCode::space:
        return Key::select;
    case KeyCode::escape:
        return Key::back;
    case KeyCode::home:
        return Key::home;
    case KeyCode::end:
        return Key::end;
    case KeyCode::pageUp:
        return Key::pageUp;
    case KeyCode::pageDown:
        return Key::pageDown;
    case KeyCode::deleteKey:
        return Key::deleteKey;
    default:
        return std::nullopt;
    }
}

bool isTextCodepoint(char32_t codepoint) noexcept
{
    return codepoint >= kFirstTextCodepoint && codepoint != kDelete;
}

std::optional<char32_t> Utf16Joiner::push(char16_t unit) noexcept
{
    const std::uint32_t value{unit};
    if (value >= kHighSurrogateFirst && value <= kHighSurrogateLast)
    {
        mHigh = unit;
        return std::nullopt;
    }
    const std::uint32_t high{mHigh};
    mHigh = 0U;
    if (value >= kLowSurrogateFirst && value <= kLowSurrogateLast)
    {
        if (high == 0U)
        {
            return std::nullopt;
        }
        return char32_t{kSupplementaryBase + ((high - kHighSurrogateFirst) << kSurrogateShift) +
                        (value - kLowSurrogateFirst)};
    }
    return char32_t{unit};
}

std::int32_t floorDivide(std::int32_t value, std::int32_t divisor) noexcept
{
    const std::int64_t wide{value};
    const std::int64_t wideDivisor{divisor};
    const std::int64_t quotient{wide / wideDivisor};
    const bool inexact{(wide % wideDivisor) != 0};
    return lithe::detail::saturatingInt32(wide < 0 && inexact ? quotient - 1 : quotient);
}

Point logicalPoint(Point client, std::int32_t magnification) noexcept
{
    return {floorDivide(client.x, magnification), floorDivide(client.y, magnification)};
}

Rect magnifiedRegion(Rect region, Size logical, std::int32_t magnification) noexcept
{
    const Rect visible = intersect(region, {0, 0, logical.width, logical.height});
    if (visible.empty())
    {
        return {};
    }
    return {visible.x * magnification,
            visible.y * magnification,
            visible.width * magnification,
            visible.height * magnification};
}

std::int32_t chooseMagnification(Size logical, Size frame, Size workArea) noexcept
{
    std::int32_t best{1};
    if (logical.width <= 0 || logical.height <= 0)
    {
        return best;
    }
    for (std::int32_t candidate{2}; candidate <= kMaximumMagnification; ++candidate)
    {
        const std::int64_t width{(std::int64_t{logical.width} * candidate) + frame.width};
        const std::int64_t height{(std::int64_t{logical.height} * candidate) + frame.height};
        if (width > workArea.width || height > workArea.height)
        {
            break;
        }
        best = candidate;
    }
    return best;
}

} // namespace lithe::platform::win32
