// SPDX-FileCopyrightText: 2026 Paul R. Decker
// SPDX-License-Identifier: GPL-3.0-only

#pragma once

#include "lithe/control_view.hpp"
#include "lithe/detail/number.hpp"
#include "lithe/font.hpp"

#include <cstddef>
#include <cstdint>
#include <limits>
#include <optional>
#include <span>
#include <string_view>

namespace lithe
{

// One column of a grid: a title for the header row and a width in pixels. A width of 0 takes an
// equal share of what the fixed widths leave. The title is a view into the grid's column text.
struct GridColumn
{
    std::string_view title{};
    std::uint16_t width{0U};
    HorizontalAlign align{HorizontalAlign::left};
};

// The rows of a grid, held by the application. The grid owns no row storage and keeps no copy of
// a cell: it asks for the text of the cells it draws, when it draws them.
class GridProvider
{
public:
    GridProvider() = default;
    virtual ~GridProvider() = default;
    GridProvider(const GridProvider&) = delete;
    GridProvider& operator=(const GridProvider&) = delete;
    GridProvider(GridProvider&&) = delete;
    GridProvider& operator=(GridProvider&&) = delete;

    virtual std::size_t rowCount() const noexcept = 0;
    // The text of one cell. row is below rowCount() and column below the grid's column count. The
    // view is valid until the next call of this function, so a provider may format into one
    // small buffer of its own.
    virtual std::string_view cell(std::size_t row, std::size_t column) const noexcept = 0;
    // An identity for a row that does not change when rows are added above it. The grid finds the
    // selected row again by it after refresh(). The default is the row number.
    virtual std::uint32_t rowKey(std::size_t row) const noexcept
    {
        return detail::saturatingNarrow<std::uint32_t>(row);
    }
};

// A table of text cells over a provider: a header row, fixed column widths, rows fetched while
// drawing, vertical scrolling and one selected row. No cell is an object. The rows and columns
// are the application's; the grid draws what the provider says now.
//
// Input, so that a touch panel needs nothing else: a press on a row and a release on the same row
// selects it (selection changed, if it was not already) and activates it (item activated); a drag
// up or down scrolls instead and selects nothing; a wheel scrolls; Up, Down, Page up, Page down,
// Home and End move the selection (with none selected, the first of them selects the first visible
// row); Select activates the selected row. There is no hover and no selection by anything else.
class GridView : public ControlView
{
public:
    static constexpr std::size_t kMaximumRows{65534U};
    static constexpr std::size_t kMaximumColumns{8U};
    static constexpr std::size_t kNoRow{std::numeric_limits<std::size_t>::max()};
    static constexpr std::uint8_t kDefaultRowHeight{28U};
    static constexpr std::int32_t kRowsPerNotch{3};
    static constexpr std::int32_t kIndicatorWidth{3};

    // columns is the column text: the columns separated by '|', each "title", "title:width" or
    // "title:width:align" with align one of l, c, r (left, the default, center, right). A title may
    // be empty and a width 0 or missing shares the rest: "Time:56|Station:120|Summary" is a header
    // and three columns. It is borrowed, as the list's items are, so it also comes from the XML of
    // a form. The same text decides the columns of a grid built from a form.
    GridView(Rect frame,
             const Font& font,
             std::string_view columns = {},
             std::uint8_t rowHeight = kDefaultRowHeight,
             Style style = {}) noexcept;

    // The provider and the column text are borrowed and must outlive the grid. Both calls reset
    // the selection and the scroll position. Columns beyond kMaximumColumns are ignored.
    void setProvider(GridProvider* provider) noexcept;
    void setColumns(std::string_view columns) noexcept;
    [[nodiscard]] GridColumn column(std::size_t index) const noexcept;
    // The provider's rows changed. Selection follows its row key: it stays on the same row when
    // rows come and go above it, and clears when its row is gone. Silent: no event. The scroll
    // position is clamped to the new row count.
    void refresh() noexcept;

    [[nodiscard]] std::size_t rowCount() const noexcept;
    [[nodiscard]] std::size_t columnCount() const noexcept;
    // Rows that fit under the header, whole or part: a row cut by the frame counts.
    [[nodiscard]] std::size_t visibleRowCount() const noexcept;
    [[nodiscard]] std::size_t firstVisibleRow() const noexcept
    {
        return mFirst;
    }
    // Scrolls so row is the first one shown, as far as the row count allows.
    void scrollToRow(std::size_t row) noexcept;
    [[nodiscard]] std::optional<std::size_t> selectedRow() const noexcept;
    // Silent application refresh: moves the selection and scrolls it into view, with no event.
    // nullopt clears it. False for a row that does not exist.
    [[nodiscard]] bool selectRow(std::optional<std::size_t> row) noexcept;
    // The row under a point in the grid's own coordinates; nullopt on the header and below the
    // rows.
    [[nodiscard]] std::optional<std::size_t> rowAt(Point local) const noexcept;
    [[nodiscard]] std::int32_t rowHeight() const noexcept
    {
        return mRowHeight;
    }

    bool handleKey(Key key) noexcept override;
    bool handleScroll(std::int32_t delta) noexcept override;
    void handlePointerEvent(PointerEvent event) noexcept override;
    void activate() noexcept override;

protected:
    void focusChanged() noexcept override;
    void drawSelf(Painter& painter, Rect absoluteFrame) noexcept override;

private:
    static constexpr std::uint16_t kNone{0xffffU};

    [[nodiscard]] bool hasHeader() const noexcept;
    [[nodiscard]] std::int32_t headerHeight() const noexcept;
    [[nodiscard]] std::int32_t contentWidth() const noexcept;
    [[nodiscard]] Rect columnRect(std::size_t column, std::int32_t y) const noexcept;
    [[nodiscard]] std::size_t maxFirst() const noexcept;
    void setFirst(std::size_t first) noexcept;
    void moveSelection(std::size_t row) noexcept;
    [[nodiscard]] std::size_t keyTarget(Key key, std::size_t rows) const noexcept;
    void select(std::size_t row) noexcept;
    void ensureVisible(std::size_t row) noexcept;
    void drawRow(Painter& painter, Rect row, std::size_t index, bool selected) const noexcept;
    void drawHeader(Painter& painter, Rect row) const noexcept;
    void drawIndicator(Painter& painter, Rect bounds) const noexcept;
    [[nodiscard]] bool dragTo(Point local) noexcept;

    GridProvider* mProvider{nullptr};
    std::string_view mColumns{};
    const Font* mFont;
    std::uint32_t mSelectedKey{0U};
    std::uint16_t mFirst{0U};
    std::uint16_t mSelected{kNone};
    std::uint16_t mPressedRow{kNone};
    std::uint16_t mDragFirst{0U};
    std::int16_t mDragStartY{0};
    std::uint8_t mRowHeight{kDefaultRowHeight};
    bool mDragging{false};
    bool mSuppressActivation{false};
};

} // namespace lithe
