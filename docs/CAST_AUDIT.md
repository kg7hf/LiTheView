# Cast audit

LitheView treats every explicit cast as a boundary that requires evidence. Internal type mismatches
must be corrected at their source rather than hidden by successive conversions between layers.

The initial audit found 255 explicit casts. The enforced footprint is the reviewed named-cast lines
listed under "Ceilings" below, and the tree has no application-layer downcasts, C-style casts,
functional casts, cast-to-void result suppression, or repeated pointer/length conversion chains. Fixed-capacity heterogeneous views use a private
discriminated union rather than raw byte storage, XML fields parse directly into their destination
types, and signed geometry crosses into unsigned storage indexing in one checked helper.

## Approved boundaries

The remaining cast-bearing lines are restricted to these reviewed categories:

| Boundary | Reason |
|---|---|
| Packed color and UTF-8 representations | A masked 32-bit channel narrows to one byte, and `char` storage preserves UTF-8 byte representations. |
| Signed geometry to `std::size_t` | Geometry permits negative off-screen coordinates; memory indexing does not. Negative values fail closed before the audited conversion. |
| Wide arithmetic to signed geometry | Products and ratios are evaluated in 64 bits, range checked, and saturated before returning to the 32-bit GUI coordinate domain. |
| Parsed external numbers | XML values and bounded indexes are range checked before conversion to their declared field type. |
| Legacy signed XML values | Old LCDView color syntax requires preserving a defined 32-bit two's-complement representation. |
| Win32 bitmap descriptor | `StretchDIBits` requires a `BITMAPINFO*` for a verified standard-layout header-plus-three-mask object. |
| Win32 callback context | `LPARAM`, `LONG_PTR`, `void*`, and `GWLP_USERDATA` are OS-defined storage forms for caller-owned pointers. |
| Win32 DIB section | `CreateDIBSection` returns the pixel storage as a `void*`; the window layer views it once as a span of `Xrgb8888Pixel` after the bitmap's size and format are checked. |
| Win32 minimum window size | `WM_GETMINMAXINFO` supplies a borrowed `MINMAXINFO*` through `LPARAM`; the simulator reads it only in that message and retains no pointer. |
| STM32 LTDC framebuffer | The BSP exposes a fixed physical address rather than a typed pixel span. |
| CMSIS cache maintenance | CMSIS requires a `uint32_t*` address and signed byte count after explicit range validation. |
| STM32 touch coordinates | The BSP publishes unsigned coordinates; both axes are range-checked before entering signed GUI geometry. |

Every approved line is tagged `LITHEVIEW_CAST_BOUNDARY` with its local justification.

## What the audit checks

`tools/check_casts.py` runs as the `litheview_cast_audit` build target (so a plain build fails) and as
the `litheview_cast_audit` ctest. It needs Python 3.10 or newer, and only when the tests are configured
(`LITHEVIEW_BUILD_TESTS=ON`): a top-level configure with tests and without Python is an error, a
subdirectory consumer skips it, and a build or install of the library without tests never looks for
Python. It blanks comments, string literals, character
literals and raw strings (keeping every newline), then looks for these forms, on one line or split
over several:

