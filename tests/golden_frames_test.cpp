// SPDX-FileCopyrightText: 2026 Paul R. Decker
// SPDX-License-Identifier: GPL-3.0-only

// Renders the widgets the terminal's first page uses (label, button, list, progress, text field)
// and the designer smoke form, in both pixel formats, and writes each frame as a binary PPM into
// the folder named by argv[1]. tools/golden_frames.py compares those frames, pixel for pixel, with
// the committed reference images in tests/golden-frames. This program also requires the tiled
// renderer to produce the same bytes as the full-frame render, so it checks the render and
// invalidate path as well as the pixels. It never writes into the reference folder.

#include "lithe/application.hpp"
#include "lithe/controller.hpp"
#include "lithe/detail/representation.hpp"
#include "lithe/font.hpp"
#include "lithe/layout.hpp"
#include "lithe/tiled_renderer.hpp"
#include "lithe/xml_layout.hpp"
#include "main_form.hpp"

#include <algorithm>
#include <array>
#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <filesystem>
#include <fstream>
#include <memory>
#include <optional>
#include <span>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

namespace
{

using lithe::PixelFormat;

int gFailures{0};

void expect(bool condition, const std::string& message)
{
    if (!condition)
    {
        std::printf("FAIL: %s\n", message.c_str());
        ++gFailures;
    }
}

constexpr std::size_t kViewCapacity{16U};
constexpr std::int32_t kWidgetWidth{240};
constexpr std::int32_t kWidgetHeight{120};
constexpr std::int32_t kFormWidth{480};
constexpr std::int32_t kFormHeight{272};
constexpr std::size_t kTextCapacity{24U};
constexpr std::int32_t kIconSize{12};
constexpr std::size_t kIconStrideBytes{2U};
constexpr std::int32_t kTileWidth{73};
constexpr std::int32_t kTileHeight{11};

// A 12-by-12 alpha1 house, most-significant bit first, two bytes per row.
constexpr std::array<std::uint8_t, 24> kIconBits{
    0x06U, 0x00U, 0x0fU, 0x00U, 0x1fU, 0x80U, 0x3fU, 0xc0U, 0x7fU, 0xe0U, 0xffU, 0xf0U,
    0x7fU, 0xe0U, 0x70U, 0xe0U, 0x70U, 0xe0U, 0x70U, 0xe0U, 0x70U, 0xe0U, 0x7fU, 0xe0U,
};

// The base colors of every widget are explicit. The focused, pressed and disabled colors are the
// widget defaults on purpose: a change to a default state color moves these frames, and the move
// goes through the approval in docs/GOLDEN_FRAMES.md.
constexpr std::string_view kLabelXml =
    "<panel frame=\"0,0,240,120\" backgroundColor=\"0x00302010\">"
    "<label frame=\"4,4,232,16\" text=\"RIGHT (FLAGS 9)\" textColor=\"0x00ffffff\" "
    "textAlignmentFlags=\"9\"/>"
    "<label frame=\"4,24,232,16\" text=\"LEFT (FLAGS 12)\" textColor=\"0x0080f0ff\" "
    "textAlignmentFlags=\"12\"/>"
    "<label frame=\"4,44,232,16\" text=\"CENTER (FLAGS 6)\" textColor=\"0x00a0ffa0\" "
    "textAlignmentFlags=\"6\"/>"
    "<label frame=\"4,64,232,24\" text=\"SCALE 2\" textColor=\"0x00ffffff\" textScale=\"2\" "
    "backgroundColor=\"0x00604020\" borderColor=\"0x00ffffff\" borderWidth=\"1\"/>"
    "<label frame=\"4,94,232,16\" text=\"DISABLED\" textColor=\"0x00c0c0c0\" enabled=\"0\" "
    "backgroundColor=\"0x00403020\"/>"
    "</panel>";

constexpr std::string_view kButtonXml =
    "<panel frame=\"0,0,240,120\" backgroundColor=\"0x00302010\">"
    "<button frame=\"4,4,112,28\" runtimeID=\"1\" text=\"OPEN\" "
    "backgroundColor=\"0x00604020\" textColor=\"0x00ffffff\"/>"
    "<button frame=\"120,4,36,28\" runtimeID=\"2\" icon=\"home\" "
    "backgroundColor=\"0x00604020\" textColor=\"0x0080f0ff\"/>"
    "<button frame=\"160,4,76,28\" runtimeID=\"3\" icon=\"home\" text=\"HOME\" "
    "backgroundColor=\"0x00604020\" textColor=\"0x00ffffff\"/>"
    "<button frame=\"4,36,112,28\" runtimeID=\"4\" text=\"EMCON\" behavior=\"toggle\" "
    "checked=\"1\" backgroundColor=\"0x00604020\" textColor=\"0x00ffffff\" "
    "selectedBackgroundColor=\"0x00fae4d6\" selectedForegroundColor=\"0x00803d1a\"/>"
    "<button frame=\"120,36,116,28\" runtimeID=\"5\" text=\"MUTE\" behavior=\"toggle\" "
    "backgroundColor=\"0x00604020\" textColor=\"0x00ffffff\"/>"
    "<button frame=\"4,68,112,28\" runtimeID=\"6\" text=\"LOCK\" icon=\"home\" "
    "behavior=\"toggle\" checked=\"1\" enabled=\"0\"/>"
    "<button frame=\"120,68,116,28\" runtimeID=\"7\" text=\"DISABLED\" enabled=\"0\" "
    "backgroundColor=\"0x00604020\" textColor=\"0x00ffffff\"/>"
    "</panel>";

constexpr std::string_view kProgressXml =
    "<panel frame=\"0,0,240,120\" backgroundColor=\"0x00302010\">"
    "<progress frame=\"8,8,224,16\" value=\"0\" accentColor=\"0x0040c040\" "
    "backgroundColor=\"0x00202020\" textColor=\"0x00ffffff\"/>"
    "<progress frame=\"8,32,224,16\" value=\"35\" accentColor=\"0x0040c040\" "
    "backgroundColor=\"0x00202020\" textColor=\"0x00ffffff\"/>"
    "<progress frame=\"8,56,224,16\" value=\"73\" accentColor=\"0x00df6c2d\" "
    "backgroundColor=\"0x00202020\" textColor=\"0x00ffffff\" borderColor=\"0x00ffffff\" "
    "borderWidth=\"1\"/>"
    "<progress frame=\"8,80,224,16\" value=\"100\" accentColor=\"0x0040c040\" "
    "backgroundColor=\"0x00202020\" textColor=\"0x00ffffff\"/>"
    "<progress frame=\"8,104,60,8\" value=\"50\" accentColor=\"0x000040ff\" "
    "backgroundColor=\"0x00202020\" textColor=\"0x00ffffff\"/>"
    "</panel>";

constexpr std::string_view kListXml =
    "<panel frame=\"0,0,240,120\" backgroundColor=\"0x00302010\">"
    "<list frame=\"4,4,112,112\" backgroundColor=\"0x00181818\" textColor=\"0x00ffffff\" "
    "accentColor=\"0x00805020\" items=\"HEARD|CALLS|LQA|MESSAGES|CHANNELS|SETUP\" "
    "rowHeight=\"28\" selectedIndex=\"2\"/>"
    "<list frame=\"124,4,112,112\" backgroundColor=\"0x00181818\" textColor=\"0x00ffffff\" "
    "accentColor=\"0x00805020\" items=\"ONE|TWO|THREE|FOUR|FIVE|SIX\" rowHeight=\"28\" "
    "selectedIndex=\"5\" enabled=\"0\"/>"
    "</panel>";

constexpr std::string_view kTextFieldXml =
    "<panel frame=\"0,0,240,120\" backgroundColor=\"0x00302010\">"
    "<textfield frame=\"4,4,232,28\" binding=\"callsign\" placeholder=\"CALLSIGN\" "
    "maxLength=\"23\" backgroundColor=\"0x00181818\" textColor=\"0x00ffffff\"/>"
    "<textfield frame=\"4,40,232,28\" binding=\"empty\" placeholder=\"DEVICE NAME\" "
    "maxLength=\"23\" backgroundColor=\"0x00181818\" textColor=\"0x00ffffff\"/>"
    "<textfield frame=\"4,76,232,28\" binding=\"locked\" placeholder=\"LOCKED\" "
    "maxLength=\"23\" enabled=\"0\" backgroundColor=\"0x00181818\" textColor=\"0x00ffffff\"/>"
    "</panel>";

// Owns the icon and the three text buffers every scene may bind.
class SceneResources final : public lithe::ResourceProvider
{
public:
    SceneResources() noexcept
    {
        mIcon.data = std::as_bytes(std::span{kIconBits});
        mIcon.width = kIconSize;
        mIcon.height = kIconSize;
        mIcon.strideBytes = kIconStrideBytes;
        mIcon.format = lithe::BitmapFormat::alpha1;
        fill(mCallsign, "STATION 7");
        fill(mLocked, "READ ONLY");
    }

