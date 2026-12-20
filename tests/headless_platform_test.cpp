// SPDX-FileCopyrightText: 2026 Paul R. Decker
// SPDX-License-Identifier: GPL-3.0-only

// The headless platform on its own: the display over caller storage, the scripted session, the
// frame digest and its text form, and the PNG writer. It needs no form and no golden file; the
// generated 640x480 form against stored goldens is headless_form_test.cpp.

#include "lithe/application.hpp"
#include "lithe/controller.hpp"
#include "lithe/detail/index.hpp"
#include "lithe/platform/golden.hpp"
#include "lithe/platform/headless.hpp"
#include "lithe/view.hpp"

#include <algorithm>
#include <array>
#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <optional>
#include <span>
#include <string>
#include <string_view>
#include <vector>

namespace
{

using namespace lithe;
using namespace lithe::platform;

int gFailures{0};

void expect(bool condition, const char* what)
{
    if (!condition)
    {
        std::printf("FAIL: %s\n", what);
        ++gFailures;
    }
}

// A view that fills its frame with a color chosen by what happened to it last, so a frame shows
// whether the scripted input arrived.
class ProbeView final : public View
{
public:
    explicit ProbeView(Rect frame) noexcept : View(frame)
    {
        setFocusable(true);
    }

    void handlePointerEvent(PointerEvent event) noexcept override
    {
        View::handlePointerEvent(event);
        lastTimestamp = event.timestampMs;
        ++pointerEvents;
        invalidate();
    }

    bool handleKey([[maybe_unused]] Key key) noexcept override
    {
        ++keyCount;
        invalidate();
        return true;
    }

    bool handleTextInput(char32_t codepoint) noexcept override
    {
        lastCodepoint = codepoint;
        invalidate();
        return true;
    }

    void drawSelf(Painter& painter, Rect absoluteFrame) noexcept override
    {
        const std::uint32_t shade = 0x20U + keyCount * 0x20U;
        painter.fillRect(absoluteFrame, Color::rgb(shade));
    }

    std::uint32_t lastTimestamp{0U};
    std::size_t pointerEvents{0U};
    std::uint32_t keyCount{0U};
    char32_t lastCodepoint{0U};
};

class QuietDelegate final : public ControllerDelegate
{
public:
    void onAction([[maybe_unused]] ViewController& controller,
                  [[maybe_unused]] ViewId action) noexcept override
    {
    }
    void onBack([[maybe_unused]] ViewController& controller) noexcept override
    {
    }
};

class Collector final : public CaptureSink
{
public:
    explicit Collector(bool keepGoing = true) noexcept : mKeepGoing(keepGoing)
    {
    }

    bool captured(std::uint32_t label, const Surface& frame) noexcept override
    {
        labels.push_back(label);
        const auto digest = digestFrame(frame);
        digests.push_back(digest ? *digest : FrameDigest{});
        return mKeepGoing;
    }

