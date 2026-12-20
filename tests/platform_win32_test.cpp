// SPDX-FileCopyrightText: 2026 Paul R. Decker
// SPDX-License-Identifier: GPL-3.0-only

#include "lithe/platform/win32/event.hpp"
#include "lithe/platform/win32/native_runner.hpp"
#include "lithe/platform/win32/translation.hpp"
#include "lithe/platform/win32/window.hpp"

#include <array>
#include <cstdint>
#include <cstdio>
#include <optional>
#include <span>
#include <tuple>
#include <vector>

// The Win32 window layer and native runner, tested with real windows that are never shown: the
// tests send the messages Windows would send and read what the layer made of them.

namespace
{

namespace plat = lithe::platform::win32;

int failures{};

void check(bool condition, const char* message)
{
    if (!condition)
    {
        std::printf("FAIL: %s\n", message);
        ++failures;
    }
}

// The client area must stay well above the narrowest window Windows allows (its minimum track
// width depends on the theme and the DPI), so the test sizes do not assume a tiny window.
constexpr lithe::Size kLogical{160, 120};
constexpr std::int32_t kMagnification{2};
constexpr const wchar_t* kClassName{L"LitheView.PlatformWin32.Test"};

plat::WindowConfig testConfig() noexcept
{
    plat::WindowConfig config{};
    config.className = kClassName;
    config.title = L"LitheView platform test";
    config.logicalSize = kLogical;
    config.magnification = kMagnification;
    // A test window must not end the test program's message loop.
    config.quitWhenDestroyed = false;
    return config;
}

plat::Event keyEvent(plat::KeyCode code, std::uint8_t value = 0U)
{
    plat::Event event{};
    event.kind = plat::EventKind::key;
    event.key = code;
    event.keyValue = value;
    return event;
}

plat::Event moveEvent(plat::PointerButton button, std::int32_t x)
{
    plat::Event event{};
    event.kind = plat::EventKind::pointer;
    event.phase = lithe::PointerPhase::moved;
    event.button = button;
    event.position = {x, 0};
    return event;
}

// The mouse messages carry a client position in the low and high halves of lParam, signed.
LPARAM pointParam(int x, int y)
{
    return MAKELPARAM(x & 0xffff, y & 0xffff);
}

// Takes every event the window has queued, oldest first.
std::vector<plat::Event> drain(plat::Window& window)
{
    std::vector<plat::Event> events;
    while (const std::optional<plat::Event> event = window.pollEvent())
    {
        events.push_back(*event);
    }
    return events;
}

void send(plat::Window& window, UINT message, WPARAM wParam = 0U, LPARAM lParam = 0)
{
    SendMessageW(window.handle(), message, wParam, lParam);
}

// ---------------------------------------------------------------------------------------------
// The queue

void testQueueOrderAndCapacity()
{
    plat::EventQueue queue;
    check(queue.empty() && !queue.pop().has_value(), "a new queue is empty");
    for (std::size_t index{0U}; index < plat::EventQueue::kCapacity; ++index)
    {
        check(queue.push(keyEvent(plat::KeyCode::letter, 'A')) == plat::PushResult::queued,
              "a queue with room takes an event");
    }
    check(queue.size() == plat::EventQueue::kCapacity, "a full queue holds its capacity");
    check(queue.push(keyEvent(plat::KeyCode::escape)) == plat::PushResult::full,
          "a full queue refuses the new event");
    check(queue.droppedCount() == 1U, "a refusal is counted");
    const std::optional<plat::Event> first = queue.pop();
    check(first.has_value() && first->key == plat::KeyCode::letter,
          "the oldest event is kept, not the newest");
    check(queue.push(keyEvent(plat::KeyCode::escape)) == plat::PushResult::queued,
          "room made by a pop is usable");
    std::size_t popped{1U};
    std::optional<plat::Event> last;
    while (const std::optional<plat::Event> event = queue.pop())
    {
        last = event;
        ++popped;
    }
    check(popped == plat::EventQueue::kCapacity + 1U, "the ring returned every queued event");
    check(last.has_value() && last->key == plat::KeyCode::escape, "the ring wraps in order");
    std::ignore = queue.push(keyEvent(plat::KeyCode::up));
    queue.clear();
    check(queue.empty(), "clear empties the queue");
}

void testQueueCoalescesPointerMoves()
{
    plat::EventQueue queue;
    check(queue.push(moveEvent(plat::PointerButton::left, 1)) == plat::PushResult::queued,
          "the first move is queued");
    check(queue.push(moveEvent(plat::PointerButton::left, 2)) == plat::PushResult::coalesced,
          "a move after a move of the same button replaces it");
    check(queue.size() == 1U, "coalescing adds nothing");
    check(queue.push(moveEvent(plat::PointerButton::right, 3)) == plat::PushResult::queued,
          "a move of another button is a new event");
    std::ignore = queue.push(keyEvent(plat::KeyCode::up));
    check(queue.push(moveEvent(plat::PointerButton::right, 4)) == plat::PushResult::queued,
          "a move after another kind of event is a new event");
    const std::optional<plat::Event> first = queue.pop();
    check(first.has_value() && first->position.x == 2, "the newest position replaced the older");
}

// ---------------------------------------------------------------------------------------------
// The pure translation

void testKeyTranslation()
{
    check(plat::translateVirtualKey(VK_LEFT).code == plat::KeyCode::left, "left arrow");
    check(plat::translateVirtualKey(VK_RETURN).code == plat::KeyCode::enter, "enter");
    check(plat::translateVirtualKey(VK_PRIOR).code == plat::KeyCode::pageUp, "page up");
    check(plat::translateVirtualKey(VK_DELETE).code == plat::KeyCode::deleteKey, "delete");
    const plat::KeyTranslation letter = plat::translateVirtualKey('Q');
    check(letter.code == plat::KeyCode::letter && letter.value == 'Q', "a letter keeps its letter");
    const plat::KeyTranslation digit = plat::translateVirtualKey(VK_NUMPAD3);
    check(digit.code == plat::KeyCode::digit && digit.value == '3', "a numpad digit is a digit");
    const plat::KeyTranslation first = plat::translateVirtualKey(VK_F1);
    const plat::KeyTranslation last = plat::translateVirtualKey(VK_F12);
    check(first.code == plat::KeyCode::function && first.value == 1U, "F1 is function key 1");
    check(last.code == plat::KeyCode::function && last.value == 12U, "F12 is function key 12");
    check(plat::translateVirtualKey(VK_F13).code == plat::KeyCode::unknown, "F13 is not named");
    check(plat::translateVirtualKey(VK_SHIFT).code == plat::KeyCode::unknown,
          "shift is a modifier");
}

void testDefaultKeyBinding()
{
    check(plat::defaultKeyBinding(plat::KeyCode::up) == lithe::Key::up, "up");
    check(plat::defaultKeyBinding(plat::KeyCode::right) == lithe::Key::right, "right");
    check(plat::defaultKeyBinding(plat::KeyCode::enter) == lithe::Key::select, "enter selects");
    check(plat::defaultKeyBinding(plat::KeyCode::space) == lithe::Key::select, "space selects");
    check(plat::defaultKeyBinding(plat::KeyCode::escape) == lithe::Key::back, "escape goes back");
    check(!plat::defaultKeyBinding(plat::KeyCode::tab).has_value(), "tab has no Core key yet");
    check(!plat::defaultKeyBinding(plat::KeyCode::function).has_value(), "F keys are the owner's");
}

void testTextFilter()
{
    check(!plat::isTextCodepoint(0x08U), "backspace is never text");
    check(!plat::isTextCodepoint(0x0dU), "carriage return is never text");
    check(!plat::isTextCodepoint(0x1bU), "escape is never text");
    check(!plat::isTextCodepoint(0x1fU), "the last control character is never text");
    check(plat::isTextCodepoint(0x20U), "space is text");
    check(!plat::isTextCodepoint(0x7fU), "delete is never text");
    check(plat::isTextCodepoint(U'a') && plat::isTextCodepoint(0x1f600U), "letters and emoji");
}

void testUtf16Joiner()
{
    plat::Utf16Joiner joiner;
    check(joiner.push(u'a') == U'a', "a unit of the basic plane is itself");
    check(!joiner.push(0xd83dU).has_value(), "a high surrogate waits");
    check(joiner.push(0xde00U) == 0x1f600U, "its low surrogate completes the character");
    check(!joiner.push(0xde00U).has_value(), "a lone low surrogate is dropped");
    check(!joiner.push(0xd83dU).has_value(), "a high surrogate waits again");
    check(joiner.push(u'b') == U'b', "a unit after a lone high surrogate is itself");
    check(!joiner.push(0xde00U).has_value(), "and the dropped high surrogate does not pair later");
}

void testPointMapping()
{
    check(plat::floorDivide(5, 2) == 2 && plat::floorDivide(4, 2) == 2, "positive division");
    check(plat::floorDivide(-1, 2) == -1 && plat::floorDivide(-2, 2) == -1, "rounds down");
    check(plat::floorDivide(-3, 2) == -2 && plat::floorDivide(0, 2) == 0, "negative and zero");
    const lithe::Point point = plat::logicalPoint({25, -1}, 2);
    check(point.x == 12 && point.y == -1, "a point left of or above the window stays outside");
}

void testMagnificationChoice()
{
    const lithe::Size terminal{640, 480};
    const lithe::Size frame{16, 39};
    check(plat::chooseMagnification(terminal, frame, {1366, 728}) == 1, "1366x768 gets 1x");
    check(plat::chooseMagnification(terminal, frame, {1920, 1040}) == 2,
          "1920x1080 barely gets 2x");
    check(plat::chooseMagnification(terminal, frame, {3840, 2080}) == 4, "4K gets 4x");
    check(plat::chooseMagnification(terminal, frame, {100, 100}) == 1, "never below 1x");
    check(plat::chooseMagnification({0, 0}, frame, {3840, 2080}) == 1, "an empty size is 1x");
    check(plat::chooseMagnification({1, 1}, {0, 0}, {100000, 100000}) ==
              plat::kMaximumMagnification,
          "never above the maximum");
}

// ---------------------------------------------------------------------------------------------
// The window

void testCreate()
{
    plat::Window window;
    check(window.handle() == nullptr, "no window before create");
    plat::WindowConfig bad = testConfig();
    bad.className = nullptr;
    check(window.create(bad) == plat::WindowResult::invalidSize, "a class name is required");
    bad = testConfig();
    bad.logicalSize = {0, 48};
    check(window.create(bad) == plat::WindowResult::invalidSize, "a size is required");
    bad = testConfig();
    bad.magnification = plat::kMaximumMagnification + 1;
    check(window.create(bad) == plat::WindowResult::invalidSize, "a magnification is bounded");
    check(window.create(testConfig()) == plat::WindowResult::ok, "a window is created");
    check(window.handle() != nullptr && IsWindow(window.handle()) != FALSE, "it exists");
    check(IsWindowVisible(window.handle()) == FALSE, "and is not shown until asked");
    check(window.create(testConfig()) == plat::WindowResult::alreadyCreated, "once only");
    check(window.logicalSize().width == kLogical.width &&
              window.logicalSize().height == kLogical.height,
          "logical size");
    check(window.magnification() == kMagnification, "magnification");
    check(window.pixels().size() == 160U * 120U, "one pixel per logical pixel");
    RECT client{};
    GetClientRect(window.handle(), &client);
    check(client.right == kLogical.width * kMagnification &&
              client.bottom == kLogical.height * kMagnification,
          "the client area is the magnified size");
    const lithe::Surface surface = window.display().surface();
    check(surface.valid() && surface.format == lithe::PixelFormat::xrgb8888,
          "the display surface is the DIB section");
    check(surface.usedBytes() == 160U * 120U * sizeof(lithe::Xrgb8888Pixel), "its size");
}

void testAutomaticMagnification()
{
    plat::Window window;
    plat::WindowConfig config = testConfig();
    config.magnification = 0;
    check(window.create(config) == plat::WindowResult::ok, "an automatic window is created");
    check(window.magnification() >= 1 && window.magnification() <= plat::kMaximumMagnification,
          "an automatic magnification is a whole number in range");
}

void testKeyMessages()
{
    plat::Window window;
    check(window.create(testConfig()) == plat::WindowResult::ok, "window");
    send(window, WM_KEYDOWN, VK_LEFT);
    send(window, WM_KEYDOWN, VK_LEFT, 0x40000000);
    send(window, WM_KEYUP, VK_LEFT);
    send(window, WM_KEYDOWN, VK_SHIFT);
    send(window, WM_KEYDOWN, VK_F5);
    const std::vector<plat::Event> events = drain(window);
    check(events.size() == 4U, "three named keys and the key release; the shift key is no event");
    if (events.size() == 4U)
    {
        check(events[0].kind == plat::EventKind::key && events[0].key == plat::KeyCode::left &&
                  events[0].pressed && !events[0].repeat,
              "a key press");
        check(events[1].pressed && events[1].repeat, "an auto-repeat is marked");
        check(!events[2].pressed, "a key release");
        check(events[3].key == plat::KeyCode::function && events[3].keyValue == 5U, "F5");
    }
}

void testTextMessages()
{
    plat::Window window;
    check(window.create(testConfig()) == plat::WindowResult::ok, "window");
    send(window, WM_CHAR, 'a');
    send(window, WM_CHAR, 0x08U);
    send(window, WM_CHAR, 0x0dU);
    send(window, WM_CHAR, 0x1bU);
    send(window, WM_CHAR, 0x7fU);
    send(window, WM_CHAR, 0xd83dU);
    send(window, WM_CHAR, 0xde00U);
    send(window, WM_CHAR, 0xde00U);
    const std::vector<plat::Event> events = drain(window);
    check(events.size() == 2U, "control characters and a lone surrogate are not text");
    if (events.size() == 2U)
    {
        check(events[0].kind == plat::EventKind::text && events[0].codepoint == U'a', "a letter");
        check(events[1].codepoint == 0x1f600U, "a surrogate pair is one character");
    }
}

void testPointerMessages()
{
    plat::Window window;
    check(window.create(testConfig()) == plat::WindowResult::ok, "window");
    send(window, WM_MOUSEMOVE, 0U, pointParam(1, 1));
    send(window, WM_LBUTTONUP, 0U, pointParam(1, 1));
    send(window, WM_LBUTTONDOWN, MK_LBUTTON, pointParam(21, 9));
    send(window, WM_MOUSEMOVE, MK_LBUTTON, pointParam(30, 12));
    send(window, WM_MOUSEMOVE, MK_LBUTTON, pointParam(-3, -1));
    send(window, WM_LBUTTONUP, 0U, pointParam(-3, -1));
    const std::vector<plat::Event> events = drain(window);
    check(events.size() == 4U,
          "hover, then press, one coalesced move and release; a release with no press is nothing");
    if (events.size() == 4U)
    {
        check(events[0].button == plat::PointerButton::none && events[0].position.x == 0,
              "a hover move has no button and a logical position");
        check(events[1].phase == lithe::PointerPhase::pressed &&
                  events[1].button == plat::PointerButton::left && events[1].position.x == 10 &&
                  events[1].position.y == 4,
              "a press is at the logical position under it");
        check(events[2].phase == lithe::PointerPhase::moved &&
                  events[2].button == plat::PointerButton::left && events[2].position.x == -2 &&
                  events[2].position.y == -1,
              "a drag outside the window keeps its sign and the last position");
        check(events[3].phase == lithe::PointerPhase::released && events[3].position.x == -2,
              "a release");
    }
}

void testOtherButtonsAndCapture()
{
    plat::Window window;
    check(window.create(testConfig()) == plat::WindowResult::ok, "window");
    send(window, WM_LBUTTONDOWN, MK_LBUTTON, pointParam(2, 2));
    send(window, WM_RBUTTONDOWN, MK_RBUTTON, pointParam(2, 2));
    send(window, WM_CAPTURECHANGED);
    send(window, WM_CAPTURECHANGED);
    const std::vector<plat::Event> events = drain(window);
    check(events.size() == 4U, "two presses and one cancel for each held button");
    if (events.size() == 4U)
    {
        check(events[1].button == plat::PointerButton::right, "the right button");
        check(events[2].phase == lithe::PointerPhase::cancelled &&
                  events[2].button == plat::PointerButton::left,
              "losing the capture cancels the left button");
        check(events[3].phase == lithe::PointerPhase::cancelled &&
                  events[3].button == plat::PointerButton::right,
              "and the right button");
    }
}

void testWheelMessage()
{
    plat::Window window;
    check(window.create(testConfig()) == plat::WindowResult::ok, "window");
    POINT where{20, 10};
    ClientToScreen(window.handle(), &where);
    send(window, WM_MOUSEWHEEL, MAKEWPARAM(0, WHEEL_DELTA), pointParam(where.x, where.y));
    send(window, WM_MOUSEWHEEL, MAKEWPARAM(0, -WHEEL_DELTA & 0xffff), pointParam(where.x, where.y));
    const std::vector<plat::Event> events = drain(window);
    check(events.size() == 2U, "two wheel notches");
    if (events.size() == 2U)
    {
        check(events[0].kind == plat::EventKind::wheel && events[0].wheelDelta == WHEEL_DELTA,
              "away from the user is positive");
        check(events[0].position.x == 10 && events[0].position.y == 5,
              "the position is made client-relative and logical");
        check(events[1].wheelDelta == -WHEEL_DELTA, "toward the user is negative");
    }
}

void testFocusMessages()
{
    plat::Window window;
    check(window.create(testConfig()) == plat::WindowResult::ok, "window");
    send(window, WM_SETFOCUS);
    send(window, WM_KILLFOCUS);
    const std::vector<plat::Event> events = drain(window);
    check(events.size() == 2U && events[0].kind == plat::EventKind::focus && events[0].focused &&
              !events[1].focused,
          "focus gained and lost");
}

void testCloseMessages()
{
    plat::Window window;
    check(window.create(testConfig()) == plat::WindowResult::ok, "window");
    const HWND handle = window.handle();
    send(window, WM_CLOSE);
    const std::vector<plat::Event> events = drain(window);
    check(events.size() == 1U && events[0].kind == plat::EventKind::closeRequested &&
              events[0].cause == plat::CloseCause::user,
          "a user close is a request");
    check(IsWindow(handle) != FALSE, "the request alone does not destroy the window");
    window.close();
    check(IsWindow(handle) == FALSE && window.handle() == nullptr, "the close command does");
}

void testSessionEnd()
{
    plat::Window window;
    check(window.create(testConfig()) == plat::WindowResult::ok, "window");
    check(SendMessageW(window.handle(), WM_QUERYENDSESSION, 0U, 0) == TRUE,
          "the session may end by default");
    window.holdClose(true, L"Unkeying the transmitter");
    check(SendMessageW(window.handle(), WM_QUERYENDSESSION, 0U, 0) == FALSE,
          "a held close refuses the end of the session");
    window.holdClose(false, L"");
    check(SendMessageW(window.handle(), WM_QUERYENDSESSION, 0U, 0) == TRUE, "and releases it");
    send(window, WM_ENDSESSION, FALSE);
    check(drain(window).empty(), "a session that was not ended is no event");
    send(window, WM_ENDSESSION, TRUE);
    const std::vector<plat::Event> events = drain(window);
    check(events.size() == 1U && events[0].cause == plat::CloseCause::sessionEnd,
          "the end of the session is a close request with its cause");
}

void testFullQueueKeepsClose()
{
    plat::Window window;
    check(window.create(testConfig()) == plat::WindowResult::ok, "window");
    for (std::size_t index{0U}; index < plat::EventQueue::kCapacity + 6U; ++index)
    {
        send(window, WM_KEYDOWN, VK_UP);
    }
    check(window.droppedEventCount() == 6U, "the owner that falls behind sees the loss");
    send(window, WM_CLOSE);
    const std::vector<plat::Event> events = drain(window);
    check(events.size() == plat::EventQueue::kCapacity + 1U,
          "the queue's events and then the close request");
    check(!events.empty() && events.back().kind == plat::EventKind::closeRequested,
          "a close request is never lost to a full queue");
}

COLORREF pixelOf(HDC device, int x, int y)
{
    return GetPixel(device, x, y);
}

void testPaintCopiesOnlyTheDirtyRectangle()
{
    plat::Window window;
    check(window.create(testConfig()) == plat::WindowResult::ok, "window");
    const std::span<lithe::Xrgb8888Pixel> pixels = window.pixels();
    pixels[0] = {0U, 0U, 255U, 255U};
    pixels[1] = {0U, 255U, 0U, 255U};
    pixels[2] = {255U, 0U, 0U, 255U};

    BITMAPINFO info{};
    info.bmiHeader.biSize = sizeof(BITMAPINFOHEADER);
    info.bmiHeader.biWidth = kLogical.width * kMagnification;
    info.bmiHeader.biHeight = -(kLogical.height * kMagnification);
    info.bmiHeader.biPlanes = 1U;
    info.bmiHeader.biBitCount = 32U;
    info.bmiHeader.biCompression = BI_RGB;
    void* bits{nullptr};
    const HBITMAP target = CreateDIBSection(nullptr, &info, DIB_RGB_COLORS, &bits, nullptr, 0U);
    const HDC device = CreateCompatibleDC(nullptr);
    check(target != nullptr && device != nullptr, "an off-screen target");
    const HGDIOBJ previous = SelectObject(device, target);

    // Client columns 3 to 4 are logical columns 1 and 2: the dirty rectangle widens to whole
    // logical pixels, and each is magnified to 2x2.
    window.paint(device, RECT{3, 0, 5, 2});
    check(pixelOf(device, 0, 0) == RGB(0, 0, 0), "outside the dirty rectangle nothing is copied");
    check(pixelOf(device, 2, 0) == RGB(0, 255, 0), "the first copied pixel (green, magnified)");
    check(pixelOf(device, 3, 1) == RGB(0, 255, 0), "to its last magnified pixel");
    check(pixelOf(device, 4, 0) == RGB(0, 0, 255), "the next logical pixel");
    check(pixelOf(device, 5, 1) == RGB(0, 0, 255), "and its last magnified pixel");
    check(pixelOf(device, 6, 0) == RGB(0, 0, 0), "nothing past the widened rectangle");
    check(pixelOf(device, 2, 2) == RGB(0, 0, 0), "nor below it");

    window.paint(device, RECT{0, 0, 2, 2});
    check(pixelOf(device, 0, 0) == RGB(255, 0, 0) && pixelOf(device, 1, 1) == RGB(255, 0, 0),
          "the first logical pixel (red) fills a 2x2 block");

    SelectObject(device, previous);
    DeleteDC(device);
    DeleteObject(target);
}

void testPresentInvalidatesTheMagnifiedRegion()
{
    // The rectangle arithmetic is pure; a window that is not shown keeps no update region, so
    // presenting to one is only checked not to fail.
    const lithe::Size logical{64, 48}; // pure arithmetic: independent of the test window
    const lithe::Rect inside = plat::magnifiedRegion({1, 2, 3, 4}, logical, 2);
    check(inside.x == 2 && inside.y == 4 && inside.width == 6 && inside.height == 8,
          "a region is the region times the magnification");
    const lithe::Rect clipped = plat::magnifiedRegion({-5, -5, 7, 7}, logical, 2);
    check(clipped.x == 0 && clipped.y == 0 && clipped.width == 4 && clipped.height == 4,
          "a region partly outside is clipped to the window");
    check(plat::magnifiedRegion({-5, -5, 2, 2}, logical, 2).empty(),
          "a region outside the window is nothing");
    check(plat::magnifiedRegion({60, 40, 20, 20}, logical, 3).right() == 192,
          "a region past the far edge stops at the far edge");
    plat::Window window;
    check(window.create(testConfig()) == plat::WindowResult::ok, "window");
    const std::array<lithe::Rect, 3> regions{lithe::Rect{1, 2, 3, 4},
                                             lithe::Rect{-5, -5, 2, 2},
                                             lithe::Rect{0, 0, kLogical.width, kLogical.height}};
    window.display().present(regions);
    window.display().present({});
    check(IsWindow(window.handle()) != FALSE, "presenting leaves the window alone");
}

// ---------------------------------------------------------------------------------------------
// The native runner

class RecordingClient final : public plat::RunnerClient
{
public:
    bool handleEvent(const plat::Event& event) noexcept override
    {
        ++events;
        if (event.kind == plat::EventKind::key && event.key == plat::KeyCode::letter)
        {
            ++shortcuts;
            return true;
        }
        if (event.kind == plat::EventKind::closeRequested && consumeClose)
        {
            ++closesSeen;
            return true;
        }
        return false;
    }
    bool handleKey(lithe::Key key) noexcept override
    {
        enter();
        keys.push_back(key);
        if (reenter && window != nullptr)
        {
            // What a modal service would do: more messages while the step runs, once.
            reenter = false;
            SendMessageW(window->handle(), WM_KEYDOWN, VK_RIGHT, 0);
            SendMessageW(window->handle(), WM_TIMER, 1U, 0);
        }
        leave();
        return changes;
    }
    bool handleTextInput(char32_t codepoint) noexcept override
    {
        texts.push_back(codepoint);
        return changes;
    }
    bool handlePointer(lithe::PointerEvent event) noexcept override
    {
        pointers.push_back(event);
        return changes;
    }
    bool advanceTime(std::uint32_t elapsedMs) noexcept override
    {
        enter();
        elapsed.push_back(elapsedMs);
        leave();
        return changes;
    }
    bool animationsRunning() const noexcept override
    {
        return animating;
    }
    bool renderFrame() noexcept override
    {
        ++renders;
        return renderResult;
    }