    const lithe::Bitmap* bitmap(std::string_view name) const noexcept override
    {
        return name == "home" ? &mIcon : nullptr;
    }

    lithe::MutableTextBuffer textBuffer(std::string_view name) const noexcept override
    {
        if (name == "callsign" || name == "device-name")
        {
            return mCallsign;
        }
        if (name == "empty")
        {
            return mEmpty;
        }
        return name == "locked" ? lithe::MutableTextBuffer{mLocked} : lithe::MutableTextBuffer{};
    }

private:
    static void fill(std::array<char, kTextCapacity>& buffer, std::string_view text) noexcept
    {
        buffer.fill('\0');
        std::copy(text.begin(), text.end(), buffer.begin());
    }

    lithe::Bitmap mIcon{};
    mutable std::array<char, kTextCapacity> mCallsign{};
    mutable std::array<char, kTextCapacity> mEmpty{};
    mutable std::array<char, kTextCapacity> mLocked{};
};

template <PixelFormat Format, std::int32_t Width, std::int32_t Height>
class FrameDisplay final : public lithe::Display
{
public:
    using Storage = typename lithe::PixelFormatTraits<Format>::Storage;

    lithe::Surface surface() noexcept override
    {
        return lithe::Surface{
            lithe::PixelSurface<Format>{std::span{mPixels}, Width, Height, Width}};
    }

