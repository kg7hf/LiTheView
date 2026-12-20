# SPDX-FileCopyrightText: 2026 Paul R. Decker
# SPDX-License-Identifier: GPL-3.0-only

"""Tests for tools/check_casts.py: a sample of every cast form is caught, in every folder and file
type the audit reads, and the forms that look like casts but are not stay quiet.
Run: python -m unittest discover -s tests/scripts -v"""

from __future__ import annotations

import io
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock
from typing import Dict, List

REPOSITORY = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPOSITORY / "tools"))

import check_casts as audit  # noqa: E402

PRELUDE = "#include <cstdint>\n"
TAGGED = "// LITHEVIEW_CAST_BOUNDARY: a test boundary\n"


def run_audit(files: Dict[str, str], exact: Dict[str, int] | None = None) -> audit.Report:
    """Write ``files`` (relative path to text) into a fresh folder and audit it. The preview and
    simulator boundaries are exact figures for the whole repository, so a small tree turns them off."""
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        for relative, text in files.items():
            path = root / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        return audit.audit(root, exact={} if exact is None else exact)


def kinds(report: audit.Report) -> List[str]:
    return [finding.kind for finding in report.findings]


class CaughtFormsTests(unittest.TestCase):
    """Each sample must fail the audit, and the failure must name the line."""

    def assert_caught(self, body: str, kind: str, line: int, extra: str = "", path: str = "src/sample.cpp") -> None:
        report = run_audit({path: PRELUDE + extra + body})
        matching = [finding for finding in report.findings if finding.kind == kind]
        self.assertTrue(matching, f"{body!r} was not reported as {kind}: {report.findings}")
        self.assertEqual(matching[0].line, line, report.findings)

    def test_each_named_cast_without_a_tag_is_caught(self) -> None:
        for spelling in (
            "static_cast<std::uint8_t>(value)",
            "reinterpret_cast<const char*>(pointer)",
            "const_cast<int*>(pointer)",
            "dynamic_cast<Derived*>(base)",
            "std::bit_cast<std::uint32_t>(real)",
            "std::launder(pointer)",
            "std::launder<int*>(pointer)",
            "launder(pointer)",
            "std::start_lifetime_as_array<Item>(pointer, 4U)",
            "std::start_lifetime_as<Item>(pointer)",
        ):
            with self.subTest(spelling=spelling):
                self.assert_caught(f"auto x = {spelling};\n", "unreviewed explicit cast", 2)

    def test_a_named_cast_split_over_lines_is_caught(self) -> None:
        self.assert_caught("auto x = static_cast\n    <std::uint8_t>(value);\n", "unreviewed explicit cast", 2)
        self.assert_caught("auto x = static_cast<\n    std::uint8_t>(value);\n", "unreviewed explicit cast", 2)

    def test_the_tag_may_sit_on_the_line_or_one_or_two_lines_above_but_not_three(self) -> None:
        line = "auto x = static_cast<std::uint8_t>(value);\n"
        self.assertEqual(kinds(run_audit({"src/a.cpp": PRELUDE + TAGGED + line})), [])
        self.assertEqual(kinds(run_audit({"src/a.cpp": PRELUDE + TAGGED + "\n" + line})), [])
        self.assertEqual(
            kinds(run_audit({"src/a.cpp": PRELUDE + "auto x = static_cast<std::uint8_t>(v); // LITHEVIEW_CAST_BOUNDARY: ok\n"})),
            [],
        )
        self.assertEqual(
            kinds(run_audit({"src/a.cpp": PRELUDE + TAGGED + "\n\n" + line})), ["unreviewed explicit cast"]
        )

    def test_a_c_style_cast_to_each_kind_of_type_is_caught(self) -> None:
        samples = {
            "fixed width": "auto x = (std::uint8_t)value;\n",
            "global fixed width": "auto x = (uint16_t)value;\n",
            "builtin": "auto x = (int)value;\n",
            "two word builtin": "auto x = (unsigned char)value;\n",
            "long long": "auto x = (unsigned long long)value;\n",
            "size": "auto x = (std::size_t)value;\n",
            "floating": "auto x = (float)value;\n",
            "bool": "auto x = (bool)value;\n",
            "pointer": "auto x = (const char*)pointer;\n",
            "pointer to pointer": "auto x = (void **)pointer;\n",
            "reference": "auto x = (Thing&)other;\n",
            "void result": "(void)call();\n",
            "void result after if": "if (ready) (void)call();\n",
            "after return": "int f() { return (int)value; }\n",
            "after comparison": "bool f() { return a > (int)value; }\n",
            "negative operand": "auto x = (int)-1;\n",
            "address": "auto x = (std::uintptr_t)&value;\n",
        }
        for label, body in samples.items():
            with self.subTest(label=label):
                self.assert_caught(body, "C-style cast", 2)

    def test_a_c_style_cast_to_a_type_the_tree_declares_is_caught(self) -> None:
        declarations = (
            "enum class ViewKind : std::uint8_t { a };\n"
            "using ViewId = std::uint16_t;\n"
            "struct Rect { int x; };\n"
        )
        for body in ("auto x = (ViewKind)3;\n", "auto x = (ViewId)3;\n", "auto x = (Rect)3;\n", "auto x = (lithe::ViewKind)3;\n"):
            with self.subTest(body=body):
                report = run_audit({"src/a.cpp": PRELUDE + declarations + body})
                self.assertEqual(kinds(report), ["C-style cast"], report.findings)

    def test_a_c_style_cast_split_over_lines_is_caught_on_its_first_line(self) -> None:
        self.assert_caught("auto x = (std::uint32_t)\n    value;\n", "C-style cast", 2)
        self.assert_caught("auto x = (\n    std::uint8_t\n    )value;\n", "C-style cast", 2)
        self.assert_caught("auto x = (const\n    char *)\n    pointer;\n", "C-style cast", 2)

    def test_a_functional_cast_of_a_scalar_or_enumeration_is_caught(self) -> None:
        declarations = "enum class ViewKind : std::uint8_t { a };\nusing ViewId = std::uint16_t;\n"
        samples = (
            "auto x = std::int32_t(value);\n",
            "auto x = std::uint8_t(value + 1U);\n",
            "auto x = int(value);\n",
            "auto x = unsigned(value);\n",
            "auto x = double(value);\n",
            "auto x = bool(value);\n",
            "auto x = char('0' + digit);\n",
            "auto x = std::size_t(index);\n",
            "auto x = std::ptrdiff_t(offset);\n",
            "auto x = ViewKind(3);\n",
            "auto x = ViewId(3);\n",
            "auto x = flag ? std::uint8_t(a) : std::uint8_t(b);\n",
            "int f() { return std::int32_t(value); }\n",
            "auto x = values[std::size_t(index)];\n",
            "auto x = std::uint8_t (value);\n",
        )
        for body in samples:
            with self.subTest(body=body):
                report = run_audit({"src/a.cpp": PRELUDE + declarations + body})
                self.assertEqual(kinds(report), ["functional cast"], report.findings)

    def test_a_qualified_functional_cast_is_caught_whatever_its_qualification(self) -> None:
        declarations = (
            "namespace lithe { enum class ViewKind : std::uint8_t { a }; namespace detail { using Alias = std::uint16_t; } }\n"
        )
        samples = (
            "auto x = lithe::ViewKind(3);\n",
            "auto x = ::lithe::ViewKind(3);\n",
            "auto x = lithe::detail::Alias(3);\n",
            "auto x = detail::Alias(3);\n",
            "auto x = ::std::int32_t(value);\n",
            "auto x = ::std::uint8_t(value);\n",
            "auto x = std::int32_t(value);\n",
            "int f() { return lithe::ViewKind(raw) == lithe::ViewKind::a; }\n",
        )
        for body in samples:
            with self.subTest(body=body):
                report = run_audit({"src/a.cpp": PRELUDE + declarations + body})
                self.assertEqual(kinds(report), ["functional cast"], report.findings)

    def test_an_enumeration_brace_conversion_of_a_runtime_value_is_caught(self) -> None:
        declarations = (
            "namespace lithe { enum class ViewKind : std::uint8_t { a, b }; }\n"
            "enum class Key : std::uint8_t { up, down };\n"
        )
        samples = (
            "auto x = lithe::ViewKind{raw};\n",
            "auto x = ::lithe::ViewKind{raw};\n",
            "auto x = Key{raw};\n",
            "auto x = Key{values[index]};\n",
            "auto x = Key{message.key};\n",
            "auto x = Key{read()};\n",
            "auto x = Key{kDefaultKey};\n",
            "auto x = Key{\n    raw};\n",
            "Key f(std::uint8_t raw) { return Key{raw}; }\n",
            "auto x = Key{config::gRuntime};\n",
            "auto x = Key{detail::kSomeInt};\n",
            "auto x = lithe::ViewKind{lithe::Other::a};\n",
            "auto x = Key{Other::up};\n",
        )
        for body in samples:
            with self.subTest(body=body):
                report = run_audit({"src/a.cpp": PRELUDE + declarations + body})
                self.assertEqual(kinds(report), ["enumeration brace conversion of a runtime value"], report.findings)

    def test_an_enumeration_brace_conversion_as_a_declaration_or_member_initializer_is_caught(self) -> None:
        declarations = "enum class Key : std::uint8_t { up, down };\nnamespace lithe { enum class ViewKind : std::uint8_t { a }; }\n"
        samples = (
            "void f(std::uint8_t raw) { const Key key{raw}; }\n",
            "void f(std::uint8_t raw) { Key key{raw}; }\n",
            "void f(std::uint8_t raw) { constexpr Key key{raw}; }\n",
            "void f(std::uint8_t raw) { lithe::ViewKind kind{raw}; }\n",
            "void f() { static constexpr Key key{config::gRuntime}; }\n",
            "struct Holder { Key mKind; explicit Holder(std::uint8_t raw) : mKind{raw} {} };\n",
            "struct Holder { int a; Key mKind; Holder(int x, std::uint8_t raw) : a{x}, mKind{raw} {} };\n",
            "struct Holder { Key mKind{}; explicit Holder(std::uint8_t raw) : mKind{detail::kSomeInt} {} };\n",
        )
        for body in samples:
            with self.subTest(body=body):
                report = run_audit({"src/a.cpp": PRELUDE + declarations + body})
                self.assertEqual(kinds(report), ["enumeration brace conversion of a runtime value"], report.findings)

    def test_a_functional_cast_through_a_pointer_or_reference_alias_is_caught(self) -> None:
        for declaration in (
            "using WordPointer = const std::uint32_t*;\n",
            "using WordPointer = std::uint32_t const *;\n",
            "using WordPointer = const volatile std::uint32_t* const;\n",
            "typedef const std::uint32_t* WordPointer;\n",
            "using WordPointer = std::uint32_t&;\n",
            "using WordPointer = std::uint32_t&&;\n",
        ):
            with self.subTest(declaration=declaration):
                report = run_audit({"src/a.cpp": PRELUDE + declaration + "auto w = *WordPointer(bytes);\n"})
                self.assertEqual(kinds(report), ["functional cast"], report.findings)

    def test_a_functional_cast_to_a_template_type_parameter_is_caught(self) -> None:
        samples = (
            "template <typename To, typename From> To checkedValue(From v) { return To(v); }\n",
            "template <class To> To twice(To v) { return To(v + v); }\n",
            "template <std::integral Destination, std::integral Source>\nDestination narrow(Source v)\n{\n    return Destination(v);\n}\n",
            "template <typename T> struct Box { static T make(int v) { return T(v); } };\n",
            "template <typename T, std::size_t N = 4U> T first(const T* p) { return T (p[0]); }\n",
            "template <typename... Ts> auto all(int v) { return (Ts(v), ...); }\n",
        )
        for body in samples:
            with self.subTest(body=body):
                report = run_audit({"src/a.cpp": PRELUDE + body})
                self.assertEqual(kinds(report), ["functional cast"], report.findings)

    def test_a_named_cast_spelled_through_a_macro_is_caught(self) -> None:
        for body in (
            "#define LITHE_AS static_cast\n",
            "#  define LITHE_AS  reinterpret_cast\n",
            "#define LITHE_AS(T, x) static_cast<T>(x)\n",
            "#define LITHE_AS \\\n    const_cast\n",
            "#define LITHE_LAUNDER std::launder\n",
            "#define LITHE_BITS std::bit_cast\n",
        ):
            with self.subTest(body=body):
                report = run_audit({"src/a.cpp": PRELUDE + body})
                self.assertEqual(kinds(report), ["unreviewed explicit cast"], report.findings)

    def test_each_vendor_fallback_type_is_caught(self) -> None:
        for name in (
            "GPIO_PinState", "FunctionalState", "FlagStatus", "ITStatus", "ErrorStatus", "osStatus_t",
            "osPriority_t", "HAL_StatusTypeDef", "IRQn_Type", "TickType_t", "UART_HandleTypeDef",
        ):
            for body in (f"auto a = ({name})raw;\n", f"auto b = {name}(raw);\n"):
                with self.subTest(body=body):
                    self.assertEqual(len(run_audit({"src/a.cpp": PRELUDE + body}).findings), 1, body)

    def test_a_cast_into_a_vendor_type_is_caught_even_when_the_vendor_header_is_not_audited(self) -> None:
        header = (
            "typedef enum { HAL_OK = 0, HAL_ERROR = 1 } HAL_StatusTypeDef;\n"
            "typedef uint32_t Vendor_Ticks;\n"
            "typedef enum Vendor_Mode_Tag { vendor_a } Vendor_Mode;\n"
            "typedef struct { int x; } GPIO_TypeDef;\n"
            "auto vendorCast = (int)notReadByTheAudit;\n"
        )
        uses = (
            "auto a = (HAL_StatusTypeDef)raw;\n",
            "auto b = HAL_StatusTypeDef(raw);\n",
            "auto c = (Vendor_Ticks)raw;\n",
            "auto d = Vendor_Ticks(raw);\n",
            "auto e = (Vendor_Mode)raw;\n",
            "auto f = Vendor_Mode{raw};\n",
            "auto g = (GPIO_TypeDef*)raw;\n",
        )
        for folder, listed in (("examples/e/Drivers/HAL/hal.h", False), ("examples/e/Core/Inc/vendor.h", True)):
            for use in uses:
                with self.subTest(header=folder, use=use):
                    files = {folder: header, "examples/e/App/a.cpp": PRELUDE + use}
                    if listed:
                        files[audit.SKIP_LIST] = f"{folder} | test vendor header\n"
                    report = run_audit(files)
                    self.assertEqual([finding.path for finding in report.findings], ["examples/e/App/a.cpp"], report.findings)
                    self.assertEqual(len(report.findings), 1)

    def test_vendor_names_are_known_when_the_vendor_submodules_are_not_populated(self) -> None:
        for use in ("auto a = (HAL_StatusTypeDef)raw;\n", "auto b = (IRQn_Type)raw;\n", "auto c = (TickType_t)raw;\n"):
            with self.subTest(use=use):
                self.assertEqual(kinds(run_audit({"src/a.cpp": PRELUDE + use})), ["C-style cast"])

    def test_the_same_sample_is_caught_in_every_folder_and_file_type_the_audit_reads(self) -> None:
        sample = "auto x = static_cast<std::uint8_t>(value);\nauto y = (int)value;\nauto z = int(value);\n"
        places = (
            "include/lithe/a.hpp",
            "include/lithe/a.h",
            "src/a.cpp",
            "src/a.cc",
            "src/a.cxx",
            "src/a.inl",
            "src/a.ipp",
            "src/a.tpp",
            "resources/fonts/a.cpp",
            "tests/a.cpp",
            "tests/deep/er/a.hpp",
            "tests/designer-fixtures/a.hpp",
            "examples/anything/App/a.hpp",
            "examples/anything/Tests/a.cpp",
            "examples/stm32h750b-dk-sdr/Application/a.hpp",
            "tools/a.cpp",
            "tools/designer/templates/simulator/a.cpp",
            "tools/designer/other/a.hpp",
            "cmake/render_config.hpp.in",
            "examples/anything/cmake/front_panel.hpp.in",
            "tests/package_consumer/configuration.hpp.in",
            "a.cpp",
        )
        for place in places:
            with self.subTest(place=place):
                report = run_audit({place: PRELUDE + sample})
                found = {finding.kind for finding in report.findings if finding.path == place}
                self.assertEqual(
                    found, {"unreviewed explicit cast", "C-style cast", "functional cast"}, report.findings
                )

    def test_a_cast_inside_a_function_like_macro_is_caught(self) -> None:
        self.assert_caught("#define BYTE(x) ((std::uint8_t)(x))\n", "C-style cast", 2)


