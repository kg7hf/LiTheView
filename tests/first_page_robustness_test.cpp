// SPDX-FileCopyrightText: 2026 Paul R. Decker
// SPDX-License-Identifier: GPL-3.0-only

// Regression tests for the findings of docs/TERMINAL_FIRST_PAGE_REVIEW.md that this change fixes:
// a font that returns a glyph its data cannot back, widgets whose frame lies at the end of the
// integer range, and the sink contract of the tiled renderer. Under the memory-errors job the first
// two groups fail loudly, as a heap-buffer-overflow and as signed-integer-overflow reports, when
// the fix is removed.

#include "lithe/application.hpp"
#include "lithe/controller.hpp"
#include "lithe/list_view.hpp"
#include "lithe/tiled_renderer.hpp"
#include "lithe/widgets.hpp"

#include <algorithm>
#include <array>
#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <limits>
#include <span>
#include <string>
#include <vector>

namespace
{

int gFailures{0};

void expect(bool condition, const char* message)
{
    if (!condition)
    {
        std::printf("FAIL: %s\n", message);
        ++gFailures;
    }
}

constexpr std::int32_t kSide{32};
constexpr std::size_t kPixelCount{1024U};
constexpr std::int32_t kMaximum{std::numeric_limits<std::int32_t>::max()};
constexpr std::int32_t kMinimum{std::numeric_limits<std::int32_t>::min()};

class SmallDisplay final : public lithe::Display
{
public:
    lithe::Surface surface() noexcept override
    {
        return lithe::Surface{lithe::PixelSurface<lithe::PixelFormat::rgb565>{
            std::span{mPixels}, kSide, kSide, kSide}};
    }
    void present([[maybe_unused]] std::span<const lithe::Rect> regions) noexcept override
    {
        ++mPresented;
    }
    bool untouched() const noexcept
    {
        return std::ranges::all_of(mPixels,
                                   [](std::uint16_t pixel)
                                   {
                                       return pixel == 0U;
                                   });
    }
    std::size_t presented() const noexcept
    {
        return mPresented;
    }

private:
    std::array<std::uint16_t, kPixelCount> mPixels{};
    std::size_t mPresented{0U};
};

// A font whose glyphs come from a heap vector, so a read past the data is reported by
// AddressSanitizer.
class OpenFont final : public lithe::Font
{
public:
    OpenFont(lithe::GlyphCoverage coverage,
             std::uint8_t width,
             std::uint8_t advance,
             std::size_t dataBytes) noexcept
        : mCoverage(coverage), mWidth(width), mAdvance(advance), mData(dataBytes, std::byte{0xffU})
    {
    }
    bool glyph(char32_t, lithe::Glyph& result) const noexcept override
    {
        result.data = std::span<const std::byte>{mData};
        result.width = mWidth;
        result.height = 7U;
        result.advance = mAdvance;
        result.coverage = mCoverage;
        return true;
    }
    std::uint8_t lineHeight() const noexcept override
    {
        return 8U;
    }

private:
    lithe::GlyphCoverage mCoverage;
    std::uint8_t mWidth;
    std::uint8_t mAdvance;
    std::vector<std::byte> mData;
};

template <typename View> void renderOnce(View& view, SmallDisplay& display)
{
    lithe::DamageTracker damage{};
    lithe::Surface surface = display.surface();
    lithe::Painter painter{surface, damage};
    view.render(painter, {}, true);
}

void testUnbackedGlyphsAreNotRead()
{
    struct Case
    {
        const char* name;
        lithe::GlyphCoverage coverage;
        std::uint8_t width;
        std::uint8_t advance;
        std::size_t dataBytes;
    };
    const std::array<Case, 5> cases{{
        {"alpha8 rows longer than the data", lithe::GlyphCoverage::alpha8, 5U, 6U, 2U},
        {"alpha1 rows longer than the data", lithe::GlyphCoverage::alpha1, 16U, 18U, 3U},
        {"row mask wider than eight pixels", lithe::GlyphCoverage::rowMask, 16U, 18U, 7U},
        {"row mask without its seven rows", lithe::GlyphCoverage::rowMask, 5U, 6U, 2U},
        {"zero advance", lithe::GlyphCoverage::rowMask, 5U, 0U, 7U},
    }};
    for (const Case& item : cases)
    {
        OpenFont font{item.coverage, item.width, item.advance, item.dataBytes};
        SmallDisplay display{};
        lithe::LabelView label{{0, 0, kSide, 16}, font, "AB", {}};
        renderOnce(label, display);
        const lithe::TextMetrics metrics = lithe::Painter::measureText("AB", font, 1U);
        expect(display.untouched(), item.name);
        expect(metrics.width == 0, "an unusable glyph measures as missing");
    }
}

void testFramesAtTheEndOfTheRangeDrawNothingAndDoNotOverflow()
{
    const std::array<std::int32_t, 4> origins{kMaximum - 2, kMaximum, kMinimum, kMinimum + 2};
    for (const std::int32_t origin : origins)
    {
        const std::array<lithe::Rect, 4> frames{{
            {origin, 0, 2, 120},
            {0, origin, 120, 2},
            {origin, origin, 2, 2},
            {origin, 0, kMaximum, 120},
        }};
        for (const lithe::Rect frame : frames)
        {
            SmallDisplay display{};
            lithe::LabelView label{frame, lithe::font5x7(), "A", {}};
            lithe::ButtonView button{frame, lithe::font5x7(), "A"};
            std::array<char, 8> text{};
            lithe::TextFieldView field{frame, lithe::font5x7(), text, 7U, "P"};
            lithe::ProgressView progress{frame, 50};
            lithe::ListView list{frame, lithe::font5x7(), "A|B|C|D|E|F"};
            renderOnce(label, display);
            renderOnce(button, display);
            renderOnce(field, display);
            renderOnce(progress, display);
            renderOnce(list, display);
            // The views lie outside the 32 by 32 surface, so nothing is drawn. A view that
            // reaches into it would be a different test.
            if (frame.x < kSide && frame.right() > 0 && frame.y < kSide && frame.bottom() > 0)
            {
                continue;
            }
            expect(display.untouched(), "a frame outside the surface draws nothing");
        }
    }
}

// A view that only counts how often its drawing code runs.
class CountingView final : public lithe::View
{
public:
    explicit CountingView(lithe::Rect frame) noexcept : View(frame)
    {
    }

