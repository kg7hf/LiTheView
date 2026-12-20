// SPDX-FileCopyrightText: 2026 Paul R. Decker
// SPDX-License-Identifier: GPL-3.0-only

// T1: the terminal faces draw every non-ASCII character the terminal shows with its own
// glyph, never the missing-glyph fallback, and the monospace face has one advance.

#include "lithe/font.hpp"
#include "lithe/painter.hpp"

#include <algorithm>
#include <array>
#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <span>

namespace
{
int failures{};

void check(bool condition, const char* message)
{
    if (!condition)
    {
        std::printf("FAIL: %s\n", message);
        ++failures;
    }
}

bool sameData(std::span<const std::byte> left, std::span<const std::byte> right)
{
    return left.size() == right.size() &&
           (left.empty() || std::equal(left.begin(), left.end(), right.begin()));
}

constexpr std::array<char32_t, 12> kTerminalCharacters{U'\u00a7',
                                                       U'\u00b0',
                                                       U'\u00b7',
                                                       U'\u00b9',
                                                       U'\u00e9',
                                                       U'\u2013',
                                                       U'\u2014',
                                                       U'\u2026',
                                                       U'\u2192',
                                                       U'\u25cf',
                                                       U'\u2699',
                                                       U'\u26a0'};

void verifyFace(const lithe::GeneratedFont& font, std::uint8_t size, const char* name)
{
    const auto& manifest = font.manifest();
    check(manifest.pixelSize == size && manifest.glyphCount == 108U &&
              manifest.coverage == lithe::GlyphCoverage::alpha8,
          name);
    lithe::Glyph question{};
    lithe::Glyph replacement{};
    lithe::Glyph missing{};
    check(font.glyph(U'?', question) && font.glyph(U'\ufffd', replacement) &&
              font.glyph(U'\U0001f642', missing),
          "face has the fallback glyphs");
    for (const char32_t codepoint : kTerminalCharacters)
    {
        lithe::Glyph glyph{};
        check(font.glyph(codepoint, glyph) && glyph.valid() && glyph.data.size() > 0U,
              "terminal character has a drawable glyph");
        check(!sameData(glyph.data, question.data) && !sameData(glyph.data, replacement.data),
              "terminal character is its own glyph, not the missing-glyph fallback");
    }
    // The missing-glyph fallback itself is the '?' glyph, so an unknown character never
    // reads as one of the terminal's own characters.
    check(sameData(missing.data, question.data), "an unknown character falls back to '?'");
}
} // namespace

int main()
{
    using namespace lithe;
    verifyFace(terminalSans11(), 11U, "sans 11 regular manifest");
    verifyFace(terminalSans11Bold(), 11U, "sans 11 bold manifest");
    verifyFace(terminalSans14(), 14U, "sans 14 regular manifest");
    verifyFace(terminalSans14Bold(), 14U, "sans 14 bold manifest");
    verifyFace(terminalSans17(), 17U, "sans 17 regular manifest");
    verifyFace(terminalSans17Bold(), 17U, "sans 17 bold manifest");
    verifyFace(terminalSans20(), 20U, "sans 20 regular manifest");
    verifyFace(terminalSans20Bold(), 20U, "sans 20 bold manifest");
    verifyFace(terminalMono14(), 14U, "mono 14 manifest");

    check(terminalSans11().lineHeight() < terminalSans14().lineHeight() &&
              terminalSans14().lineHeight() < terminalSans17().lineHeight() &&
              terminalSans17().lineHeight() < terminalSans20().lineHeight(),
          "the sizes are distinct and ordered");

    // Monospace: every printable ASCII character advances by the same amount.
    Glyph reference{};
    check(terminalMono14().glyph(U'0', reference), "mono face has digits");
    bool uniform = true;
    for (char32_t codepoint = U' '; codepoint <= U'~'; ++codepoint)
    {
        Glyph glyph{};
        uniform = terminalMono14().glyph(codepoint, glyph) && glyph.advance == reference.advance &&
                  uniform;
    }
    check(uniform, "the monospace face has one advance for ASCII");
    const TextMetrics narrow = Painter::measureText("iiiiiiii", terminalMono14(), 1U);
    const TextMetrics wide = Painter::measureText("WWWWWWWW", terminalMono14(), 1U);
    check(narrow.width == wide.width && narrow.width > 0, "log columns line up in the mono face");
    const TextMetrics sansNarrow = Painter::measureText("iiiiiiii", terminalSans14(), 1U);
    const TextMetrics sansWide = Painter::measureText("WWWWWWWW", terminalSans14(), 1U);
    check(sansNarrow.width < sansWide.width, "the proportional face is not monospace");

    // A string with every terminal character measures as valid text.
    const TextMetrics text = Painter::measureText(
        "\xc2\xa7 \xc2\xb7 \xc2\xb9 \xe2\x80\x93 \xe2\x80\x94 \xe2\x86\x92 "
        "\xe2\x97\x8f \xe2\x9a\xa0 \xe2\x9a\x99 \xe2\x80\xa6 \xc2\xb0 \xc3\xa9",
        terminalSans14(),
        1U);
    check(text.validUtf8 && text.width > 0, "a string of terminal characters measures");

    return failures == 0 ? 0 : 1;
}
