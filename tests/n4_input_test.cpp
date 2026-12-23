// SPDX-FileCopyrightText: 2026 Paul R. Decker
// SPDX-License-Identifier: GPL-3.0-only

// N4 slice 1: the keys Home, End, Page up, Page down and Delete (C2), the mouse wheel (C3), the
// text caret (C5), label wrap (W4), the refused press of a disabled control (H6) and the grid (W6).

#include "lithe/lithe.hpp"

#include <array>
#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <string>
#include <string_view>
#include <tuple>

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

class Recorder final : public ControllerDelegate
{
public:
    std::size_t actions{0U};
    std::size_t refused{0U};
    const View* lastRefused{nullptr};
    std::size_t selections{0U};
    std::size_t lastSelection{GridView::kNoRow};
    std::size_t lastPrevious{GridView::kNoRow};
    std::size_t activations{0U};
    std::size_t lastActivated{GridView::kNoRow};
    std::size_t textChanges{0U};

    void onAction([[maybe_unused]] ViewController& controller,
                  [[maybe_unused]] ViewId action) noexcept override
    {
        ++actions;
    }
    void onBack([[maybe_unused]] ViewController& controller) noexcept override
    {
    }
    void onControlPressRefused([[maybe_unused]] ViewController& controller,
                               View& control) noexcept override
    {
        ++refused;
        lastRefused = &control;
    }
    void onControlSelectionChanged([[maybe_unused]] ViewController& controller,
                                   [[maybe_unused]] View& control,
                                   SelectionChange event) noexcept override
    {
        ++selections;
        lastSelection = event.index;
        lastPrevious = event.previousIndex;
    }
    void onControlItemActivated([[maybe_unused]] ViewController& controller,
                                [[maybe_unused]] View& control,
                                ItemActivation event) noexcept override
    {
        ++activations;
        lastActivated = event.index;
    }
    void onControlTextChanged([[maybe_unused]] ViewController& controller,
                              [[maybe_unused]] View& control,
                              [[maybe_unused]] TextChange event) noexcept override
    {
        ++textChanges;
    }
};

// --- keys (C2) -----------------------------------------------------------------------------

void testNewKeysDoNotMoveFocus()
{
    View root{{0, 0, 100, 40}};
    ButtonView first{{0, 0, 40, 20}, font5x7(), "a"};
    ButtonView second{{50, 0, 40, 20}, font5x7(), "b"};
    root.addSubview(first);
    root.addSubview(second);
    ViewController controller{root};
    controller.activate();
    for (const Key key : {Key::home, Key::end, Key::pageUp, Key::pageDown, Key::deleteKey})
    {
        check(!controller.handleKey(key), "a view that has no use for the key declines it");
        check(controller.focusedView() == &first, "and the focus stays where it was");
    }
}

// --- wheel (C3) ----------------------------------------------------------------------------

class WheelView final : public View
{
public:
    using View::View;
    std::int32_t last{0};
    std::size_t calls{0U};
    bool takes{true};
    bool handleScroll(std::int32_t delta) noexcept override
    {
        last = delta;
        ++calls;
        return takes;
    }
};