class QuietFormsTests(unittest.TestCase):
    """Source that is not a cast, or is not read at all, passes."""

    def assert_clean(self, files: Dict[str, str]) -> None:
        report = run_audit(files)
        self.assertEqual(report.findings, [], report.findings)

    def test_comments_strings_and_character_literals_are_not_code(self) -> None:
        self.assert_clean(
            {
                "src/a.cpp": PRELUDE
                + "// auto x = static_cast<int>(y); (int)y; int(y)\n"
                + "/* (void)y;\n   std::uint8_t(y); reinterpret_cast<int*>(p) */\n"
                + 'const char* text = "static_cast<int>(y) (int)y int(y) \\" (void)y";\n'
                + 'const char* raw = R"x(static_cast<int>(y) (int)y)x";\n'
                + "const char quote = '\"'; const char paren = '(';\n"
                + "const int big = 1'000'000; auto y = big;\n"
                + "int continued = 1; // comment \\\n   (int)continued;\n"
            }
        )

    def test_enumeration_braces_that_are_constants_or_definitions_are_quiet(self) -> None:
        body = "\n".join(
            [
                "enum class Key : std::uint8_t { up, down };",
                "enum class [[nodiscard]] Error : std::uint8_t { none };",
                "auto a = Key{};",
                "auto b = Key{0};",
                "auto c = Key{Key::up};",
                "auto d = Key{::Key::down};",
                "Key e{Key::down};",
                "const Key g{};",
                "const Key h{1};",
                "Old i{plain};",
                "struct Holder { Key key{Key::down}; Key mKind; explicit Holder(int) : mKind{Key::up} {} };",
                "struct Counter { std::uint8_t mCount; explicit Counter(std::uint8_t raw) : mCount{raw} {} };",
                "template <Key Value> struct Tagged { static constexpr Key key = Value; };",
            ]
        )
        self.assert_clean({"src/a.cpp": PRELUDE + body + "\n"})

    def test_template_code_that_is_not_a_functional_cast_is_quiet(self) -> None:
        body = "\n".join(
            [
                "template <typename T> T zero() { return T(); }",
                "template <typename T> struct Box { T value{}; explicit Box(T v) : value{v} {} };",
                "template <typename T> void take(T v) noexcept;",
                "template <typename T> constexpr T twice(T v) { return v + v; }",
                "template <typename T> using List = std::array<T, 4U>;",
                "template <typename T> bool same(T a, T b) { return std::is_same_v<T, int> && a == b; }",
                "template <typename T> T build(int v) { return T{v}; }",
                "template <typename T> auto use(T (*callback)(int)) { return callback(1); }",
                "template <auto Fn> int call(int v) { return Fn(v); }",
                "template <std::size_t Index> int at(const int* p) { return p[Index]; }",
                "template <typename T> T copy(const T& v) { return v; }",
                "struct After { int convert(int v) { return int{v}; } };",
                "#define LITHE_COUNT(x) (sizeof(x) / sizeof((x)[0]))",
            ]
        )
        self.assert_clean({"src/a.cpp": PRELUDE + "enum class Old : int { plain };\n" + body + "\n"})

    def test_forms_that_only_look_like_casts_are_quiet(self) -> None:
        body = "\n".join(
            [
                "enum class Kind : std::uint8_t { a, b };",
                "enum Old : unsigned { c };",
                "struct Color { explicit Color(std::uint32_t v) : value{v} {} std::uint32_t value; };",
                "using Id = std::uint16_t;",
                "constexpr std::size_t kSize = sizeof(int) + sizeof(std::uint8_t) + alignof(std::uint16_t);",
                "static_assert(sizeof(std::uint8_t) == 1U);",
                "std::uint16_t zero = std::uint16_t{0U};",
                "std::uint16_t value{0U};",
                "std::uint16_t widened{value};",
                "const std::int64_t wide = std::int64_t{kSize} * 2;",
                "std::uint32_t empty = std::uint32_t();",
                "std::uint32_t emptyBraces = std::uint32_t{};",
                "std::uint32_t declared(5U);",
                "std::uint32_t function(std::uint8_t);",
                "void take(int);",
                "void takeAll(int, const char*, Kind) noexcept;",
                "void later(const Color*) const;",
                "auto lambda = [](int) {};",
                "auto lambdaPointer = [](const char*) noexcept {};",
                "using Callback = void (*)(int);",
                "std::function<void(int)> callback;",
                "std::array<std::uint8_t, 4U> bytes{};",
                "auto maximum = std::numeric_limits<std::uint8_t>::max();",
                "template <typename T> constexpr T twice(T v) { return v + v; }",
                "int convert() const { return 1; }",
                "operator int() const { return 1; }",
                "bool same = std::is_same_v<std::uint8_t, unsigned char>;",
                "Color color{3U}; Color other = Color(4U); auto third = Color{5U};",
                "int sum = (kSize) + (kSize);",
                "bool test = (kSize) < (kSize);",
                "auto t = (kSize)- 1U;",
                "int grouped = (value + 1) * 2;",
                "auto id = Id{3U};",
                "auto kind = Kind::a;",
                "std::ignore = call();",
                "int f(int (*callback)(int));",
            ]
        )
        self.assert_clean({"src/a.cpp": PRELUDE + body + "\n"})

    def test_listed_files_third_party_folders_build_output_and_c_files_are_not_read(self) -> None:
        vendor = "/* Copyright (c) 2020 STMicroelectronics. All rights reserved. */\nauto x = (int)y;\n"
        silabs = "// Copyright 2019 Silicon Laboratories Inc.\nauto x = (int)y;\n"
        own = "auto x = (int)y;\n"
        report = run_audit(
            {
                audit.SKIP_LIST: (
                    "# a comment\n\nexamples/e/Core/Inc/vendor.hpp | STMicroelectronics template\n"
                    "examples/e/Core/Inc/silabs.hpp | Silicon Labs template\n"
                ),
                "examples/e/Core/Inc/vendor.hpp": vendor,
                "examples/e/Core/Inc/silabs.hpp": silabs,
                "examples/e/Drivers/HAL/driver.hpp": own,
                "examples/e/Middlewares/Third_Party/FreeRTOS/kernel.hpp": own,
                "build/generated/x.hpp": own,
                "build-arm/generated/x.hpp": own,
                "src/build/x.hpp": own,
                "tools/designer/src/Core/obj/x.hpp": own,
                "tools/designer/src/Core/bin/x.hpp": own,
                "node_modules/pkg/x.hpp": own,
                "examples/e/Core/Src/glue.c": own,
                "docs/example.cs": own,
                "docs/notes.md": own,
            }
        )
        self.assertEqual(report.findings, [], report.findings)
        self.assertEqual(sorted(report.skipped_vendor), ["examples/e/Core/Inc/silabs.hpp", "examples/e/Core/Inc/vendor.hpp"])

    def test_a_file_is_skipped_only_when_the_committed_list_names_it(self) -> None:
        derived = "/* Copyright (c) 2020 STMicroelectronics. Derived from STM32CubeL4. */\nauto x = (int)y;\n"
        for path in ("src/a.cpp", "examples/e/Devices/display_hal.hpp", "examples/e/Core/Inc/main.h"):
            with self.subTest(path=path):
                self.assertEqual(kinds(run_audit({path: derived})), ["C-style cast"])
        report = run_audit({"src/a.cpp": "// Talks to the STMicroelectronics HAL.\nauto x = (int)y;\n"})
        self.assertEqual(kinds(report), ["C-style cast"])

    def test_a_listed_path_that_does_not_exist_fails_the_audit(self) -> None:
        report = run_audit({audit.SKIP_LIST: "examples/e/gone.h | removed upstream\n", "src/a.cpp": "int x = 1;\n"})
        self.assertEqual(kinds(report), ["skipped path does not exist"])
        self.assertEqual((report.findings[0].path, report.findings[0].line), (audit.SKIP_LIST, 1))


