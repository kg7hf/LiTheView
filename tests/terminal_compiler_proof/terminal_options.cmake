# SPDX-FileCopyrightText: 2026 Paul R. Decker
# SPDX-License-Identifier: GPL-3.0-only

# The terminal's own compiler setup, reproduced here so LitheView is compiled and linked the way
# the terminal will compile and link it. This file copies the options; it does not define them.
# Where each part comes from (kg7hf/modem-terminal-full main bcf0faa, kg7hf/modem-core-full main
# fd05553):
#
#   modem-terminal-full  CMakeLists.txt                 C++23, no extensions; the terminal's own warning
#                                                       set (modem_project_options)
#   modem-terminal-full  cmake/TerminalToolchain.cmake  the two compiler pins, the MSVC runtime, the
#                                                       removal of /EHsc, the 64-bit requirement
#   modem-core-full      CMakeLists.txt                 Modem::RuntimeOptions, the exception and RTTI
#                                                       switches every terminal target inherits
#   modem-terminal-full  tests/cmake/TerminalTesting.cmake  checked: it holds no compiler option
#                                                       (Catch2 only), so nothing is copied from it
#
# When the terminal changes one of those files, change this one in the same step. The terminal's
# modem_project_options stops at -Wall -Wextra -Wpedantic -Werror -Wdouble-promotion: it does not
# carry the core's -Wconversion, so this file does not either.

set(CMAKE_CXX_STANDARD 23)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)

# cmake/TerminalToolchain.cmake: one compiler per delivered package.
if(WIN32)
    if(NOT CMAKE_CXX_COMPILER_ID STREQUAL "MSVC" OR
       NOT CMAKE_CXX_COMPILER_VERSION VERSION_EQUAL "19.44.35215.0")
        message(FATAL_ERROR "The terminal requires MSVC 19.44.35215 on Windows; this is "
            "${CMAKE_CXX_COMPILER_ID} ${CMAKE_CXX_COMPILER_VERSION}.")
    endif()
    # The terminal's development workspace picks the debug runtime for Debug; a delivered package
    # uses MultiThreadedDLL. The proof builds Debug and Release against a LitheView package built
    # in the same configuration, so it takes the workspace form, which is the same for Release.
    set(CMAKE_MSVC_RUNTIME_LIBRARY "MultiThreaded$<$<CONFIG:Debug>:Debug>DLL")
    # The core runtime options disable exceptions; /EHsc would turn them back on.
    string(REGEX REPLACE "(^| )/EHsc( |$)" " " CMAKE_CXX_FLAGS "${CMAKE_CXX_FLAGS}")
elseif(CMAKE_SYSTEM_NAME STREQUAL "Linux")
    if(NOT CMAKE_CXX_COMPILER_ID STREQUAL "GNU" OR
       NOT CMAKE_CXX_COMPILER_VERSION VERSION_EQUAL "14.2.0")
        message(FATAL_ERROR "The terminal requires GCC 14.2.0 on Linux; this is "
            "${CMAKE_CXX_COMPILER_ID} ${CMAKE_CXX_COMPILER_VERSION}.")
    endif()
endif()
if(NOT CMAKE_SIZEOF_VOID_P EQUAL 8)
    message(FATAL_ERROR "The terminal packages use a 64-bit host.")
endif()

# modem-core-full Modem::RuntimeOptions, then the terminal's modem_project_options.
add_library(terminal_proof_options INTERFACE)
target_compile_features(terminal_proof_options INTERFACE cxx_std_23)
if(MSVC)
    target_compile_options(terminal_proof_options INTERFACE
        $<$<COMPILE_LANGUAGE:CXX>:/GR->
        $<$<COMPILE_LANGUAGE:CXX>:/EHs->
        $<$<COMPILE_LANGUAGE:CXX>:/EHc->
        /W4 /WX /permissive-)
    target_compile_definitions(terminal_proof_options INTERFACE
        $<$<COMPILE_LANGUAGE:CXX>:_HAS_EXCEPTIONS=0>)
else()
    target_compile_options(terminal_proof_options INTERFACE
        $<$<COMPILE_LANGUAGE:CXX>:-fno-exceptions>
        $<$<COMPILE_LANGUAGE:CXX>:-fno-rtti>
        -Wall -Wextra -Wpedantic -Werror -Wdouble-promotion -Wno-error=double-promotion)
endif()
