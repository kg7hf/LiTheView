// SPDX-FileCopyrightText: 2026 Paul R. Decker
// SPDX-License-Identifier: GPL-3.0-only
using System.Text;
using LitheView.Designer.Core.Documents;
using LitheView.Designer.Core.Preview;
using LitheView.Designer.Core.Profiles;
using LitheView.Designer.Core.Projects;
using LitheView.Designer.Core.Schema;

namespace LitheView.Designer.Core.Tests;

// The windowed target of N2: catalogue entries for a 640x480 window, a keyboard and a mouse with a
// wheel; a project that names its own C++ namespace and default face; one CMake target per project;
// and a preview that draws the project's face and is not capped at 64 views.
internal static class WindowTargetTests
{
    private const string WindowSurface = "litheview.surface.window-640x480-xrgb8888";

    public static void CatalogueEntries(string library)
    {
        DisplaySurfaceCatalogLoadResult surfaces = ProfileCatalogLoader.LoadSurfaces(
            Path.Combine(library, "profiles/display-surfaces"));
        DisplaySurfaceLoadResult window = surfaces.Surfaces.Single(item => item.Profile!.Id == WindowSurface);
        Require(window.IsValid && window.Profile!.PixelSize is { Width: 640, Height: 480 } &&
            window.Profile.Shape == SurfaceShape.Rectangle, "The window surface is a 640x480 rectangle.");
        DisplayDefinitionLoadResult definition = DisplayDefinitionProfileLoader.LoadFile(
            Path.Combine(library, "profiles/display-definitions/window-640x480-xrgb8888.json"));
        Require(definition.IsValid, "The window display definition loads.");

        IReadOnlyList<LogicalInputConfigurationLoadResult> inputs = LogicalInputCatalog.Load(
            Path.Combine(library, "profiles/logical-inputs"));
        Require(inputs.Select(item => item.Configuration!.Id).SequenceEqual(inputs.Select(item => item.Configuration!.Id)
            .Order(StringComparer.Ordinal)), "The input catalogue is sorted by id.");
        LogicalInputConfigurationProfile keyboard = LogicalInputCatalog.Find(inputs, "litheview.input.keyboard")
            ?? throw new InvalidOperationException("The keyboard entry is missing.");
        LogicalInputConfigurationProfile mouse = LogicalInputCatalog.Find(inputs, "litheview.input.mouse-wheel")
            ?? throw new InvalidOperationException("The mouse entry is missing.");
        Require(keyboard is { Keys: true, Text: true, Pointer: false, Wheel: false } &&
            mouse is { Pointer: true, Wheel: true, Keys: false, Text: false }, "The entries describe what the devices offer.");
        Require(LogicalInputCatalog.Find(inputs, "litheview.input.pointer-keys-text") is not null ||
            inputs.Count >= 5, "The existing entries stay in the catalogue.");

        // The wheel is optional in the schema, and omitted when false: older profiles keep their hash.
        LogicalInputConfigurationLoadResult mouseResult = inputs.Single(item => item.Configuration!.Id == mouse.Id);
        LogicalInputConfigurationLoadResult encoder = LogicalInputConfigurationLoader.LoadFile(
            Path.Combine(library, "profiles/logical-inputs/encoder-select.json"));
        Require(Encoding.UTF8.GetString(mouseResult.CanonicalUtf8!).Contains("\"wheel\":true", StringComparison.Ordinal) &&
            !Encoding.UTF8.GetString(encoder.CanonicalUtf8!).Contains("wheel", StringComparison.Ordinal),
            "The wheel is written only when set.");
        LogicalInputConfigurationLoadResult again = LogicalInputConfigurationLoader.Load(mouseResult.CanonicalUtf8!);
        Require(again.IsValid && again.Sha256 == mouseResult.Sha256 && again.Configuration!.Wheel,
            "The wheel survives a canonical round trip.");
    }

