// SPDX-FileCopyrightText: 2026 Paul R. Decker
// SPDX-License-Identifier: GPL-3.0-only

#include "lithe/layout.hpp"

#include <array>
#include <cstdio>

namespace
{
int failures{0};
void check(bool condition, const char* message)
{
    if (!condition)
    {
        std::printf("FAIL: %s\n", message);
        ++failures;
    }
}

constexpr std::int32_t kSide = 160;
constexpr std::size_t kPixelCount = 160U * 160U;
using Pixels = std::array<lithe::Pixel, kPixelCount>;

const lithe::Style kPanel{.background = lithe::Color::rgb(0x113355U)};
const lithe::Style kTransparent{.foreground = lithe::Color::rgb(0xffffffU)};
const lithe::Style kBar{.background = lithe::Color::rgb(0x000000U),
                        .foreground = lithe::Color::rgb(0xffffffU),
                        .accent = lithe::Color::rgb(0x00cc44U)};

// Two independent changes, one to a transparent label and one to a progress bar
// beside it, must repaint exactly what a full repaint would.
void changeBoth(lithe::View& root,
                lithe::LabelView& label,
                lithe::ProgressView& bar,
                const char* what)
{
    Pixels pixels{};
    lithe::DamageTracker damage;
    lithe::Painter painter{{pixels, kSide, kSide, kSide}, damage};
    root.render(painter, {}, true);
    const Pixels before = pixels;
    label.setText("88");
    bar.setValue(80);
    root.render(painter);
    const Pixels incremental = pixels;
    check(incremental != before, what);
    root.render(painter, {}, true);
    check(pixels == incremental, what);
}
void changeBarThenLabel(lithe::View& root,
                        lithe::LabelView& label,
                        lithe::ProgressView& bar,
                        const char* what)
{
    Pixels pixels{};
    lithe::DamageTracker damage;
    lithe::Painter painter{{pixels, kSide, kSide, kSide}, damage};
    root.render(painter, {}, true);
    const Pixels before = pixels;
    bar.setValue(80);
    label.setText("88");
    root.render(painter);
    const Pixels incremental = pixels;
    check(incremental != before, what);
    root.render(painter, {}, true);
    check(pixels == incremental, what);
}

void siblingsInRoot()
{
    lithe::View root{{0, 0, kSide, kSide}, kPanel};
    lithe::LabelView label{{100, 10, 40, 20}, lithe::font5x7(), "50", kTransparent};
    lithe::ProgressView bar{{10, 10, 80, 20}, 50, kBar};
    root.addSubview(label);
    root.addSubview(bar);
    changeBoth(root, label, bar, "label then bar in one root repaint like a full repaint");
}
void siblingsInRootBarFirst()
{
    lithe::View root{{0, 0, kSide, kSide}, kPanel};
    lithe::LabelView label{{100, 10, 40, 20}, lithe::font5x7(), "50", kTransparent};
    lithe::ProgressView bar{{10, 10, 80, 20}, 50, kBar};
    root.addSubview(bar);
    root.addSubview(label);
    changeBarThenLabel(root, label, bar, "bar then label in one root repaint like a full repaint");
}
void siblingsInPanel()
{
    lithe::View root{{0, 0, kSide, kSide}, kPanel};
    lithe::View panel{{10, 40, 140, 60}, {.background = lithe::Color::rgb(0x442211U)}};
    lithe::LabelView label{{100, 10, 30, 20}, lithe::font5x7(), "50", kTransparent};
    lithe::ProgressView bar{{5, 10, 80, 20}, 50, kBar};
    root.addSubview(panel);
    panel.addSubview(label);
    panel.addSubview(bar);
    changeBoth(root, label, bar, "siblings inside a panel repaint like a full repaint");
}
} // namespace

int main()
{
    siblingsInRoot();
    siblingsInRootBarFirst();
    siblingsInPanel();
    if (failures != 0)
    {
        std::printf("%d transparent sibling checks failed\n", failures);
        return 1;
    }
    std::printf("PASS: transparent sibling checks\n");
    return 0;
}