class CeilingTests(unittest.TestCase):
    def tagged_line(self, index: int) -> str:
        return f"// LITHEVIEW_CAST_BOUNDARY: boundary {index}\nauto v{index} = static_cast<int>(w);\n"

    def test_core_may_hold_its_ceiling_and_no_more(self) -> None:
        ceiling = audit.CEILINGS_AT_MOST["core"]
        at_ceiling = "".join(self.tagged_line(index) for index in range(ceiling))
        self.assertEqual(kinds(run_audit({"src/a.cpp": at_ceiling})), [])
        over = at_ceiling + self.tagged_line(ceiling)
        self.assertEqual(kinds(run_audit({"src/a.cpp": over})), ["cast footprint grew"])

    def test_a_cast_line_counts_once_however_many_casts_it_holds(self) -> None:
        text = "// LITHEVIEW_CAST_BOUNDARY: two on one line\nauto v = static_cast<int>(a) + static_cast<int>(b);\n"
        report = run_audit({"src/a.cpp": text})
        self.assertEqual(report.counts["core"], 1)

    def test_every_area_has_its_own_ceiling(self) -> None:
        areas = {
            "starter": "examples/stm32h750b-dk-starter-1/App/a.cpp",
            "completed-starter": "examples/stm32h750b-dk-starter-1-complete/App/a.cpp",
            "h750-menu": "examples/stm32h750b-dk-menu-1-complete/App/a.cpp",
            "h750-sdr": "examples/stm32h750b-dk-sdr/App/a.cpp",
            "l4r9-menu": "examples/stm32l4r9i-disco-menu-1/App/a.cpp",
            "tiny-gecko": "examples/efm32tg-stk3300-menu-1/Platform/Win32/a.cpp",
            "tiny-gecko-sensor": "examples/efm32tg-stk3300-menu-1/Devices/capacitive_position.hpp",
            "tiny-gecko-complete": "examples/efm32tg-stk3300-menu-1-complete/Platform/Win32/a.cpp",
            "tiny-gecko-complete-sensor": "examples/efm32tg-stk3300-menu-1-complete/Devices/capacitive_position.hpp",
        }
        for area, path in areas.items():
            with self.subTest(area=area):
                self.assertEqual(audit.area_of(path), area)
                over = "".join(self.tagged_line(index) for index in range(audit.CEILINGS_AT_MOST[area] + 1))
                self.assertEqual(kinds(run_audit({path: over})), ["cast footprint grew"])

    def test_the_preview_and_simulator_boundaries_are_exact(self) -> None:
        exact = audit.CEILINGS_EXACT
        self.assertEqual(audit.area_of("src/designer_preview/a.cpp"), "preview")
        self.assertEqual(audit.area_of("tools/designer/templates/simulator/win32.cpp"), "simulator")
        exact_here = {"preview": 3, "simulator": 1}
        casts = "".join(f"auto v{index} = static_cast<int>(w);\n" for index in range(3))
        self.assertEqual(kinds(run_audit({"src/designer_preview/a.cpp": casts}, exact_here)), ["cast boundary changed"])
        simulator = "// LITHEVIEW_CAST_BOUNDARY: one\nauto v = static_cast<int>(w);\n"
        files = {"src/designer_preview/a.cpp": casts, "tools/designer/templates/simulator/a.cpp": simulator}
        self.assertEqual(kinds(run_audit(files, exact_here)), [])
        files["src/designer_preview/a.cpp"] = casts + "auto v3 = static_cast<int>(w);\n"
        self.assertEqual(kinds(run_audit(files, exact_here)), ["cast boundary changed"])
        self.assertEqual({"preview": 71, "simulator": 1}, dict(exact))

    def test_c_style_and_functional_casts_have_no_tag_and_no_ceiling(self) -> None:
        for line in ("auto v = (int)w;", "auto v = int(w);"):
            with self.subTest(line=line):
                tagged = f"// LITHEVIEW_CAST_BOUNDARY: not accepted for this form\n{line}\n"
                self.assertEqual(len(run_audit({"src/a.cpp": tagged}).findings), 1)


