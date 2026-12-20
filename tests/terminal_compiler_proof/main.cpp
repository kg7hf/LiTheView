// SPDX-FileCopyrightText: 2026 Paul R. Decker
// SPDX-License-Identifier: GPL-3.0-only

// One program that includes every public LitheView header (lithe/lithe.hpp) and a
// designer-generated form. It exists to be compiled and linked under the terminal's compiler
// options; what it checks at run time is only that the form builds, takes a key and draws.

#include "lithe/layout.hpp"
#include "lithe/lithe.hpp"
#include "lithe/painter.hpp"
#include "main_form.hpp"

#include <array>
#include <cstddef>
#include <cstdio>
#include <string_view>

namespace
{

constexpr std::int32_t kWidth{480};
constexpr std::int32_t kHeight{272};
constexpr std::size_t kPixelCount{480U * 272U};
constexpr std::size_t kDeviceNameCapacity{24U};

class Resources final : public lithe::ResourceProvider
{
public:
    const lithe::Bitmap* bitmap([[maybe_unused]] std::string_view name) const noexcept override
    {
        return nullptr;
    }

    lithe::MutableTextBuffer textBuffer(std::string_view name) const noexcept override
    {
        return name == "device-name" ? lithe::MutableTextBuffer{mText} : lithe::MutableTextBuffer{};
    }

private:
    mutable std::array<char, kDeviceNameCapacity> mText{};
};

class Page final : public lithe::generated::MainForm::Instance<>
{
public:
    int opened{0};

protected:
    void onOpenButtonClicked() noexcept override
    {
        ++opened;
    }
};

std::array<lithe::Pixel, kPixelCount> gPixels{};

} // namespace

int main()
{
    Resources resources{};
    Page page{};
    if (!page.build(lithe::font5x7(), &resources))
    {
        std::puts("FAIL: the generated form did not build");
        return 1;
    }
    lithe::ViewController* controller = page.controller();
    if (controller == nullptr)
    {
        std::puts("FAIL: the form has no controller");
        return 1;
    }
    controller->activate();
    lithe::DamageTracker damage{};
    lithe::Painter painter{lithe::Surface{gPixels, kWidth, kHeight, kWidth}, damage};
    page.getRootPanel()->render(painter, {}, true);
    std::size_t painted{0};
    for (const lithe::Pixel pixel : gPixels)
    {
        painted += pixel == lithe::Pixel{} ? 0U : 1U;
    }
    if (painted == 0U || damage.empty())
    {
        std::puts("FAIL: the form drew nothing");
        return 1;
    }
    if (!controller->handleKey(lithe::Key::select) || page.opened != 1)
    {
        std::puts("FAIL: the focused button did not take the select key");
        return 1;
    }
    std::puts("PASS: generated form built, drew and took a key");
    return 0;
}
