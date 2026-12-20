# Widget registry

One row per widget the designer can place and `StaticLayout` can build. The catalog,
[`schema/widgets.json`](../schema/widgets.json), is the source of truth for ids, runtime kinds, C++ types
and XML elements; this page is the index around it: where the class lives, which tests name it, and which
page explains it. `tests/scripts/test_widget_registry.py` fails when this table and the catalog disagree
(a widget missing, extra or out of order, a different kind, type, element or palette group, or a `ViewKind`
without a row; the `ViewKind` check does not depend on order), so adding a widget without a row here fails
CI. It also checks that every header, test file and page named in the table exists, and that the class is
defined in its header; it does **not** check that a listed test file names the class (the Tests column is
a search result written by hand).

Every widget also has a generated section in [WIDGET_PROPERTY_REFERENCE.md](WIDGET_PROPERTY_REFERENCE.md)
(properties, ranges, XML attributes, C++ members). Do not edit that file by hand.

| Id | Runtime kind | C++ type | Header (`include/lithe/`) | XML | Palette group | Tests that name the class (`tests/`) | Topic page |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `panel` | `panel` | `lithe::View` | `view.hpp` | `<panel>` | Containers | (base class: most tests) | - |
| `label` | `label` | `lithe::LabelView` | `widgets.hpp` | `<label>` | Content | `control_objects_test.cpp`, `test_main.cpp`, `text_setpoint_test.cpp`, `transparent_sibling_test.cpp` | - |
| `button` | `button` | `lithe::ButtonView` | `widgets.hpp` | `<button>` | Input | `control_objects_test.cpp`, `drop_down_test.cpp`, `framebuffer_free_test.cpp`, `generated_form_test.cpp`, `test_main.cpp`, `text_events_test.cpp` | BUTTONS.md |
| `progress` | `progress` | `lithe::ProgressView` | `widgets.hpp` | `<progress>` | Content | `transparent_sibling_test.cpp` | - |
| `image` | `image` | `lithe::ImageView` | `widgets.hpp` | `<image>` | Content | none by class name | - |
| `animated-image` | `animatedImage` | `lithe::AnimatedImageView` | `widgets.hpp` | `<image>` | Content | `test_main.cpp` | ANIMATIONS.md |
| `icon` | `icon` | `lithe::IconView` | `widgets.hpp` | `<icon>` | Content | none by class name | - |
| `line` | `line` | `lithe::LineView` | `widgets.hpp` | `<line>` | Content | none by class name | - |
| `scroll` | `scroll` | `lithe::ScrollView` | `widgets.hpp` | `<scroll>` | Containers | `drop_down_test.cpp`, `test_main.cpp` | - |
| `table` | `table` | `lithe::TableView` | `widgets.hpp` | `<table>` | Containers | none by class name | - |
| `picker` | `picker` | `lithe::PickerView` | `widgets.hpp` | `<picker>` | Input | `control_events_test.cpp`, `test_main.cpp` | WHEEL_PICKER.md |
| `checkbox` | `checkbox` | `lithe::CheckboxView` | `widgets.hpp` | `<checkbox>` | Input | `control_events_test.cpp`, `test_main.cpp` | BUTTONS.md |
| `radio` | `radio` | `lithe::RadioButtonView` | `widgets.hpp` | `<radio>` | Input | `control_events_test.cpp`, `test_main.cpp` | BUTTONS.md |
| `text-field` | `textField` | `lithe::TextFieldView` | `widgets.hpp` | `<textfield>` | Input | `test_main.cpp`, `text_events_test.cpp`, `text_setpoint_test.cpp` | CONTROL_OBJECTS.md |
| `softkey` | `softkey` | `lithe::SoftkeyView` | `widgets.hpp` | `<softkey>` | Input | `test_main.cpp` | - |
| `tab-bar` | `tabBar` | `lithe::TabBarView` | `widgets.hpp` | `<tabbar>` | Input | `generated_form_test.cpp`, `test_main.cpp` | TABS.md |
| `tab-view` | `tabView` | `lithe::TabView` | `widgets.hpp` | `<tabview>` | Containers | `generated_form_test.cpp`, `test_main.cpp` | TABS.md |
| `wheel-picker` | `wheelPicker` | `lithe::WheelPickerView` | `widgets.hpp` | `<wheelpicker>` | Input | `control_events_test.cpp`, `generated_form_test.cpp`, `test_main.cpp` | WHEEL_PICKER.md |
| `drop-down` | `dropDown` | `lithe::DropDownView` | `widgets.hpp` | `<dropdown>` | Input | `drop_down_test.cpp` | CONTROL_OBJECTS.md |
| `list` | `list` | `lithe::ListView` | `list_view.hpp` | `<list>` | Input | `list_view_test.cpp` | CONTROL_OBJECTS.md |
| `axis` | `axis` | `lithe::AxisView` | `telemetry_views.hpp` | `<axis>` | Data | `telemetry_views_test.cpp` | TELEMETRY_VIEWS.md |
| `marker-range` | `markerRange` | `lithe::MarkerRangeView` | `telemetry_views.hpp` | `<marker-range>` | Data | `telemetry_views_test.cpp` | TELEMETRY_VIEWS.md |
| `meter` | `meter` | `lithe::MeterView` | `telemetry_views.hpp` | `<meter>` | Data | `telemetry_views_test.cpp` | TELEMETRY_VIEWS.md |
| `plot` | `plot` | `lithe::PlotView` | `telemetry_views.hpp` | `<plot>` | Data | `telemetry_views_test.cpp` | TELEMETRY_VIEWS.md |
| `waterfall` | `waterfall` | `lithe::WaterfallView` | `telemetry_views.hpp` | `<waterfall>` | Data | `telemetry_views_test.cpp` | TELEMETRY_VIEWS.md |

