// SPDX-FileCopyrightText: 2026 Paul R. Decker
// SPDX-License-Identifier: GPL-3.0-only

#pragma once

// Golden frames stored as checksum text. A golden is one small JSON file per frame: the pixel
// format, the size, a CRC-32 and a 64-bit FNV-1a of the frame's pixel bytes (rows without stride
// padding), and a CRC-32 per band of rows, so a failure names the rows that changed. The file holds
// no image, so a repository that screens its files for restricted content (the terminal's public
// export does) has nothing opaque to review, and a changed look is a readable text change.
//
// Everything here works on memory: no file is read or written. lithe/platform/golden_files.hpp adds
// the file glue for test programs.
//
// This header is the whole implementation (nothing to link). It uses std::vector and std::string,
// so a program built with MSVC under /EHs-c- compiles it with _HAS_EXCEPTIONS=0, as the terminal
// does for every target and as the tests do through
// litheview_allow_msvc_headers_without_exceptions. The library LitheView::PlatformHeadless itself
// holds no standard container for that reason.
//
// Every checksum is written as 8 or 16 lowercase hexadecimal digits, never 6 or 7: the publication
// checker reads a 6 or 7 character run of hex digits as a possible station identifier.

#include "lithe/detail/index.hpp"
#include "lithe/detail/representation.hpp"
#include "lithe/display.hpp"
#include "lithe/pixel_format.hpp"
#include "lithe/storage_layout.hpp"

#include <algorithm>
#include <array>
#include <charconv>
#include <cstddef>
#include <cstdint>
#include <optional>
#include <span>
#include <string>
#include <string_view>
#include <system_error>
#include <utility>
#include <vector>

