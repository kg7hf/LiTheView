// SPDX-FileCopyrightText: 2026 Paul R. Decker
// SPDX-License-Identifier: GPL-3.0-only

// N4 slice 1 widgets on the headless platform at 480x272 RGB565, compared with the checksum
// goldens in tests/headless-goldens: the grid (header, rows from a provider, scrolling by wheel,
// selection, the scroll indicator), the text caret in the middle of a field wider than its text,
// a wrapped label with a line limit and an ellipsis, and a refused press on a disabled button.
//
// argv[1] is the golden folder, argv[2] the folder that receives the frames of a failure.
// LITHE_UPDATE_GOLDENS=1 rewrites the goldens.

#include "lithe/application.hpp"
#include "lithe/controller.hpp"
#include "lithe/detail/index.hpp"
#include "lithe/font.hpp"
#include "lithe/grid_view.hpp"
#include "lithe/platform/golden_files.hpp"
#include "lithe/platform/headless.hpp"
#include "lithe/widgets.hpp"

#include <array>
#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <filesystem>
#include <span>
#include <string>
#include <string_view>
#include <vector>

namespace
{

using namespace lithe;
using namespace lithe::platform;

constexpr std::int32_t kWidth{480};
constexpr std::int32_t kHeight{272};

int gFailures{0};

void expect(bool condition, const std::string& message)
{
    if (!condition)
    {
        std::printf("FAIL: %s\n", message.c_str());
        ++gFailures;
    }
}

class Heard final : public GridProvider
{
public:
    std::size_t rowCount() const noexcept override
    {
        return 60U;
    }
    std::string_view cell(std::size_t row, std::size_t column) const noexcept override
    {
        static constexpr std::array<std::string_view, 4> kStations{
            "K7ABC", "W1XYZ", "N3NEW", "KG7HF"};
        static constexpr std::array<std::string_view, 3> kKinds{
            "Call to N3NEW", "Sounding", "Partial frame & noise"};
        mText.clear();
        switch (column)
        {
        case 0U:
            mText = "12:" + std::string(row < 10U ? "0" : "") + std::to_string(row);
            break;
        case 1U:
            mText = std::string{kStations[row % kStations.size()]};
            break;
        default:
            mText = std::string{kKinds[row % kKinds.size()]};
            break;
        }
        return mText;
    }

private:
    mutable std::string mText;
};

class Page final : public ControllerDelegate
{
public:
    Page()
    {
        mRoot.addSubview(mGrid);
        mRoot.addSubview(mField);
        mRoot.addSubview(mLabel);
        mRoot.addSubview(mButton);
        mRoot.addSubview(mReason);
        mButton.setEnabled(false);
        mLabel.setWrap(TextWrap::word);
        mLabel.setMaxLines(3U);
        mLabel.setEllipsis(true);
        mGrid.setProvider(&mHeard);
    }

    void onAction([[maybe_unused]] ViewController& controller,
                  [[maybe_unused]] ViewId action) noexcept override
    {
    }
    void onBack([[maybe_unused]] ViewController& controller) noexcept override
    {
    }
    void onControlPressRefused([[maybe_unused]] ViewController& controller,
                               View& control) noexcept override
    {
        if (&control == &mButton)
        {
            ++refused;
            mReason.setText("Receive only: TX is off.");
        }
    }
    void onControlItemActivated([[maybe_unused]] ViewController& controller,
                                [[maybe_unused]] View& control,
                                ItemActivation event) noexcept override
    {
        activated = event.index;
    }

    ViewController& controller() noexcept
    {
        return mController;
    }

    std::size_t refused{0U};
    std::size_t activated{GridView::kNoRow};

private:
    static Style panel() noexcept
    {
        Style style{};
        style.background = Color::rgb(0x182030U);
        style.foreground = Color::rgb(0xe8ecf4U);
        style.accent = Color::rgb(0x2d6cdfU);
        style.border = Color::rgb(0x44506cU);
        return style;
    }
    static Style labelStyle() noexcept
    {
        Style style = panel();
        style.textAlign = {HorizontalAlign::left, VerticalAlign::top};
        return style;
    }

    View mRoot{{0, 0, kWidth, kHeight}, panel()};
    Heard mHeard;
    GridView mGrid{{4, 4, 320, 264}, terminalSans11(), "Time:52|Station:80|Heard", 13U, panel()};
    std::array<char, 40> mBuffer{};
    std::array<char, 40> mBackup{};
    TextFieldView mField{
        {334, 4, 142, 24}, terminalSans11(), mBuffer, 0U, "Message", panel(), mBackup};
    LabelView mLabel{{334, 36, 142, 56},
                     terminalSans11(),
                     "A frame was heard from K7ABC but its last block did not decode, so the "
                     "receipt is unconfirmed.",
                     labelStyle()};
    ButtonView mButton{{334, 100, 142, 30}, terminalSans11(), "SEND", "", panel()};
    LabelView mReason{{334, 136, 142, 20}, terminalSans11(), "", panel()};
    ViewController mController{mRoot, *this};
};

class GoldenSink final : public CaptureSink
{
public:
    explicit GoldenSink(const GoldenFiles& files) : mFiles(files)
    {
    }