void testWheelRouting()
{
    WheelView outer{{0, 0, 100, 100}};
    WheelView inner{{10, 10, 40, 40}};
    outer.addSubview(inner);
    ButtonView button{{60, 10, 30, 30}, font5x7(), "b"};
    outer.addSubview(button);
    ViewController controller{outer};
    controller.activate();
    const View* const focused = controller.focusedView();

    check(controller.handleWheel({20, 20}, 120) && inner.calls == 1U && inner.last == 120 &&
              outer.calls == 0U,
          "the wheel goes to the deepest view under the pointer");
    inner.takes = false;
    check(controller.handleWheel({20, 20}, -240) && inner.calls == 2U && outer.calls == 1U &&
              outer.last == -240,
          "a view that declines passes it to its parent");
    check(controller.handleWheel({60, 10}, 120) && outer.calls == 2U,
          "a view with no scroll behaviour passes it up too: a button under the pointer");
    check(controller.focusedView() == focused, "the wheel changes no focus");
    outer.takes = false;
    check(!controller.handleWheel({20, 20}, 120), "nobody takes it: not handled");
    check(!controller.handleWheel({500, 500}, 120), "outside the root: not handled");
    outer.takes = true;
    check(!controller.handleWheel({20, 20}, 0), "a zero step is not a wheel step");

    inner.setEnabled(false);
    inner.takes = true;
    const std::size_t before = inner.calls;
    check(controller.handleWheel({20, 20}, 120) && inner.calls == before,
          "a disabled view is skipped; its parent gets the step");
    inner.setEnabled(true);
    inner.setVisible(false);
    check(controller.handleWheel({20, 20}, 120) && inner.calls == before,
          "a hidden view is skipped");
    inner.setVisible(true);

    controller.handlePointer({{62, 12}, PointerPhase::pressed, 0U});
    check(!controller.handleWheel({20, 20}, 120), "a held press refuses the wheel");
    controller.handlePointer({{62, 12}, PointerPhase::cancelled, 0U});
    check(controller.handleWheel({20, 20}, 120), "and after it ends the wheel works again");
}

// --- caret (C5) ----------------------------------------------------------------------------

struct Field
{
    std::array<char, 32> text{};
    std::array<char, 32> backup{};
    View root{{0, 0, 120, 60}};
    TextFieldView field;
    ButtonView other{{0, 30, 40, 20}, font5x7(), "o"};
    ViewController controller{root};

    explicit Field(bool transactional)
        : field({0, 0, 120, 24},
                font5x7(),
                text,
                0U,
                {},
                {},
                transactional ? std::span<char>{backup} : std::span<char>{})
    {
        root.addSubview(field);
        root.addSubview(other);
        std::ignore = controller.focus(field);
    }
    void type(std::u32string_view value)
    {
        for (const char32_t character : value)
        {
            check(controller.handleTextInput(character), "a character is typed");
        }
    }
};

void testCaretInsertAndDelete()
{
    Field f{true};
    check(f.controller.handleKey(Key::select) && f.field.editing(), "Select starts an edit");
    f.type(U"abcd");
    check(f.field.text() == "abcd" && f.field.caret() == 4U,
          "typing appends and the caret follows");
    check(f.controller.handleKey(Key::left) && f.controller.handleKey(Key::left) &&
              f.field.caret() == 2U && f.controller.focusedView() == &f.field,
          "Left moves the caret while editing and keeps the focus");
    f.type(U"X");
    check(f.field.text() == "abXcd" && f.field.caret() == 3U, "a character goes in at the caret");
    check(f.controller.handleKey(Key::home) && f.field.caret() == 0U, "Home goes to the start");
    check(f.controller.handleKey(Key::left) && f.field.caret() == 0U,
          "Left at the start stays and still keeps the focus");
    check(f.controller.handleKey(Key::deleteKey) && f.field.text() == "bXcd" &&
              f.field.caret() == 0U,
          "Delete removes the character after the caret");
    check(f.controller.handleKey(Key::end) && f.field.caret() == 4U, "End goes to the end");
    check(f.controller.handleKey(Key::right) && f.field.caret() == 4U &&
              f.controller.focusedView() == &f.field,
          "Right at the end stays and keeps the focus");
    check(!f.controller.handleKey(Key::deleteKey) || f.field.text() == "bXcd",
          "Delete at the end removes nothing");
    check(f.controller.handleKey(Key::left) && f.controller.handleKey(Key::left) &&
              f.controller.handleTextInput(U'\b') && f.field.text() == "bcd" &&
              f.field.caret() == 1U,
          "backspace removes the character before the caret");
    check(f.controller.handleKey(Key::home) && !f.controller.handleTextInput(U'\b') &&
              f.field.text() == "bcd",
          "backspace at the start removes nothing");
    check(f.controller.handleKey(Key::back) && !f.field.editing() && f.field.text().empty() &&
              f.field.caret() == 0U,
          "Back cancels the edit; the caret is at the end of the restored text");
}

