# SPDX-FileCopyrightText: 2026 Paul R. Decker
# SPDX-License-Identifier: GPL-3.0-only

# Implicit narrowing is the one cast form no text audit can see: the conversion has no spelling.
# What stops it is the compiler, with the first-party warning set as errors. This file proves the
# compiler does: it compiles one sample of every narrowing form with exactly the flags
# litheview_configure_first_party_target() uses (LITHEVIEW_GNU_WARNING_FLAGS or
# LITHEVIEW_MSVC_WARNING_FLAGS, plus -Werror or /WX) and stops the configure step when a sample
# that must be rejected compiles, or when the clean control sample does not.
#
# Known gaps are written into the table as ACCEPT, so that a change which closes them, or a
# compiler update that opens another, is noticed too (docs/CAST_AUDIT.md lists both):
#   * MSVC at /W4 does not report an unsigned/signed conversion of the same width (C4365 is off by
#     default and needs a flag the first-party set does not carry); GCC and Clang do.
#   * Clang reports no narrowing in a compound assignment of a wider integer to a narrower one
#     (std::uint8_t a; a += int); GCC and MSVC do.
#   * Neither Clang, clang-tidy's narrowing check, nor MSVC at /W4 reports the narrowing of
#     arithmetic on small operands (a std::uint8_t sum of two std::uint8_t assigned back to a
#     std::uint8_t); GCC does with -Warith-conversion. That flag is GCC-only and is left out of
#     the static-analysis configuration (LITHEVIEW_GNU_ONLY_WARNINGS=OFF), where the sample is
#     expected to compile.

include_guard(GLOBAL)

if(MSVC)
    set(litheview_gate_flags ${LITHEVIEW_MSVC_WARNING_FLAGS} /WX)
    set(litheview_gate_key MSVC)
elseif(CMAKE_CXX_COMPILER_ID STREQUAL "GNU")
    set(litheview_gate_flags ${LITHEVIEW_GNU_WARNING_FLAGS} -Werror)
    set(litheview_gate_key GNU)
else()
    set(litheview_gate_flags ${LITHEVIEW_GNU_WARNING_FLAGS} -Werror)
    set(litheview_gate_key CLANG)
endif()

set(litheview_gate_directory "${CMAKE_CURRENT_BINARY_DIR}/narrowing_gate")
set(litheview_gate_rejected 0)
set(litheview_gate_accepted 0)
set(litheview_gate_failures "")
# What GCC does with small-operand arithmetic depends on the GCC-only warning flag being present.
if(LITHEVIEW_GNU_ONLY_WARNINGS)
    set(litheview_gate_gnu_arith REJECT)
else()
    set(litheview_gate_gnu_arith ACCEPT)
endif()

# litheview_narrowing_form(<name> GNU <REJECT|ACCEPT> CLANG <REJECT|ACCEPT> MSVC <REJECT|ACCEPT>
#                          CODE <declarations>)
function(litheview_narrowing_form name)
    cmake_parse_arguments(PARSE_ARGV 1 form "" "GNU;CLANG;MSVC;CODE" "")
    set(expected "${form_${litheview_gate_key}}")
    set(source "${litheview_gate_directory}/${name}.cpp")
    file(WRITE "${source}"
        "#include <cstddef>\n#include <cstdint>\nnamespace litheview_narrowing_gate\n{\n${form_CODE}\n}\n")
    set(CMAKE_TRY_COMPILE_TARGET_TYPE STATIC_LIBRARY)
    try_compile(compiled
        SOURCES "${source}"
        COMPILE_DEFINITIONS ${litheview_gate_flags}
        CXX_STANDARD 23
        CXX_STANDARD_REQUIRED ON
        OUTPUT_VARIABLE compiler_output
        NO_CACHE)
    # Every mismatch is collected and reported together, so one configure shows them all.
    if(expected STREQUAL "REJECT" AND compiled)
        string(APPEND litheview_gate_failures
            "Narrowing gate: the sample '${name}' compiled but must be rejected with the first-party "
            "warning set (${litheview_gate_flags}).\n${form_CODE}\n"
            "A warning flag was removed or weakened, or the compiler no longer reports this "
            "conversion.\n\n")
    elseif(expected STREQUAL "ACCEPT" AND NOT compiled)
        string(APPEND litheview_gate_failures
            "Narrowing gate: the sample '${name}' must compile with ${litheview_gate_flags} but was "
            "rejected:\n${compiler_output}\n\n")
    endif()
    set(litheview_gate_failures "${litheview_gate_failures}" PARENT_SCOPE)
    if(expected STREQUAL "REJECT")
        math(EXPR rejected "${litheview_gate_rejected} + 1")
        set(litheview_gate_rejected ${rejected} PARENT_SCOPE)
    else()
        math(EXPR accepted "${litheview_gate_accepted} + 1")
        set(litheview_gate_accepted ${accepted} PARENT_SCOPE)
    endif()
endfunction()

