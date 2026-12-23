# SPDX-FileCopyrightText: 2026 Paul R. Decker
# SPDX-License-Identifier: GPL-3.0-only

# Compile one sample of every implicit narrowing form with the first-party warning set (the
# configure step stops when one is accepted). Host builds only: a cross build cannot link a probe.
if(NOT CMAKE_CROSSCOMPILING)
    include(${CMAKE_CURRENT_LIST_DIR}/narrowing_gate.cmake)
endif()

if(LITHEVIEW_BUILD_RENDERING_TESTS)
    add_executable(litheview_tests
        generated_form_test.cpp
        generated_widget_metadata_test.cpp
        test_main.cpp)
    target_link_libraries(litheview_tests PRIVATE
        litheview_demo_common
        litheview_generated_form_smoke
        litheview_generated_button_form_smoke
        litheview_generated_tab_form_smoke
        litheview_generated_wheel_form_smoke
        litheview_round_demo
        litheview_stm32u545_probe
        litheview_stm32u545_round_probe)
    litheview_configure_first_party_target(litheview_tests)
    litheview_allow_msvc_headers_without_exceptions(litheview_tests)
    target_compile_definitions(litheview_tests PRIVATE
        LITHEVIEW_GENERATED_INCLUDE_SOURCE_XML=1)
    add_test(NAME litheview_tests COMMAND litheview_tests)
endif()
if(TARGET LitheView::GeneratedSans20 AND TARGET LitheView::GeneratedSans28)
    add_executable(litheview_font_sizes_tests font_sizes_test.cpp)
    target_link_libraries(litheview_font_sizes_tests PRIVATE
        LitheView::Core LitheView::GeneratedSans20 LitheView::GeneratedSans28)
    litheview_configure_first_party_target(litheview_font_sizes_tests)
    add_test(NAME litheview_font_sizes_tests COMMAND litheview_font_sizes_tests)
endif()
if(TARGET LitheView::GeneratedTerminal)
    add_executable(litheview_terminal_fonts_tests terminal_fonts_test.cpp)
    target_link_libraries(litheview_terminal_fonts_tests PRIVATE
        LitheView::Core LitheView::GeneratedTerminal)
    litheview_configure_first_party_target(litheview_terminal_fonts_tests)
    add_test(NAME litheview_terminal_fonts_tests COMMAND litheview_terminal_fonts_tests)
endif()
if(TARGET LitheView::PlatformWin32)
    add_executable(litheview_platform_win32_tests platform_win32_test.cpp)
    target_link_libraries(litheview_platform_win32_tests PRIVATE LitheView::PlatformWin32)
    litheview_configure_first_party_target(litheview_platform_win32_tests)
    add_test(NAME litheview_platform_win32_tests COMMAND litheview_platform_win32_tests)