void testCaretUtf8AndCapacity()
{
    Field f{true};
    check(f.controller.handleKey(Key::select), "edit starts");
    check(f.controller.handleTextInput(U'\u00e9') && f.controller.handleTextInput(U'e') &&
              f.field.text() == "\xc3\xa9"
                                "e" &&
              f.field.caret() == 3U,
          "a two-byte character takes two bytes of caret");
    check(f.controller.handleKey(Key::left) && f.field.caret() == 2U &&
              f.controller.handleKey(Key::left) && f.field.caret() == 0U,
          "Left steps over a whole character");
    check(f.controller.handleKey(Key::right) && f.field.caret() == 2U, "Right steps over it");
    check(f.controller.handleKey(Key::home) && f.controller.handleKey(Key::deleteKey) &&
              f.field.text() == "e",
          "Delete removes a whole character");
    check(f.field.setCaret(1U) && f.field.caret() == 1U && f.field.setCaret(99U) &&
              f.field.caret() == 1U,
          "setCaret clamps to the text");
    check(f.controller.handleKey(Key::home) && f.controller.handleTextInput(U'\u00e9') &&
              f.field.setCaret(1U) && f.field.caret() == 0U,
          "setCaret moves to a character boundary, never inside one");

    Field full{true};
    full.controller.handleKey(Key::select);
    const std::string thirtyOne(31U, 'z');
    full.type(std::u32string(31U, U'z'));
    check(full.controller.handleKey(Key::home) && !full.controller.handleTextInput(U'q') &&
              full.field.text() == thirtyOne,
          "a full field takes nothing at the caret either");
}

void testCaretKeysOutsideEditing()
{
    Field f{true};
    f.type(U"ab");
    check(f.field.text() == "ab" && f.field.editing(), "typing starts an edit by itself");
    f.controller.handleKey(Key::select); // commit
    check(!f.field.editing(), "Select commits");
    check(!f.controller.handleKey(Key::home) && !f.controller.handleKey(Key::deleteKey),
          "with an edit buffer the caret keys wait for an edit");
    check(f.controller.handleKey(Key::right) && f.controller.focusedView() == &f.other,
          "Right moves the focus when no edit is in progress");

    Field live{false};
    live.type(U"xyz");
    check(live.field.caret() == 3U && !live.field.editing(), "a live field has no edit state");
    check(live.controller.handleKey(Key::home) && live.field.caret() == 0U,
          "Home works on a live field");
    check(live.controller.handleKey(Key::deleteKey) && live.field.text() == "yz", "so does Delete");
    check(live.controller.handleKey(Key::right) && live.controller.focusedView() == &live.other,
          "Right still moves the focus on a live field");
    check(live.field.setText("new") && live.field.caret() == 3U,
          "setText puts the caret at the end");
    std::ignore = live.controller.focus(live.field);
    live.controller.handleKey(Key::home);
    live.type(U"A");
    check(live.field.text() == "Anew", "typing after Home inserts at the start");
}

// --- label wrap (W4) ------------------------------------------------------------------------

struct Canvas
{
    static constexpr std::int32_t kW = 80;
    static constexpr std::int32_t kH = 40;
    std::array<Rgb565Pixel, 80U * 40U> pixels{};
    DamageTracker damage{};
    void draw(View& root)
    {
        Painter painter{Surface{PixelSurface<PixelFormat::rgb565>{pixels, kW, kH, kW}}, damage};
        root.render(painter, {}, true);
    }
    bool inkIn(Rect area) const
    {
        const Rgb565Pixel background = pixels.front();
        for (std::int32_t y = area.y; y < area.bottom(); ++y)
        {
            for (std::int32_t x = area.x; x < area.right(); ++x)
            {
                if (pixels[detail::nonnegativeSize((y * kW) + x)] != background)
                {
                    return true;
                }
            }
        }
        return false;
    }
};

Style labelStyle()
{
    Style style{};
    style.background = Color::rgb(0x102030U);
    style.foreground = Color::rgb(0xffffffU);
    style.textAlign = {HorizontalAlign::left, VerticalAlign::top};
    return style;
}