    void present(std::span<const lithe::Rect> regions) noexcept override
    {
        mPresented += regions.size();
    }

    lithe::PixelBufferView buffer() const noexcept
    {
        return {std::as_bytes(std::span{mPixels}),
                Format,
                Width,
                Height,
                lithe::detail::nonnegativeSize(Width) *
                    lithe::PixelFormatTraits<Format>::kBytesPerPixel};
    }

    std::size_t presented() const noexcept
    {
        return mPresented;
    }

    // Back to the state of a new display, so no scene starts on the pixels of the one before it.
    void reset() noexcept
    {
        mPixels.fill(Storage{});
        mPresented = 0U;
    }

private:
    std::array<Storage,
               lithe::detail::nonnegativeSize(Width) * lithe::detail::nonnegativeSize(Height)>
        mPixels{};
    std::size_t mPresented{0U};
};

// Rebuilds the frame from the tiles the tiled renderer hands over.
class AssemblingSink final : public lithe::TileSink
{
public:
    explicit AssemblingSink(lithe::PixelBufferView expected) noexcept : mExpected(expected)
    {
        mBytes.assign(mExpected.data.size(), std::byte{0U});
    }

    bool beginFrame(lithe::Size frameSize, PixelFormat format) noexcept override
    {
        mBegan = frameSize.width == mExpected.width && frameSize.height == mExpected.height &&
                 format == mExpected.format;
        return mBegan;
    }

    bool writeTile(lithe::Rect destination, lithe::PixelBufferView pixels) noexcept override
    {
        if (!mBegan || !pixels.valid() || destination.x < 0 || destination.y < 0 ||
            destination.right() > mExpected.width || destination.bottom() > mExpected.height ||
            pixels.width != destination.width || pixels.height != destination.height)
        {
            return false;
        }
        const std::size_t pixelBytes = lithe::bytesPerPixel(pixels.format);
        for (std::int32_t row = 0; row < destination.height; ++row)
        {
            const std::size_t from = lithe::detail::nonnegativeSize(row) * pixels.strideBytes;
            const std::size_t to =
                (lithe::detail::nonnegativeSize(destination.y + row) * mExpected.strideBytes) +
                (lithe::detail::nonnegativeSize(destination.x) * pixelBytes);
            for (std::size_t byte = 0U;
                 byte < lithe::detail::nonnegativeSize(destination.width) * pixelBytes;
                 ++byte)
            {
                mBytes[to + byte] = pixels.data[from + byte];
            }
        }
        return true;
    }

    bool endFrame(bool complete) noexcept override
    {
        mEnded = complete;
        return complete;
    }

