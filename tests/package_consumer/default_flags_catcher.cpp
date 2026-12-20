// SPDX-FileCopyrightText: 2026 Paul R. Decker
// SPDX-License-Identifier: GPL-3.0-only

#include "default_flags_catcher.hpp"

#include <cstdint>
#include <optional>

bool defaultFlagsLibraryCatchesBadOptionalAccess()
{
    const std::optional<std::uint16_t> empty;
    try
    {
        return empty.value() == 0U;
    }
    catch (const std::bad_optional_access&)
    {
        return true;
    }
}