endif()
add_executable(litheview_control_objects_tests control_objects_test.cpp)
target_link_libraries(litheview_control_objects_tests PRIVATE LitheView::Core LitheView::CompactFont)
litheview_configure_first_party_target(litheview_control_objects_tests)
add_test(NAME litheview_control_objects_tests COMMAND litheview_control_objects_tests)
add_executable(litheview_n2_core_widgets_tests n2_core_widgets_test.cpp)
target_link_libraries(litheview_n2_core_widgets_tests PRIVATE LitheView::Core LitheView::CompactFont)
litheview_configure_first_party_target(litheview_n2_core_widgets_tests)
add_test(NAME litheview_n2_core_widgets_tests COMMAND litheview_n2_core_widgets_tests)
add_executable(litheview_n4_input_tests n4_input_test.cpp)
target_link_libraries(litheview_n4_input_tests PRIVATE LitheView::Core LitheView::CompactFont)
litheview_configure_first_party_target(litheview_n4_input_tests)
add_test(NAME litheview_n4_input_tests COMMAND litheview_n4_input_tests)
add_executable(litheview_control_events_tests control_events_test.cpp)
target_link_libraries(litheview_control_events_tests PRIVATE LitheView::Core LitheView::CompactFont)
litheview_configure_first_party_target(litheview_control_events_tests)
add_test(NAME litheview_control_events_tests COMMAND litheview_control_events_tests)
add_executable(litheview_drop_down_tests drop_down_test.cpp)
target_link_libraries(litheview_drop_down_tests PRIVATE LitheView::Core LitheView::CompactFont)
litheview_configure_first_party_target(litheview_drop_down_tests)
add_test(NAME litheview_drop_down_tests COMMAND litheview_drop_down_tests)
add_executable(litheview_list_view_tests list_view_test.cpp)
target_link_libraries(litheview_list_view_tests PRIVATE LitheView::Core LitheView::CompactFont)
litheview_configure_first_party_target(litheview_list_view_tests)
add_test(NAME litheview_list_view_tests COMMAND litheview_list_view_tests)
add_executable(litheview_transparent_sibling_tests transparent_sibling_test.cpp)
target_link_libraries(litheview_transparent_sibling_tests PRIVATE LitheView::Core LitheView::CompactFont)
litheview_configure_first_party_target(litheview_transparent_sibling_tests)
add_test(NAME litheview_transparent_sibling_tests COMMAND litheview_transparent_sibling_tests)
add_executable(litheview_telemetry_views_tests telemetry_views_test.cpp)
target_link_libraries(litheview_telemetry_views_tests PRIVATE LitheView::Core LitheView::CompactFont)
litheview_configure_first_party_target(litheview_telemetry_views_tests)
add_test(NAME litheview_telemetry_views_tests COMMAND litheview_telemetry_views_tests)
add_executable(litheview_text_events_tests text_events_test.cpp)
target_link_libraries(litheview_text_events_tests PRIVATE LitheView::Core LitheView::CompactFont)
litheview_configure_first_party_target(litheview_text_events_tests)
add_test(NAME litheview_text_events_tests COMMAND litheview_text_events_tests)
add_executable(litheview_text_setpoint_tests text_setpoint_test.cpp)
target_link_libraries(litheview_text_setpoint_tests PRIVATE LitheView::Core LitheView::CompactFont)
litheview_configure_first_party_target(litheview_text_setpoint_tests)
add_test(NAME litheview_text_setpoint_tests COMMAND litheview_text_setpoint_tests)
add_executable(litheview_view_spec_parent_tests view_spec_parent_test.cpp)
target_link_libraries(litheview_view_spec_parent_tests PRIVATE LitheView::Core LitheView::CompactFont)
litheview_configure_first_party_target(litheview_view_spec_parent_tests)
add_test(NAME litheview_view_spec_parent_tests COMMAND litheview_view_spec_parent_tests)
add_executable(litheview_framebuffer_free_tests framebuffer_free_test.cpp)
target_link_libraries(litheview_framebuffer_free_tests PRIVATE LitheView::Core LitheView::CompactFont)
litheview_configure_first_party_target(litheview_framebuffer_free_tests)
litheview_allow_msvc_headers_without_exceptions(litheview_framebuffer_free_tests)
add_test(NAME litheview_framebuffer_free_tests COMMAND litheview_framebuffer_free_tests)
add_executable(litheview_storage_layout_tests storage_layout_test.cpp)
target_link_libraries(litheview_storage_layout_tests PRIVATE LitheView::Core LitheView::CompactFont)
litheview_configure_first_party_target(litheview_storage_layout_tests)
add_test(NAME litheview_storage_layout_tests COMMAND litheview_storage_layout_tests)
add_executable(litheview_r2_render_tests r2_render_test.cpp)
target_link_libraries(litheview_r2_render_tests PRIVATE LitheView::Core LitheView::CompactFont)
litheview_configure_first_party_target(litheview_r2_render_tests)
litheview_allow_msvc_headers_without_exceptions(litheview_r2_render_tests)
add_test(NAME litheview_r2_render_tests COMMAND litheview_r2_render_tests)
add_executable(litheview_native_cell_tests native_cell_render_test.cpp)
target_link_libraries(litheview_native_cell_tests PRIVATE LitheView::Core LitheView::CompactFont)
litheview_configure_first_party_target(litheview_native_cell_tests)
litheview_allow_msvc_headers_without_exceptions(litheview_native_cell_tests)
add_test(NAME litheview_native_cell_tests COMMAND litheview_native_cell_tests)
add_executable(litheview_native_preview_tests native_preview_test.cpp)
target_link_libraries(litheview_native_preview_tests PRIVATE LitheView::Core LitheView::CompactFont)
target_include_directories(litheview_native_preview_tests PRIVATE ${PROJECT_SOURCE_DIR}/tests/rendering/common)
litheview_configure_first_party_target(litheview_native_preview_tests)
litheview_allow_msvc_headers_without_exceptions(litheview_native_preview_tests)
add_test(NAME litheview_native_preview_tests COMMAND litheview_native_preview_tests)
add_executable(litheview_display_definition_tests display_definition_test.cpp)
target_link_libraries(litheview_display_definition_tests PRIVATE LitheView::Core LitheView::CompactFont)
litheview_configure_first_party_target(litheview_display_definition_tests)
add_test(NAME litheview_display_definition_tests COMMAND litheview_display_definition_tests)
add_executable(litheview_surface_input_tests surface_input_test.cpp)
target_link_libraries(litheview_surface_input_tests PRIVATE LitheView::Core LitheView::CompactFont)
litheview_configure_first_party_target(litheview_surface_input_tests)
add_test(NAME litheview_surface_input_tests COMMAND litheview_surface_input_tests)
add_executable(litheview_surface_layout_adapter_tests surface_layout_adapter_test.cpp)
target_link_libraries(litheview_surface_layout_adapter_tests PRIVATE LitheView::Core LitheView::CompactFont)
litheview_configure_first_party_target(litheview_surface_layout_adapter_tests)
add_test(NAME litheview_surface_layout_adapter_tests COMMAND litheview_surface_layout_adapter_tests)
add_executable(litheview_surface_layout_tests surface_layout_test.cpp)
target_include_directories(litheview_surface_layout_tests PRIVATE ${PROJECT_SOURCE_DIR}/include)
target_compile_features(litheview_surface_layout_tests PRIVATE cxx_std_23)
litheview_configure_first_party_target(litheview_surface_layout_tests)
add_test(NAME litheview_surface_layout_tests COMMAND litheview_surface_layout_tests)
if(LITHEVIEW_BUILD_RENDERING_TESTS)
    add_executable(litheview_round_surface_tests round_surface_test.cpp)
    target_link_libraries(litheview_round_surface_tests PRIVATE litheview_round_demo)
    litheview_configure_first_party_target(litheview_round_surface_tests)
    add_test(NAME litheview_round_surface_tests COMMAND litheview_round_surface_tests)