class CommandLineTests(unittest.TestCase):
    def invoke(self, *arguments: str):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(audit.CEILINGS_EXACT, {"preview": 0, "simulator": 0}):
            with redirect_stdout(out), redirect_stderr(err):
                code = audit.main(list(arguments))
        return code, out.getvalue(), err.getvalue()

    def test_exit_codes_and_report_lines(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "src").mkdir()
            (root / "src" / "a.cpp").write_text("auto x = 1;\n", encoding="utf-8")
            code, out, _err = self.invoke("--root", folder)
            self.assertEqual(code, 0)
            self.assertIn("LitheView cast audit passed", out)
            (root / "src" / "a.cpp").write_text("auto x = (int)y;\nauto z = int(y);\n", encoding="utf-8")
            code, _out, err = self.invoke("--root", folder)
            self.assertEqual(code, 1)
            self.assertIn("src/a.cpp:1: C-style cast", err)
            self.assertIn("src/a.cpp:2: functional cast", err)
            self.assertIn("FAILED: 2 finding(s)", err)
            code, _out, err = self.invoke("--root", str(root / "missing"))
            self.assertEqual(code, 2)

    def test_list_prints_the_reviewed_lines_and_list_skipped_prints_vendor_files(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "src").mkdir()
            (root / "src" / "a.cpp").write_text(
                "// LITHEVIEW_CAST_BOUNDARY: reviewed\nauto x = static_cast<int>(y);\n", encoding="utf-8"
            )
            (root / "src" / "v.cpp").write_text("// vendor\nauto x = (int)y;\n", encoding="utf-8")
            (root / "tools").mkdir()
            (root / audit.SKIP_LIST).write_text("src/v.cpp | vendor header\n", encoding="utf-8")
            _code, out, _err = self.invoke("--root", folder, "--list")
            self.assertIn("src/a.cpp:2: static_cast", out)
            self.assertIn("1 files skipped by tools/cast_audit_skip.txt", out)
            code, out, _err = self.invoke("--root", folder, "--list-skipped")
            self.assertEqual((code, out.split()), (0, ["src/v.cpp"]))