    public static void ManifestIdentity(string library)
    {
        (DesignerWorkspace workspace, _, _) = Create(library, "identity", null, null);
        DesignerProjectManifest named = workspace.Manifest with { CppNamespace = "terminal_ui", DefaultFace = "dejavu-sans-20-bold" };
        Require(DesignerProjectValidator.Validate(named).Count == 0, "A namespace and a built-in face are accepted.");
        byte[] canonical = DesignerProjectCanonicalizer.Canonicalize(named);
        DesignerProjectLoadResult loaded = DesignerProjectLoader.Load(canonical);
        Require(loaded.IsValid && loaded.Manifest!.CppNamespace == "terminal_ui" &&
            loaded.Manifest.DefaultFace == "dejavu-sans-20-bold" &&
            DesignerProjectCanonicalizer.Canonicalize(loaded.Manifest).AsSpan().SequenceEqual(canonical),
            "The namespace and face reach a canonical fixed point.");
        string plain = Encoding.UTF8.GetString(DesignerProjectCanonicalizer.Canonicalize(workspace.Manifest));
        Require(!plain.Contains("cppNamespace", StringComparison.Ordinal) && !plain.Contains("defaultFace", StringComparison.Ordinal),
            "A project without them keeps its bytes.");
        foreach (string bad in new[] { "", "Terminal", "1ui", "ui-x", "ui__x", "ui_", "lithe", "generated", "simulator", "assets", "std", "detail", new string('a', 49) })
        {
            Require(DesignerProjectValidator.Validate(workspace.Manifest with { CppNamespace = bad }).Any(item => item.Code == "LVPM1110"),
                $"Namespace '{bad}' is refused.");
        }
        Require(DesignerProjectValidator.Validate(workspace.Manifest with { DefaultFace = "comic-sans" }).Any(item => item.Code == "LVPM1111"),
            "An unknown face is refused.");
        Require(BuiltInFaces.All.Count == 17 && BuiltInFaces.IsKnown(BuiltInFaces.DefaultId) && !BuiltInFaces.IsKnown("nope") &&
            BuiltInFaces.All.Select(item => item.Id).Distinct().Count() == 17, "The built-in faces are seventeen distinct ids.");
    }

    public static void NamespacedProjectGeneratesOneTarget(string library)
    {
        (DesignerWorkspace first, DisplaySurfaceCatalogLoadResult profiles, WidgetCatalog catalog) = Create(library, "namespaced", "terminal_ui", "dejavu-sans-14");
        string root = Path.GetDirectoryName(first.ProjectDirectory)!;
        var plan = DesignerProjectForms.PlanAdd(first, "Settings");
        File.WriteAllText(plan.FormPath, plan.Xml);
        File.WriteAllText(plan.ManifestPath, plan.After);
        DesignerWorkspace project = DesignerWorkspaceService.Open(first.ManifestPath, profiles, catalog).Workspace!;
        string template = Path.Combine(root, "Generated", "{form}");
        ComponentExportResult exported = ComponentProjectExporter.ExportAll(project, template);
        Require(exported.IsValid, "Every screen exports: " + string.Join("; ", exported.Diagnostics.Select(item => item.Message)));

        string generated = Path.Combine(root, "Generated");
        string[] screens = [.. Directory.GetDirectories(generated).Select(Path.GetFileName)!.Order(StringComparer.Ordinal)!];
        Require(screens.Length == 2, "One directory per screen.");
        string index = File.ReadAllText(Path.Combine(generated, "CMakeLists.txt"));
        Require(index.StartsWith("# Generated UI project index.", StringComparison.Ordinal) &&
            index.Contains("add_library(litheview_ui_terminal_ui INTERFACE)", StringComparison.Ordinal) &&
            index.Contains("LitheView::Ui::terminal_ui", StringComparison.Ordinal) &&
            screens.All(screen => index.Contains($"include(\"${{CMAKE_CURRENT_LIST_DIR}}/{screen}/CMakeLists.txt\")", StringComparison.Ordinal)),
            "One project target includes every screen.");
        foreach (string screen in screens)
        {
            string cmake = File.ReadAllText(Path.Combine(generated, screen, "CMakeLists.txt"));
            string config = File.ReadAllText(Path.Combine(generated, screen, "product_config.hpp"));
            string form = File.ReadAllText(Path.Combine(generated, screen, "form.hpp"));
            string display = File.ReadAllText(Path.Combine(generated, screen, "display.hpp"));
            System.Text.RegularExpressions.Match target = System.Text.RegularExpressions.Regex.Match(
                cmake, @"add_library\(litheview_terminal_ui_(\w+) INTERFACE\)");
            string symbol = target.Success ? target.Groups[1].Value : string.Empty;
            Require(symbol.Length > 0 && index.Contains($"INTERFACE litheview_terminal_ui_{symbol})", StringComparison.Ordinal) &&
                cmake.Contains("LitheView::Core LitheView::GeneratedFonts", StringComparison.Ordinal),
                "Each screen has a target in the project's namespace and links its face.");
            Require(form.Contains("namespace lithe::generated::terminal_ui", StringComparison.Ordinal) &&
                display.Contains("namespace lithe::generated::terminal_ui::assets::" + symbol, StringComparison.Ordinal) &&
                config.Contains("namespace lithe::simulator::terminal_ui::" + symbol, StringComparison.Ordinal),
                "Two projects cannot collide: code lives in the project's namespace.");
            Require(config.Contains("static_assert(lithe::validateSurfaceInput(Configuration::kInput, kInputRequirements)", StringComparison.Ordinal) &&
                config.Contains("kTargetProvidesInput", StringComparison.Ordinal) &&
                config.Contains("defaultFont()", StringComparison.Ordinal) && config.Contains("generatedSans()", StringComparison.Ordinal),
                "The input contract and the default face are in the generated configuration.");
        }

        // The index is the same bytes whichever screen was generated last.
        byte[] before = File.ReadAllBytes(Path.Combine(generated, "CMakeLists.txt"));
        Require(ComponentProjectExporter.Export(project, generated).IsValid &&
            before.SequenceEqual(File.ReadAllBytes(Path.Combine(generated, "CMakeLists.txt"))), "Regeneration is stable.");

        // An unowned CMakeLists.txt next to the screens is never overwritten, and the screen is not written.
        string other = Path.Combine(root, "Other");
        Directory.CreateDirectory(other);
        File.WriteAllText(Path.Combine(other, "CMakeLists.txt"), "# mine\n");
        ComponentExportResult refused = ComponentProjectExporter.Export(project, other);
        Require(!refused.IsValid && File.ReadAllText(Path.Combine(other, "CMakeLists.txt")) == "# mine\n" &&
            !Directory.Exists(Path.Combine(other, "main")), "An unowned project file blocks generation before anything is written.");

        // A project without a namespace keeps today's output: no index, no face.
        (DesignerWorkspace legacy, _, _) = Create(library, "legacy", null, null);
        string legacyOut = Path.Combine(Path.GetDirectoryName(legacy.ProjectDirectory)!, "out");
        Require(ComponentProjectExporter.Export(legacy, legacyOut).IsValid &&
            !File.Exists(Path.Combine(Path.GetDirectoryName(legacyOut)!, "CMakeLists.txt")) &&
            !File.ReadAllText(Path.Combine(legacyOut, "product_config.hpp")).Contains("defaultFont", StringComparison.Ordinal) &&
            File.ReadAllText(Path.Combine(legacyOut, "CMakeLists.txt")).Contains("litheview_generated_component", StringComparison.Ordinal),
            "A project without a namespace or face generates what it always did.");
    }

