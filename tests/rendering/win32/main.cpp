// SPDX-FileCopyrightText: 2026 Paul R. Decker
// SPDX-License-Identifier: GPL-3.0-only

#include "lithe/platform/win32/native_runner.hpp"
#include "litheview/win32_host_config.hpp"
#include "win32_host.hpp"

#include <array>
#include <cstddef>
#include <cstdint>
#include <span>

// The Windows rendering fixture: a scene drawn into a window. The window, its input and its
// message loop are the platform layer (LitheView::PlatformWin32); this file is only the product's
// scene and, for an RGB565 product, the conversion into the window's pixels.

namespace
{

using ConfiguredDemo = lithe::examples::ProductScene;
using ProductConfiguration = lithe::examples::ProductConfiguration;
namespace winlayer = lithe::platform::win32;

constexpr int kLogicalWidth = ConfiguredDemo::kWidth;
constexpr int kLogicalHeight = ConfiguredDemo::kHeight;
// The window shows the scene at twice its size, as the fixture always has.
constexpr std::int32_t kWindowMagnification{2};
constexpr int kInitializeFailure{2};
constexpr int kClassFailure{1};
constexpr int kFirstFrameFailure{3};

// The display a scene renders into. An XRGB8888 product draws straight into the window's DIB
// section. An RGB565 product keeps its own 16-bit framebuffer and converts each damaged region
// into the window's pixels when it is presented.
template <lithe::PixelFormat Format> class ProductDisplay final : public lithe::Display
{
    static_assert(Format == lithe::PixelFormat::rgb565 || Format == lithe::PixelFormat::xrgb8888);

public:
    explicit ProductDisplay(winlayer::Window& window) noexcept : mWindow{window}
    {
    }

    lithe::Surface surface() noexcept override
    {
        if constexpr (Format == lithe::PixelFormat::rgb565)
        {
            return lithe::Surface{lithe::PixelSurface<Format>{
                std::span{mPixels}, kLogicalWidth, kLogicalHeight, kLogicalWidth}};
        }
        else
        {
            return mWindow.display().surface();
        }
    }

    void present(std::span<const lithe::Rect> regions) noexcept override
    {
        if constexpr (Format == lithe::PixelFormat::rgb565)
        {
            convert(regions);
        }
        mWindow.display().present(regions);
    }

private:
    using FramebufferPixel = typename lithe::PixelFormatTraits<Format>::Storage;

    static constexpr std::size_t kPixelCount = lithe::detail::nonnegativeSize(kLogicalWidth) *
                                               lithe::detail::nonnegativeSize(kLogicalHeight);
    static constexpr std::size_t kOwnPixelCount =
        Format == lithe::PixelFormat::rgb565 ? kPixelCount : 0U;

    void convert(std::span<const lithe::Rect> regions) noexcept
    {
        const std::span<lithe::Xrgb8888Pixel> window = mWindow.pixels();
        for (const lithe::Rect& region : regions)
        {
            const lithe::Rect visible =
                lithe::intersect(region, {0, 0, kLogicalWidth, kLogicalHeight});
            for (std::int32_t y = visible.y; y < visible.bottom(); ++y)
            {
                for (std::int32_t x = visible.x; x < visible.right(); ++x)
                {
                    const std::size_t index = (lithe::detail::nonnegativeSize(y) *
                                               lithe::detail::nonnegativeSize(kLogicalWidth)) +
                                              lithe::detail::nonnegativeSize(x);
                    const lithe::Color color = lithe::Color::fromRgb565(mPixels[index]);
                    window[index] = {color.blue, color.green, color.red, 255U};
                }
            }
        }
    }

    winlayer::Window& mWindow;
    std::array<FramebufferPixel, kOwnPixelCount> mPixels{};
};

using ConfiguredDisplay = ProductDisplay<ProductConfiguration::kFormat>;

// The scene as the native runner's client: the runner reads the window's events and calls these.
class Host final : public winlayer::RunnerClient
{
public:
    Host() noexcept = default;

    [[nodiscard]] winlayer::Window& window() noexcept
    {
        return mWindow;
    }
    [[nodiscard]] bool initialize() noexcept
    {
        return mDemo.initialize();
    }

    bool handleKey(lithe::Key key) noexcept override
    {
        return mDemo.handleKey(key);
    }
    bool handleTextInput(char32_t codepoint) noexcept override
    {
        return mDemo.handleTextInput(codepoint);
    }
    bool handlePointer(lithe::PointerEvent event) noexcept override
    {
        return mDemo.handlePointer(event);
    }
    bool advanceTime(std::uint32_t elapsedMs) noexcept override
    {
        return mDemo.advanceTime(elapsedMs);
    }
    bool animationsRunning() const noexcept override
    {
        return mDemo.animationsRunning();
    }
    bool renderFrame() noexcept override
    {
        return mDemo.render(mDisplay);
    }

private:
    winlayer::Window mWindow{};
    ConfiguredDisplay mDisplay{mWindow};
    ConfiguredDemo mDemo{};
};

int failureCode(const winlayer::RunnerResult result, const winlayer::WindowResult window) noexcept
{
    if (result == winlayer::RunnerResult::firstFrame)
    {
        return kFirstFrameFailure;
    }
    return window == winlayer::WindowResult::classRegistration ? kClassFailure : kInitializeFailure;
}

} // namespace

int lithe::examples::runWin32(HINSTANCE hInstance, int nShowCmd)
{
    // Host adapter presentation storage is bounded and kept off the WinMain stack.
    static Host host{};
    if (!host.initialize())
    {
        return kInitializeFailure;
    }
    winlayer::NativeRunner runner{host.window(), host};
    winlayer::RunnerConfig config{};
    config.window.className = lithe::examples::kHostWindowClass;
    config.window.title = lithe::examples::kHostWindowTitle;
    config.window.logicalSize = {kLogicalWidth, kLogicalHeight};
    config.window.magnification = kWindowMagnification;
    config.window.instance = hInstance;
    config.showCommand = nShowCmd;
    const winlayer::RunOutcome outcome = runner.run(config);
    if (outcome.result != winlayer::RunnerResult::ok)
    {
        return failureCode(outcome.result, runner.windowResult());
    }
    return outcome.exitCode;
}
