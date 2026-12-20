// SPDX-FileCopyrightText: 2026 Paul R. Decker
// SPDX-License-Identifier: GPL-3.0-only

// ViewSpec::parent is a std::optional<std::uint16_t>, so code that takes or writes a parent
// keeps every form that type has. A value is written as a 16-bit value where it is written
// (std::uint16_t{0U}): assigning an unsigned int to the optional makes MSVC report C4244 from
// inside <optional>. These checks pin the type and build the static layout that
// docs/XML_LAYOUT.md shows.

#include "lithe/lithe.hpp"

#include <array>
#include <cstdint>
#include <cstdio>
#include <optional>
#include <type_traits>

namespace
{

static_assert(std::is_same_v<decltype(lithe::ViewSpec::parent), std::optional<std::uint16_t>>);

// The static layout docs/XML_LAYOUT.md shows, as written there.
constexpr auto documentedViews = []
{
    std::array<lithe::ViewSpec, 2> result{};
    result[0].kind = lithe::ViewKind::panel;
    result[0].id = 1;
    result[0].frame = {0, 0, 320, 240};
    result[1].kind = lithe::ViewKind::button;
    result[1].parent = std::uint16_t{0U};
    result[1].id = 101;
    result[1].frame = {8, 8, 304, 36};
    result[1].text = "OPEN";
    return result;
}();

static_assert(!documentedViews[0].parent.has_value());
static_assert(documentedViews[1].parent.has_value() && documentedViews[1].parent.value() == 0U);

} // namespace

int main()
{
    // The checks are static_asserts; running the program only proves it links.
    std::puts("ViewSpec parent is std::optional<std::uint16_t>");
    return 0;
}
