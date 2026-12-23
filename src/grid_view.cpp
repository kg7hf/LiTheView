// SPDX-FileCopyrightText: 2026 Paul R. Decker
// SPDX-License-Identifier: GPL-3.0-only

#include "lithe/grid_view.hpp"

#include "lithe/detail/arithmetic.hpp"
#include "lithe/detail/index.hpp"
#include "lithe/painter.hpp"

#include <algorithm>
#include <tuple>

namespace lithe
{
namespace
{
constexpr std::int32_t kCellInset{4};
constexpr std::int32_t kMinimumThumb{8};
constexpr std::int32_t kMinimumSlop{4};
constexpr std::int32_t kWheelNotch{120};

std::int32_t magnitude(std::int32_t value) noexcept
{
    return value < 0 ? -value : value;
}
} // namespace

GridView::GridView(Rect frame,
                   const Font& font,
                   std::string_view columns,
                   std::uint8_t rowHeight,
                   Style style) noexcept
    : ControlView(frame, style), mColumns(columns), mFont(&font),
      mRowHeight(rowHeight == 0U ? kDefaultRowHeight : rowHeight)
{
    setFocusable(true);
}

std::size_t GridView::rowCount() const noexcept
{
    return mProvider == nullptr ? 0U : std::min(mProvider->rowCount(), kMaximumRows);
}

std::size_t GridView::columnCount() const noexcept
{
    if (mColumns.empty())
    {
        return 0U;
    }
    std::size_t count = 1U;
    for (const char character : mColumns)
    {
        if (character == '|')
        {
            ++count;
        }
    }
    return std::min(count, kMaximumColumns);
}

GridColumn GridView::column(std::size_t index) const noexcept
{
    GridColumn result{};
    if (index >= columnCount())
    {
        return result;
    }
    std::string_view item = mColumns;
    for (std::size_t skipped = 0U; skipped < index; ++skipped)
    {
        item.remove_prefix(item.find('|') + 1U);
    }
    item = item.substr(0U, item.find('|'));
    const std::size_t firstColon = item.find(':');
    result.title = item.substr(0U, firstColon);
    if (firstColon == std::string_view::npos)
    {
        return result;
    }
    std::string_view rest = item.substr(firstColon + 1U);
    const std::size_t secondColon = rest.find(':');
    std::uint32_t width = 0U;
    for (const char digit : rest.substr(0U, secondColon))
    {
        if (digit < '0' || digit > '9')
        {
            break;
        }
        width = std::min<std::uint32_t>(width * 10U + detail::digitValue(digit), 65535U);
    }
    result.width = detail::saturatingNarrow<std::uint16_t>(width);
    if (secondColon != std::string_view::npos && secondColon + 1U < rest.size())
    {
        const char align = rest[secondColon + 1U];
        result.align = align == 'r'   ? HorizontalAlign::right
                       : align == 'c' ? HorizontalAlign::center
                                      : HorizontalAlign::left;
    }
    return result;
}

bool GridView::hasHeader() const noexcept
{
    for (std::size_t index = 0U; index < columnCount(); ++index)
    {
        if (!column(index).title.empty())
        {
            return true;
        }
    }
    return false;
}

std::int32_t GridView::headerHeight() const noexcept
{
    return hasHeader() ? std::int32_t{mRowHeight} : 0;
}

std::int32_t GridView::contentWidth() const noexcept
{
    return std::max<std::int32_t>(0, frame().width - kIndicatorWidth);
}

std::size_t GridView::visibleRowCount() const noexcept
{
    const std::int32_t room = std::max<std::int32_t>(0, frame().height - headerHeight());
    return std::max<std::size_t>(1U, detail::nonnegativeSize(room / mRowHeight));
}

std::size_t GridView::maxFirst() const noexcept
{
    const std::size_t rows = rowCount();
    const std::size_t whole = visibleRowCount();
    return rows > whole ? rows - whole : 0U;
}

Rect GridView::columnRect(std::size_t column, std::int32_t y) const noexcept
{
    std::int32_t fixed = 0;
    std::int32_t flexible = 0;
    std::int32_t left = 0;
    for (std::size_t index = 0U; index < columnCount(); ++index)
    {
        const std::uint16_t width = this->column(index).width;
        if (width == 0U)
        {
            ++flexible;
        }
        else
        {
            fixed += width;
        }
    }
    const std::int32_t share =
        flexible == 0 ? 0 : std::max<std::int32_t>(0, contentWidth() - fixed) / flexible;
    for (std::size_t index = 0U; index < column && index < columnCount(); ++index)
    {
        const std::uint16_t width = this->column(index).width;
        left += width == 0U ? share : std::int32_t{width};
    }
    const std::uint16_t own = column < columnCount() ? this->column(column).width : 0U;
    return {left, y, own != 0U ? std::int32_t{own} : share, mRowHeight};
}

void GridView::setProvider(GridProvider* provider) noexcept
{
    mProvider = provider;
    mSelected = kNone;
    mFirst = 0U;
    mPressedRow = kNone;
    mDragging = false;
    invalidate();
}

void GridView::setColumns(std::string_view columns) noexcept
{
    mColumns = columns;
    mSelected = kNone;
    mFirst = 0U;
    mPressedRow = kNone;
    mDragging = false;
    invalidate();
}

void GridView::refresh() noexcept
{
    const std::size_t rows = rowCount();
    if (mSelected != kNone)
    {
        if (mSelected >= rows || mProvider->rowKey(mSelected) != mSelectedKey)
        {
            mSelected = kNone;
            for (std::size_t row = 0U; row < rows; ++row)
            {
                if (mProvider->rowKey(row) == mSelectedKey)
                {
                    mSelected = detail::saturatingNarrow<std::uint16_t>(row);
                    break;
                }
            }
        }
    }
    mPressedRow = kNone;
    mDragging = false;
    setFirst(mFirst);
    invalidate();
}

void GridView::setFirst(std::size_t first) noexcept
{
    const auto clamped = detail::saturatingNarrow<std::uint16_t>(std::min(first, maxFirst()));
    if (clamped != mFirst)
    {
        mFirst = clamped;
        invalidate();
    }
}

void GridView::scrollToRow(std::size_t row) noexcept
{
    setFirst(row);
}

std::optional<std::size_t> GridView::selectedRow() const noexcept
{
    if (mSelected == kNone || mSelected >= rowCount())
    {
        return std::nullopt;
    }
    return std::size_t{mSelected};
}

void GridView::ensureVisible(std::size_t row) noexcept
{
    const std::size_t whole = visibleRowCount();
    if (row < mFirst)
    {
        setFirst(row);
    }
    else if (row >= std::size_t{mFirst} + whole)
    {
        setFirst(row - whole + 1U);
    }
}

bool GridView::selectRow(std::optional<std::size_t> row) noexcept
{
    const InteractionGuard guard{*this};
    if (!guard)
    {
        return false;
    }
    if (!row.has_value())
    {
        mSelected = kNone;
        invalidate();
        return true;
    }
    if (*row >= rowCount())
    {
        return false;
    }
    mSelected = detail::saturatingNarrow<std::uint16_t>(*row);
    mSelectedKey = mProvider->rowKey(*row);
    ensureVisible(*row);
    invalidate();
    return true;
}

void GridView::select(std::size_t row) noexcept
{
    const std::size_t previous = mSelected == kNone ? kNoRow : std::size_t{mSelected};
    mSelected = detail::saturatingNarrow<std::uint16_t>(row);
    mSelectedKey = mProvider->rowKey(row);
    ensureVisible(row);
    invalidate();
    if (previous != row)
    {
        notifySelectionChanged({previous, row});
    }
}

void GridView::moveSelection(std::size_t row) noexcept
{
    select(row);
}

std::optional<std::size_t> GridView::rowAt(Point local) const noexcept
{
    const std::int32_t top = headerHeight();
    if (local.x < 0 || local.x >= frame().width || local.y < top || local.y >= frame().height)
    {
        return std::nullopt;
    }
    const std::size_t row =
        std::size_t{mFirst} + detail::nonnegativeSize((local.y - top) / mRowHeight);
    if (row >= rowCount())
    {
        return std::nullopt;
    }
    return row;
}

bool GridView::handleKey(Key key) noexcept
{
    const InteractionGuard guard{*this};
    const std::size_t rows = rowCount();
    if (!guard || !interactionEnabled() || rows == 0U)
    {
        return false;
    }
    if (key != Key::up && key != Key::down && key != Key::pageUp && key != Key::pageDown &&
        key != Key::home && key != Key::end)
    {
        return false; // Left and right traverse focus; Select activates.
    }
    mSuppressActivation = false;
    moveSelection(keyTarget(key, rows));
    return true; // Clamps at both ends, never wraps.
}

// The row a navigation key goes to from the selection, clamped to the rows.
std::size_t GridView::keyTarget(Key key, std::size_t rows) const noexcept
{
    const std::size_t last = rows - 1U;
    if (key == Key::home)
    {
        return 0U;
    }
    if (key == Key::end)
    {
        return last;
    }
    if (mSelected == kNone)
    {
        return mFirst; // The first press only picks a row.
    }
    const std::size_t from = mSelected;
    const std::size_t whole = visibleRowCount();
    switch (key)
    {
    case Key::up:
        return from == 0U ? 0U : from - 1U;
    case Key::down:
        return std::min(from + 1U, last);
    case Key::pageUp:
        return from > whole ? from - whole : 0U;
    default:
        return std::min(from + whole, last);
    }
}

bool GridView::handleScroll(std::int32_t delta) noexcept
{
    if (rowCount() <= visibleRowCount())
    {
        return false;
    }
    const std::int32_t notches = (magnitude(delta) + kWheelNotch - 1) / kWheelNotch;
    const std::size_t rows = detail::nonnegativeSize(notches * kRowsPerNotch);
    if (delta > 0)
    {
        setFirst(rows >= mFirst ? 0U : std::size_t{mFirst} - rows);
    }
    else
    {
        setFirst(std::size_t{mFirst} + rows);
    }
    return true;
}

bool GridView::dragTo(Point local) noexcept
{
    const std::int32_t travel = std::int32_t{mDragStartY} - local.y;
    if (!mDragging && magnitude(travel) < std::max(kMinimumSlop, std::int32_t{mRowHeight} / 2))
    {
        return false;
    }
    mDragging = true;
    mPressedRow = kNone;
    const std::int32_t rows = travel / mRowHeight;
    const std::int32_t first = std::int32_t{mDragFirst} + rows;
    setFirst(detail::nonnegativeSize(std::max<std::int32_t>(0, first)));
    invalidate();
    return true;
}

void GridView::handlePointerEvent(PointerEvent event) noexcept
{
    const InteractionGuard guard{*this};
    if (!guard || !interactionEnabled())
    {
        return;
    }
    View::handlePointerEvent(event);
    if (event.phase == PointerPhase::pressed)
    {
        mSuppressActivation = false;
        mDragging = false;
        mDragStartY = detail::saturatingNarrow<std::int16_t>(event.position.y);
        mDragFirst = mFirst;
        const auto row = rowAt(event.position);
        mPressedRow = row.has_value() ? detail::saturatingNarrow<std::uint16_t>(*row) : kNone;
        invalidate();
        return;
    }
    if (event.phase == PointerPhase::moved)
    {
        if (mPressedRow != kNone || mDragging)
        {
            std::ignore = dragTo(event.position);
        }
        return;
    }
    const auto released = rowAt(event.position);
    const std::uint16_t pressed = mPressedRow;
    const bool dragged = mDragging;
    mPressedRow = kNone;
    mDragging = false;
    invalidate();
    mSuppressActivation = event.phase == PointerPhase::released;
    if (event.phase == PointerPhase::released && !dragged && pressed != kNone &&
        released.has_value() && *released == pressed)
    {
        select(*released);
        notifyItemActivated({*released});
    }
}

void GridView::activate() noexcept
{
    const InteractionGuard guard{*this};
    if (!guard || !interactionEnabled())
    {
        return;
    }
    if (mSuppressActivation)
    {
        mSuppressActivation = false;
        return;
    }
    if (const auto row = selectedRow())
    {
        notifyItemActivated({*row});
    }
}

void GridView::focusChanged() noexcept
{
    mPressedRow = kNone;
    mDragging = false;
    mSuppressActivation = false;
    invalidate();
}

void GridView::drawHeader(Painter& painter, Rect row) const noexcept
{
    const Style base = style();
    const Style current = resolvedStyle();
    painter.fillRect(row, base.border);
    for (std::size_t column = 0U; column < columnCount(); ++column)
    {
        const Rect cell = columnRect(column, row.y);
        const GridColumn spec = this->column(column);
        painter.drawTextLayout(
            {row.x + cell.x + kCellInset, row.y, cell.width - (kCellInset * 2), row.height},
            spec.title,
            *mFont,
            current.foreground,
            {.align = {spec.align, VerticalAlign::center},
             .overflow = TextOverflow::ellipsis,
             .scale = base.textScale,
             .rawText = true});
    }
}

void GridView::drawRow(Painter& painter, Rect row, std::size_t index, bool selected) const noexcept
{
    const Style base = style();
    const Style current = resolvedStyle();
    if (selected || mPressedRow == index)
    {
        painter.fillRect(row, enabled() ? base.accent : current.background);
    }
    for (std::size_t column = 0U; column < columnCount(); ++column)
    {
        const Rect cell = columnRect(column, row.y);
        painter.drawTextLayout(
            {row.x + cell.x + kCellInset, row.y, cell.width - (kCellInset * 2), row.height},
            mProvider->cell(index, column),
            *mFont,
            current.foreground,
            {.align = {this->column(column).align, VerticalAlign::center},
             .overflow = TextOverflow::ellipsis,
             .scale = base.textScale,
             .rawText = true});
    }
}

void GridView::drawIndicator(Painter& painter, Rect bounds) const noexcept
{
    const std::size_t rows = rowCount();
    const std::size_t whole = visibleRowCount();
    if (rows <= whole)
    {
        return;
    }
    const Style base = style();
    const Style current = resolvedStyle();
    const std::int32_t top = bounds.y + headerHeight();
    const std::int32_t track = std::max<std::int32_t>(1, bounds.bottom() - top);
    const std::int32_t total = detail::saturatingNarrow<std::int32_t>(rows);
    const std::int32_t shown = detail::saturatingNarrow<std::int32_t>(whole);
    const std::int32_t thumb =
        std::min(track, std::max(kMinimumThumb, detail::multiplyDivide(track, shown, total)));
    const std::int32_t range = detail::saturatingNarrow<std::int32_t>(maxFirst());
    const std::int32_t offset =
        range == 0 ? 0 : detail::multiplyDivide(track - thumb, std::int32_t{mFirst}, range);
    const std::int32_t x = bounds.right() - kIndicatorWidth;
    painter.fillRect({x, top, kIndicatorWidth, track}, base.border);
    painter.fillRect({x, top + offset, kIndicatorWidth, thumb}, current.foreground);
}

void GridView::drawSelf(Painter& painter, Rect bounds) noexcept
{
    const Style base = style();
    const Style current = resolvedStyle();
    painter.fillRect(bounds, base.background);
    if (mFont == nullptr)
    {
        return;
    }
    const Rect saved = painter.clip();
    painter.setClip(intersect(saved, bounds));
    if (hasHeader())
    {
        drawHeader(painter, {bounds.x, bounds.y, contentWidth(), mRowHeight});
    }
    if (mProvider != nullptr)
    {
        const std::size_t rows = rowCount();
        std::int32_t y = bounds.y + headerHeight();
        for (std::size_t index = mFirst; index < rows && y < bounds.bottom(); ++index)
        {
            drawRow(painter, {bounds.x, y, contentWidth(), mRowHeight}, index, index == mSelected);
            y += mRowHeight;
        }
    }
    drawIndicator(painter, bounds);
    painter.setClip(saved);
    painter.strokeRect(bounds, focused() ? current.foreground : base.border, 1U);
}

} // namespace lithe