    std::vector<std::uint32_t> labels;
    std::vector<FrameDigest> digests;

private:
    bool mKeepGoing;
};

// ---- the display ---------------------------------------------------------------------------

void displaySizing()
{
    expect(HeadlessDisplay::requiredBytes(PixelFormat::xrgb8888, {640, 480}) == 1228800U,
           "xrgb8888 640x480 needs 1228800 bytes");
    expect(HeadlessDisplay::requiredBytes(PixelFormat::rgb565, {640, 480}) == 614400U,
           "rgb565 640x480 needs 614400 bytes");
    expect(HeadlessDisplay::requiredBytes(PixelFormat::rgb565, {0, 480}) == 0U,
           "an empty frame needs nothing and is refused");
    expect(HeadlessDisplay::requiredBytes(PixelFormat::rgb565, {-4, 8}) == 0U,
           "a negative width is refused");

    std::vector<std::byte> small(10U, std::byte{0xaaU});
    HeadlessDisplay tooSmall{small, PixelFormat::rgb565, {8, 8}};
    expect(!tooSmall.valid(), "storage that is too small is not a valid display");

    std::vector<std::byte> storage(HeadlessDisplay::requiredBytes(PixelFormat::rgb565, {8, 4}),
                                   std::byte{0xaaU});
    HeadlessDisplay display{storage, PixelFormat::rgb565, {8, 4}};
    expect(display.valid(), "exact storage is a valid display");
    expect(std::ranges::all_of(storage,
                               [](std::byte value)
                               {
                                   return value == std::byte{0U};
                               }),
           "the storage is zeroed when the display is made");
    const Surface surface = display.surface();
    expect(surface.width == 8 && surface.height == 4 && surface.strideBytes == 16U &&
               surface.format == PixelFormat::rgb565,
           "the surface is tightly packed");
    const std::array<Rect, 2> regions{{{0, 0, 4, 4}, {4, 0, 4, 4}}};
    display.present(regions);
    expect(display.presentCount() == 1U && display.regionCount() == 2U, "present counts");
    storage.front() = std::byte{1U};
    display.clear();
    expect(storage.front() == std::byte{0U} && display.presentCount() == 0U &&
               display.regionCount() == 0U,
           "clear zeroes the pixels and the counters");
}

// ---- the session ---------------------------------------------------------------------------

void sessionDeliversTimeAndInput()
{
    std::vector<std::byte> storage(HeadlessDisplay::requiredBytes(PixelFormat::xrgb8888, {64, 32}));
    HeadlessDisplay display{storage, PixelFormat::xrgb8888, {64, 32}};
    View root{{0, 0, 64, 32}};
    ProbeView probe{{0, 0, 64, 32}};
    QuietDelegate delegate;
    ViewController controller{root, delegate};
    Application application{display};
    expect(root.addSubview(probe) && application.push(controller), "the scene builds");

    Session session{application, display};
    Collector sink;
    const std::array<ScriptEvent, 9> script{{
        ScriptEvent::capture(1U),
        ScriptEvent::keyPress(Key::down),
        ScriptEvent::advance(40U),
        ScriptEvent::press({10, 10}),
        ScriptEvent::advance(15U),
        ScriptEvent::move({12, 10}),
        ScriptEvent::release({12, 10}),
        ScriptEvent::typed(U'K'),
        ScriptEvent::capture(2U),
    }};
    const PlayResult played = session.play(script, &sink);
    expect(played.ok && played.played == script.size(), "the script runs to its end");
    expect(session.nowMs() == 55U, "time moves only by the advance events");
    expect(probe.keyCount == 1U && probe.lastCodepoint == U'K', "a key and a character arrive");
    expect(probe.pointerEvents == 3U && probe.lastTimestamp == 55U,
           "pointer events carry the scripted time");
    expect(sink.labels == std::vector<std::uint32_t>{1U, 2U}, "both captures report their label");
    expect(sink.digests.size() == 2U && sink.digests[0].crc32 != sink.digests[1].crc32,
           "the frame changed between the captures");
    expect(display.presentCount() > 0U, "the frames were presented");
}

void sessionStopsWhereItShould()
{
    std::vector<std::byte> storage(HeadlessDisplay::requiredBytes(PixelFormat::rgb565, {16, 16}));
    HeadlessDisplay display{storage, PixelFormat::rgb565, {16, 16}};
    View root{{0, 0, 16, 16}};
    QuietDelegate delegate;
    ViewController controller{root, delegate};
    Application application{display};
    expect(application.push(controller), "the scene builds");
    Session session{application, display};

    Collector stopper{false};
    const std::array<ScriptEvent, 3> script{
        {ScriptEvent::advance(1U), ScriptEvent::capture(7U), ScriptEvent::advance(1U)}};
    const PlayResult stopped = session.play(script, &stopper);
    expect(!stopped.ok && stopped.played == 1U && stopped.stoppedAt == 1U && session.nowMs() == 1U,
           "a sink that says stop stops the script at that event");

    const PlayResult noSink = session.play(script, nullptr);
    expect(!noSink.ok && noSink.stoppedAt == 1U, "a capture with no sink is an error");

    const std::array<ScriptEvent, 1U> unhandled{{ScriptEvent::keyPress(Key::select)}};
    const PlayResult counted = session.play(unhandled, nullptr);
    expect(counted.ok && counted.unhandled == 1U, "input nothing takes is counted, not an error");

    std::vector<std::byte> none;
    HeadlessDisplay broken{none, PixelFormat::rgb565, {16, 16}};
    Session blind{application, broken};
    const PlayResult failed = blind.play(unhandled, nullptr);
    expect(!failed.ok, "a display that is not valid stops the script");
}

// ---- digests -------------------------------------------------------------------------------

struct Frame
{
    std::vector<std::byte> bytes;
    Surface surface;
};

// The low 32 bits; every value used here is small.
std::uint32_t lowWordOf(std::size_t value)
{
    return value & 0xffffffffU;
}

Frame makeFrame(PixelFormat format, Size size)
{
    Frame frame;
    frame.bytes.assign(HeadlessDisplay::requiredBytes(format, size), std::byte{0U});
    const std::size_t stride = frame.bytes.size() / detail::nonnegativeSize(size.height);
    frame.surface = Surface{frame.bytes, format, size.width, size.height, stride};
    for (std::size_t index = 0U; index < frame.bytes.size(); ++index)
    {
        frame.bytes[index] = std::byte{lithe::detail::lowByte(lowWordOf(index * 7U + index / 13U))};
    }
    return frame;
}

void digestTracksPixels()
{
    Frame frame = makeFrame(PixelFormat::xrgb8888, {40, 70});
    const auto before = digestFrame(frame.surface);
    const auto again = digestFrame(frame.surface);
    expect(before && again && compareDigests(*before, *again).same, "a digest is repeatable");
    expect(before && before->bandCrc32.size() == 5U, "70 rows in bands of 16 make 5 bands");

    const std::size_t row20 = 20U * 40U * 4U;
    frame.bytes[row20 + 3U] ^= std::byte{1U};
    const auto changed = digestFrame(frame.surface);
    const DigestComparison difference = compareDigests(*before, *changed);
    expect(!difference.same && difference.differingBands == 1U && difference.firstRow == 16U &&
               difference.lastRow == 31U,
           "one changed byte names its band's rows");

    frame.bytes[(69U * 40U * 4U)] ^= std::byte{1U};
    const DigestComparison last = compareDigests(*before, *digestFrame(frame.surface));
    expect(last.differingBands == 2U && last.firstRow == 16U && last.lastRow == 69U,
           "the last band is shorter and ends at the last row");

    Frame other = makeFrame(PixelFormat::rgb565, {40, 70});
    expect(compareDigests(*before, *digestFrame(other.surface)).layoutDiffers,
           "another pixel format is a different layout");
    expect(!digestFrame(frame.surface, 0U), "a band of zero rows is refused");
    expect(!digestFrame(Surface{}), "an empty surface has no digest");
}

void digestIgnoresStridePadding()
{
    // Rows of 5 bytes padded to 8: the padding must not count.
    std::vector<std::byte> bytes(8U * 4U, std::byte{0U});
    for (std::size_t row = 0U; row < 4U; ++row)
    {
        for (std::size_t column = 0U; column < 5U; ++column)
        {
            bytes[row * 8U + column] =
                std::byte{lithe::detail::lowByte(lowWordOf(row * 16U + column))};
        }
    }
    const Surface padded{bytes, PixelFormat::rgb888, 1, 4, 8U};
    // 1 pixel of rgb888 is 3 bytes, so only 3 of the 8 bytes of each row are pixels.
    const auto first = digestFrame(padded);
    bytes[3U] = std::byte{0xffU};
    bytes[7U] = std::byte{0xffU};
    const auto second = digestFrame(Surface{bytes, PixelFormat::rgb888, 1, 4, 8U});
    expect(first && second && compareDigests(*first, *second).same,
           "bytes between the rows are not part of the frame");
    bytes[2U] = std::byte{0xffU};
    expect(
        !compareDigests(*first, *digestFrame(Surface{bytes, PixelFormat::rgb888, 1, 4, 8U})).same,
        "a pixel byte is");
}

// ---- the text form -------------------------------------------------------------------------

void textRoundTrip()
{
    const Frame frame = makeFrame(PixelFormat::rgb565, {64, 40});
    const auto digest = digestFrame(frame.surface);
    expect(digest.has_value(), "the frame has a digest");
    const std::string text = formatDigest(*digest, "round\"trip\\x");
    expect(text.find("round_trip_x") != std::string::npos, "a name cannot break the line");
    const auto parsed = parseDigest(text);
    expect(parsed && parsed->format == digest->format && parsed->width == 64 &&
               parsed->height == 40 && parsed->crc32 == digest->crc32 &&
               parsed->fnv1a64 == digest->fnv1a64 && parsed->bandCrc32 == digest->bandCrc32 &&
               parsed->bandRows == digest->bandRows,
           "text round-trips");
    expect(formatDigest(*parsed, "round\"trip\\x") == text, "and formats the same again");
    expect(text.find("\r") == std::string::npos, "the text has only line feeds");

    // The checker reads a run of 6 or 7 hex digits as a possible identifier: every checksum is
    // written in 8 or 16 digits, in quotes, on its own line.
    bool wide = true;
    std::size_t at = 0U;
    while ((at = text.find("\": \"", at)) != std::string::npos)
    {
        at += 4U;
        const std::size_t end = text.find('"', at);
        const std::string_view value = std::string_view{text}.substr(at, end - at);
        const bool hex =
            !value.empty() && value.find_first_not_of("0123456789abcdef") == std::string_view::npos;
        wide = wide && (!hex || value.size() == 8U || value.size() == 16U || value.size() <= 5U);
    }
    expect(wide, "no checksum is written as 6 or 7 hex digits");
}

void textRefusals()
{
    const Frame frame = makeFrame(PixelFormat::rgb565, {32, 32});
    const std::string good = formatDigest(*digestFrame(frame.surface), "refusals");
    expect(parseDigest(good).has_value(), "the good text parses");
    std::string crlf;
    for (const char c : good)
    {
        if (c == '\n')
        {
            crlf.push_back('\r');
        }
        crlf.push_back(c);
    }
    expect(parseDigest(crlf).has_value(), "the good text with CRLF line endings parses");
    expect(!parseDigest(""), "empty text is refused");
    expect(!parseDigest("{}"), "an empty object is refused");

    const auto replaced = [&](std::string_view from, std::string_view to)
    {
        std::string text = good;
        const std::size_t at = text.find(from);
        text.replace(at, from.size(), to);
        return parseDigest(text).has_value();
    };
    expect(!replaced("lithe-golden-frame", "lithe-other-frame"), "another schema is refused");
    expect(!replaced("\"version\": 1", "\"version\": 2"), "another version is refused");
    expect(!replaced("rgb565", "rgb999"), "an unknown pixel format is refused");
    expect(!replaced("\"width\": 32", "\"width\": 0"), "a zero width is refused");
    expect(!replaced("\"bandRows\": 16", "\"bandRows\": 0"), "a zero band is refused");
    expect(!replaced("\"width\": 32", "\"width\": x2"), "a number that is not one is refused");
    const std::size_t crcAt = good.find("\"crc32\": \"") + 10U;
    expect(!replaced(good.substr(crcAt, 8U), good.substr(crcAt, 7U)),
           "a checksum of 7 digits is refused");
    expect(!replaced(good.substr(crcAt, 8U), "zzzzzzzz"), "a checksum that is not hex is refused");
    std::string cut = good.substr(0U, good.rfind("  ]"));
    expect(!parseDigest(cut), "text cut inside the bands is refused");
}

// ---- the PNG -------------------------------------------------------------------------------

std::uint32_t slowCrc(std::span<const std::byte> bytes)
{
    std::uint32_t crc = 0xffffffffU;
    for (const std::byte byte : bytes)
    {
        crc ^= std::to_integer<std::uint32_t>(byte);
        for (int bit = 0; bit < 8; ++bit)
        {
            crc = (crc & 1U) != 0U ? (0xedb88320U ^ (crc >> 1U)) : (crc >> 1U);
        }
    }
    return ~crc;
}

std::uint32_t bigEndian(std::span<const std::byte> bytes)
{
    return (std::to_integer<std::uint32_t>(bytes[0]) << 24U) |
           (std::to_integer<std::uint32_t>(bytes[1]) << 16U) |
           (std::to_integer<std::uint32_t>(bytes[2]) << 8U) |
           std::to_integer<std::uint32_t>(bytes[3]);
}

// Reads the PNG back with code that shares nothing with the writer; false when it is not one the
// writer could have made.
bool decodePng(const std::vector<std::byte>& png,
               std::uint32_t& width,
               std::uint32_t& height,
               std::vector<std::byte>& rows)
{
    constexpr std::array<std::uint8_t, 8> kSignature{
        0x89U, 0x50U, 0x4eU, 0x47U, 0x0dU, 0x0aU, 0x1aU, 0x0aU};
    if (png.size() < 8U ||
        !std::ranges::equal(std::span{png}.first(8U), std::as_bytes(std::span{kSignature})))
    {
        return false;
    }
    std::vector<std::byte> zlib;
    std::size_t at = 8U;
    bool ended = false;
    while (at + 12U <= png.size() && !ended)
    {
        const std::uint32_t length = bigEndian(std::span{png}.subspan(at, 4U));
        if (at + 12U + length > png.size())
        {
            return false;
        }
        const auto body = std::span{png}.subspan(at + 4U, 4U + length);
        if (slowCrc(body) != bigEndian(std::span{png}.subspan(at + 8U + length, 4U)))
        {
            return false;
        }
        const std::string type{std::to_integer<char>(body[0]),
                               std::to_integer<char>(body[1]),
                               std::to_integer<char>(body[2]),
                               std::to_integer<char>(body[3])};
        if (type == "IHDR")
        {
            width = bigEndian(body.subspan(4U, 4U));
            height = bigEndian(body.subspan(8U, 4U));
            if (std::to_integer<int>(body[12U]) != 8 || std::to_integer<int>(body[13U]) != 2)
            {
                return false;
            }
        }
        else if (type == "IDAT")
        {
            zlib.insert(zlib.end(), body.begin() + 4, body.end());
        }
        ended = type == "IEND";
        at += 12U + length;
    }
    if (!ended || zlib.size() < 6U || std::to_integer<int>(zlib[0]) != 0x78)
    {
        return false;
    }
    std::size_t cursor = 2U;
    bool last = false;
    while (!last)
    {
        last = (std::to_integer<int>(zlib[cursor]) & 1) != 0;
        const std::size_t size = std::to_integer<std::size_t>(zlib[cursor + 1U]) |
                                 (std::to_integer<std::size_t>(zlib[cursor + 2U]) << 8U);
        const std::size_t complement = std::to_integer<std::size_t>(zlib[cursor + 3U]) |
                                       (std::to_integer<std::size_t>(zlib[cursor + 4U]) << 8U);
        if ((size ^ 0xffffU) != complement || cursor + 5U + size > zlib.size())
        {
            return false;
        }
        const auto block = std::span{zlib}.subspan(cursor + 5U, size);
        rows.insert(rows.end(), block.begin(), block.end());
        cursor += 5U + size;
    }
    std::uint32_t low = 1U;
    std::uint32_t high = 0U;
    for (const std::byte byte : rows)
    {
        low = (low + std::to_integer<std::uint32_t>(byte)) % 65521U;
        high = (high + low) % 65521U;
    }
    return cursor + 4U == zlib.size() &&
           bigEndian(std::span{zlib}.subspan(cursor, 4U)) == ((high << 16U) | low);
}

void pngRoundTrip()
{
    // 200 columns by 120 rows is 72120 bytes of rows: two stored blocks.
    for (const PixelFormat format :
         {PixelFormat::xrgb8888, PixelFormat::rgb565, PixelFormat::rgb888})
    {
        Frame frame = makeFrame(format, {200, 120});
        const std::vector<std::byte> png = encodePng(frame.surface);
        std::uint32_t width = 0U;
        std::uint32_t height = 0U;
        std::vector<std::byte> rows;
        expect(decodePng(png, width, height, rows) && width == 200U && height == 120U &&
                   rows.size() == 120U * (1U + 200U * 3U),
               "the PNG decodes: signature, chunk checksums, stored blocks and Adler-32");
        if (rows.size() != 120U * 601U)
        {
            continue;
        }
        // The first pixel of the second row, and the filter byte, against the surface itself.
        const std::size_t pixelBytes = bytesPerPixel(format);
        const std::size_t sourceOffset = frame.surface.strideBytes + pixelBytes;
        Color expected{};
        switch (format)
        {
        case PixelFormat::rgb565:
            expected = PixelFormatTraits<PixelFormat::rgb565>::read(frame.bytes, sourceOffset);
            break;
        case PixelFormat::rgb888:
            expected = PixelFormatTraits<PixelFormat::rgb888>::read(frame.bytes, sourceOffset);
            break;
        default:
            expected = PixelFormatTraits<PixelFormat::xrgb8888>::read(frame.bytes, sourceOffset);
            break;
        }
        const std::size_t at = 601U + 1U + 3U;
        expect(rows[601U] == std::byte{0U} && rows[at] == std::byte{expected.red} &&
                   rows[at + 1U] == std::byte{expected.green} &&
                   rows[at + 2U] == std::byte{expected.blue},
               "a pixel keeps its color");
    }
    Frame packed = makeFrame(PixelFormat::rrrr2222, {4, 4});
    expect(encodePng(packed.surface).empty(), "a packed format has no PNG");
    expect(encodePng(Surface{}).empty(), "an empty surface has no PNG");
}

} // namespace

int main()
{
    displaySizing();
    sessionDeliversTimeAndInput();
    sessionStopsWhereItShould();
    digestTracksPixels();
    digestIgnoresStridePadding();
    textRoundTrip();
    textRefusals();
    pngRoundTrip();
    if (gFailures != 0)
    {
        std::printf("%d failure(s)\n", gFailures);
        return 1;
    }
    std::printf("headless platform: ok\n");
    return 0;
}
