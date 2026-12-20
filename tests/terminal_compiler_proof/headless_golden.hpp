// SPDX-FileCopyrightText: 2026 Paul R. Decker
// SPDX-License-Identifier: GPL-3.0-only

// The text of tests/headless-goldens/window_form_rgb565_start.json, so the proof opens no file at
// run time. `TerminalCompilerProofTests` in tests/scripts/test_ci_tools.py fails when the two
// differ; copy the golden between the markers when it changes on purpose.

#pragma once

#include <string_view>

namespace proof
{

// BEGIN GOLDEN
inline constexpr std::string_view kGoldenText{R"GOLDEN({
  "schema": "lithe-golden-frame",
  "version": 1,
  "name": "window_form_rgb565_start",
  "pixelFormat": "rgb565",
  "width": 640,
  "height": 480,
  "bandRows": 16,
  "crc32": "a71bc0c5",
  "fnv1a64": "1bd234eac876a4de",
  "bands": [
    "0838608f",
    "b05697e0",
    "be05063d",
    "4d830197",
    "14df5b4c",
    "3a11215a",
    "be05063d",
    "be05063d",
    "be05063d",
    "be05063d",
    "be05063d",
    "be05063d",
    "be05063d",
    "be05063d",
    "be05063d",
    "be05063d",
    "be05063d",
    "be05063d",
    "be05063d",
    "be05063d",
    "be05063d",
    "be05063d",
    "be05063d",
    "be05063d",
    "be05063d",
    "be05063d",
    "be05063d",
    "be05063d",
    "286cf419",
    "2429e643"
  ]
}
)GOLDEN"};
// END GOLDEN

} // namespace proof