    public static async Task PreviewDrawsTheFaceAndPastSixtyFourViewsAsync(string library, string worker)
    {
        Require(File.Exists(worker), $"Native preview worker is missing: {worker}");
        await using PreviewWorkerClient client = new(worker);
        PreviewWorkerCapabilities capabilities = await client.StartAsync().ConfigureAwait(false);
        Require(capabilities.AbiVersion == PreviewLimits.AbiVersion && PreviewLimits.MaximumViews == 256,
            "The worker speaks preview ABI 2 with 256 views.");
        PreviewSurface surface = new(PreviewPixelFormat.Rgb565, PreviewShape.Rectangle, PreviewQuantization.Native, 64, 48, 128);
        byte[] text = Encoding.UTF8.GetBytes("<panel frame=\"0,0,64,48\" backgroundColor=\"0x00223344\"><label frame=\"2,2,60,40\" text=\"Hg\"/></panel>");
        async Task<PreviewFrame> Render(string? face, byte[]? snapshot = null) => await client.RenderAsync(
            new PreviewRenderRequest(surface, snapshot ?? text, DefaultFace: face), TimeSpan.FromSeconds(5)).ConfigureAwait(false);

        PreviewFrame none = await Render(null).ConfigureAwait(false);
        PreviewFrame compact = await Render("font5x7").ConfigureAwait(false);
        Require(none.Status == PreviewStatus.Ok && compact.Status == PreviewStatus.Ok && none.Pixels.AsSpan().SequenceEqual(compact.Pixels),
            "No face is the 5x7 face.");
        // The terminal's 14 and 20 px faces carry the same DejaVu rasters as the generated faces of that
        // size (they add glyphs, not a design), so they draw alike; every other face draws differently.
        Dictionary<string, string> twins = new()
        {
            ["terminal-sans-14"] = "dejavu-sans-14", ["terminal-sans-14-bold"] = "dejavu-sans-14-bold",
            ["terminal-sans-20"] = "dejavu-sans-20", ["terminal-sans-20-bold"] = "dejavu-sans-20-bold"
        };
        Dictionary<string, byte[]> frames = new() { [BuiltInFaces.DefaultId] = none.Pixels };
        foreach (BuiltInFace face in BuiltInFaces.All.Where(item => item.Id != BuiltInFaces.DefaultId))
        {
            PreviewFrame frame = await Render(face.Id).ConfigureAwait(false);
            Require(frame.Status == PreviewStatus.Ok, $"Face {face.Id} draws: {frame.Diagnostic}");
            if (twins.TryGetValue(face.Id, out string? twin))
            {
                Require(frames[twin].AsSpan().SequenceEqual(frame.Pixels), $"Face {face.Id} shares the raster of {twin}.");
            }
            else
            {
                Require(frames.Values.All(item => !item.AsSpan().SequenceEqual(frame.Pixels)),
                    $"Face {face.Id} draws differently from the faces before it.");
            }
            frames[face.Id] = frame.Pixels;
        }
        PreviewFrame unknown = await Render("comic-sans").ConfigureAwait(false);
        Require(unknown.Status == PreviewStatus.MissingResource && unknown.Diagnostic.Contains("LVPR1007", StringComparison.Ordinal),
            "A face the worker does not know is reported, not drawn as another face.");
        await AssertThrows<ArgumentOutOfRangeException>(() => Render(new string('x', PreviewLimits.MaximumFaceBytes + 1)),
            "The client refuses an over-long face id.").ConfigureAwait(false);

        string Tree(int groups, int perGroup) =>
            "<panel frame=\"0,0,64,48\">" + string.Concat(Enumerable.Repeat(
                "<panel frame=\"0,0,64,48\">" + string.Concat(Enumerable.Repeat("<label frame=\"0,0,8,8\" text=\"X\"/>", perGroup)) + "</panel>", groups)) + "</panel>";
        PreviewFrame wide = await Render(null, Encoding.UTF8.GetBytes(Tree(15, 15))).ConfigureAwait(false);
        PreviewFrame full = await Render(null, Encoding.UTF8.GetBytes(Tree(15, 16))).ConfigureAwait(false);
        PreviewFrame over = await Render(null, Encoding.UTF8.GetBytes(Tree(16, 16))).ConfigureAwait(false);
        Require(wide.Status == PreviewStatus.Ok && full.Status == PreviewStatus.Ok && over.Status == PreviewStatus.InvalidSnapshot,
            "A screen of 256 views previews; one view more is refused rather than truncated.");
    }

