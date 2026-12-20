# SPDX-FileCopyrightText: 2026 Paul R. Decker
# SPDX-License-Identifier: GPL-3.0-only

# Compiler proof for the terminal: one small program that includes LitheView and one form the
# designer generated, compiled and linked under the terminal's own compiler options. It consumes
# an installed LitheView package, as the terminal will (find_package, DESTINATION_FORMAT=ALL).
cmake_minimum_required(VERSION 3.25)
project(LitheViewTerminalCompilerProof LANGUAGES CXX)

include(terminal_options.cmake)

find_package(LitheView CONFIG REQUIRED)

# The generated form is the designer's committed output for tests/designer-fixtures/
# document-compiler-smoke; the designer tests keep it equal to what the designer generates.
set(PROOF_FORM_DIR "${CMAKE_CURRENT_LIST_DIR}/../designer-fixtures/document-compiler-smoke/generated")

add_executable(litheview_terminal_compiler_proof
    main.cpp
    "${PROOF_FORM_DIR}/main_form.cpp")
target_include_directories(litheview_terminal_compiler_proof PRIVATE "${PROOF_FORM_DIR}")
target_link_libraries(litheview_terminal_compiler_proof PRIVATE
    terminal_proof_options LitheView::Core LitheView::CompactFont)
# An imported target's include directories are treated as system headers by default, and the compiler
# then reports no warning from them. The terminal's warnings must reach LitheView's headers.
set_target_properties(litheview_terminal_compiler_proof PROPERTIES NO_SYSTEM_FROM_IMPORTED ON)

# The headless platform and a generated 640x480 form (docs/HEADLESS_PLATFORM.md): the same options,
# the installed LitheView::PlatformHeadless, and a run that compares the rendered frame with a stored
# checksum golden. The form is the designer's committed output for tests/designer-fixtures/
# headless-640x480-smoke.
set(PROOF_WINDOW_DIR "${CMAKE_CURRENT_LIST_DIR}/../designer-fixtures/headless-640x480-smoke/generated")
# The golden's text is in headless_golden.hpp, so no file is opened at run time; a script test keeps
# the two equal.

add_executable(litheview_terminal_headless_proof
    headless_main.cpp
    "${PROOF_WINDOW_DIR}/window_form.cpp")
target_include_directories(litheview_terminal_headless_proof PRIVATE "${PROOF_WINDOW_DIR}")
target_link_libraries(litheview_terminal_headless_proof PRIVATE
    terminal_proof_options LitheView::PlatformHeadless LitheView::CompactFont)
set_target_properties(litheview_terminal_headless_proof PROPERTIES NO_SYSTEM_FROM_IMPORTED ON)

enable_testing()
add_test(NAME litheview_terminal_compiler_proof COMMAND litheview_terminal_compiler_proof)
add_test(NAME litheview_terminal_headless_proof COMMAND litheview_terminal_headless_proof)