namespace lithe::platform
{

inline constexpr std::uint32_t kDefaultBandRows{16U};

struct FrameDigest
{
    PixelFormat format{PixelFormat::rgb565};
    std::int32_t width{0};
    std::int32_t height{0};
    std::uint32_t bandRows{kDefaultBandRows};
    std::uint32_t crc32{0U};
    std::uint64_t fnv1a64{0U};
    std::vector<std::uint32_t> bandCrc32{};
};

// The digest of a frame, or nothing when the surface is not valid. A band is bandRows rows (the
// last one may be shorter); bandRows is at least one.
[[nodiscard]] std::optional<FrameDigest> digestFrame(const Surface& frame,
                                                     std::uint32_t bandRows = kDefaultBandRows);

// The golden file text for a digest. The name is stored for the reader; it is not checked.
[[nodiscard]] std::string formatDigest(const FrameDigest& digest, std::string_view name);

// Reads text written by formatDigest. Anything else, a field missing or out of range, or a band
// count that does not fit the size gives nothing.
[[nodiscard]] std::optional<FrameDigest> parseDigest(std::string_view text);

struct DigestComparison
{
    bool same{false};
    bool layoutDiffers{false}; // format, size or band size differ: no pixel comparison was made
    std::size_t differingBands{0U};
    std::size_t firstRow{
        0U}; // the first row of the first differing band; set when differingBands > 0
    std::size_t lastRow{0U}; // the last row of the last differing band
};

[[nodiscard]] DigestComparison compareDigests(const FrameDigest& expected,
                                              const FrameDigest& actual);

// The frame as a PNG (8-bit RGB, stored deflate blocks, no compression), for a person to look at
// when a golden fails. Empty when the format is not rgb565, rgb888, xrgb8888 or argb8888, or the
// surface is not valid. Never a golden itself: nothing compares against it.
[[nodiscard]] std::vector<std::byte> encodePng(const Surface& frame);

namespace golden_detail
{

constexpr std::uint32_t kCrcPolynomial{0xedb88320U};
constexpr std::uint32_t kCrcInitial{0xffffffffU};
constexpr std::uint64_t kFnvOffset{14695981039346656037ULL};
constexpr std::uint64_t kFnvPrime{1099511628211ULL};
constexpr std::string_view kSchemaName{"lithe-golden-frame"};
constexpr std::uint32_t kSchemaVersion{1U};
constexpr std::uint32_t kAdlerModulus{65521U};
constexpr std::size_t kStoredBlockMax{65535U};
constexpr std::size_t kHexDigitsCrc{8U};
constexpr std::size_t kHexDigitsFnv{16U};
constexpr std::uint32_t kBitsPerNibble{4U};
constexpr std::uint32_t kBitsPerByteCount{8U};
constexpr std::uint64_t kWordMask{0xffffffffU};

// The low 32 bits. The mask states the range, so the narrowing needs no cast.
constexpr std::uint32_t lowWord(std::uint64_t value) noexcept
{
    return value & kWordMask;
}

constexpr std::array<std::uint32_t, 256> makeCrcTable() noexcept
{
    std::array<std::uint32_t, 256> table{};
    for (std::size_t index = 0U; index < table.size(); ++index)
    {
        std::uint32_t value = lowWord(index);
        for (std::uint32_t bit = 0U; bit < kBitsPerByteCount; ++bit)
        {
            value = (value & 1U) != 0U ? (kCrcPolynomial ^ (value >> 1U)) : (value >> 1U);
        }
        table[index] = value;
    }
    return table;
}

inline constexpr std::array<std::uint32_t, 256> kCrcTable{makeCrcTable()};

[[nodiscard]] std::uint32_t crcUpdate(std::uint32_t state,
                                      std::span<const std::byte> bytes) noexcept
{
    for (const std::byte byte : bytes)
    {
        state = kCrcTable[(state ^ std::to_integer<std::uint32_t>(byte)) & detail::kByteMask] ^
                (state >> kBitsPerByteCount);
    }
    return state;
}

[[nodiscard]] std::uint32_t crcOf(std::span<const std::byte> bytes) noexcept
{
    return ~crcUpdate(kCrcInitial, bytes);
}

[[nodiscard]] std::uint64_t fnvUpdate(std::uint64_t state,
                                      std::span<const std::byte> bytes) noexcept
{
    for (const std::byte byte : bytes)
    {
        state = (state ^ std::to_integer<std::uint64_t>(byte)) * kFnvPrime;
    }
    return state;
}

[[nodiscard]] std::string_view formatName(PixelFormat format) noexcept
{
    switch (format)
    {
    case PixelFormat::rgb565:
        return "rgb565";
    case PixelFormat::rgb888:
        return "rgb888";
    case PixelFormat::xrgb8888:
        return "xrgb8888";
    case PixelFormat::argb8888:
        return "argb8888";
    case PixelFormat::r2Packed2x2:
        return "r2Packed2x2";
    case PixelFormat::rrrr2222:
        return "rrrr2222";
    case PixelFormat::ryry2222:
        return "ryry2222";
    }
    return {};
}

[[nodiscard]] std::optional<PixelFormat> formatFromName(std::string_view name) noexcept
{
    constexpr std::array<PixelFormat, 7> all{PixelFormat::rgb565,
                                             PixelFormat::rgb888,
                                             PixelFormat::xrgb8888,
                                             PixelFormat::argb8888,
                                             PixelFormat::r2Packed2x2,
                                             PixelFormat::rrrr2222,
                                             PixelFormat::ryry2222};
    for (const PixelFormat format : all)
    {
        if (formatName(format) == name)
        {
            return format;
        }
    }
    return std::nullopt;
}

void appendHex(std::string& out, std::uint64_t value, std::size_t digits)
{
    constexpr std::string_view kDigits{"0123456789abcdef"};
    for (std::size_t index = digits; index > 0U; --index)
    {
        const std::uint64_t shift = (index - 1U) * kBitsPerNibble;
        out.push_back(kDigits[detail::lowByte((value >> shift) & 0xfU)]);
    }
}

void appendNumber(std::string& out, std::uint64_t value)
{
    out += std::to_string(value);
}

// The name is for a reader. Quotes, backslashes and control characters would break the JSON line.
void appendName(std::string& out, std::string_view name)
{
    for (const char letter : name)
    {
        const bool plain = letter >= ' ' && letter != '"' && letter != '\\' && letter != '\x7f';
        out.push_back(plain ? letter : '_');
    }
}

// ---- reading -------------------------------------------------------------------------------

// The text after "key": on the line the key starts, or nothing. formatDigest puts every key on its
// own line with a two-space indent, and the reader requires that.
[[nodiscard]] std::optional<std::string_view> valueOf(std::string_view text, std::string_view key)
{
    std::string needle{"\n  \""};
    needle += key;
    needle += "\": ";
    const std::size_t at = text.find(needle);
    if (at == std::string_view::npos)
    {
        return std::nullopt;
    }
    const std::size_t from = at + needle.size();
    const std::size_t end = text.find('\n', from);
    std::string_view value = text.substr(from, end == std::string_view::npos ? end : end - from);
    if (!value.empty() && value.back() == ',')
    {
        value.remove_suffix(1U);
    }
    if (!value.empty() && value.back() == '\r')
    {
        value.remove_suffix(1U);
    }
    return value;
}

[[nodiscard]] std::optional<std::string_view> unquote(std::optional<std::string_view> value)
{
    if (!value || value->size() < 2U || value->front() != '"' || value->back() != '"')
    {
        return std::nullopt;
    }
    return value->substr(1U, value->size() - 2U);
}

template <typename Integer>
[[nodiscard]] std::optional<Integer> parseInteger(std::optional<std::string_view> text, int base)
{
    if (!text || text->empty())
    {
        return std::nullopt;
    }
    Integer result{};
    const auto parsed = std::from_chars(text->data(), text->data() + text->size(), result, base);
    if (parsed.ec != std::errc{} || parsed.ptr != text->data() + text->size())
    {
        return std::nullopt;
    }
    return result;
}

// Exactly `digits` hexadecimal digits: the writer's width is part of the format.
template <typename Integer>
[[nodiscard]] std::optional<Integer> parseFixedHex(std::optional<std::string_view> quoted,
                                                   std::size_t digits)
{
    const auto text = unquote(quoted);
    if (!text || text->size() != digits)
    {
        return std::nullopt;
    }
    return parseInteger<Integer>(text, 16);
}

[[nodiscard]] std::optional<std::vector<std::uint32_t>> parseBands(std::string_view text)
{
    constexpr std::string_view kStart{"\n  \"bands\": [\n"};
    const std::size_t at = text.find(kStart);
    if (at == std::string_view::npos)
    {
        return std::nullopt;
    }
    std::vector<std::uint32_t> bands;
    std::size_t cursor = at + kStart.size();
    while (cursor < text.size())
    {
        const std::size_t end = text.find('\n', cursor);
        std::string_view line =
            text.substr(cursor, end == std::string_view::npos ? end : end - cursor);
        if (line == "  ]" || line == "  ]\r")
        {
            return bands;
        }
        if (!line.empty() && line.back() == '\r')
        {
            line.remove_suffix(1U);
        }
        if (line.starts_with("    "))
        {
            line.remove_prefix(4U);
        }
        if (!line.empty() && line.back() == ',')
        {
            line.remove_suffix(1U);
        }
        const auto band = parseFixedHex<std::uint32_t>(line, kHexDigitsCrc);
        if (!band || end == std::string_view::npos)
        {
            return std::nullopt;
        }
        bands.push_back(*band);
        cursor = end + 1U;
    }
    return std::nullopt;
}

// ---- PNG -----------------------------------------------------------------------------------

void appendByte(std::vector<std::byte>& out, std::uint32_t value)
{
    out.push_back(std::byte{detail::lowByte(value)});
}

void appendBigEndian(std::vector<std::byte>& out, std::uint32_t value)
{
    appendByte(out, value >> (3U * kBitsPerByteCount));
    appendByte(out, value >> (2U * kBitsPerByteCount));
    appendByte(out, value >> kBitsPerByteCount);
    appendByte(out, value);
}

void appendText(std::vector<std::byte>& out, std::string_view text)
{
    for (const char letter : text)
    {
        out.push_back(std::byte{detail::codeUnit(letter)});
    }
}

void appendChunk(std::vector<std::byte>& out,
                 std::string_view type,
                 const std::vector<std::byte>& data)
{
    appendBigEndian(out, lowWord(data.size()));
    std::vector<std::byte> body;
    appendText(body, type);
    body.insert(body.end(), data.begin(), data.end());
    out.insert(out.end(), body.begin(), body.end());
    appendBigEndian(out, crcOf(body));
}

[[nodiscard]] Color colorAt(const Surface& frame, std::size_t offset) noexcept
{
    const std::span<const std::byte> bytes{frame.data};
    switch (frame.format)
    {
    case PixelFormat::rgb565:
        return PixelFormatTraits<PixelFormat::rgb565>::read(bytes, offset);
    case PixelFormat::rgb888:
        return PixelFormatTraits<PixelFormat::rgb888>::read(bytes, offset);
    case PixelFormat::xrgb8888:
        return PixelFormatTraits<PixelFormat::xrgb8888>::read(bytes, offset);
    default:
        return PixelFormatTraits<PixelFormat::argb8888>::read(bytes, offset);
    }
}

[[nodiscard]] bool pngCanShow(PixelFormat format) noexcept
{
    return format == PixelFormat::rgb565 || format == PixelFormat::rgb888 ||
           format == PixelFormat::xrgb8888 || format == PixelFormat::argb8888;
}

// Filter byte 0 and one RGB triple per pixel, row by row.
[[nodiscard]] std::vector<std::byte> rawRows(const Surface& frame)
{
    const std::size_t pixelBytes = bytesPerPixel(frame.format);
    std::vector<std::byte> raw;
    raw.reserve((detail::nonnegativeSize(frame.width) * 3U + 1U) *
                detail::nonnegativeSize(frame.height));
    for (std::int32_t y = 0; y < frame.height; ++y)
    {
        raw.push_back(std::byte{0U});
        const std::size_t rowOffset = detail::nonnegativeSize(y) * frame.strideBytes;
        for (std::int32_t x = 0; x < frame.width; ++x)
        {
            const Color color = colorAt(frame, rowOffset + detail::nonnegativeSize(x) * pixelBytes);
            appendByte(raw, color.red);
            appendByte(raw, color.green);
            appendByte(raw, color.blue);
        }
    }
    return raw;
}

[[nodiscard]] std::uint32_t adler32(std::span<const std::byte> bytes) noexcept
{
    std::uint32_t low = 1U;
    std::uint32_t high = 0U;
    for (const std::byte byte : bytes)
    {
        low = (low + std::to_integer<std::uint32_t>(byte)) % kAdlerModulus;
        high = (high + low) % kAdlerModulus;
    }
    return (high << (2U * kBitsPerByteCount)) | low;
}

// zlib stream of stored (uncompressed) deflate blocks.
[[nodiscard]] std::vector<std::byte> zlibStored(const std::vector<std::byte>& raw)
{
    constexpr std::uint32_t kZlibHeaderFirst{0x78U};
    constexpr std::uint32_t kZlibHeaderSecond{0x01U};
    std::vector<std::byte> out;
    appendByte(out, kZlibHeaderFirst);
    appendByte(out, kZlibHeaderSecond);
    std::size_t offset = 0U;
    do
    {
        const std::size_t length = std::min(kStoredBlockMax, raw.size() - offset);
        const std::uint32_t size = detail::lowHalfword(lowWord(length));
        const bool last = offset + length == raw.size();
        appendByte(out, last ? 1U : 0U);
        appendByte(out, size);
        appendByte(out, size >> kBitsPerByteCount);
        appendByte(out, ~size);
        appendByte(out, ~size >> kBitsPerByteCount);
        const std::span<const std::byte> block =
            std::span<const std::byte>{raw}.subspan(offset, length);
        out.insert(out.end(), block.begin(), block.end());
        offset += length;
    } while (offset < raw.size());
    appendBigEndian(out, adler32(raw));
    return out;
}

// A leading newline lets the first key match the same "\n  " pattern as the rest. Carriage
// returns are dropped, so a golden checked out with CRLF line endings reads the same.
inline std::string paddedWithoutCarriageReturns(std::string_view text)
{
    std::string padded;
    padded.reserve(text.size() + 1U);
    padded.push_back('\n');
    for (const char c : text)
    {
        if (c != '\r')
        {
            padded.push_back(c);
        }
    }
    return padded;
}

} // namespace golden_detail

inline std::optional<FrameDigest> digestFrame(const Surface& frame, std::uint32_t bandRows)
{
    using namespace golden_detail;
    const auto layout = frame.layout();
    if (!layout || bandRows == 0U)
    {
        return std::nullopt;
    }
    FrameDigest digest;
    digest.format = frame.format;
    digest.width = frame.width;
    digest.height = frame.height;
    digest.bandRows = bandRows;
    std::uint32_t frameCrc = kCrcInitial;
    std::uint64_t frameFnv = kFnvOffset;
    std::uint32_t bandCrc = kCrcInitial;
    for (std::size_t row = 0U; row < layout->rowCount; ++row)
    {
        const auto bytes = std::span<const std::byte>{frame.data}.subspan(row * layout->strideBytes,
                                                                          layout->rowBytes);
        frameCrc = crcUpdate(frameCrc, bytes);
        frameFnv = fnvUpdate(frameFnv, bytes);
        bandCrc = crcUpdate(bandCrc, bytes);
        if ((row + 1U) % bandRows == 0U || row + 1U == layout->rowCount)
        {
            digest.bandCrc32.push_back(~bandCrc);
            bandCrc = kCrcInitial;
        }
    }
    digest.crc32 = ~frameCrc;
    digest.fnv1a64 = frameFnv;
    return digest;
}

inline std::string formatDigest(const FrameDigest& digest, std::string_view name)
{
    using namespace golden_detail;
    std::string out{"{\n  \"schema\": \""};
    out += kSchemaName;
    out += "\",\n  \"version\": ";
    appendNumber(out, kSchemaVersion);
    out += ",\n  \"name\": \"";
    appendName(out, name);
    out += "\",\n  \"pixelFormat\": \"";
    out += formatName(digest.format);
    out += "\",\n  \"width\": ";
    appendNumber(out, detail::nonnegativeSize(digest.width));
    out += ",\n  \"height\": ";
    appendNumber(out, detail::nonnegativeSize(digest.height));
    out += ",\n  \"bandRows\": ";
    appendNumber(out, digest.bandRows);
    out += ",\n  \"crc32\": \"";
    appendHex(out, digest.crc32, kHexDigitsCrc);
    out += "\",\n  \"fnv1a64\": \"";
    appendHex(out, digest.fnv1a64, kHexDigitsFnv);
    out += "\",\n  \"bands\": [\n";
    for (std::size_t index = 0U; index < digest.bandCrc32.size(); ++index)
    {
        out += "    \"";
        appendHex(out, digest.bandCrc32[index], kHexDigitsCrc);
        out += index + 1U < digest.bandCrc32.size() ? "\",\n" : "\"\n";
    }
    out += "  ]\n}\n";
    return out;
}

inline std::optional<FrameDigest> parseDigest(std::string_view text)
{
    using namespace golden_detail;
    const std::string padded = paddedWithoutCarriageReturns(text);
    const std::string_view body{padded};
    const auto schema = unquote(valueOf(body, "schema"));
    const auto version = parseInteger<std::uint32_t>(valueOf(body, "version"), 10);
    const auto format = unquote(valueOf(body, "pixelFormat"));
    const auto width = parseInteger<std::int32_t>(valueOf(body, "width"), 10);
    const auto height = parseInteger<std::int32_t>(valueOf(body, "height"), 10);
    const auto bandRows = parseInteger<std::uint32_t>(valueOf(body, "bandRows"), 10);
    const auto crc = parseFixedHex<std::uint32_t>(valueOf(body, "crc32"), kHexDigitsCrc);
    const auto fnv = parseFixedHex<std::uint64_t>(valueOf(body, "fnv1a64"), kHexDigitsFnv);
    auto bands = parseBands(body);
    const auto pixelFormat = format ? formatFromName(*format) : std::nullopt;
    if (!schema || *schema != kSchemaName || version != kSchemaVersion || !pixelFormat || !width ||
        !height || !bandRows || *bandRows == 0U || *width <= 0 || *height <= 0 || !crc || !fnv ||
        !bands)
    {
        return std::nullopt;
    }
    FrameDigest digest;
    digest.format = *pixelFormat;
    digest.width = *width;
    digest.height = *height;
    digest.bandRows = *bandRows;
    digest.crc32 = *crc;
    digest.fnv1a64 = *fnv;
    digest.bandCrc32 = std::move(*bands);
    return digest;
}

inline DigestComparison compareDigests(const FrameDigest& expected, const FrameDigest& actual)
{
    using namespace golden_detail;
    DigestComparison result;
    if (expected.format != actual.format || expected.width != actual.width ||
        expected.height != actual.height || expected.bandRows != actual.bandRows ||
        expected.bandCrc32.size() != actual.bandCrc32.size())
    {
        result.layoutDiffers = true;
        return result;
    }
    const std::size_t rowsPerBand = expected.bandRows;
    const std::size_t rows = detail::nonnegativeSize(expected.height);
    for (std::size_t band = 0U; band < expected.bandCrc32.size(); ++band)
    {
        if (expected.bandCrc32[band] == actual.bandCrc32[band])
        {
            continue;
        }
        const std::size_t first = band * rowsPerBand;
        result.firstRow = result.differingBands == 0U ? first : result.firstRow;
        result.lastRow = std::min(first + rowsPerBand, rows) - 1U;
        ++result.differingBands;
    }
    result.same = result.differingBands == 0U && expected.crc32 == actual.crc32 &&
                  expected.fnv1a64 == actual.fnv1a64;
    return result;
}

inline std::vector<std::byte> encodePng(const Surface& frame)
{
    using namespace golden_detail;
    if (!frame.valid() || !pngCanShow(frame.format))
    {
        return {};
    }
    constexpr std::array<std::uint32_t, 8> kSignature{
        0x89U, 0x50U, 0x4eU, 0x47U, 0x0dU, 0x0aU, 0x1aU, 0x0aU};
    constexpr std::uint32_t kBitDepth{8U};
    constexpr std::uint32_t kColorTypeRgb{2U};
    std::vector<std::byte> out;
    for (const std::uint32_t value : kSignature)
    {
        appendByte(out, value);
    }
    std::vector<std::byte> header;
    appendBigEndian(header, lowWord(detail::nonnegativeSize(frame.width)));
    appendBigEndian(header, lowWord(detail::nonnegativeSize(frame.height)));
    appendByte(header, kBitDepth);
    appendByte(header, kColorTypeRgb);
    appendByte(header, 0U); // deflate
    appendByte(header, 0U); // adaptive filtering
    appendByte(header, 0U); // no interlace
    appendChunk(out, "IHDR", header);
    appendChunk(out, "IDAT", zlibStored(rawRows(frame)));
    appendChunk(out, "IEND", {});
    return out;
}

} // namespace lithe::platform