    bool captured(std::uint32_t label, const Surface& frame) noexcept override
    {
        const std::string name = std::string{"n4_"} + std::string{kNames.at(label)};
        const GoldenResult result = mFiles.check(name, frame);
        expect(result.ok(), result.message.empty() ? name : result.message);
        ++checked;
        return true;
    }

    static constexpr std::array<std::string_view, 9> kNames{"start",
                                                            "grid_wheel",
                                                            "grid_selected",
                                                            "grid_end",
                                                            "field_caret",
                                                            "field_end",
                                                            "refused",
                                                            "field_slide",
                                                            "field_home"};
    std::size_t checked{0U};

private:
    const GoldenFiles& mFiles;
};

void renderPage(const GoldenFiles& files)
{
    std::vector<std::byte> storage(
        HeadlessDisplay::requiredBytes(PixelFormat::rgb565, {kWidth, kHeight}));
    HeadlessDisplay display{storage, PixelFormat::rgb565, {kWidth, kHeight}};
    expect(display.valid(), "the display");
    Page page;
    Application application{display};
    expect(application.push(page.controller()), "the page becomes the active page");
    Session session{application, display};
    GoldenSink sink{files};

    // The wheel is read in notches of 120; three notches down is nine rows.
    const std::array<ScriptEvent, 9> grid{{
        ScriptEvent::capture(0U),
        ScriptEvent::wheel({100, 100}, -360),
        ScriptEvent::capture(1U),
        // Row 3 of the scrolled view: header 13, then rows of 13 starting at y 17.
        ScriptEvent::press({100, 17 + (3 * 13) + 5}),
        ScriptEvent::advance(40U),
        ScriptEvent::release({100, 17 + (3 * 13) + 5}),
        ScriptEvent::capture(2U),
        ScriptEvent::keyPress(Key::end),
        ScriptEvent::capture(3U),
    }};
    PlayResult played = session.play(grid, &sink);
    expect(played.ok && played.unhandled == 0U, "the grid script plays and every input is taken");
    expect(page.activated == 12U, "the tap activated row 12 (the third row of the scrolled view)");

    // The text field: Tab to it, edit, type, move the caret into the middle and type again.
    const std::array<ScriptEvent, 22> field{{
        ScriptEvent::keyPress(Key::tab),  ScriptEvent::keyPress(Key::select),
        ScriptEvent::typed(U'C'),         ScriptEvent::typed(U'Q'),
        ScriptEvent::typed(U' '),         ScriptEvent::typed(U'N'),
        ScriptEvent::typed(U'E'),         ScriptEvent::typed(U'T'),
        ScriptEvent::keyPress(Key::left), ScriptEvent::keyPress(Key::left),
        ScriptEvent::keyPress(Key::left), ScriptEvent::typed(U'-'),
        ScriptEvent::capture(4U),         ScriptEvent::keyPress(Key::deleteKey),
        ScriptEvent::keyPress(Key::end),  ScriptEvent::typed(U' '),
        ScriptEvent::typed(U'7'),         ScriptEvent::typed(U'.'),
        ScriptEvent::typed(U'1'),         ScriptEvent::typed(U'0'),
        ScriptEvent::typed(U'2'),         ScriptEvent::capture(5U),
    }};
    played = session.play(field, &sink);
    expect(played.ok && played.unhandled == 0U, "the field script plays and every input is taken");

    // A press on the disabled SEND button: the page says why.
    const std::array<ScriptEvent, 3> refused{{
        ScriptEvent::press({400, 115}),
        ScriptEvent::release({400, 115}),
        ScriptEvent::capture(6U),
    }};
    played = session.play(refused, &sink);
    expect(played.ok && page.refused == 1U, "the refused press was reported once");
    // Text wider than the field slides so the caret stays in view; Home slides it back.
    const std::array<ScriptEvent, 14> slide{{
        ScriptEvent::typed(U' '),
        ScriptEvent::typed(U'U'),
        ScriptEvent::typed(U'S'),
        ScriptEvent::typed(U'B'),
        ScriptEvent::typed(U' '),
        ScriptEvent::typed(U'C'),
        ScriptEvent::typed(U'Q'),
        ScriptEvent::typed(U' '),
        ScriptEvent::typed(U'A'),
        ScriptEvent::typed(U'L'),
        ScriptEvent::typed(U'L'),
        ScriptEvent::capture(7U),
        ScriptEvent::keyPress(Key::home),
        ScriptEvent::capture(8U),
    }};
    played = session.play(slide, &sink);
    expect(played.ok, "the slide script plays");
    expect(sink.checked == 9U, "nine frames were compared");
}

} // namespace

int main(int argc, char** argv)
{
    const std::span<char*> arguments(argv, detail::nonnegativeSize(argc));
    if (arguments.size() != 3U)
    {
        std::printf("usage: litheview_n4_widgets_golden_tests GOLDEN_FOLDER FAILURE_FOLDER\n");
        return 2;
    }
    const GoldenFiles files{std::filesystem::path{arguments[1]},
                            std::filesystem::path{arguments[2]},
                            GoldenFiles::updateRequested()};
    renderPage(files);
    if (gFailures != 0)
    {
        std::printf("%d failure(s)\n", gFailures);
        return 1;
    }
    std::printf("n4 widget goldens: ok\n");
    return 0;
}