    bool matches() const noexcept
    {
        if (!mBegan || !mEnded)
        {
            return false;
        }
        for (std::int32_t row = 0; row < mExpected.height; ++row)
        {
            const std::size_t offset = lithe::detail::nonnegativeSize(row) * mExpected.strideBytes;
            const std::size_t rowBytes = lithe::detail::nonnegativeSize(mExpected.width) *
                                         lithe::bytesPerPixel(mExpected.format);
            for (std::size_t byte = 0U; byte < rowBytes; ++byte)
            {
                if (mBytes[offset + byte] != mExpected.data[offset + byte])
                {
                    return false;
                }
            }
        }
        return true;
    }

private:
    lithe::PixelBufferView mExpected;
    std::vector<std::byte> mBytes{};
    bool mBegan{false};
    bool mEnded{false};
};

std::uint8_t byteAt(lithe::PixelBufferView buffer, std::size_t offset) noexcept
{
    return std::to_integer<std::uint8_t>(buffer.data[offset]);
}

// Writes the frame as a binary PPM, 8 bits per channel. RGB565 widens each channel by replicating
// its high bits, which maps every RGB565 value to a different RGB888 value, so no two distinct
// RGB565 pixels share an output pixel.
bool writePpm(const std::filesystem::path& path, lithe::PixelBufferView buffer)
{
    std::ofstream file{path, std::ios::binary};
    if (!file)
    {
        return false;
    }
    file << "P6\n" << buffer.width << ' ' << buffer.height << "\n255\n";
    std::string row(lithe::detail::nonnegativeSize(buffer.width) * 3U, '\0');
    for (std::int32_t y = 0; y < buffer.height && file; ++y)
    {
        const std::size_t offset = lithe::detail::nonnegativeSize(y) * buffer.strideBytes;
        for (std::int32_t x = 0; x < buffer.width; ++x)
        {
            const std::size_t column = lithe::detail::nonnegativeSize(x);
            unsigned red{};
            unsigned green{};
            unsigned blue{};
            if (buffer.format == PixelFormat::rgb565)
            {
                const unsigned low{byteAt(buffer, offset + (column * 2U))};
                const unsigned high{byteAt(buffer, offset + (column * 2U) + 1U)};
                const unsigned value = low | (high << 8U);
                const unsigned r5 = (value >> 11U) & 0x1fU;
                const unsigned g6 = (value >> 5U) & 0x3fU;
                const unsigned b5 = value & 0x1fU;
                red = (r5 << 3U) | (r5 >> 2U);
                green = (g6 << 2U) | (g6 >> 4U);
                blue = (b5 << 3U) | (b5 >> 2U);
            }
            else
            {
                blue = byteAt(buffer, offset + (column * 4U));
                green = byteAt(buffer, offset + (column * 4U) + 1U);
                red = byteAt(buffer, offset + (column * 4U) + 2U);
            }
            row[(column * 3U)] = lithe::detail::utf8CodeUnit(red);
            row[(column * 3U) + 1U] = lithe::detail::utf8CodeUnit(green);
            row[(column * 3U) + 2U] = lithe::detail::utf8CodeUnit(blue);
        }
        file << row;
    }
    file.close();
    return !file.fail();
}

// One scene in one pixel format at one size: build, render, check the tiled path, write the frame.
template <PixelFormat Format, std::int32_t Width, std::int32_t Height, typename Build>
void renderScene(const std::string& name, const std::filesystem::path& folder, Build&& build)
{
    using Storage = typename lithe::PixelFormatTraits<Format>::Storage;
    // Too large for the stack on the smoke form's size, so one display per format and size, cleared
    // for every scene: a scene that draws nothing leaves a blank frame, not the previous scene's.
    static FrameDisplay<Format, Width, Height> display{};
    display.reset();
    lithe::ViewController* controller = build();
    const std::string label = name + (Format == PixelFormat::rgb565 ? ".rgb565" : ".xrgb8888");
    if (controller == nullptr)
    {
        expect(false, label + ": the scene did not build");
        return;
    }
    lithe::Application application{display};
    expect(application.push(*controller) && application.render(), label + ": renders");
    expect(display.presented() > 0U, label + ": presents");

    std::array<Storage,
               lithe::detail::nonnegativeSize(kTileWidth) *
                   lithe::detail::nonnegativeSize(kTileHeight)>
        tile{};
    const lithe::Surface workspace{
        lithe::PixelSurface<Format>{tile, kTileWidth, kTileHeight, kTileWidth}};
    AssemblingSink sink{display.buffer()};
    const lithe::TileRenderResult tiles =
        lithe::TiledRenderer::render(application, {Width, Height}, workspace, sink);
    expect(tiles.ok() && sink.matches(),
           label + ": the tiled renderer writes the same bytes as the full frame");
    expect(writePpm(folder / (label + ".ppm"), display.buffer()),
           label + ": the frame file is written");
}

template <PixelFormat Format>
void renderWidgetScene(const std::string& name,
                       std::string_view xml,
                       lithe::ViewId pressedId,
                       const std::filesystem::path& folder)
{
    static std::array<lithe::ViewSpec, kViewCapacity> specs{};
    static std::array<lithe::WidgetStateStyle, kViewCapacity> states{};
    static SceneResources resources{};
    static lithe::StaticLayout<kViewCapacity> layout{};
    static std::optional<lithe::ViewController> controller{};
    controller.reset();
    specs = {};
    states = {};
    renderScene<Format, kWidgetWidth, kWidgetHeight>(
        name,
        folder,
        [&]() -> lithe::ViewController*
        {
            const lithe::XmlLayoutResult parsed =
                lithe::XmlLayoutParser::parse(xml, specs, lithe::XmlParseOptions{true, {}, states});
            if (!parsed.ok() ||
                !layout
                     .build(std::span<const lithe::ViewSpec>{specs}.first(parsed.nodeCount),
                            lithe::font5x7(),
                            &resources)
                     .ok() ||
                layout.root() == nullptr)
            {
                return nullptr;
            }
            // A pressed look needs a press that has not been released.
            if (pressedId != 0U)
            {
                if (lithe::View* const pressed = layout.root()->find(pressedId))
                {
                    pressed->handlePointerEvent({{2, 2}, lithe::PointerPhase::pressed, 0U, 0U});
                }
            }
            controller.emplace(*layout.root());
            return &*controller;
        });
    controller.reset();
}

template <PixelFormat Format> void renderSmokeForm(const std::filesystem::path& folder)
{
    static SceneResources resources{};
    // The generated instance builds once; a second pixel format needs a fresh object.
    auto fresh = std::make_unique<lithe::generated::MainForm::Instance<>>();
    renderScene<Format, kFormWidth, kFormHeight>(
        "smoke_form",
        folder,
        [&]() -> lithe::ViewController*
        {
            if (!fresh->build(lithe::font5x7(), &resources).ok())
            {
                return nullptr;
            }
            return fresh->controller();
        });
}

} // namespace

