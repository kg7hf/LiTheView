// SPDX-FileCopyrightText: 2026 Paul R. Decker
// SPDX-License-Identifier: GPL-3.0-only

// The headless platform and a designer-generated 640x480 form, compiled and linked under the
// terminal's compiler options against the installed package. At run time it builds the form,
// renders it headless, digests the frame and compares the digest with the stored golden text in
// headless_golden.hpp, so it shows that the page renders without a window under the same compilers
// the terminal uses.

#include "../designer-fixtures/headless-640x480-smoke/generated/window_form.hpp"
#include "headless_golden.hpp"
#include "lithe/application.hpp"
#include "lithe/font.hpp"
#include "lithe/platform/golden.hpp"
#include "lithe/platform/headless.hpp"

#include <algorithm>
#include <array>
#include <cstddef>
#include <cstdio>
#include <string_view>
#include <vector>

namespace
{

constexpr std::int32_t kWidth{640};
constexpr std::int32_t kHeight{480};
constexpr std::size_t kCallsignCapacity{24U};

class Resources final : public lithe::ResourceProvider
{
public:
    Resources() noexcept
    {
        constexpr std::string_view kStart{"STATION 7"};
        std::copy(kStart.begin(), kStart.end(), mCallsign.begin());
    }

    const lithe::Bitmap* bitmap([[maybe_unused]] std::string_view name) const noexcept override
    {
        return nullptr;
    }

    lithe::MutableTextBuffer textBuffer(std::string_view name) const noexcept override
    {
        return name == "callsign" ? lithe::MutableTextBuffer{mCallsign}
                                  : lithe::MutableTextBuffer{};
    }

private:
    mutable std::array<char, kCallsignCapacity> mCallsign{};
};

} // namespace

int main()
{
    const auto golden = lithe::platform::parseDigest(proof::kGoldenText);
    if (!golden)
    {
        std::puts("FAIL: the embedded golden is not a golden");
        return 1;
    }

    std::vector<std::byte> storage(lithe::platform::HeadlessDisplay::requiredBytes(
        lithe::PixelFormat::rgb565, {kWidth, kHeight}));
    lithe::platform::HeadlessDisplay display{
        storage, lithe::PixelFormat::rgb565, {kWidth, kHeight}};
    Resources resources{};
    lithe::generated::WindowForm::Instance<> form{};
    if (!display.valid() || !form.build(lithe::font5x7(), &resources).ok())
    {
        std::puts("FAIL: the display or the generated form did not build");
        return 1;
    }
    lithe::Application application{display};
    lithe::platform::Session session{application, display};
    if (!application.push(*form.controller()) || !session.render())
    {
        std::puts("FAIL: the form did not render");
        return 1;
    }
    const auto digest = lithe::platform::digestFrame(display.surface());
    if (!digest || !lithe::platform::compareDigests(*golden, *digest).same)
    {
        std::puts("FAIL: the headless frame differs from the stored golden");
        return 1;
    }
    std::puts("PASS: generated 640x480 form rendered headless and matched its golden");
    return 0;
}
