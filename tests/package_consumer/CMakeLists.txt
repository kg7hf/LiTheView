# SPDX-FileCopyrightText: 2026 Paul R. Decker
# SPDX-License-Identifier: GPL-3.0-only

cmake_minimum_required(VERSION 3.25)
project(LitheViewPackageConsumer LANGUAGES CXX)

set(LITHEVIEW_SOURCE "" CACHE PATH "Optional source checkout for subdirectory integration")
if(LITHEVIEW_SOURCE)
    foreach(option IN ITEMS BUILD_RENDERING_FIXTURES BUILD_RENDERING_TESTS BUILD_WIN32
            BUILD_STM32U545_PROBE BUILD_TESTS BUILD_DESIGNER_PREVIEW BUILD_COMPACT_FONT BUILD_GENERATED_FONTS
            BUILD_GENERATED_SANS20 BUILD_GENERATED_SANS28 BUILD_GENERATED_TERMINAL)
        set(LITHEVIEW_${option} OFF CACHE BOOL "Core-only consumer" FORCE)
    endforeach()
    add_subdirectory("${LITHEVIEW_SOURCE}" litheview)
else()
    find_package(LitheView CONFIG REQUIRED)
endif()
if(TARGET LitheView::Demo)
    message(FATAL_ERROR "The public library package must not export an example application")
endif()

add_executable(litheview_package_consumer main.cpp)
target_compile_features(litheview_package_consumer PRIVATE cxx_std_23)
target_link_libraries(litheview_package_consumer PRIVATE
    LitheView::Core)

add_executable(litheview_framebuffer_free_consumer framebuffer_free_main.cpp)
target_link_libraries(litheview_framebuffer_free_consumer PRIVATE LitheView::Core)

enable_testing()
add_test(NAME litheview_package_consumer COMMAND litheview_package_consumer)
add_test(NAME litheview_framebuffer_free_consumer COMMAND litheview_framebuffer_free_consumer)
if(TARGET LitheView::GeneratedFonts)
add_executable(litheview_generated_fonts_consumer generated_fonts_main.cpp)
target_compile_features(litheview_generated_fonts_consumer PRIVATE cxx_std_23)
target_link_libraries(litheview_generated_fonts_consumer PRIVATE
    LitheView::GeneratedFonts)

add_test(NAME litheview_generated_fonts_consumer COMMAND litheview_generated_fonts_consumer)
endif()
if(TARGET LitheView::GeneratedSans20 AND TARGET LitheView::GeneratedSans28)
    add_executable(litheview_font_sizes_consumer ../font_sizes_test.cpp)
    target_compile_features(litheview_font_sizes_consumer PRIVATE cxx_std_23)
    target_link_libraries(litheview_font_sizes_consumer PRIVATE
        LitheView::GeneratedSans20 LitheView::GeneratedSans28)
    add_test(NAME litheview_font_sizes_consumer COMMAND litheview_font_sizes_consumer)
endif()

if(MSVC)
    # The core's public contract disables exceptions. MSVC still compiles a handler under
    # /EHs-c-, so a consumer can check that the package leaves what the standard library throws
    # alone; GCC and Clang reject a try block under -fno-exceptions, so there is nothing to
    # check there.
    add_executable(litheview_exception_catch_consumer exception_catch_main.cpp)
    target_link_libraries(litheview_exception_catch_consumer PRIVATE LitheView::Core)
    add_test(NAME litheview_exception_catch_consumer COMMAND litheview_exception_catch_consumer)
    # A consumer whose handler misses the exception ends in terminate and a debug-runtime dialog;
    # the timeout turns that into a failed test instead of a hung job.
    set_tests_properties(litheview_exception_catch_consumer PROPERTIES TIMEOUT 30)

    # An application's own library, built with default flags and linked after the core, must
    # still catch std::bad_optional_access: the installed core must not bring a no-exceptions
    # standard-library definition into the program.
    add_library(litheview_default_flags_catcher STATIC default_flags_catcher.cpp)
    target_compile_features(litheview_default_flags_catcher PRIVATE cxx_std_17)
    add_executable(litheview_bad_optional_access_consumer bad_optional_access_main.cpp)
    target_link_libraries(litheview_bad_optional_access_consumer PRIVATE
        LitheView::Core litheview_default_flags_catcher)
    add_test(NAME litheview_bad_optional_access_consumer COMMAND litheview_bad_optional_access_consumer)
    set_tests_properties(litheview_bad_optional_access_consumer PROPERTIES TIMEOUT 30)
endif()
add_executable(litheview_owned_font_consumer owned_font_main.cpp)
target_link_libraries(litheview_owned_font_consumer PRIVATE LitheView::Core)
add_test(NAME litheview_owned_font_consumer COMMAND litheview_owned_font_consumer)
