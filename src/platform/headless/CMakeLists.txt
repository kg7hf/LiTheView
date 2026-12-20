# SPDX-FileCopyrightText: 2026 Paul R. Decker
# SPDX-License-Identifier: GPL-3.0-only

# The headless platform (docs/HEADLESS_PLATFORM.md): a Display over caller storage, a scripted
# session. The golden-frame code is header-only (include/lithe/platform/golden.hpp) and holds the
# standard containers, so this library has none: it is built under the core's /EHs-c- and -fno-exceptions.
# Host builds only: it is meant for tests and tools, never for a board.
add_library(litheview_platform_headless STATIC
    headless.cpp
)
add_library(LitheView::PlatformHeadless ALIAS litheview_platform_headless)
set_target_properties(litheview_platform_headless PROPERTIES EXPORT_NAME PlatformHeadless)
target_link_libraries(litheview_platform_headless PUBLIC litheview_core)
litheview_configure_first_party_target(litheview_platform_headless)

install(TARGETS litheview_platform_headless
    EXPORT LitheViewTargets
    ARCHIVE DESTINATION ${CMAKE_INSTALL_LIBDIR}
    LIBRARY DESTINATION ${CMAKE_INSTALL_LIBDIR}
    RUNTIME DESTINATION ${CMAKE_INSTALL_BINDIR}
    INCLUDES DESTINATION ${CMAKE_INSTALL_INCLUDEDIR}
)
