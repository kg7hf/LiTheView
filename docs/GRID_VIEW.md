# Grid view

`lithe::GridView` (`include/lithe/grid_view.hpp`) is a table of text cells over a caller-owned row
provider: a header, fixed or shared column widths, whole-row scrolling and a selected row.

## Use

- Columns are one string, `title[:width[:l|c|r]]` joined by `|`, for example `"Time:52|Station:80|Heard"`.
  A width of 0 or none shares the remaining width; up to 8 columns; a grid whose titles are all empty has
  no header. The string is borrowed and parsed on use, so nothing is stored.
- Rows come from a `GridProvider`: `rowCount()`, `cell(row, column)` (valid until the next call) and
  optionally `rowKey(row)`. The grid owns no row storage and allocates nothing per frame; it asks only for
  the cells it draws. Call `refresh()` when the rows change; the selection follows its row key.
- A touch-sized row is the `rowHeight` argument (default 28).
- Selection moves only by a press, or by Up, Down, Page up, Page down, Home and End while focused. A press
  and release on a row selects it and reports activation. Dragging scrolls by whole rows and selects
  nothing. The mouse wheel scrolls three rows a notch. Select activates the selected row.
- Selection and activation use the same `selectionChanged` and `itemActivated` reports as `ListView`.
  Programmatic `selectRow` is silent.

## Not a designer kind yet

The grid has no `ViewKind`, XML element, schema entry or designer support. A page places it by override
(a custom view in the layout) or constructs it directly. Making it a designer kind is deferred: a new
kind adds a case to the kind switches in `StaticLayout` (`build`, `kindFor`, `storageAddress`), the XML
reader and writer and `defaultSurfacePlacement`, and the complexity gate (`tools/check_complexity.py`)
refuses any rise in those functions over the merge base. Those switches have to be made table-driven
first. That is backlog, not N4 slice 1. The `columns` text format above is already the form a designer
property would take.

Size: see "N4 slice 1 allowance" in [CONFORMANCE.md](CONFORMANCE.md).