# The control: widening, same-type and brace-widening conversions are what the library is written
# with, and they must stay quiet, or the other results mean nothing.
litheview_narrowing_form(control_widening GNU ACCEPT CLANG ACCEPT MSVC ACCEPT CODE "
std::int64_t control(std::int32_t a, std::uint8_t b, std::uint16_t c)
{
    const std::int64_t wide = a;
    const std::uint32_t byte{b};
    const std::int32_t half = c;
    const std::uint8_t literal{255U};
    return wide + byte + half + literal;
}")

# A brace conversion of a scoped enumeration from a runtime integer of its underlying type is valid
# C++17 and no compiler reports it: it is the same unchecked integer-to-enumeration conversion as
# ViewKind(raw), so tools/check_casts.py refuses it by its spelling (enum_brace_runtime).
litheview_narrowing_form(enum_brace_runtime GNU ACCEPT CLANG ACCEPT MSVC ACCEPT CODE "
enum class Kind : std::uint8_t { first, second };
Kind sample(std::uint8_t raw) { return Kind{raw}; }")

# A mask states the range of the value, so a masked narrowing needs no cast: the examples use it.
litheview_narrowing_form(masked_narrowing GNU ACCEPT CLANG ACCEPT MSVC ACCEPT CODE "
std::uint8_t sample(std::uint32_t v) { std::uint8_t r = v & 0xffU; return r; }
std::int32_t signedSample(std::uint32_t v) { std::int32_t r = v & 0xffU; return r; }
std::uint16_t halfSample(std::uint32_t v) { return v & 0xffffU; }")

# Narrowing between integers, by assignment, return, argument and arithmetic.
litheview_narrowing_form(int64_to_int32 GNU REJECT CLANG REJECT MSVC REJECT CODE "
std::int32_t sample(std::int64_t v) { std::int32_t r = v; return r; }")
litheview_narrowing_form(size_to_int32 GNU REJECT CLANG REJECT MSVC REJECT CODE "
std::int32_t sample(std::size_t v) { std::int32_t r = v; return r; }")
litheview_narrowing_form(int_to_uint8 GNU REJECT CLANG REJECT MSVC REJECT CODE "
std::uint8_t sample(int v) { std::uint8_t r = v; return r; }")
litheview_narrowing_form(uint32_to_uint16 GNU REJECT CLANG REJECT MSVC REJECT CODE "
std::uint16_t sample(std::uint32_t v) { std::uint16_t r = v; return r; }")
litheview_narrowing_form(return_narrowing GNU REJECT CLANG REJECT MSVC REJECT CODE "
std::uint16_t sample(std::uint32_t v) { return v; }")
litheview_narrowing_form(argument_narrowing GNU REJECT CLANG REJECT MSVC REJECT CODE "
void take(std::uint8_t);
void sample(int v) { take(v); }")
litheview_narrowing_form(byte_sum_to_byte GNU ${litheview_gate_gnu_arith} CLANG ACCEPT MSVC ACCEPT CODE "
std::uint8_t sample(std::uint8_t a, std::uint8_t b) { std::uint8_t r = a + b; return r; }")
litheview_narrowing_form(compound_assignment GNU REJECT CLANG ACCEPT MSVC REJECT CODE "
void sample(std::uint8_t& a, int b) { a += b; }")

# Between integers and floating point.
litheview_narrowing_form(double_to_float GNU REJECT CLANG REJECT MSVC REJECT CODE "
float sample(double v) { float r = v; return r; }")
litheview_narrowing_form(double_to_int GNU REJECT CLANG REJECT MSVC REJECT CODE "
std::int32_t sample(double v) { std::int32_t r = v; return r; }")
litheview_narrowing_form(int_to_float GNU REJECT CLANG REJECT MSVC REJECT CODE "
float sample(std::int32_t v) { float r = v; return r; }")

# Between signed and unsigned of the same width.
litheview_narrowing_form(unsigned_to_signed GNU REJECT CLANG REJECT MSVC ACCEPT CODE "
std::int32_t sample(std::uint32_t v) { std::int32_t r = v; return r; }")
litheview_narrowing_form(signed_to_unsigned GNU REJECT CLANG REJECT MSVC ACCEPT CODE "
std::uint32_t sample(std::int32_t v) { std::uint32_t r = v; return r; }")

# Brace conversion is the typed-value-at-the-source form; it must refuse what it cannot hold.
litheview_narrowing_form(brace_variable_narrowing GNU REJECT CLANG REJECT MSVC REJECT CODE "
std::uint8_t sample(int v) { return std::uint8_t{v}; }")
litheview_narrowing_form(brace_constant_too_large GNU REJECT CLANG REJECT MSVC REJECT CODE "
std::uint8_t sample() { return std::uint8_t{300}; }")
litheview_narrowing_form(brace_signed_to_unsigned GNU REJECT CLANG REJECT MSVC REJECT CODE "
std::uint32_t sample(std::int32_t v) { return std::uint32_t{v}; }")

if(NOT litheview_gate_failures STREQUAL "")
    message(FATAL_ERROR "${litheview_gate_failures}")
endif()
message(STATUS
    "LitheView narrowing gate (${litheview_gate_key}): ${litheview_gate_rejected} forms rejected, "
    "${litheview_gate_accepted} accepted as expected")