    plat::Window* window{nullptr};
    bool changes{true};
    bool animating{false};
    bool renderResult{true};
    bool consumeClose{false};
    bool reenter{false};
    int events{0};
    int shortcuts{0};
    int closesSeen{0};
    int renders{0};
    int depth{0};
    int deepest{0};
    std::vector<lithe::Key> keys;
    std::vector<char32_t> texts;
    std::vector<lithe::PointerEvent> pointers;
    std::vector<std::uint32_t> elapsed;

private:
    void enter() noexcept
    {
        ++depth;
        deepest = depth > deepest ? depth : deepest;
    }
    void leave() noexcept
    {
        --depth;
    }
};

plat::RunnerConfig runnerConfig(bool quit = false)
{
    plat::RunnerConfig config{};
    config.window = testConfig();
    config.window.quitWhenDestroyed = quit;
    config.showCommand = SW_HIDE;
    config.maxElapsedMs = 5U;
    return config;
}

// Runs the messages that are waiting, as the message loop would, and stops when none are left.
void pump()
{
    MSG message{};
    while (PeekMessageW(&message, nullptr, 0U, 0U, PM_REMOVE) != FALSE)
    {
        if (message.message == WM_QUIT)
        {
            // Not this function's to consume: leave the quit for the message loop under test.
            PostQuitMessage(0);
            return;
        }
        TranslateMessage(&message);
        DispatchMessageW(&message);
    }
}

void testRunnerStart()
{
    plat::Window window;
    RecordingClient client;
    plat::NativeRunner runner{window, client};
    check(runner.start(runnerConfig()) == plat::RunnerResult::ok, "the runner starts");
    check(client.renders == 1, "it draws the first frame");
    check(!window.timerRunning(), "and runs no timer while nothing animates");
    plat::NativeRunner second{window, client};
    check(second.start(runnerConfig()) == plat::RunnerResult::window &&
              second.windowResult() == plat::WindowResult::alreadyCreated,
          "a window that exists is reported");
}

void testRunnerReportsFailures()
{
    plat::Window window;
    RecordingClient client;
    client.renderResult = false;
    plat::NativeRunner runner{window, client};
    check(runner.start(runnerConfig()) == plat::RunnerResult::firstFrame,
          "a first frame that cannot be drawn is reported");
    plat::Window other;
    plat::NativeRunner badWindow{other, client};
    plat::RunnerConfig config = runnerConfig();
    config.window.className = nullptr;
    check(badWindow.start(config) == plat::RunnerResult::window &&
              badWindow.windowResult() == plat::WindowResult::invalidSize,
          "a window that cannot be created is reported with its reason");
}

void testRunnerMapsKeys()
{
    plat::Window window;
    RecordingClient client;
    plat::NativeRunner runner{window, client};
    check(runner.start(runnerConfig()) == plat::RunnerResult::ok, "start");
    send(window, WM_KEYDOWN, VK_LEFT);
    check(client.keys.empty(), "the window procedure only queues: no client call yet");
    pump();
    send(window, WM_KEYDOWN, VK_RETURN);
    send(window, WM_KEYDOWN, VK_SPACE);
    send(window, WM_KEYDOWN, VK_ESCAPE);
    send(window, WM_KEYDOWN, VK_TAB);
    send(window, WM_KEYUP, VK_ESCAPE);
    send(window, WM_KEYDOWN, 'Q');
    pump();
    check(client.keys.size() == 4U && client.keys[0] == lithe::Key::left &&
              client.keys[1] == lithe::Key::select && client.keys[2] == lithe::Key::select &&
              client.keys[3] == lithe::Key::back,
          "the default table: arrows, enter and space select, escape goes back");
    check(client.shortcuts == 1, "a key the client takes first never reaches Core");
    check(client.renders >= 2, "a change is drawn");
}

void testRunnerDrawsOncePerStep()
{
    plat::Window window;
    RecordingClient client;
    plat::NativeRunner runner{window, client};
    check(runner.start(runnerConfig()) == plat::RunnerResult::ok, "start");
    send(window, WM_KEYDOWN, VK_LEFT);
    send(window, WM_KEYDOWN, VK_RIGHT);
    send(window, WM_KEYDOWN, VK_UP);
    pump();
    check(client.keys.size() == 3U && client.renders == 2, "three events, one frame");
    client.changes = false;
    send(window, WM_KEYDOWN, VK_DOWN);
    pump();
    check(client.renders == 2, "an event that changes nothing draws nothing");
}

void testRunnerText()
{
    plat::Window window;
    RecordingClient client;
    plat::NativeRunner runner{window, client};
    check(runner.start(runnerConfig()) == plat::RunnerResult::ok, "start");
    send(window, WM_CHAR, 'x');
    send(window, WM_CHAR, 0x08U);
    pump();
    check(client.texts.size() == 1U && client.texts[0] == U'x',
          "text reaches Core, controls do not");
}

void testRunnerPointer()
{
    plat::Window window;
    RecordingClient client;
    plat::NativeRunner runner{window, client};
    check(runner.start(runnerConfig()) == plat::RunnerResult::ok, "start");
    send(window, WM_MOUSEMOVE, 0U, pointParam(4, 4));
    send(window, WM_RBUTTONDOWN, MK_RBUTTON, pointParam(4, 4));
    send(window, WM_RBUTTONUP, 0U, pointParam(4, 4));
    pump();
    check(client.pointers.empty(), "hover and the right button are not Core input");
    send(window, WM_LBUTTONDOWN, MK_LBUTTON, pointParam(20, 10));
    pump();
    send(window, WM_MOUSEMOVE, MK_LBUTTON, pointParam(40, 10));
    pump();
    send(window, WM_LBUTTONUP, 0U, pointParam(40, 10));
    pump();
    check(client.pointers.size() == 3U, "press, move and release of the left button");
    if (client.pointers.size() == 3U)
    {
        check(client.pointers[0].phase == lithe::PointerPhase::pressed &&
                  client.pointers[0].position.x == 10 && client.pointers[0].position.y == 5,
              "the press at its logical position");
        check(client.pointers[1].phase == lithe::PointerPhase::moved &&
                  client.pointers[1].position.x == 20,
              "the move");
        check(client.pointers[2].phase == lithe::PointerPhase::released, "the release");
    }
}

void testRunnerShortcutsAndWheel()
{
    plat::Window window;
    RecordingClient client;
    plat::NativeRunner runner{window, client};
    check(runner.start(runnerConfig()) == plat::RunnerResult::ok, "start");
    send(window, WM_MOUSEWHEEL, MAKEWPARAM(0, WHEEL_DELTA), pointParam(0, 0));
    send(window, WM_SETFOCUS);
    pump();
    check(client.events == 2 && client.keys.empty() && client.pointers.empty(),
          "a wheel notch and a focus change reach the client's first look and go no further");
}

void testRunnerAnimationTimer()
{
    plat::Window window;
    RecordingClient client;
    plat::NativeRunner runner{window, client};
    check(runner.start(runnerConfig()) == plat::RunnerResult::ok, "start");
    client.animating = true;
    send(window, WM_KEYDOWN, VK_LEFT);
    pump();
    check(window.timerRunning(), "the timer runs while the client animates");
    Sleep(30U);
    send(window, WM_TIMER, 1U, 0);
    check(client.elapsed.size() == 1U && client.elapsed[0] == 5U,
          "a tick reports the elapsed time, cut to the longest allowed");
    client.animating = false;
    send(window, WM_TIMER, 1U, 0);
    check(!window.timerRunning(), "the timer stops when the animation ends");
}

void testRunnerClose()
{
    plat::Window window;
    RecordingClient client;
    plat::NativeRunner runner{window, client};
    check(runner.start(runnerConfig(true)) == plat::RunnerResult::ok, "start");
    const HWND handle = window.handle();
    client.consumeClose = true;
    send(window, WM_CLOSE);
    pump();
    check(client.closesSeen == 1 && IsWindow(handle) != FALSE,
          "a client that takes the close request keeps the window");
    client.consumeClose = false;
    send(window, WM_CLOSE);
    pump();
    check(IsWindow(handle) == FALSE, "a close request nobody takes closes the window");
    check(runner.runMessageLoop() == 0, "and the message loop ends with the quit code");
}

void testRunnerNeverNestsSteps()
{
    plat::Window window;
    RecordingClient client;
    client.window = &window;
    plat::NativeRunner runner{window, client};
    check(runner.start(runnerConfig()) == plat::RunnerResult::ok, "start");
    client.animating = true;
    send(window, WM_KEYDOWN, VK_LEFT);
    client.reenter = true;
    pump();
    check(client.deepest == 1, "no step ran inside another");
    check(client.keys.size() == 2U && client.keys[1] == lithe::Key::right,
          "a message sent during a step is handled after it");
}

void testRunnerRunsTheMessageLoop()
{
    plat::Window window;
    class EscapeClient final : public plat::RunnerClient
    {
    public:
        explicit EscapeClient(plat::Window& owner) noexcept : mWindow{owner}
        {
        }
        bool handleKey(lithe::Key key) noexcept override
        {
            keys.push_back(key);
            mWindow.close();
            return false;
        }
        bool handleTextInput(char32_t) noexcept override
        {
            return false;
        }
        bool handlePointer(lithe::PointerEvent) noexcept override
        {
            return false;
        }
        bool advanceTime(std::uint32_t) noexcept override
        {
            return false;
        }
        bool animationsRunning() const noexcept override
        {
            return false;
        }
        bool renderFrame() noexcept override
        {
            // The first frame is drawn with the window made and its step sink set: queue a key
            // for the message loop to find.
            if (!posted)
            {
                posted = PostMessageW(mWindow.handle(), WM_KEYDOWN, VK_ESCAPE, 0) != FALSE;
            }
            return true;
        }

        std::vector<lithe::Key> keys;
        bool posted{false};

    private:
        plat::Window& mWindow;
    } client{window};
    plat::NativeRunner runner{window, client};
    const plat::RunOutcome outcome = runner.run(runnerConfig(true));
    check(outcome.result == plat::RunnerResult::ok && outcome.exitCode == 0,
          "run() starts, loops until the window is gone and returns its quit code");
    check(client.keys.size() == 1U && client.keys[0] == lithe::Key::back,
          "the key posted at start was handled by the loop");
}

} // namespace

int main()
{
    testQueueOrderAndCapacity();
    testQueueCoalescesPointerMoves();
    testKeyTranslation();
    testDefaultKeyBinding();
    testTextFilter();
    testUtf16Joiner();
    testPointMapping();
    testMagnificationChoice();
    testCreate();
    testAutomaticMagnification();
    testKeyMessages();
    testTextMessages();
    testPointerMessages();
    testOtherButtonsAndCapture();
    testWheelMessage();
    testFocusMessages();
    testCloseMessages();
    testSessionEnd();
    testFullQueueKeepsClose();
    testPaintCopiesOnlyTheDirtyRectangle();
    testPresentInvalidatesTheMagnifiedRegion();
    testRunnerStart();
    testRunnerReportsFailures();
    testRunnerMapsKeys();
    testRunnerDrawsOncePerStep();
    testRunnerText();
    testRunnerPointer();
    testRunnerShortcutsAndWheel();
    testRunnerAnimationTimer();
    testRunnerClose();
    testRunnerNeverNestsSteps();
    testRunnerRunsTheMessageLoop();
    if (failures != 0)
    {
        std::printf("%d check(s) failed\n", failures);
        return 1;
    }
    std::printf("platform_win32: all checks passed\n");
    return 0;
}
