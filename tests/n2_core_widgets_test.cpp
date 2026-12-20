// SPDX-FileCopyrightText: 2026 Paul R. Decker
// SPDX-License-Identifier: GPL-3.0-only

// N2 Core and widget changes for the first terminal page: Tab keys and public
// focus calls (C2, C4), the raised child limit with a linear focus walk (C1),
// repaint of in-place text rewrites (W2) and raw text without entity decoding (W5).

#include "lithe/lithe.hpp"

#include <array>
#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <memory>
#include <string_view>
#include <vector>

namespace
{
int failures{0};

void check(bool value, const char* message)
{
    if (!value)
    {
        std::printf("FAIL: %s\n", message);
        ++failures;
    }
}

using namespace lithe;

constexpr std::int32_t kWidth = 96;
constexpr std::int32_t kHeight = 16;
constexpr std::size_t kPixelCount = 96U * 16U;

struct Canvas
{
    std::array<Rgb565Pixel, kPixelCount> pixels{};
    DamageTracker damage{};

    void draw(View& root, bool force = false)
    {
        Painter painter{Surface{PixelSurface<PixelFormat::rgb565>{pixels, kWidth, kHeight, kWidth}},
                        damage};
        root.render(painter, {}, force);
    }
    bool sameAs(const Canvas& other) const
    {
        return pixels == other.pixels;
    }
};

bool anyInk(const Canvas& canvas)
{
    for (const Rgb565Pixel pixel : canvas.pixels)
    {
        if (pixel != canvas.pixels.front())
        {
            return true;
        }
    }
    return false;
}

Style opaque()
{
    Style style{};
    style.background = Color::rgb(0x102030U);
    return style;
}

struct Row
{
    View root{{0, 0, 640, 480}};
    std::vector<std::unique_ptr<ButtonView>> buttons;

