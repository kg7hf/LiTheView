// SPDX-FileCopyrightText: 2026 Paul R. Decker
// SPDX-License-Identifier: GPL-3.0-only

// A consumer that links LitheView::Core keeps working exception handling of its own: the
// package must not change what the standard library throws. A standard-library switch that
// renames std::exception for every consumer (as _HAS_EXCEPTIONS=0 does on MSVC) makes this
// handler miss the exception the runtime throws.

#include "lithe/lithe.hpp"

#include <cstdio>
#include <exception>
#include <string>

int main()
{
    bool caught = false;
    try
    {
        const int value = std::stoi(std::string{"not a number"});
        std::printf("parsed %d\n", value);
    }
    catch (const std::exception&)
    {
        caught = true;
    }
    if (!caught)
    {
        std::puts("catch (const std::exception&) did not catch what the runtime threw");
        return 1;
    }
    return 0;
}