    private static (DesignerWorkspace Workspace, DisplaySurfaceCatalogLoadResult Profiles, WidgetCatalog Catalog) Create(
        string library, string name, string? ns, string? face)
    {
        DisplaySurfaceCatalogLoadResult profiles = ProfileCatalogLoader.LoadSurfaces(Path.Combine(library, "profiles/display-surfaces"));
        WidgetCatalog catalog = WidgetCatalogLoader.LoadFile(Path.Combine(library, "schema/widgets.json")).Catalog!;
        string root = Path.Combine(library, "build/window-target-tests", Guid.NewGuid().ToString("N"), name);
        LogicalInputConfigurationLoadResult keyboard = LogicalInputConfigurationLoader.LoadFile(
            Path.Combine(library, "profiles/logical-inputs/pointer-keys-text.json"));
        DesignerWorkspaceLoadResult created = DesignerWorkspaceService.CreateNew(new()
        {
            ProjectDirectory = Path.Combine(root, "UI"), ProjectId = "test." + name.Replace('_', '-'), DisplayName = "Main",
            SchemaReference = "project-manifest.schema.json", Catalog = catalog, Input = keyboard.Configuration,
            Surface = profiles.Surfaces.Single(item => item.Profile!.Id == WindowSurface)
        }, profiles);
        Require(created.IsValid, "Create a window project: " + string.Join("; ", created.Diagnostics.Select(item => item.Message)));
        DesignerWorkspace workspace = created.Workspace!;
        if (ns is not null || face is not null)
        {
            File.WriteAllBytes(workspace.ManifestPath, DesignerProjectCanonicalizer.Canonicalize(
                workspace.Manifest with { CppNamespace = ns, DefaultFace = face }));
            workspace = DesignerWorkspaceService.Open(workspace.ManifestPath, profiles, catalog).Workspace!;
        }
        return (workspace, profiles, catalog);
    }

    private static async Task AssertThrows<TException>(Func<Task> action, string message) where TException : Exception
    {
        try
        {
            await action().ConfigureAwait(false);
        }
        catch (TException)
        {
            return;
        }
        throw new InvalidOperationException(message);
    }

    private static void Require(bool value, string message) { if (!value) throw new InvalidOperationException(message); }
}