void testLabelWrap()
{
    constexpr std::string_view kText{"alpha beta gamma delta epsilon"};
    LabelView label{{0, 0, 80, 40}, font5x7(), kText, labelStyle()};
    check(label.wrap() == TextWrap::none && label.maxLines() == 0U && !label.ellipsis(),
          "a label does not wrap unless asked");
    Canvas plain;
    plain.draw(label);
    const Rect secondLine{0, 10, 80, 8};
    check(!plain.inkIn(secondLine), "without wrap the text stays on one line");

    label.setWrap(TextWrap::word);
    Canvas wrapped;
    wrapped.draw(label);
    check(wrapped.inkIn(secondLine) && wrapped.inkIn({0, 20, 80, 8}),
          "with word wrap it flows onto the next lines");

    label.setMaxLines(2U);
    Canvas limited;
    limited.draw(label);
    check(limited.inkIn(secondLine) && !limited.inkIn({0, 20, 80, 8}),
          "a line limit stops it there");

    label.setEllipsis(true);
    Canvas dotted;
    dotted.draw(label);
    check(!(dotted.pixels == limited.pixels), "an ellipsis changes the last line");

    label.setWrap(TextWrap::character);
    check(label.wrap() == TextWrap::character, "wrap by character is accepted");
}

// --- refused press (H6) ---------------------------------------------------------------------

void testRefusedPress()
{
    View root{{0, 0, 120, 80}};
    ButtonView enabled{{0, 0, 50, 30}, font5x7(), "on"};
    ButtonView disabled{{60, 0, 50, 30}, font5x7(), "off"};
    LabelView label{{0, 40, 50, 20}, font5x7(), "text"};
    View group{{60, 40, 50, 30}};
    ButtonView inside{{0, 0, 40, 20}, font5x7(), "in"};
    root.addSubview(enabled);
    root.addSubview(disabled);
    root.addSubview(label);
    root.addSubview(group);
    group.addSubview(inside);
    disabled.setEnabled(false);
    group.setEnabled(false);
    Recorder recorder;
    ViewController controller{root, recorder};

    check(controller.handlePointer({{10, 10}, PointerPhase::pressed, 0U}),
          "an enabled press works");
    controller.handlePointer({{10, 10}, PointerPhase::released, 0U});
    check(recorder.refused == 0U && recorder.actions == 1U, "and reports no refusal");

    check(!controller.handlePointer({{70, 10}, PointerPhase::pressed, 0U}) &&
              recorder.refused == 1U && recorder.lastRefused == &disabled,
          "a press on a disabled button is refused and reported with that button");
    controller.handlePointer({{70, 10}, PointerPhase::released, 0U});
    check(recorder.refused == 1U && recorder.actions == 1U,
          "the release reports nothing and no action is sent");
    check(controller.focusedView() != &disabled, "a disabled control takes no focus");

    controller.handlePointer({{70, 45}, PointerPhase::pressed, 0U});
    check(recorder.refused == 2U && recorder.lastRefused == &inside,
          "a control under a disabled parent is refused too");
    controller.handlePointer({{10, 50}, PointerPhase::pressed, 0U});
    check(recorder.refused == 2U, "a press on a label is nothing to refuse");
    controller.handlePointer({{115, 75}, PointerPhase::pressed, 0U});
    check(recorder.refused == 2U, "nor is a press on empty ground");

    disabled.setVisible(false);
    controller.handlePointer({{70, 10}, PointerPhase::pressed, 0U});
    check(recorder.refused == 2U, "a hidden control is not there to refuse");

    ViewController quiet{root};
    check(!quiet.handlePointer({{70, 45}, PointerPhase::pressed, 0U}),
          "a controller with no delegate ignores it as before");
}

// --- grid (W6) --------------------------------------------------------------------------------