endif()
add_executable(litheview_first_page_robustness_tests first_page_robustness_test.cpp)
target_link_libraries(litheview_first_page_robustness_tests PRIVATE LitheView::Core LitheView::CompactFont)
litheview_configure_first_party_target(litheview_first_page_robustness_tests)
litheview_allow_msvc_headers_without_exceptions(litheview_first_page_robustness_tests)
add_test(NAME litheview_first_page_robustness_tests COMMAND litheview_first_page_robustness_tests)
# The headless platform (docs/HEADLESS_PLATFORM.md): its own behavior, then a generated 640x480 form
# rendered headless and compared with the checksum goldens in tests/headless-goldens.
add_executable(litheview_headless_platform_tests headless_platform_test.cpp)
target_link_libraries(litheview_headless_platform_tests PRIVATE LitheView::PlatformHeadless)
litheview_configure_first_party_target(litheview_headless_platform_tests)
litheview_allow_msvc_headers_without_exceptions(litheview_headless_platform_tests)
add_test(NAME litheview_headless_platform_tests COMMAND litheview_headless_platform_tests)
add_executable(litheview_headless_form_tests headless_form_test.cpp
    ${PROJECT_SOURCE_DIR}/tests/designer-fixtures/headless-640x480-smoke/generated/window_form.cpp)
