// SPDX-FileCopyrightText: 2026 Paul R. Decker
// SPDX-License-Identifier: GPL-3.0-only

#include "lithe/platform/win32/window.hpp"

#include "lithe/detail/index.hpp"
#include "lithe/detail/number.hpp"
#include "lithe/detail/representation.hpp"

#include <algorithm>
#include <bit>
#include <windowsx.h>

namespace lithe::platform::win32
{

namespace
{

// A fixed-size window: a caption with a close and a minimize button, no sizing border, no maximize
// and no menu bar.
constexpr DWORD kWindowStyle{WS_OVERLAPPED | WS_CAPTION | WS_SYSMENU | WS_MINIMIZEBOX};
constexpr UINT kStepMessage{WM_APP + 1U};
constexpr UINT_PTR kTickTimerId{1U};
constexpr std::int32_t kMaximumLogicalExtent{4096};
constexpr int kKeyDownBit{0x8000};
constexpr int kRepeatFlag{KF_REPEAT};
constexpr std::uint32_t kBitsPerPixel{32U};
constexpr std::uint8_t kLeftBit{1U};
constexpr std::uint8_t kMiddleBit{2U};
constexpr std::uint8_t kRightBit{4U};
constexpr Size kFallbackWorkArea{640, 480};

static_assert(sizeof(Xrgb8888Pixel) == kBitsPerPixel / 8U);

struct ButtonMessage
{
    PointerButton button{PointerButton::none};
    bool down{false};
};

std::optional<ButtonMessage> classifyButton(UINT message) noexcept
{
    switch (message)
    {
    case WM_LBUTTONDOWN:
        return ButtonMessage{PointerButton::left, true};
    case WM_LBUTTONUP:
        return ButtonMessage{PointerButton::left, false};
    case WM_MBUTTONDOWN:
        return ButtonMessage{PointerButton::middle, true};
    case WM_MBUTTONUP:
        return ButtonMessage{PointerButton::middle, false};
    case WM_RBUTTONDOWN:
        return ButtonMessage{PointerButton::right, true};
    case WM_RBUTTONUP:
        return ButtonMessage{PointerButton::right, false};
    default:
        return std::nullopt;
    }
}

std::uint8_t buttonBit(PointerButton button) noexcept
{
    switch (button)
    {
    case PointerButton::left:
        return kLeftBit;
    case PointerButton::middle:
        return kMiddleBit;
    case PointerButton::right:
        return kRightBit;
    default:
        return 0U;
    }
}

std::uint8_t withButton(std::uint8_t held, std::uint8_t bit) noexcept
{
    return lithe::detail::lowByte(std::uint32_t{held} | std::uint32_t{bit});
}

std::uint8_t withoutButton(std::uint8_t held, std::uint8_t bit) noexcept
{
    return lithe::detail::lowByte(std::uint32_t{held} & ~std::uint32_t{bit});
}

bool isMouseMessage(UINT message) noexcept
{
    return classifyButton(message).has_value() || message == WM_MOUSEMOVE ||
           message == WM_MOUSEWHEEL || message == WM_CAPTURECHANGED;
}

bool keyIsDown(int virtualKey) noexcept
{
    return (GetKeyState(virtualKey) & kKeyDownBit) != 0;
}

Modifiers currentModifiers() noexcept
{
    return {keyIsDown(VK_SHIFT), keyIsDown(VK_CONTROL), keyIsDown(VK_MENU)};
}

bool validMagnification(std::int32_t magnification) noexcept
{
    return magnification >= 0 && magnification <= kMaximumMagnification;
}

bool validLogicalSize(Size size) noexcept
{
    return size.width > 0 && size.width <= kMaximumLogicalExtent && size.height > 0 &&
           size.height <= kMaximumLogicalExtent;
}

Size frameExtent() noexcept
{
    RECT frame{0, 0, 0, 0};
    AdjustWindowRectEx(&frame, kWindowStyle, FALSE, 0U);
    return {frame.right - frame.left, frame.bottom - frame.top};
}

Size primaryWorkArea() noexcept
{
    MONITORINFO info{};
    info.cbSize = sizeof(MONITORINFO);
    const HMONITOR monitor = MonitorFromPoint(POINT{0, 0}, MONITOR_DEFAULTTOPRIMARY);
    if (monitor == nullptr || GetMonitorInfoW(monitor, &info) == FALSE)
    {
        return kFallbackWorkArea;
    }
    return {info.rcWork.right - info.rcWork.left, info.rcWork.bottom - info.rcWork.top};
}

Point clientPoint(LPARAM lParam) noexcept
{
    return {GET_X_LPARAM(lParam), GET_Y_LPARAM(lParam)};
}

// A window class is registered once per process and name; a second window of the same class finds
// it already there.
bool registerWindowClass(HINSTANCE instance, const wchar_t* className, WNDPROC procedure) noexcept
{
    WNDCLASSEXW windowClass{};
    windowClass.cbSize = sizeof(WNDCLASSEXW);
    windowClass.lpfnWndProc = procedure;
    windowClass.hInstance = instance;
    windowClass.hCursor = LoadCursorW(nullptr, MAKEINTRESOURCEW(32512));
    windowClass.lpszClassName = className;
    return RegisterClassExW(&windowClass) != 0 || GetLastError() == ERROR_CLASS_ALREADY_EXISTS;
}

} // namespace

lithe::Surface Window::DibDisplay::surface() noexcept
{
    return lithe::Surface{
        lithe::PixelSurface<lithe::PixelFormat::xrgb8888>{mOwner.mPixels,
                                                          mOwner.mLogicalSize.width,
                                                          mOwner.mLogicalSize.height,
                                                          mOwner.mLogicalSize.width}};
}

void Window::DibDisplay::present(std::span<const lithe::Rect> regions) noexcept
{
    if (mOwner.mWindow == nullptr)
    {
        return;
    }
    for (const lithe::Rect& region : regions)
    {
        const lithe::Rect client =
            magnifiedRegion(region, mOwner.mLogicalSize, mOwner.mMagnification);
        if (!client.empty())
        {
            const RECT dirty{client.x, client.y, client.right(), client.bottom()};
            InvalidateRect(mOwner.mWindow, &dirty, FALSE);
        }
    }
}

Window::Window() noexcept = default;

Window::~Window()
{
    release();
}

WindowResult Window::create(const WindowConfig& config) noexcept
{
    if (mWindow != nullptr)
    {
        return WindowResult::alreadyCreated;
    }
    if (config.className == nullptr || !validLogicalSize(config.logicalSize) ||
        !validMagnification(config.magnification))
    {
        return WindowResult::invalidSize;
    }
    const HINSTANCE instance =
        config.instance != nullptr ? config.instance : GetModuleHandleW(nullptr);
    if (!registerWindowClass(instance, config.className, &Window::procedure))
    {
        return WindowResult::classRegistration;
    }
    mLogicalSize = config.logicalSize;
    mQuitWhenDestroyed = config.quitWhenDestroyed;
    const Size frame = frameExtent();
    mMagnification = config.magnification != 0
                         ? config.magnification
                         : chooseMagnification(mLogicalSize, frame, primaryWorkArea());
    mWindow = CreateWindowExW(0U,
                              config.className,
                              config.title,
                              kWindowStyle,
                              CW_USEDEFAULT,
                              CW_USEDEFAULT,
                              (mLogicalSize.width * mMagnification) + frame.width,
                              (mLogicalSize.height * mMagnification) + frame.height,
                              nullptr,
                              nullptr,
                              instance,
                              nullptr);
    if (mWindow == nullptr)
    {
        return WindowResult::creation;
    }
    // LITHEVIEW_CAST_BOUNDARY: GWLP_USERDATA is Win32's pointer-sized integer slot for the one
    // object a window procedure serves; get() below reads back the same bits as the same type.
    SetWindowLongPtrW(mWindow, GWLP_USERDATA, std::bit_cast<LONG_PTR>(this));
    const WindowResult bitmap = createBitmap();
    if (bitmap != WindowResult::ok)
    {
        release();
    }
    return bitmap;
}

WindowResult Window::createBitmap() noexcept
{
    BITMAPINFO info{};
    info.bmiHeader.biSize = sizeof(BITMAPINFOHEADER);
    info.bmiHeader.biWidth = mLogicalSize.width;
    // A negative height is a top-down bitmap: row 0 is the top row, as a Surface expects.
    info.bmiHeader.biHeight = -mLogicalSize.height;
    info.bmiHeader.biPlanes = 1U;
    info.bmiHeader.biBitCount = kBitsPerPixel;
    info.bmiHeader.biCompression = BI_RGB;
    void* bits{nullptr};
    mBitmap = CreateDIBSection(nullptr, &info, DIB_RGB_COLORS, &bits, nullptr, 0U);
    mMemory = CreateCompatibleDC(nullptr);
    if (mBitmap == nullptr || mMemory == nullptr || bits == nullptr)
    {
        return WindowResult::bitmap;
    }
    mPreviousBitmap = SelectObject(mMemory, mBitmap);
    const std::size_t count = lithe::detail::nonnegativeSize(mLogicalSize.width) *
                              lithe::detail::nonnegativeSize(mLogicalSize.height);
    // LITHEVIEW_CAST_BOUNDARY: CreateDIBSection returns the storage of a 32-bit BI_RGB bitmap as
    // void*; its pixels are B, G, R, unused, which Xrgb8888Pixel lays out byte for byte.
    mPixels = std::span<Xrgb8888Pixel>{static_cast<Xrgb8888Pixel*>(bits), count};
    return WindowResult::ok;
}

void Window::release() noexcept
{
    mReleasing = true;
    if (mWindow != nullptr)
    {
        DestroyWindow(mWindow);
    }
    if (mMemory != nullptr)
    {
        if (mPreviousBitmap != nullptr)
        {
            SelectObject(mMemory, mPreviousBitmap);
        }
        DeleteDC(mMemory);
    }
    if (mBitmap != nullptr)
    {
        DeleteObject(mBitmap);
    }
    mMemory = nullptr;
    mBitmap = nullptr;
    mPreviousBitmap = nullptr;
    mPixels = {};
    mReleasing = false;
}

void Window::show(int showCommand) noexcept
{
    if (mWindow != nullptr)
    {
        ShowWindow(mWindow, showCommand);
        UpdateWindow(mWindow);
    }
}

void Window::close() noexcept
{
    if (mWindow != nullptr)
    {
        DestroyWindow(mWindow);
    }
}

void Window::setStepSink(StepSink* sink) noexcept
{
    mSink = sink;
}

void Window::startTimer(std::uint32_t intervalMs) noexcept
{
    if (mWindow != nullptr && !mTimerRunning)
    {
        mTimerRunning = SetTimer(mWindow, kTickTimerId, intervalMs, nullptr) != 0U;
    }
}

void Window::stopTimer() noexcept
{
    if (mWindow != nullptr && mTimerRunning)
    {
        KillTimer(mWindow, kTickTimerId);
    }
    mTimerRunning = false;
}

void Window::holdClose(bool held, std::wstring_view reason) noexcept
{
    mCloseHeld = held;
    mCloseReason.fill(L'\0');
    std::copy_n(
        reason.begin(), std::min(reason.size(), kCloseReasonCapacity - 1U), mCloseReason.begin());
    if (mWindow == nullptr)
    {
        return;
    }
    if (held)
    {
        ShutdownBlockReasonCreate(mWindow, mCloseReason.data());
    }
    else
    {
        ShutdownBlockReasonDestroy(mWindow);
    }
}

std::optional<Event> Window::pollEvent() noexcept
{
    std::optional<Event> event = mEvents.pop();
    if (!event.has_value() && mLostClose.has_value())
    {
        event = mLostClose;
        mLostClose.reset();
    }
    return event;
}

std::uint32_t Window::nowMs() noexcept
{
    return GetTickCount();
}

void Window::paint(HDC target, const RECT& dirty) noexcept
{
    if (mMemory == nullptr)
    {
        return;
    }
    const std::int32_t scale = mMagnification;
    const std::int32_t left = std::max<std::int32_t>(0, floorDivide(dirty.left, scale));
    const std::int32_t top = std::max<std::int32_t>(0, floorDivide(dirty.top, scale));
    const std::int32_t right =
        std::min(mLogicalSize.width, floorDivide(dirty.right + scale - 1, scale));
    const std::int32_t bottom =
        std::min(mLogicalSize.height, floorDivide(dirty.bottom + scale - 1, scale));
    if (right <= left || bottom <= top)
    {
        return;
    }
    SetStretchBltMode(target, COLORONCOLOR);
    StretchBlt(target,
               left * scale,
               top * scale,
               (right - left) * scale,
               (bottom - top) * scale,
               mMemory,
               left,
               top,
               right - left,
               bottom - top,
               SRCCOPY);
}

LRESULT CALLBACK Window::procedure(HWND window, UINT message, WPARAM wParam, LPARAM lParam)
{
    // LITHEVIEW_CAST_BOUNDARY: reads back the bits create() stored in GWLP_USERDATA; a window the
    // layer has not bound (or has released) holds zero and gets the default procedure.
    Window* const self = std::bit_cast<Window*>(GetWindowLongPtrW(window, GWLP_USERDATA));
    if (self == nullptr)
    {
        return DefWindowProcW(window, message, wParam, lParam);
    }
    return self->handleMessage(message, wParam, lParam);
}

LRESULT Window::handleMessage(UINT message, WPARAM wParam, LPARAM lParam) noexcept
{
    const HWND window = mWindow;
    std::optional<LRESULT> handled = onKeyboardMessage(message, wParam, lParam);
    if (!handled.has_value())
    {
        handled = onMouseMessage(message, wParam, lParam);
    }
    if (!handled.has_value())
    {
        handled = onLifecycleMessage(message, wParam);
    }
    if (!handled.has_value())
    {
        handled = onStepMessage(message, wParam);
    }
    if (!handled.has_value())
    {
        handled = onPaintMessage(message);
    }
    return handled.has_value() ? *handled : DefWindowProcW(window, message, wParam, lParam);
}

std::optional<LRESULT>
Window::onKeyboardMessage(UINT message, WPARAM wParam, LPARAM lParam) noexcept
{
    switch (message)
    {
    case WM_KEYDOWN:
        onKey(wParam, lParam, true);
        return 0;
    case WM_KEYUP:
        onKey(wParam, lParam, false);
        return 0;
    case WM_CHAR:
        onChar(wParam);
        return 0;
    default:
        return std::nullopt;
    }
}

std::optional<LRESULT> Window::onMouseMessage(UINT message, WPARAM wParam, LPARAM lParam) noexcept
{
    if (!isMouseMessage(message))
    {
        return std::nullopt;
    }
    switch (message)
    {
    case WM_MOUSEMOVE:
        onMove(lParam);
        break;
    case WM_MOUSEWHEEL:
        onWheel(wParam, lParam);
        break;
    case WM_CAPTURECHANGED:
        onCaptureLost();
        break;
    default:
        onButton(message, lParam);
        break;
    }
    return 0;
}

std::optional<LRESULT> Window::onLifecycleMessage(UINT message, WPARAM wParam) noexcept
{
    switch (message)
    {
    case WM_CLOSE:
        onClose(CloseCause::user);
        return 0;
    case WM_QUERYENDSESSION:
        return mCloseHeld ? FALSE : TRUE;
    case WM_ENDSESSION:
        if (wParam != 0U)
        {
            onClose(CloseCause::sessionEnd);
        }
        return 0;
    case WM_SETFOCUS:
    case WM_KILLFOCUS:
    {
        Event event = makeEvent(EventKind::focus);
        event.focused = message == WM_SETFOCUS;
        post(event);
        return 0;
    }
    case WM_DESTROY:
        onDestroy();
        return 0;
    default:
        return std::nullopt;
    }
}

std::optional<LRESULT> Window::onStepMessage(UINT message, WPARAM wParam) noexcept
{
    if (message == kStepMessage)
    {
        mStepPosted = false;
        runStep(StepReason::events);
        return 0;
    }
    if (message == WM_TIMER && wParam == kTickTimerId)
    {
        runStep(StepReason::timer);
        return 0;
    }
    return std::nullopt;
}

std::optional<LRESULT> Window::onPaintMessage(UINT message) noexcept
{
    if (message == WM_ERASEBKGND)
    {
        return 1;
    }
    if (message != WM_PAINT)
    {
        return std::nullopt;
    }
    PAINTSTRUCT paintInfo{};
    const HDC device = BeginPaint(mWindow, &paintInfo);
    paint(device, paintInfo.rcPaint);
    EndPaint(mWindow, &paintInfo);
    return 0;
}

void Window::onKey(WPARAM wParam, LPARAM lParam, bool pressed) noexcept
{
    const KeyTranslation key =
        translateVirtualKey(lithe::detail::saturatingNarrow<std::uint32_t>(wParam));
    if (key.code == KeyCode::unknown)
    {
        return;
    }
    Event event = makeEvent(EventKind::key);
    event.key = key.code;
    event.keyValue = key.value;
    event.pressed = pressed;
    event.repeat = pressed && (HIWORD(lParam) & kRepeatFlag) != 0;
    post(event);
}

void Window::onChar(WPARAM wParam) noexcept
{
    const std::optional<char32_t> codepoint = mJoiner.push(char16_t{LOWORD(wParam)});
    if (!codepoint.has_value() || !isTextCodepoint(*codepoint))
    {
        return;
    }
    Event event = makeEvent(EventKind::text);
    event.codepoint = *codepoint;
    post(event);
}

PointerButton Window::heldButton() const noexcept
{
    if ((mHeldButtons & kLeftBit) != 0U)
    {
        return PointerButton::left;
    }
    if ((mHeldButtons & kMiddleBit) != 0U)
    {
        return PointerButton::middle;
    }
    return (mHeldButtons & kRightBit) != 0U ? PointerButton::right : PointerButton::none;
}

void Window::onButton(UINT message, LPARAM lParam) noexcept
{
    const std::optional<ButtonMessage> classified = classifyButton(message);
    if (!classified.has_value())
    {
        return;
    }
    const std::uint8_t bit = buttonBit(classified->button);
    if (!classified->down && (mHeldButtons & bit) == 0U)
    {
        return;
    }
    Event event = makeEvent(EventKind::pointer);
    event.position = logicalPoint(clientPoint(lParam), mMagnification);
    event.button = classified->button;
    event.phase = classified->down ? PointerPhase::pressed : PointerPhase::released;
    if (classified->down)
    {
        if (mHeldButtons == 0U)
        {
            SetCapture(mWindow);
        }
        mHeldButtons = withButton(mHeldButtons, bit);
    }
    else
    {
        mHeldButtons = withoutButton(mHeldButtons, bit);
    }
    post(event);
    if (mHeldButtons == 0U && GetCapture() == mWindow)
    {
        ReleaseCapture();
    }
}

void Window::onMove(LPARAM lParam) noexcept
{
    Event event = makeEvent(EventKind::pointer);
    event.position = logicalPoint(clientPoint(lParam), mMagnification);
    event.phase = PointerPhase::moved;
    event.button = heldButton();
    post(event);
}

void Window::onWheel(WPARAM wParam, LPARAM lParam) noexcept
{
    // A wheel message carries screen coordinates, unlike every other mouse message.
    POINT where{GET_X_LPARAM(lParam), GET_Y_LPARAM(lParam)};
    ScreenToClient(mWindow, &where);
    Event event = makeEvent(EventKind::wheel);
    event.position = logicalPoint({where.x, where.y}, mMagnification);
    event.wheelDelta = GET_WHEEL_DELTA_WPARAM(wParam);
    post(event);
}

void Window::onCaptureLost() noexcept
{
    for (const PointerButton button :
         {PointerButton::left, PointerButton::middle, PointerButton::right})
    {
        if ((mHeldButtons & buttonBit(button)) != 0U)
        {
            Event event = makeEvent(EventKind::pointer);
            event.phase = PointerPhase::cancelled;
            event.button = button;
            post(event);
        }
    }
    mHeldButtons = 0U;
}

void Window::onClose(CloseCause cause) noexcept
{
    Event event = makeEvent(EventKind::closeRequested);
    event.cause = cause;
    post(event);
}

void Window::onDestroy() noexcept
{
    stopTimer();
    if (mCloseHeld)
    {
        ShutdownBlockReasonDestroy(mWindow);
    }
    SetWindowLongPtrW(mWindow, GWLP_USERDATA, 0);
    mWindow = nullptr;
    mHeldButtons = 0U;
    if (mQuitWhenDestroyed && !mReleasing)
    {
        PostQuitMessage(0);
    }
}

Event Window::makeEvent(EventKind kind) const noexcept
{
    Event event{};
    event.kind = kind;
    event.timestampMs = nowMs();
    event.modifiers = currentModifiers();
    return event;
}

void Window::post(const Event& event) noexcept
{
    if (mEvents.push(event) == PushResult::full && event.kind == EventKind::closeRequested)
    {
        // A request to close is never lost to a full queue: the owner reads it once the queue is
        // empty.
        mLostClose = event;
    }
    requestStep();
}

void Window::requestStep() noexcept
{
    if (mWindow != nullptr && mSink != nullptr && !mStepPosted)
    {
        mStepPosted = PostMessageW(mWindow, kStepMessage, 0U, 0) != FALSE;
    }
}

void Window::runStep(StepReason reason) noexcept
{
    if (mSink == nullptr)
    {
        return;
    }
    if (mInStep)
    {
        // A step that pumps messages must not be entered again; ask for one after it returns.
        mStepAgain = true;
        return;
    }
    mInStep = true;
    mSink->onStep(reason);
    mInStep = false;
    if (mStepAgain)
    {
        mStepAgain = false;
        requestStep();
    }
}

} // namespace lithe::platform::win32
