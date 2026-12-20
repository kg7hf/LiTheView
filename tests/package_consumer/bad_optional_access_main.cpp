// SPDX-FileCopyrightText: 2026 Paul R. Decker
// SPDX-License-Identifier: GPL-3.0-only

// An application links LitheView::Core and its own libraries. Its own library, built with
// default flags and linked after the core, must still catch std::bad_optional_access: nothing
// in the installed core may bring a standard-library definition that cannot throw into the
// program. The executable also calls into the core so that the core's objects are linked.

#include "default_flags_catcher.hpp"

#include <array>
#include <cstdint>
#include <cstdio>
#include <lithe/lithe.hpp>
#include <span>

int main()
{
    std::array<lithe::ViewSpec, 2U> specs{};
    specs[0].kind = lithe::ViewKind::panel;
    specs[0].frame = {0, 0, 32, 32};
    specs[1].kind = lithe::ViewKind::button;
    specs[1].parent = std::uint16_t{0U};
    specs[1].id = 1;
    specs[1].frame = {4, 4, 16, 8};
    std::array<char, 2048U> xml{};
    const lithe::XmlWriteResult written = lithe::XmlLayoutWriter::write(specs, xml);
    if (!written.ok())
    {
        std::puts("the core's XML writer failed");
        return 1;
    }
    if (!defaultFlagsLibraryCatchesBadOptionalAccess())
    {
        std::puts("a default-flags library did not catch std::bad_optional_access");
        return 1;
    }
    return 0;
}
