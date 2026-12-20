// SPDX-FileCopyrightText: 2026 Paul R. Decker
// SPDX-License-Identifier: GPL-3.0-only

namespace LitheView.Designer.Core.Preview;

// A face linked into the library itself, as opposed to one a project converts and imports. The preview
// worker links the same faces under the same ids, so the canvas draws what the application will draw.
// The id is the stable spelling in manifests and in the preview protocol; the entry point and the CMake
// target are what generated code and builds name.
public sealed record BuiltInFace(string Id, string DisplayName, string EntryPoint, string CMakeTarget, int PixelHeight);

public static class BuiltInFaces
{
    public const string DefaultId = "font5x7";

    public static IReadOnlyList<BuiltInFace> All { get; } =
    [
        new("font5x7", "5x7 compact", "font5x7", "LitheView::CompactFont", 7),
        new("font5x7-bold", "5x7 compact bold", "font5x7Bold", "LitheView::CompactFont", 7),
        new("dejavu-sans-14", "DejaVu Sans 14 px", "generatedSans", "LitheView::GeneratedFonts", 14),
        new("dejavu-sans-14-bold", "DejaVu Sans 14 px bold", "generatedSansBold", "LitheView::GeneratedFonts", 14),
        new("dejavu-sans-20", "DejaVu Sans 20 px", "generatedSans20", "LitheView::GeneratedSans20", 20),
        new("dejavu-sans-20-bold", "DejaVu Sans 20 px bold", "generatedSans20Bold", "LitheView::GeneratedSans20", 20),
        new("dejavu-sans-28", "DejaVu Sans 28 px", "generatedSans28", "LitheView::GeneratedSans28", 28),
        new("dejavu-sans-28-bold", "DejaVu Sans 28 px bold", "generatedSans28Bold", "LitheView::GeneratedSans28", 28),
        new("terminal-sans-11", "Terminal sans 11 px", "terminalSans11", "LitheView::GeneratedTerminal", 11),
        new("terminal-sans-11-bold", "Terminal sans 11 px bold", "terminalSans11Bold", "LitheView::GeneratedTerminal", 11),
        new("terminal-sans-14", "Terminal sans 14 px", "terminalSans14", "LitheView::GeneratedTerminal", 14),
        new("terminal-sans-14-bold", "Terminal sans 14 px bold", "terminalSans14Bold", "LitheView::GeneratedTerminal", 14),
        new("terminal-sans-17", "Terminal sans 17 px", "terminalSans17", "LitheView::GeneratedTerminal", 17),
        new("terminal-sans-17-bold", "Terminal sans 17 px bold", "terminalSans17Bold", "LitheView::GeneratedTerminal", 17),
        new("terminal-sans-20", "Terminal sans 20 px", "terminalSans20", "LitheView::GeneratedTerminal", 20),
        new("terminal-sans-20-bold", "Terminal sans 20 px bold", "terminalSans20Bold", "LitheView::GeneratedTerminal", 20),
        new("terminal-mono-14", "Terminal mono 14 px", "terminalMono14", "LitheView::GeneratedTerminal", 14)
    ];

    public static bool IsKnown(string? id) => Find(id) is not null;

    public static BuiltInFace? Find(string? id) => All.FirstOrDefault(item => item.Id == id);
}