class Rows final : public GridProvider
{
public:
    std::size_t count{0U};
    std::uint32_t keyBase{1000U};
    mutable std::size_t cellCalls{0U};
    std::size_t rowCount() const noexcept override
    {
        return count;
    }
    std::string_view cell(std::size_t row, std::size_t column) const noexcept override
    {
        ++cellCalls;
        mText = std::to_string(row + keyShift) + (column == 0U ? "a" : "b");
        return mText;
    }
    std::uint32_t rowKey(std::size_t row) const noexcept override
    {
        return keyBase + detail::saturatingNarrow<std::uint32_t>(row);
    }
    std::size_t keyShift{0U};

private:
    mutable std::string mText;
};

constexpr std::string_view kColumns{"No:40|Name"};

struct GridRig
{
    View root{{0, 0, 120, 100}};
    Rows rows;
    GridView grid{{0, 0, 120, 100}, font5x7(), kColumns, 10U};
    Recorder recorder;
    ViewController controller{root, recorder};
    GridRig()
    {
        root.addSubview(grid);
        grid.setProvider(&rows);
        controller.activate();
    }
};

void testGridGeometry()
{
    GridRig rig;
    rig.rows.count = 40U;
    rig.grid.refresh();
    // 100 px high, a 10 px header and 10 px rows: nine whole rows.
    check(rig.grid.visibleRowCount() == 9U && rig.grid.rowCount() == 40U &&
              rig.grid.columnCount() == 2U,
          "the grid counts its whole rows under the header");
    check(!rig.grid.selectedRow().has_value(), "nothing is selected until a press or a key");
    check(!rig.grid.rowAt({5, 5}).has_value(), "the header is no row");
    check(rig.grid.rowAt({5, 10}) == std::optional<std::size_t>{0U} &&
              rig.grid.rowAt({5, 29}) == std::optional<std::size_t>{1U},
          "rows start under the header");
    check(!rig.grid.rowAt({-1, 20}).has_value() && !rig.grid.rowAt({5, 100}).has_value(),
          "nothing outside the frame is a row");
    rig.grid.scrollToRow(100U);
    check(rig.grid.firstVisibleRow() == 31U, "scrolling stops when the last row is in view");
    rig.grid.scrollToRow(5U);
    check(rig.grid.firstVisibleRow() == 5U &&
              rig.grid.rowAt({5, 10}) == std::optional<std::size_t>{5U},
          "a scrolled grid maps points to its first row");
}

void testGridBounds()
{
    GridRig rig;
    for (const std::size_t count : {std::size_t{0U},
                                    std::size_t{1U},
                                    std::size_t{9U},
                                    std::size_t{10U},
                                    GridView::kMaximumRows,
                                    GridView::kMaximumRows + 100U})
    {
        rig.rows.count = count;
        rig.grid.refresh();
        const std::size_t shown = std::min(count, GridView::kMaximumRows);
        check(rig.grid.rowCount() == shown, "the row count is the provider's, bounded");
        rig.grid.scrollToRow(GridView::kMaximumRows);
        check(rig.grid.firstVisibleRow() ==
                  (shown > rig.grid.visibleRowCount() ? shown - rig.grid.visibleRowCount() : 0U),
              "the scroll position stops at the last whole page");
        check(rig.controller.handleKey(Key::end) == (shown != 0U), "End needs rows");
        std::ignore = rig.grid.selectRow(std::nullopt);
        check(rig.controller.handleKey(Key::home) == (shown != 0U), "Home needs rows");
        check(shown == 0U || rig.grid.selectedRow() == std::optional<std::size_t>{0U},
              "Home selects the first row");
        rig.grid.scrollToRow(0U);
    }
    rig.rows.count = 3U;
    rig.grid.refresh();
    check(rig.grid.selectRow(2U) && rig.grid.selectedRow() == std::optional<std::size_t>{2U} &&
              !rig.grid.selectRow(3U),
          "selectRow refuses a row that does not exist");
    GridView bare{{0, 0, 50, 50}, font5x7()};
    check(bare.rowCount() == 0U && bare.columnCount() == 0U && !bare.selectedRow().has_value(),
          "a grid with no provider and no columns is empty");
}

