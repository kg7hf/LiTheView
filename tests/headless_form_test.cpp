// SPDX-FileCopyrightText: 2026 Paul R. Decker
// SPDX-License-Identifier: GPL-3.0-only

// A generated 640x480 form rendered on the headless platform, driven by a scripted session, and
// compared with the checksum goldens in tests/headless-goldens. No window, display or image file is
// involved: the frames are digested in memory and the digests are text (docs/HEADLESS_PLATFORM.md).
//
// argv[1] is the golden folder, argv[2] the folder that receives the frames of a failure (a PNG to
// look at and a candidate golden to copy after review). LITHE_UPDATE_GOLDENS=1 rewrites the
// goldens.

#include "lithe/application.hpp"
#include "lithe/controller.hpp"
#include "lithe/detail/index.hpp"
#include "lithe/font.hpp"
#include "lithe/platform/golden_files.hpp"
#include "lithe/platform/headless.hpp"
#include "window_form.hpp"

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

constexpr std::int32_t kWidth{640};
constexpr std::int32_t kHeight{480};
constexpr std::size_t kTextCapacity{24U};

int gFailures{0};

void expect(bool condition, const std::string& message)
{
    if (!condition)
    {
        std::printf("FAIL: %s\n", message.c_str());
        ++gFailures;
    }
}

class FormResources final : public ResourceProvider
{
public:
    FormResources() noexcept
    {
        constexpr std::string_view kStart{"STATION 7"};
        std::copy(kStart.begin(), kStart.end(), mCallsign.begin());
    }

    const Bitmap* bitmap([[maybe_unused]] std::string_view name) const noexcept override
    {
        return nullptr;
    }

    MutableTextBuffer textBuffer(std::string_view name) const noexcept override
    {
        return name == "callsign" ? MutableTextBuffer{mCallsign} : MutableTextBuffer{};
    }

    std::string_view callsign() const noexcept
    {
        return std::string_view{mCallsign.data()};
    }

private:
    mutable std::array<char, kTextCapacity> mCallsign{};
};

// The generated base reports the two buttons through these hooks; the form counts them.
class CountingForm final : public generated::WindowForm::Instance<>
{
public:
    std::size_t next{0U};
    std::size_t previous{0U};

protected:
    void onNextButtonClicked() noexcept override
    {
        ++next;
    }
    void onPreviousButtonClicked() noexcept override
    {
        ++previous;
    }
};

// One capture of the session, checked against its golden as the script runs.
class GoldenSink final : public CaptureSink
{
public:
    GoldenSink(const GoldenFiles& files,
               std::string prefix,
               const std::array<std::string_view, 5>& names)
        : mFiles(files), mPrefix(std::move(prefix)), mNames(names)
    {
    }

    bool captured(std::uint32_t label, const Surface& frame) noexcept override
    {
        const std::string name = mPrefix + std::string{mNames[label % mNames.size()]};
        const GoldenResult result = mFiles.check(name, frame);
        expect(result.ok(), result.message.empty() ? name : result.message);
        ++checked;
        return true;
    }

    std::size_t checked{0U};

private:
    const GoldenFiles& mFiles;
    std::string mPrefix;
    const std::array<std::string_view, 5>& mNames;
};

constexpr std::array<std::string_view, 5> kNames{
    "start", "focus_next", "next_pressed", "text_edit", "edit_ended"};

template <PixelFormat Format> void renderForm(const GoldenFiles& files, std::string_view formatName)
{
    const std::string prefix = "window_form_" + std::string{formatName} + "_";
    std::vector<std::byte> storage(HeadlessDisplay::requiredBytes(Format, {kWidth, kHeight}));
    HeadlessDisplay display{storage, Format, {kWidth, kHeight}};
    expect(display.valid(), prefix + "display");

    FormResources resources;
    CountingForm form;
    expect(form.build(font5x7(), &resources).ok(), prefix + "the generated form builds");
    Application application{display};
    expect(application.push(*form.controller()), prefix + "the form becomes the active page");

    Session session{application, display};
    GoldenSink sink{files, prefix, kNames};
    // Down moves the focus from the callsign field to the NEXT button, a press and release inside
    // it clicks it, select on the field starts an edit, a character is typed, and back ends it.
    const std::array<ScriptEvent, 14> script{{
        ScriptEvent::capture(0U),
        ScriptEvent::keyPress(Key::down),
        ScriptEvent::capture(1U),
        ScriptEvent::press({400, 68}),
        ScriptEvent::advance(80U),
        ScriptEvent::capture(2U),
        ScriptEvent::release({400, 68}),
        ScriptEvent::advance(80U),
        ScriptEvent::keyPress(Key::up),
        ScriptEvent::keyPress(Key::select),
        ScriptEvent::typed(U'X'),
        ScriptEvent::capture(3U),
        ScriptEvent::keyPress(Key::back),
        ScriptEvent::capture(4U),
    }};
    const PlayResult played = session.play(script, &sink);
    expect(played.ok && played.played == script.size(), prefix + "the script plays to its end");
    expect(sink.checked == 5U, prefix + "five captures were compared");
    expect(display.presentCount() > 0U && display.regionCount() > 0U,
           prefix + "frames were presented");
    expect(form.next == 1U, prefix + "NEXT was clicked once");
}

} // namespace

int main(int argc, char** argv)
{
    // Parentheses: cppcheck reads braces as a two-element list and reports arguments[2] out of
    // bounds.
    const std::span<char*> arguments(argv, detail::nonnegativeSize(argc));
    if (arguments.size() != 3U)
    {
        std::printf("usage: litheview_headless_form_tests GOLDEN_FOLDER FAILURE_FOLDER\n");
        return 2;
    }
    const GoldenFiles files{std::filesystem::path{arguments[1]},
                            std::filesystem::path{arguments[2]},
                            GoldenFiles::updateRequested()};
    renderForm<PixelFormat::rgb565>(files, "rgb565");
    renderForm<PixelFormat::xrgb8888>(files, "xrgb8888");
    if (gFailures != 0)
    {
        std::printf("%d failure(s)\n", gFailures);
        return 1;
    }
    std::printf("headless form: ok\n");
    return 0;
}
