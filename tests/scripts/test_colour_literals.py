# SPDX-FileCopyrightText: 2026 Paul R. Decker
# SPDX-License-Identifier: GPL-3.0-only

"""Colours in designer files, generated code and goldens are written with 8 hex digits.

The terminal's public export screens every file for amateur-radio station identifiers
(tools/publishing/check_public_content.py in the terminal repository). Its pattern is a prefix
(AAR, AAD, AFA or AAT), one digit and one to three letters, so it can match a hexadecimal token of
exactly 6 or 7 characters: 720 of the 6-digit colours read as `#RRGGBB` do (for example `#AAD1BC`),
and no 8-digit token and no 16-bit RGB565 literal does. LitheView therefore writes a colour as
0x00RRGGBB or #00RRGGBB (designer files, the generated C++) and checksums as 8 or 16 digits, and this test keeps
it so (docs/HEADLESS_PLATFORM.md, "Colours and checksums").

The identifier pattern below is copied from that checker; if the checker changes, change it here.
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path
from typing import Iterator

REPOSITORY = Path(__file__).resolve().parents[2]

# check_public_content.py IDENTIFIER, with the same flags.
IDENTIFIER = re.compile(r"(?<![A-Z0-9])(?:(?:AAR|AAD|AFA|AAT)[0-9][A-Z]{1,3}|1HF[ \t\r\n]{0,8}AAT)(?![A-Z0-9])", re.IGNORECASE)

# A colour spelled #RRGGBB. (0xRRGGBB is not a risk: the checker's pattern cannot start after the "x".)
SIX_DIGIT_COLOUR = re.compile(r"(?<![0-9A-Za-z])#[0-9A-Fa-f]{6}(?![0-9A-Za-z])")

DESIGNER_SUFFIXES = {".xml", ".json", ".hpp", ".cpp", ".txt"}
FOLDERS = ("tests/designer-fixtures", "tests/headless-goldens", "schema")
# Assets are third-party file formats the designer only copies (an SVG says #ffffff); they are not
# colours the designer or the generator writes, and 6 digits of white do not match the pattern.
SKIPPED_SUFFIXES = {".svg", ".png", ".ppm", ".bmp"}


def text_files(*suffixes: str) -> Iterator[Path]:
    for folder in FOLDERS:
        root = REPOSITORY / folder
        if not root.is_dir():
            continue
        for path in sorted(root.rglob("*")):
            if path.is_file() and path.suffix.lower() not in SKIPPED_SUFFIXES and (not suffixes or path.suffix.lower() in suffixes):
                yield path


class ColourLiteralTests(unittest.TestCase):
    def test_the_patterns_do_what_this_file_says(self) -> None:
        self.assertTrue(IDENTIFIER.search("#AAD1BC"))
        self.assertTrue(IDENTIFIER.search("color=\"#afa9ef\""))
        self.assertIsNone(IDENTIFIER.search("0xafa9ef;"))
        self.assertIsNone(IDENTIFIER.search("0x00AAD1BC"))
        self.assertIsNone(IDENTIFIER.search("aad1bc12"))
        self.assertTrue(SIX_DIGIT_COLOUR.search("color: #1a2B3c;"))
        self.assertIsNone(SIX_DIGIT_COLOUR.search("0x402818"))
        self.assertIsNone(SIX_DIGIT_COLOUR.search("0x00402818"))
        self.assertIsNone(SIX_DIGIT_COLOUR.search("#00402818"))
        self.assertIsNone(SIX_DIGIT_COLOUR.search("0xf800"))
        self.assertIsNone(SIX_DIGIT_COLOUR.search("0x402818ff"))

    def test_there_are_files_to_check(self) -> None:
        names = {path.name for path in text_files()}
        self.assertIn("main.litheview.xml", names)
        self.assertIn("window_form.hpp", names)
        self.assertIn("window_form_rgb565_start.json", names)

    def test_no_designer_file_generated_file_or_golden_spells_a_colour_with_six_digits(self) -> None:
        offenders = []
        for path in text_files(*DESIGNER_SUFFIXES):
            for match in SIX_DIGIT_COLOUR.finditer(path.read_text(encoding="utf-8", errors="replace")):
                offenders.append(f"{path.relative_to(REPOSITORY)}: {match.group(0)}")
        self.assertEqual(offenders, [], "write a colour as 8 hex digits (0x00RRGGBB), never 6")

    def test_nothing_in_those_folders_reads_as_a_station_identifier(self) -> None:
        offenders = []
        for path in text_files():
            data = path.read_bytes()
            for text in (data.decode("latin-1"), data.decode("utf-16-le", errors="ignore")):
                for match in IDENTIFIER.finditer(text):
                    offenders.append(f"{path.relative_to(REPOSITORY)}: {match.group(0)!r}")
        self.assertEqual(offenders, [])

    def test_golden_checksums_are_8_or_16_digits_in_quotes(self) -> None:
        folder = REPOSITORY / "tests" / "headless-goldens"
        goldens = sorted(folder.glob("*.json"))
        self.assertTrue(goldens)
        quoted = re.compile(r'"([0-9a-f]+)"')
        for path in goldens:
            for value in quoted.findall(path.read_text(encoding="utf-8")):
                if value.isdigit() and len(value) <= 5:  # width, height and version are not quoted; a short number is not a checksum
                    continue
                self.assertIn(len(value), (8, 16), f"{path.name}: {value}")


if __name__ == "__main__":
    unittest.main()