void testGridKeys()
{
    GridRig rig;
    rig.rows.count = 40U;
    rig.grid.refresh();
    check(rig.controller.focusedView() == &rig.grid, "the grid takes the focus");
    check(rig.controller.handleKey(Key::down) &&
              rig.grid.selectedRow() == std::optional<std::size_t>{0U} &&
              rig.recorder.selections == 1U && rig.recorder.lastSelection == 0U &&
              rig.recorder.lastPrevious == GridView::kNoRow,
          "the first Down selects the first visible row and reports it, with no previous row");
    check(rig.controller.handleKey(Key::down) && rig.controller.handleKey(Key::down) &&
              rig.grid.selectedRow() == std::optional<std::size_t>{2U} &&
              rig.recorder.lastPrevious == 1U,
          "Down moves one row");
    check(rig.controller.handleKey(Key::pageDown) &&
              rig.grid.selectedRow() == std::optional<std::size_t>{11U} &&
              rig.grid.firstVisibleRow() == 3U,
          "Page down moves a page and scrolls to keep the row in view");
    check(rig.controller.handleKey(Key::end) &&
              rig.grid.selectedRow() == std::optional<std::size_t>{39U} &&
              rig.grid.firstVisibleRow() == 31U,
          "End selects the last row and shows it");
    check(rig.controller.handleKey(Key::down) &&
              rig.grid.selectedRow() == std::optional<std::size_t>{39U},
          "Down at the end stays and is still handled: no wrap, no focus change");
    check(rig.controller.handleKey(Key::pageUp) &&
              rig.grid.selectedRow() == std::optional<std::size_t>{30U},
          "Page up moves back a page");
    check(rig.controller.handleKey(Key::home) &&
              rig.grid.selectedRow() == std::optional<std::size_t>{0U} &&
              rig.grid.firstVisibleRow() == 0U,
          "Home selects the first row and shows it");
    const std::size_t selections = rig.recorder.selections;
    check(rig.controller.handleKey(Key::home) && rig.recorder.selections == selections,
          "moving to the row already selected reports nothing");
    check(rig.controller.handleKey(Key::select) && rig.recorder.activations == 1U &&
              rig.recorder.lastActivated == 0U,
          "Select activates the selected row");
    check(!rig.grid.handleKey(Key::left) && !rig.grid.handleKey(Key::right),
          "Left and right are the focus's, not the grid's");
}

void testGridWheel()
{
    GridRig rig;
    rig.rows.count = 40U;
    rig.grid.refresh();
    check(rig.controller.handleWheel({30, 50}, -120) && rig.grid.firstVisibleRow() == 3U,
          "a notch down scrolls three rows");
    check(rig.controller.handleWheel({30, 50}, 120) && rig.grid.firstVisibleRow() == 0U,
          "a notch up scrolls back");
    check(rig.controller.handleWheel({30, 50}, 40) && rig.grid.firstVisibleRow() == 0U,
          "a finer wheel still takes the step it is given");
    check(rig.controller.handleWheel({30, 50}, -30) && rig.grid.firstVisibleRow() == 3U,
          "a fraction of a notch moves one notch's worth, never nothing");
    rig.grid.scrollToRow(100U);
    check(rig.controller.handleWheel({30, 50}, -120) && rig.grid.firstVisibleRow() == 31U,
          "at the end the grid still takes the wheel and stays");
    check(!rig.recorder.selections && rig.controller.focusedView() == &rig.grid &&
              !rig.grid.selectedRow().has_value(),
          "the wheel selects nothing");
    rig.rows.count = 5U;
    rig.grid.refresh();
    check(!rig.controller.handleWheel({30, 50}, -120),
          "a grid whose rows all fit leaves the wheel to its parent");
}