| Form | Rule |
|---|---|
| `static_cast`, `reinterpret_cast`, `const_cast`, `dynamic_cast`, `bit_cast`, `std::launder(p)` (deduced or with `<>`), `start_lifetime_as` | A `LITHEVIEW_CAST_BOUNDARY` tag on the line or one of the two lines above, and the area ceiling. |
| C-style cast: `(std::uint8_t)x`, `(const char*)p`, `(Enum)x`, `(void)result;` | Always a failure. |
| Functional cast of a scalar or enumeration, with any qualification: `std::int32_t(x)`, `::std::int32_t(x)`, `int(x)`, `ViewKind(x)`, `lithe::ViewKind(x)`, `detail::Alias(x)` | Always a failure. `T()` (a zero value) is not a conversion. |
| Functional cast through a pointer or reference alias: `using WordPointer = const std::uint32_t*;` then `*WordPointer(bytes)` | Always a failure: an alias whose target ends in `*` or `&` is a functional-cast target, like a scalar alias. |
| Functional cast to a template type parameter: `template <typename To, typename From> To f(From v) { return To(v); }` | Always a failure. The type is known only at instantiation, so the audit reads the `template <...>` head: a parameter introduced by `typename`, `class` or a standard concept (`std::integral T`) is a cast target inside that declaration. `T()` and `T{v}` are fine. |
| Brace conversion of an enumeration from a runtime value, as an expression (`ViewKind{raw}`), a declaration (`const ViewKind kind{raw};`) or a member initializer (`: mKind{raw}`) | Always a failure. It is the same unchecked integer-to-enumeration conversion as `ViewKind(raw)`, and every compiler accepts it (`enum_brace_runtime` in the narrowing gate). Constant only when empty, a literal, or an enumerator of that same enumeration (`ViewKind{ViewKind::button}`); a qualified name that is not one of its enumerators (`config::gRuntime`) is a runtime value. |
| A `#define` whose body spells a named-cast keyword (`#define LITHE_AS static_cast`) | Counts as a named-cast line: it needs the tag and the ceiling, so a cast cannot be written through a macro unreviewed. |

C-style and functional casts have no tag and no ceiling. Fix them at the source: give the value its
real type, use a `lithe::detail` helper (`saturatingNarrow`, `assignIfRepresentable`,
`nonnegativeSize`, `lowByte`, `lowHalfword`, `saturatingInt32`), or write `std::ignore = call();`
for a result that is deliberately unused. Never write `std::ignore =` in front of a volatile read
(a hardware register): it binds a reference and the read never happens. Read into a local, then
ignore the local. `saturatingNarrow` holds the one tagged `static_cast` for integer narrowing, and
it is reached only for a value that range checks proved fits; `lowByte` and `lowHalfword` mask and
narrow without a cast.

Scope: `.cc .cpp .cxx .h .hh .hpp .hxx .inl .ipp .tpp` and the `.in` templates of those (a generated
header is read as its template), in every folder: `include`, `src`, `resources`, `examples`, `tests`,
`tools` and anything added later. Skipped: version control, build output, dotnet `bin`/`obj`,
`node_modules`, the vendor submodule folders `Drivers` and `Middlewares`, and the files named in
`tools/cast_audit_skip.txt`. That list is committed and holds vendor-written or vendor-generated
headers copied into an example (CubeMX `main.h`, HAL configuration, FreeRTOS configuration, a lookup
table and a font header), each with its reason. Every run prints how many files the list skipped, a
listed path that no longer exists fails the audit, and no file is skipped by what its header says.
`python tools/check_casts.py --list-skipped` prints the list. The type names these headers and the
vendor folders declare (`typedef enum { ... } HAL_StatusTypeDef;`) are collected without auditing
them, so a cast into a vendor type is caught in first-party code; names ending in `TypeDef`, and
`IRQn_Type` and the FreeRTOS `*Type_t` names, are known even where a submodule is not populated.

`.c` files are **not audited**: the audit reads C++. They include first-party C with C-style casts:
the `Platform/EFM32/board.c` files of both efm32tg examples, the L4R9 `display_hal.c`, the L4R9 and
H750 newlib/CubeMX glue. The C# designer sources are outside this audit.

Brace conversions (`std::uint16_t{0U}`, `std::int64_t{width}`) are not casts. The language rejects a
narrowing brace conversion, so a typed value written this way is the preferred fix.

## Narrowing the compilers accept

An implicit narrowing is a cast nobody wrote. `tests/narrowing_gate.cmake` compiles one sample of each
narrowing form at configure time (19 samples: a control, a masked narrowing, a brace conversion of an
enumeration, and 16 forms that must be rejected: int64 to int32, size to int, int to uint8, uint32 to
uint16, return and argument positions, compound assignment, double to float, double to int, int to
float, signed/unsigned, and three brace forms) with the project's warning flags and warnings as
errors, and fails the configure if a compiler accepts a form that must be rejected or rejects one that
must compile. It also proves that a masked narrowing
(`std::uint8_t r = value & 0xffU;`) compiles on all three, which the examples use where a typed value
is not possible. GCC builds add `-Warith-conversion`, which catches `std::uint8_t r = a + b;` and
shifts of small unsigned values that `-Wconversion` misses. That flag exists only in GCC, so it is
controlled by `LITHEVIEW_GNU_ONLY_WARNINGS` (default ON); `tools/run-static-analysis.ps1` turns it
OFF, because clang-tidy reads the compile commands of a GCC build and rejects the flag as unknown.

