// SPDX-FileCopyrightText: 2026 Paul R. Decker
// SPDX-License-Identifier: GPL-3.0-only

#pragma once

// Implemented in a static library built with default compiler flags (exceptions on, no
// standard-library switches), the way an application's own libraries are.
bool defaultFlagsLibraryCatchesBadOptionalAccess();