"None by class name" means no file under `tests/*.cpp` names the class. Such a widget is still built and
drawn by the generated-form, native-preview and designer tests, but nothing exercises its behavior on its
own; a change to it should bring a test with it ([CONTRIBUTING.md](../.github/CONTRIBUTING.md), item 4).
The Tests column is a search result, not a coverage claim: a file that only constructs a widget is listed.
`image` and `animated-image` share the `<image>` element; the `animation-frames` property chooses between
them.

## Adding or changing a widget

All of these change together, in one pull request. The first four are the source; the rest must follow.

1. **Catalog**: `schema/widgets.json` (and `schema/widgets.schema.json` if the shape changes). Change
   `schemaVersion` and `compatibilityVersion` only for a breaking change, with a migration.
2. **Generated copies**: regenerate `include/lithe/designer/generated_widget_metadata.hpp`,
   `tools/designer/src/LitheView.Designer.Schema/Generated/BuiltInWidgetCatalog.g.cs` and
   [WIDGET_PROPERTY_REFERENCE.md](WIDGET_PROPERTY_REFERENCE.md) with the VS Code task
   `LitheView: regenerate Item 5 widget metadata` (`.vscode/tasks.json`, listed in `tools/designer/README.md`). The new catalog SHA-256 goes into
   `tests/generated_widget_metadata_test.cpp` and the designer Core tests, together with the new widget and
   property counts.
3. **Runtime class**: the class in `include/lithe/` and `src/`, with the `ViewKind` enumerator and
   `WidgetType` specialization in `include/lithe/widget_types.hpp`.
4. **Construction**: the `construct` case in `include/lithe/layout.hpp`, XML reading in `src/xml_layout.cpp`,
   XML writing in `src/xml_writer.cpp`, and the native preview in `src/designer_preview/preview.cpp` with its
   `preview_tests.cpp`.
5. **Tests**: a C++ test that names the class and fails without the change; a golden frame if it draws
   (named in the pull request with the reason); designer Core and Service tests if the designer sees it, and
   the exact counts in `tools/ci/run_designer_tests.py` (`SUITES`) and `docs/CI.md` moved to match.
6. **Size**: the Arm delta per object in the pull request body. A rise past a ceiling is its own named
   allowance ([CONTRIBUTING.md](../.github/CONTRIBUTING.md), item 6).
7. **Documentation**: a row here, and a topic page or a section in an existing one; `docs/CONFORMANCE.md` if
   the change moves a measured number.

No source under `tools/vscode` names a widget kind, so the extension needs no change for a new widget
unless the widget adds a new editing gesture.
