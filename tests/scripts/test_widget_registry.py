# SPDX-FileCopyrightText: 2026 Paul R. Decker
# SPDX-License-Identifier: GPL-3.0-only

"""docs/WIDGET_REGISTRY.md has exactly one row per widget of schema/widgets.json, in the catalog's order."""

from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

REPOSITORY = Path(__file__).resolve().parents[2]
CATALOG = json.loads((REPOSITORY / "schema" / "widgets.json").read_text(encoding="utf-8"))
REGISTRY = (REPOSITORY / "docs" / "WIDGET_REGISTRY.md").read_text(encoding="utf-8")
VIEW_KINDS = (REPOSITORY / "include" / "lithe" / "widget_types.hpp").read_text(encoding="utf-8")


def registry_rows(text: str) -> list[list[str]]:
    rows = []
    for line in text.splitlines():
        if line.startswith("| `"):
            rows.append([cell.strip().strip("`") for cell in line.strip().strip("|").split("|")])
    return rows


def view_kinds(text: str) -> list[str]:
    body = re.search(r"enum class ViewKind[^{]*\{([^}]*)\}", text)
    assert body is not None
    return [name.strip() for name in body.group(1).split(",") if name.strip()]


class WidgetRegistryTests(unittest.TestCase):
    def test_every_catalog_widget_has_one_row_in_catalog_order(self) -> None:
        ids = [widget["id"].rsplit(".", 1)[-1] for widget in CATALOG["widgets"]]
        self.assertEqual([row[0] for row in registry_rows(REGISTRY)], ids)

    def test_a_row_repeats_the_catalogs_kind_type_and_element(self) -> None:
        for widget, row in zip(CATALOG["widgets"], registry_rows(REGISTRY)):
            self.assertEqual(row[1], widget["runtimeKind"], widget["id"])
            self.assertEqual(row[2], widget["cppType"], widget["id"])
            self.assertEqual(row[4], f"<{widget['xml']['element']}>", widget["id"])
            self.assertEqual(row[5], widget["paletteGroup"], widget["id"])

    def test_every_view_kind_is_a_registry_kind(self) -> None:
        self.assertEqual(sorted(view_kinds(VIEW_KINDS)), sorted(row[1] for row in registry_rows(REGISTRY)))

    def test_the_header_and_test_files_named_exist(self) -> None:
        for row in registry_rows(REGISTRY):
            self.assertTrue((REPOSITORY / "include" / "lithe" / row[3]).is_file(), row[0])
            for name in re.findall(r"`([\w.]+\.cpp)`", row[6]):
                self.assertTrue((REPOSITORY / "tests" / name).is_file(), (row[0], name))
            if row[7] != "-":
                self.assertTrue((REPOSITORY / "docs" / row[7]).is_file(), (row[0], row[7]))

    def test_the_class_is_defined_in_the_header_named(self) -> None:
        for row in registry_rows(REGISTRY):
            name = row[2].rsplit("::", 1)[-1]
            header = (REPOSITORY / "include" / "lithe" / row[3]).read_text(encoding="utf-8")
            self.assertRegex(header, re.compile(rf"^class {name}\b[^;]*?\{{", re.MULTILINE), row[0])


if __name__ == "__main__":
    unittest.main()