void testGridPress()
{
    GridRig rig;
    rig.rows.count = 40U;
    rig.grid.refresh();
    // A tap: press and release on the third row (y 30..39).
    check(rig.controller.handlePointer({{20, 35}, PointerPhase::pressed, 0U, 0U}),
          "a press on a row is taken");
    check(rig.recorder.selections == 0U, "and selects nothing yet");
    check(rig.controller.handlePointer({{20, 35}, PointerPhase::released, 0U, 10U}) &&
              rig.grid.selectedRow() == std::optional<std::size_t>{2U} &&
              rig.recorder.selections == 1U && rig.recorder.activations == 1U &&
              rig.recorder.lastActivated == 2U,
          "a release on the same row selects it and activates it, once");
    // A second tap on the selected row activates again and reports no new selection.
    rig.controller.handlePointer({{20, 35}, PointerPhase::pressed, 0U, 20U});
    rig.controller.handlePointer({{20, 35}, PointerPhase::released, 0U, 30U});
    check(rig.recorder.selections == 1U && rig.recorder.activations == 2U,
          "a tap on the selected row activates it again");
    // A tap that slides off its row is nothing.
    rig.controller.handlePointer({{20, 55}, PointerPhase::pressed, 0U, 40U});
    rig.controller.handlePointer({{20, 85}, PointerPhase::moved, 0U, 50U});
    rig.controller.handlePointer({{20, 85}, PointerPhase::released, 0U, 60U});
    check(rig.recorder.selections == 1U && rig.recorder.activations == 2U,
          "a press that ends on another row selects nothing");
    // A tap on the header.
    rig.controller.handlePointer({{20, 5}, PointerPhase::pressed, 0U, 70U});
    rig.controller.handlePointer({{20, 5}, PointerPhase::released, 0U, 80U});
    check(rig.recorder.selections == 1U && rig.recorder.activations == 2U, "the header is no row");
    // Below the last row.
    rig.rows.count = 2U;
    rig.grid.refresh();
    rig.controller.handlePointer({{20, 70}, PointerPhase::pressed, 0U, 90U});
    rig.controller.handlePointer({{20, 70}, PointerPhase::released, 0U, 100U});
    check(rig.recorder.activations == 2U, "ground below the last row is no row");
}

void testGridDrag()
{
    GridRig rig;
    rig.rows.count = 40U;
    rig.grid.refresh();
    rig.controller.handlePointer({{20, 80}, PointerPhase::pressed, 0U, 0U});
    rig.controller.handlePointer({{20, 78}, PointerPhase::moved, 0U, 10U});
    check(rig.grid.firstVisibleRow() == 0U, "a small movement is still a tap, not a scroll");
    rig.controller.handlePointer({{20, 50}, PointerPhase::moved, 0U, 20U});
    check(rig.grid.firstVisibleRow() == 3U,
          "dragging up 30 px at 10 px a row moves the content three rows");
    rig.controller.handlePointer({{20, 20}, PointerPhase::moved, 0U, 30U});
    check(rig.grid.firstVisibleRow() == 6U, "and keeps following the finger");
    rig.controller.handlePointer({{20, 20}, PointerPhase::released, 0U, 40U});
    check(rig.recorder.selections == 0U && rig.recorder.activations == 0U &&
              !rig.grid.selectedRow().has_value(),
          "a drag selects and activates nothing");
    rig.controller.handlePointer({{20, 20}, PointerPhase::pressed, 0U, 50U});
    rig.controller.handlePointer({{20, 120}, PointerPhase::moved, 0U, 60U});
    check(rig.grid.firstVisibleRow() == 0U, "dragging down past the top stops at the first row");
    rig.controller.handlePointer({{20, 120}, PointerPhase::cancelled, 0U, 70U});
    check(rig.recorder.activations == 0U, "a cancelled drag does nothing more");
}

void testGridRefreshKeepsSelectionByKey()
{
    GridRig rig;
    rig.rows.count = 10U;
    rig.grid.refresh();
    check(rig.grid.selectRow(4U), "select row 4");
    // Three rows arrive above it: the keys of the old rows shift down by three places.
    rig.rows.keyBase = 997U;
    rig.rows.count = 13U;
    rig.grid.refresh();
    check(rig.grid.selectedRow() == std::optional<std::size_t>{7U},
          "the selection stays on its row when rows arrive above it");
    rig.rows.keyBase = 1000U;
    rig.rows.count = 3U;
    rig.grid.refresh();
    check(!rig.grid.selectedRow().has_value(), "it clears when its row is gone");
    check(rig.recorder.selections == 0U, "a refresh reports no event");
    check(rig.grid.selectRow(1U) && rig.recorder.selections == 0U,
          "nor does a programmatic selection");
}