    explicit Row(std::size_t count)
    {
        std::int32_t x = 0;
        std::int32_t y = 0;
        for (std::size_t index = 0; index < count; ++index)
        {
            buttons.push_back(std::make_unique<ButtonView>(Rect{x, y, 18, 18}, font5x7(), "b"));
            x += 20;
            if (x >= 320)
            {
                x = 0;
                y += 20;
            }
        }
    }
    std::size_t attach()
    {
        std::size_t added = 0;
        for (auto& button : buttons)
        {
            if (!root.addSubview(*button))
            {
                break;
            }
            ++added;
        }
        return added;
    }
    std::size_t indexOf(const View* view) const
    {
        for (std::size_t index = 0; index < buttons.size(); ++index)
        {
            if (buttons[index].get() == view)
            {
                return index;
            }
        }
        return buttons.size();
    }
};

void testTabKeys()
{
    Row row{3};
    check(row.attach() == 3U, "tab test children attach");
    ViewController controller{row.root};
    controller.activate();
    check(row.indexOf(controller.focusedView()) == 0U, "activate focuses the first view");
    check(controller.handleKey(Key::tab), "Tab is handled");
    check(row.indexOf(controller.focusedView()) == 1U, "Tab moves focus to the next view");
    check(controller.handleKey(Key::tab) && row.indexOf(controller.focusedView()) == 2U,
          "Tab moves on");
    check(controller.handleKey(Key::tab) && row.indexOf(controller.focusedView()) == 0U,
          "Tab wraps to the first view");
    check(controller.handleKey(Key::backTab) && row.indexOf(controller.focusedView()) == 2U,
          "BackTab wraps to the last view");
    check(controller.handleKey(Key::backTab) && row.indexOf(controller.focusedView()) == 1U,
          "BackTab moves to the previous view");

    View empty{{0, 0, 10, 10}};
    ViewController none{empty};
    check(!none.handleKey(Key::tab) && !none.handleKey(Key::backTab),
          "Tab with nothing focusable is not handled");
}

void testPublicFocusCalls()
{
    Row row{4};
    check(row.attach() == 4U, "focus test children attach");
    ViewController controller{row.root};
    check(controller.focusedView() == nullptr, "nothing is focused before the first call");
    check(controller.focusNext() == FocusResult::focused &&
              row.indexOf(controller.focusedView()) == 0U,
          "focusNext from no focus selects the first view");
    check(controller.focusNext() == FocusResult::focused &&
              row.indexOf(controller.focusedView()) == 1U,
          "focusNext selects the next view");
    check(controller.focusPrevious() == FocusResult::focused &&
              row.indexOf(controller.focusedView()) == 0U,
          "focusPrevious selects the previous view");
    check(controller.focusPrevious() == FocusResult::focused &&
              row.indexOf(controller.focusedView()) == 3U,
          "focusPrevious wraps to the last view");
    check(controller.focus(*row.buttons[1]) == FocusResult::focused &&
              controller.focusedView() == row.buttons[1].get() && row.buttons[1]->focused() &&
              !row.buttons[3]->focused(),
          "focus(view) moves focus there and clears the old view");
    row.buttons[2]->setEnabled(false);
    check(controller.focus(*row.buttons[2]) == FocusResult::notFocusable &&
              controller.focusedView() == row.buttons[1].get(),
          "focus(view) refuses a disabled view and keeps the focus");
    ButtonView outsider{{0, 0, 10, 10}, font5x7(), "x"};
    check(controller.focus(outsider) == FocusResult::notFocusable &&
              controller.focusedView() == row.buttons[1].get(),
          "focus(view) refuses a view outside the root");
    row.buttons[2]->setEnabled(true);
    row.buttons[3]->setVisible(false);
    check(controller.focusNext() == FocusResult::focused &&
              controller.focusedView() == row.buttons[2].get() &&
              controller.focusNext() == FocusResult::focused &&
              controller.focusedView() == row.buttons[0].get(),
          "focus calls skip a hidden view");
    View empty{{0, 0, 10, 10}};
    ViewController none{empty};
    check(none.focusNext() == FocusResult::nothingFocusable &&
              none.focusPrevious() == FocusResult::nothingFocusable,
          "focus calls report nothing focusable");
}

void testManyChildren()
{
    constexpr std::size_t kMany = 100;
    static_assert(kMany > 16U, "the old child limit was 16");
    Row row{kMany};
    check(row.attach() == kMany && row.root.subviewCount() == kMany,
          "a parent takes more than 16 children");
    std::vector<std::unique_ptr<ButtonView>> extra;
    std::size_t refused = 0;
    for (std::size_t index = 0; index < config::kMaxChildren; ++index)
    {
        extra.push_back(std::make_unique<ButtonView>(Rect{0, 0, 4, 4}, font5x7(), "e"));
        if (!row.root.addSubview(*extra.back()))
        {
            ++refused;
        }
    }
    check(refused > 0U && row.root.subviewCount() == config::kMaxChildren,
          "the child limit still stops at the configured maximum");

    // Focus walk over the first 64 focusable views (the focus list bound) in child order.
    ViewController controller{row.root};
    controller.activate();
    bool inOrder = row.indexOf(controller.focusedView()) == 0U;
    for (std::size_t step = 1; step < config::kMaxFocusableViews && inOrder; ++step)
    {
        inOrder = controller.handleKey(Key::tab) && row.indexOf(controller.focusedView()) == step;
    }
    check(inOrder, "Tab visits many children in child order");
}

void testInPlaceRepaint()
{
    std::array<char, 8> buffer{'A', 'A', 'A', 'A', 'A', 'A', 'A', 'A'};
    LabelView label{
        {0, 0, kWidth, kHeight}, font5x7(), std::string_view{buffer.data(), 4}, opaque()};
    Canvas live;
    live.draw(label);
    check(anyInk(live), "the label draws its text");

    buffer[1] = 'B';
    buffer[2] = 'C';
    label.setText(std::string_view{buffer.data(), 4}); // same pointer, same length
    live.draw(label);

    LabelView fresh{
        {0, 0, kWidth, kHeight}, font5x7(), std::string_view{buffer.data(), 4}, opaque()};
    Canvas expected;
    expected.draw(fresh);
    check(live.sameAs(expected), "a label rewritten in place repaints to the new content");

    ButtonView button{
        {0, 0, kWidth, kHeight}, font5x7(), std::string_view{buffer.data(), 4}, {}, opaque()};
    Canvas liveButton;
    liveButton.draw(button);
    buffer[0] = 'Z';
    button.setText(std::string_view{buffer.data(), 4});
    liveButton.draw(button);
    ButtonView freshButton{
        {0, 0, kWidth, kHeight}, font5x7(), std::string_view{buffer.data(), 4}, {}, opaque()};
    Canvas expectedButton;
    expectedButton.draw(freshButton);
    check(liveButton.sameAs(expectedButton),
          "a button text rewritten in place repaints to the new content");

    std::array<char, 4> detail{'1', '2', '3', '4'};
    ButtonView detailed{{0, 0, kWidth, kHeight}, font5x7(), "x", {detail.data(), 4}, opaque()};
    Canvas liveDetail;
    liveDetail.draw(detailed);
    detail[3] = '9';
    detailed.setDetail({detail.data(), 4});
    liveDetail.draw(detailed);
    ButtonView freshDetailed{{0, 0, kWidth, kHeight}, font5x7(), "x", {detail.data(), 4}, opaque()};
    Canvas expectedDetail;
    expectedDetail.draw(freshDetailed);
    check(liveDetail.sameAs(expectedDetail),
          "a button detail rewritten in place repaints to the new content");
}

void testRawText()
{
    // Decoded, "&amp;" is one ampersand; raw, it is five characters.
    TextLayoutOptions decoded{};
    TextLayoutOptions raw{};
    raw.rawText = true;
    const Size unbounded{4096, 4096};
    const TextMetrics decodedMetrics =
        Painter::measureTextLayout("&amp;", font5x7(), unbounded, decoded);
    const TextMetrics rawMetrics = Painter::measureTextLayout("&amp;", font5x7(), unbounded, raw);
    check(rawMetrics.width > decodedMetrics.width, "raw text measures every character");
    check(Painter::measureTextLayout("a<b", font5x7(), unbounded, raw).width ==
              Painter::measureTextLayout("a<b", font5x7(), unbounded, decoded).width,
          "a lone < measures the same either way");

    // A raw label shows "&amp;" literally: the same pixels as decoded "&amp;amp;".
    LabelView rawLabel{{0, 0, kWidth, kHeight}, font5x7(), "&amp;"};
    rawLabel.setRawText(true);
    check(rawLabel.rawText(), "raw text can be selected on a label");
    Canvas shownRaw;
    shownRaw.draw(rawLabel);
    LabelView escaped{{0, 0, kWidth, kHeight}, font5x7(), "&amp;amp;"};
    Canvas shownEscaped;
    shownEscaped.draw(escaped);
    check(shownRaw.sameAs(shownEscaped), "raw text draws the entity literally");

    LabelView plain{{0, 0, kWidth, kHeight}, font5x7(), "&amp;"};
    Canvas shownDecoded;
    shownDecoded.draw(plain);
    check(!shownDecoded.sameAs(shownRaw), "decoding stays the default");

    rawLabel.setRawText(false);
    Canvas shownBack;
    shownBack.draw(rawLabel);
    check(shownBack.sameAs(shownDecoded), "switching raw text off repaints decoded");
}
} // namespace

int main()
{
    testTabKeys();
    testPublicFocusCalls();
    testManyChildren();
    testInPlaceRepaint();
    testRawText();
    return failures == 0 ? 0 : 1;
}