Three gaps are known and recorded as expected acceptance in the gate, not hidden: MSVC accepts a
same-width signed/unsigned conversion, Clang accepts a compound assignment of a wider integer to a
narrower one, and neither Clang nor MSVC reports small-operand arithmetic narrowed on assignment.
The last is covered on GCC. The cast audit's own tests live in
`tests/scripts/test_check_casts.py` (every form, every folder and extension, and negative controls) and
run in the `checks` job and as the `litheview_cast_audit_self_tests` ctest.

## Ceilings

Named-cast lines per area, from `tools/check_casts.py` (ceiling, with the count today where it is
lower): core 15, H750 starter 9, completed starter 10 (9), H750 menu 11 (9), L4R9 menu 15, H750 SDR 8,
tiny Gecko 10 and its complete variant 10, the two sensor areas 1 each. The preview boundary (71) and
the generated simulator (1) are exact. Ceilings may only fall.
Vendor/library submodules and ignored build products are excluded; first-party application sources
remain audited. Both GCC and Clang builds also enable `-Wold-style-cast`, and the cast-focused
`clang-tidy` profile checks C-style, downcast, reinterpret and const-cast rules, and
`google-readability-casting` (at the syntax-tree level) finds functional casts to non-class types
that are not template-dependent: `decltype(x)(y)`, `std::type_identity_t<T>(y)`, a cast through an
alias template. It reads `src` and `tests`; it does not read `examples`.

## Review rule

Do not add a tag merely to silence the audit, and never add an allow-list entry. First inspect the
producer, every intermediate layer, and the final consumer. Change the shared type when the value has
one logical domain. A cast is only eligible when an external ABI or a deliberate serialized/memory
representation forces two domains to meet, and its range, alignment, lifetime, and ownership
assumptions are locally proven.

## Not covered

- C# designer sources (casts in C#).
- `.c` files, including the first-party ones named above.
- Functional casts whose target type the text audit cannot name: `decltype(x)(y)`,
  `std::type_identity_t<T>(y)`, a cast through an alias template, and `decltype(v)(w)` or any
  template-dependent target inside a generic lambda. For `src` and `tests`, `google-readability-casting`
  in the clang-tidy profile finds the non-dependent ones; it skips template-dependent expressions, and
  it does not read `examples`, so there none of these is found.
- A template type parameter used as a cast target is found only when the parameter is introduced by
  `typename`, `class` or a `std::` concept. A concept of this tree or a constrained parameter with
  another spelling is not.
- Reading an object's bytes as another type without a cast: `memcpy`, a union, a `char*` walk.
  Nothing here finds them.
- Enumeration brace conversions whose braced value is a member access, a call or an index in a
  *declaration* or *member initializer* (`const Key key{message.key};`, `: mKey{read()}`): the audit
  cannot tell a same-type copy from an integer without types. The expression form `Key{message.key}`
  is refused. A member initializer is found only for a member the audit saw declared with the
  enumeration's type; a member declared through an alias of the enumeration is not.
- Vendor type names the audit knows only by pattern or by a header it can read: a vendor type with
  another name, in a checkout whose vendor submodules are not populated, is not seen.
- C-style casts written as a function-pointer, template-parameter or macro-parameter type. They are
  not looked for; `-Wold-style-cast -Werror` rejects them in every first-party target.
- `tests/package_consumer` builds eight targets with no warning flags, so implicit narrowing there is
  not reported by any compiler. The examples use their own flag sets, some without `-Wsign-conversion`,
  and CI does not build them.
- Vendor-generated files and `.c` files, by the rule above.
- Implicit narrowing in the three gaps named above, on the compiler that has the gap.