target_link_libraries(litheview_headless_form_tests PRIVATE LitheView::PlatformHeadless LitheView::CompactFont)
target_include_directories(litheview_headless_form_tests PRIVATE
    ${PROJECT_SOURCE_DIR}/tests/designer-fixtures/headless-640x480-smoke/generated)
litheview_configure_first_party_target(litheview_headless_form_tests)
litheview_allow_msvc_headers_without_exceptions(litheview_headless_form_tests)
add_test(NAME litheview_headless_form_tests
    COMMAND litheview_headless_form_tests
        ${PROJECT_SOURCE_DIR}/tests/headless-goldens
        ${CMAKE_CURRENT_BINARY_DIR}/headless-failures)
if(TARGET LitheView::GeneratedTerminal)
    # N4 slice 1 widgets (grid, caret, label wrap, refused press) as checksum goldens at 480x272.
    add_executable(litheview_n4_widgets_golden_tests n4_widgets_golden_test.cpp)
    target_link_libraries(litheview_n4_widgets_golden_tests PRIVATE
        LitheView::PlatformHeadless LitheView::GeneratedTerminal)
    litheview_configure_first_party_target(litheview_n4_widgets_golden_tests)
    litheview_allow_msvc_headers_without_exceptions(litheview_n4_widgets_golden_tests)
    add_test(NAME litheview_n4_widgets_golden_tests
        COMMAND litheview_n4_widgets_golden_tests
            ${PROJECT_SOURCE_DIR}/tests/headless-goldens
            ${CMAKE_CURRENT_BINARY_DIR}/n4-failures)
endif()
# Golden frames: the render program writes each frame, tools/golden_frames.py compares it pixel for
# pixel with the reference image in tests/golden-frames (docs/GOLDEN_FRAMES.md).
add_executable(litheview_golden_frames_render golden_frames_test.cpp
    ${PROJECT_SOURCE_DIR}/tests/designer-fixtures/document-compiler-smoke/generated/main_form.cpp)
target_link_libraries(litheview_golden_frames_render PRIVATE LitheView::Core LitheView::CompactFont)
target_include_directories(litheview_golden_frames_render PRIVATE
    ${PROJECT_SOURCE_DIR}/tests/designer-fixtures/document-compiler-smoke/generated)
litheview_configure_first_party_target(litheview_golden_frames_render)
litheview_allow_msvc_headers_without_exceptions(litheview_golden_frames_render)
if(Python3_Interpreter_FOUND)
    add_test(NAME litheview_golden_frames
        COMMAND ${Python3_EXECUTABLE} ${PROJECT_SOURCE_DIR}/tools/golden_frames.py
            --render $<TARGET_FILE:litheview_golden_frames_render>
            --reference ${PROJECT_SOURCE_DIR}/tests/golden-frames
            --work ${CMAKE_CURRENT_BINARY_DIR}/golden-frames)
    add_test(NAME litheview_golden_frames_self_tests
        COMMAND ${Python3_EXECUTABLE} -m unittest discover -s ${PROJECT_SOURCE_DIR}/tests/scripts
            -p test_golden_frames.py)
endif()
if(Python3_Interpreter_FOUND)
    add_test(NAME litheview_cast_audit
        COMMAND ${Python3_EXECUTABLE} ${PROJECT_SOURCE_DIR}/tools/check_casts.py
            --root ${PROJECT_SOURCE_DIR})
    add_test(NAME litheview_cast_audit_self_tests
        COMMAND ${Python3_EXECUTABLE} -m unittest discover -s ${PROJECT_SOURCE_DIR}/tests/scripts
            -p test_check_casts.py)
endif()