int main(int argc, char** argv)
{
    if (argc != 2)
    {
        std::printf("usage: litheview_golden_frames_render FOLDER\n");
        return 2;
    }
    const std::span<char*> arguments{argv, lithe::detail::nonnegativeSize(argc)};
    const std::filesystem::path folder{arguments[1]};
    std::error_code error;
    std::filesystem::create_directories(folder, error);
    if (error)
    {
        std::printf("FAIL: cannot create %s\n", folder.string().c_str());
        return 2;
    }
    struct Scene
    {
        std::string_view name;
        std::string_view xml;
        lithe::ViewId pressedId;
    };
    // The controller focuses the first focusable view when a scene becomes active, so every scene
    // with a button, a list or a text field shows a focused one. Button 5 is held down.
    const std::array<Scene, 5> scenes{{
        {"label", kLabelXml, 0U},
        {"button", kButtonXml, 5U},
        {"progress", kProgressXml, 0U},
        {"list", kListXml, 0U},
        {"text_field", kTextFieldXml, 0U},
    }};
    for (const Scene& scene : scenes)
    {
        renderWidgetScene<PixelFormat::rgb565>(
            std::string{scene.name}, scene.xml, scene.pressedId, folder);
        renderWidgetScene<PixelFormat::xrgb8888>(
            std::string{scene.name}, scene.xml, scene.pressedId, folder);
    }
    renderSmokeForm<PixelFormat::rgb565>(folder);
    renderSmokeForm<PixelFormat::xrgb8888>(folder);
    if (gFailures != 0)
    {
        std::printf("%d failure(s)\n", gFailures);
        return 1;
    }
    std::printf("golden frames rendered: 12 frames\n");
    return 0;
}