void testGridDisabledAndStyle()
{
    GridRig rig;
    rig.rows.count = 12U;
    rig.grid.refresh();
    rig.grid.setEnabled(false);
    check(!rig.controller.handleKey(Key::down) && !rig.controller.handleWheel({30, 50}, -120),
          "a disabled grid takes no key and no wheel");
    rig.recorder.refused = 0U;
    rig.controller.handlePointer({{20, 35}, PointerPhase::pressed, 0U, 0U});
    check(rig.recorder.refused == 1U && rig.recorder.lastRefused == &rig.grid,
          "a press on a disabled grid is a refused press");
}

void testGridAsksOnlyForWhatItDraws()
{
    GridRig rig;
    rig.rows.count = 40000U;
    rig.grid.refresh();
    Canvas canvas;
    GridView small{{0, 0, 80, 40}, font5x7(), kColumns, 10U};
    small.setProvider(&rig.rows);
    rig.rows.cellCalls = 0U;
    canvas.draw(small);
    // 40 px: a header and three rows of two cells.
    check(rig.rows.cellCalls == 6U, "drawing fetches only the cells that are shown");
    rig.rows.cellCalls = 0U;
    small.scrollToRow(30000U);
    canvas.draw(small);
    check(rig.rows.cellCalls == 6U && small.firstVisibleRow() == 30000U,
          "wherever it is scrolled to");
}

void testGridColumns()
{
    GridView grid{{0, 0, 200, 80}, font5x7(), "Time:50|Station|Summary:0:r|:30:c|x:abc"};
    check(grid.columnCount() == 5U, "the column text names five columns");
    const GridColumn first = grid.column(0U);
    const GridColumn second = grid.column(1U);
    const GridColumn third = grid.column(2U);
    const GridColumn fourth = grid.column(3U);
    const GridColumn fifth = grid.column(4U);
    check(first.title == "Time" && first.width == 50U && first.align == HorizontalAlign::left,
          "title and width");
    check(second.title == "Station" && second.width == 0U, "a bare title shares the rest");
    check(third.title == "Summary" && third.width == 0U && third.align == HorizontalAlign::right,
          "an alignment after a zero width");
    check(fourth.title.empty() && fourth.width == 30U && fourth.align == HorizontalAlign::center,
          "an empty title with a width and centered");
    check(fifth.width == 0U && grid.column(9U).title.empty(),
          "bad digits count as no width; a missing column is empty");
    GridView headerless{{0, 0, 100, 40}, font5x7(), "|:20", 10U};
    check(headerless.columnCount() == 2U && headerless.visibleRowCount() == 4U,
          "all titles empty: no header row");
    GridView many{{0, 0, 100, 40}, font5x7(), "a|b|c|d|e|f|g|h|i|j"};
    check(many.columnCount() == GridView::kMaximumColumns, "columns are bounded");
}

} // namespace

int main()
{
    testNewKeysDoNotMoveFocus();
    testWheelRouting();
    testCaretInsertAndDelete();
    testCaretUtf8AndCapacity();
    testCaretKeysOutsideEditing();
    testLabelWrap();
    testRefusedPress();
    testGridGeometry();
    testGridBounds();
    testGridKeys();
    testGridWheel();
    testGridPress();
    testGridDrag();
    testGridRefreshKeepsSelectionByKey();
    testGridDisabledAndStyle();
    testGridAsksOnlyForWhatItDraws();
    testGridColumns();
    if (failures != 0)
    {
        std::printf("%d failure(s)\n", failures);
        return 1;
    }
    std::printf("n4 input: ok\n");
    return 0;
}