class RepositoryTests(unittest.TestCase):
    def test_the_repository_passes_its_own_audit(self) -> None:
        report = audit.audit(REPOSITORY)
        self.assertEqual(report.findings, [], "\n".join(finding.describe() for finding in report.findings))

    def test_every_named_cast_in_the_repository_is_tagged_and_counted(self) -> None:
        report = audit.audit(REPOSITORY)
        self.assertGreater(sum(report.counts.values()), 0)
        for relative, line, _spelling in report.boundary_lines:
            if audit.area_of(relative) == "preview":
                continue
            lines = (REPOSITORY / relative).read_text(encoding="utf-8", errors="replace").splitlines()
            window = lines[max(0, line - 3) : line]
            self.assertTrue(any(audit.TAG in text for text in window), f"{relative}:{line}")

    def test_the_audit_reads_the_folders_and_file_types_it_claims_to(self) -> None:
        files = list(audit.discover(REPOSITORY))
        relative = {path.relative_to(REPOSITORY).as_posix() for path in files}
        for expected in (
            "include/lithe/detail/number.hpp",
            "src/telemetry_views.cpp",
            "tests/control_events_test.cpp",
            "examples/stm32h750b-dk-sdr/Application/sdr_screen.hpp",
            "tools/designer/templates/simulator/win32.cpp",
            "cmake/render_config.hpp.in",
            "resources/fonts/font5x7.cpp",
        ):
            self.assertIn(expected, relative)
        self.assertFalse([name for name in relative if name.startswith("build")])


if __name__ == "__main__":
    unittest.main()