    int drawn{0};

protected:
    void drawSelf([[maybe_unused]] lithe::Painter& painter,
                  [[maybe_unused]] lithe::Rect absoluteFrame) noexcept override
    {
        ++drawn;
    }
};

// A view whose clipped area is empty cannot change a pixel, so its drawing code must not run: the
// widgets do plain integer arithmetic on their frames, and this keeps a frame outside the surface
// away from it. This fails in a plain build; the overflow test above fails only under UBSan.
void testDrawingCodeDoesNotRunOnAnEmptyClip()
{
    struct Case
    {
        const char* name;
        lithe::Rect frame;
        int expected;
    };
    const std::array<Case, 7> cases{{
        {"inside the surface", {0, 0, 10, 10}, 1},
        {"partly inside the surface", {kSide - 3, 4, 10, 10}, 1},
        {"right of the surface", {kSide, 0, 10, 10}, 0},
        {"below the surface", {0, kSide, 10, 10}, 0},
        {"far outside the surface", {kMaximum - 2, kMaximum - 2, 2, 2}, 0},
        {"left of the surface", {-10, 0, 10, 10}, 0},
        {"without an area", {4, 4, 0, 0}, 0},
    }};
    for (const Case& item : cases)
    {
        SmallDisplay display{};
        CountingView view{item.frame};
        renderOnce(view, display);
        expect(view.drawn == item.expected, item.name);
    }

    SmallDisplay display{};
    CountingView parent{{kSide + 5, 0, 20, 20}};
    CountingView child{{0, 0, 10, 10}};
    expect(parent.addSubview(child), "the child is added");
    renderOnce(parent, display);
    expect(parent.drawn == 0 && child.drawn == 0,
           "a child of a view outside the surface is not drawn");
}

// A sink that fails on the first tile; endFrame(false) answers as told.
class FailingSink final : public lithe::TileSink
{
public:
    explicit FailingSink(bool closesAbandonedFrame) noexcept : mCloses(closesAbandonedFrame)
    {
    }
    bool beginFrame(lithe::Size, lithe::PixelFormat) noexcept override
    {
        return true;
    }
    bool writeTile(lithe::Rect, lithe::PixelBufferView) noexcept override
    {
        return false;
    }
    bool endFrame(bool complete) noexcept override
    {
        ++mEnds;
        mLastComplete = complete;
        return mCloses;
    }
    int ends() const noexcept
    {
        return mEnds;
    }
    bool lastComplete() const noexcept
    {
        return mLastComplete;
    }

private:
    bool mCloses;
    int mEnds{0};
    bool mLastComplete{true};
};

void testTiledRenderer()
{
    lithe::ProgressView progress{{0, 0, kSide, kSide}, 50};
    lithe::ViewController controller{progress};
    SmallDisplay display{};
    lithe::Application application{display};
    expect(application.push(controller) && application.render(), "scene renders");
    expect(display.presented() == 1U, "the first frame is presented");
    progress.invalidate();

    std::array<std::uint16_t, 16 * 16> tile{};
    const lithe::Surface workspace{
        lithe::PixelSurface<lithe::PixelFormat::rgb565>{std::span{tile}, 16, 16, 16}};

    FailingSink closes{true};
    lithe::TileRenderResult result =
        lithe::TiledRenderer::render(application, {kSide, kSide}, workspace, closes);
    expect(result.error == lithe::TileRenderError::sinkWriteFailed,
           "a sink that closes the abandoned frame gets the real failure reported");
    expect(closes.ends() == 1 && !closes.lastComplete(), "the abandoned frame is ended once");

    FailingSink refuses{false};
    result = lithe::TiledRenderer::render(application, {kSide, kSide}, workspace, refuses);
    expect(result.error == lithe::TileRenderError::sinkEndFailed,
           "a sink that refuses endFrame(false) turns the failure into sinkEndFailed");

    // The tiled render consumed the invalidation; the display path has nothing left to draw.
    const std::size_t before = display.presented();
    expect(application.render() && display.presented() == before,
           "a forced tiled render leaves no dirty state for the display path");
}

} // namespace

int main()
{
    testUnbackedGlyphsAreNotRead();
    testFramesAtTheEndOfTheRangeDrawNothingAndDoNotOverflow();
    testDrawingCodeDoesNotRunOnAnEmptyClip();
    testTiledRenderer();
    if (gFailures != 0)
    {
        std::printf("%d failure(s)\n", gFailures);
        return 1;
    }
    std::printf("first page robustness tests passed\n");
    return 0;
}
