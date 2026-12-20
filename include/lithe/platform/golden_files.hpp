// SPDX-FileCopyrightText: 2026 Paul R. Decker
// SPDX-License-Identifier: GPL-3.0-only

#pragma once

// File glue for golden frames, for test programs. It is header-only on purpose: it uses
// <filesystem> and <fstream>, which a library built without exceptions cannot carry on every
// compiler, so each test executable compiles it with its own settings (tests add
// litheview_allow_msvc_headers_without_exceptions). Product code never includes it.
//
// check() compares a frame with <goldenDirectory>/<name>.json. A frame that differs or has no
// golden writes the frame it drew as <failureDirectory>/<name>.actual.png (to look at) and as
// <failureDirectory>/<name>.actual.json (a candidate golden, to copy after review). In update mode
// it writes the golden instead and reports "updated"; the changed file is then an ordinary text
// change in the change under review.

#include "lithe/detail/representation.hpp"
#include "lithe/display.hpp"
#include "lithe/platform/golden.hpp"

#include <algorithm>
#include <cstddef>
#include <cstdint>
#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <iterator>
#include <optional>
#include <string>
#include <string_view>
#include <system_error>
#include <utility>
#include <vector>

namespace lithe::platform
{

enum class [[nodiscard]] GoldenOutcome : std::uint8_t
{
    matched,
    updated,
    missing,
    mismatch,
    unreadable,
    unsupported,
    badName
};

struct GoldenResult
{
    GoldenOutcome outcome{GoldenOutcome::badName};
    std::string message{};

    [[nodiscard]] bool ok() const noexcept
    {
        return outcome == GoldenOutcome::matched || outcome == GoldenOutcome::updated;
    }
};

class GoldenFiles
{
public:
    GoldenFiles(std::filesystem::path goldenDirectory,
                std::filesystem::path failureDirectory,
                bool update)
        : mGolden(std::move(goldenDirectory)), mFailure(std::move(failureDirectory)),
          mUpdate(update)
    {
    }

    // True when the environment variable LITHE_UPDATE_GOLDENS is "1".
    [[nodiscard]] static bool updateRequested()
    {
#if defined(_WIN32)
        char* value = nullptr;
        std::size_t length = 0U;
        const bool found =
            _dupenv_s(&value, &length, "LITHE_UPDATE_GOLDENS") == 0 && value != nullptr;
        const bool requested = found && std::string_view{value} == "1";
        std::free(value);
        return requested;
#else
        const char* value = std::getenv("LITHE_UPDATE_GOLDENS");
        return value != nullptr && std::string_view{value} == "1";
#endif
    }

    [[nodiscard]] GoldenResult check(std::string_view name, const Surface& frame) const
    {
        if (!validName(name))
        {
            return {GoldenOutcome::badName, "golden name must be 1 to 64 of a-z 0-9 _ . -"};
        }
        const auto actual = digestFrame(frame);
        if (!actual)
        {
            return {GoldenOutcome::unsupported,
                    std::string{name} + ": the frame is not a valid surface"};
        }
        const std::string text = formatDigest(*actual, name);
        const std::filesystem::path path = mGolden / (std::string{name} + ".json");
        const std::optional<std::string> stored = readFile(path);
        if (mUpdate)
        {
            return update(path, name, text, stored);
        }
        if (!stored)
        {
            writeCandidates(name, frame, text);
            return {GoldenOutcome::missing,
                    std::string{name} + ": no golden at " + path.string() + "; the frame is in " +
                        mFailure.string()};
        }
        const auto expected = parseDigest(*stored);
        if (!expected)
        {
            return {GoldenOutcome::unreadable,
                    std::string{name} + ": " + path.string() + " is not a golden file"};
        }
        const DigestComparison same = compareDigests(*expected, *actual);
        if (same.same)
        {
            return {GoldenOutcome::matched, {}};
        }
        writeCandidates(name, frame, text);
        return {GoldenOutcome::mismatch, describe(name, same)};
    }

private:
    [[nodiscard]] static bool validName(std::string_view name) noexcept
    {
        constexpr std::size_t kMaxName{64U};
        return !name.empty() && name.size() <= kMaxName &&
               std::ranges::all_of(name,
                                   [](char letter)
                                   {
                                       return (letter >= 'a' && letter <= 'z') ||
                                              (letter >= '0' && letter <= '9') || letter == '_' ||
                                              letter == '.' || letter == '-';
                                   });
    }

    [[nodiscard]] static std::optional<std::string> readFile(const std::filesystem::path& path)
    {
        std::ifstream file{path, std::ios::binary};
        if (!file)
        {
            return std::nullopt;
        }
        return std::string{std::istreambuf_iterator<char>{file}, std::istreambuf_iterator<char>{}};
    }

    static bool writeFile(const std::filesystem::path& path, std::string_view bytes)
    {
        std::error_code ignored;
        std::filesystem::create_directories(path.parent_path(), ignored);
        std::ofstream file{path, std::ios::binary};
        file << bytes;
        file.close();
        return !file.fail();
    }

    [[nodiscard]] GoldenResult update(const std::filesystem::path& path,
                                      std::string_view name,
                                      const std::string& text,
                                      const std::optional<std::string>& stored) const
    {
        if (stored && *stored == text)
        {
            return {GoldenOutcome::matched, {}};
        }
        if (!writeFile(path, text))
        {
            return {GoldenOutcome::unreadable,
                    std::string{name} + ": cannot write " + path.string()};
        }
        return {GoldenOutcome::updated, std::string{name} + ": wrote " + path.string()};
    }

    void writeCandidates(std::string_view name, const Surface& frame, const std::string& text) const
    {
        // Best effort: the verdict is already decided, these files only help a person look.
        writeFile(mFailure / (std::string{name} + ".actual.json"), text);
        const std::vector<std::byte> png = encodePng(frame);
        std::string bytes;
        bytes.reserve(png.size());
        for (const std::byte byte : png)
        {
            bytes.push_back(detail::utf8CodeUnit(std::to_integer<char32_t>(byte)));
        }
        if (!bytes.empty())
        {
            writeFile(mFailure / (std::string{name} + ".actual.png"), bytes);
        }
    }

    [[nodiscard]] std::string describe(std::string_view name, const DigestComparison& same) const
    {
        std::string message{name};
        if (same.layoutDiffers)
        {
            message += ": the format or size differs from the golden";
        }
        else if (same.differingBands == 0U)
        {
            message += ": the checksums differ but no band does";
        }
        else
        {
            message += ": " + std::to_string(same.differingBands) + " band(s) differ, rows " +
                       std::to_string(same.firstRow) + " to " + std::to_string(same.lastRow);
        }
        return message + "; the frame is in " + mFailure.string();
    }

    std::filesystem::path mGolden;
    std::filesystem::path mFailure;
    bool mUpdate;
};

} // namespace lithe::platform
