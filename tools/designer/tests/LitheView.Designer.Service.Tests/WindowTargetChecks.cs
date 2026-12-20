// SPDX-FileCopyrightText: 2026 Paul R. Decker
// SPDX-License-Identifier: GPL-3.0-only

using System.Text.Json;
using LitheView.Designer.Core.Profiles;
using LitheView.Designer.Core.Projects;
using LitheView.Designer.Core.Schema;

namespace LitheView.Designer.Service.Tests;

internal static partial class Program
{
    // The window target: catalogue inputs through project creation and input changes, and a
    // namespaced project exported whole.
    private static async Task CheckWindowTargetAsync(DesignerService service, string library, string application)
    {
        Directory.CreateDirectory(application);
        WidgetCatalog catalog = WidgetCatalogLoader.LoadFile(Path.Combine(library, "schema/widgets.json")).Catalog!;
        DisplaySurfaceCatalogLoadResult surfaces = ProfileCatalogLoader.LoadSurfaces(Path.Combine(library, "profiles/display-surfaces"));
        ServiceResponse options = await service.HandleAsync(JsonSerializer.Serialize(new ServiceRequest
        {
            Id = ++_requestId, ProtocolVersion = 1, Method = "project.options", Params = new()
        }, Protocol.JsonOptions)).ConfigureAwait(false);
        Require(options.Ok, "Project options load.");
        JsonElement catalogue = Result(options).GetProperty("inputCatalog");
        JsonElement wheel = catalogue.EnumerateArray().Single(item => item.GetProperty("id").GetString() == "litheview.input.mouse-wheel");
        JsonElement keyboard = catalogue.EnumerateArray().Single(item => item.GetProperty("id").GetString() == "litheview.input.keyboard");
        Require(wheel.GetProperty("wheel").GetBoolean() && wheel.GetProperty("pointer").GetBoolean() &&
            keyboard.GetProperty("keys").GetBoolean() && !keyboard.GetProperty("pointer").GetBoolean(),
            "Project options offer the keyboard and the mouse with a wheel.");
        Require(Result(options).GetProperty("surfaces").EnumerateArray().Any(item =>
            item.GetProperty("id").GetString() == "litheview.surface.window-640x480-xrgb8888"),
            "Project options offer the 640x480 window.");

        string directory = Path.Combine(application, "window");
        ServiceResponse created = await service.HandleAsync(JsonSerializer.Serialize(new ServiceRequest
        {
            Id = ++_requestId, ProtocolVersion = 1, Method = "project.create", Params = new() { Project = new()
            {
                ApplicationRoot = application, ProjectDirectory = directory, ProjectId = "test.window", DisplayName = "Window",
                SurfaceId = "litheview.surface.window-640x480-xrgb8888", LogicalInput = "litheview.input.mouse-wheel",
                ComponentDirectory = "window/Generated", BuildDirectory = "build/window"
            } }
        }, Protocol.JsonOptions)).ConfigureAwait(false);
        Require(created.Ok, "A window project with the wheel input is created: " + created.Error?.Message);
        string manifestPath = Result(created).GetProperty("manifestPath").GetString()!;
        DesignerWorkspace workspace = DesignerWorkspaceService.Open(manifestPath, surfaces, catalog).Workspace!;
        Require(workspace.ResolvedProject.Display.Input is { Pointer: true, Wheel: true, Keys: false },
            "The project locks the catalogue entry it was created with.");

        string xml = File.ReadAllText(workspace.FormPath);
        ValueTask<ServiceResponse> Configure(string? choice) => service.HandleAsync(JsonSerializer.Serialize(new ServiceRequest
        {
            Id = ++_requestId, ProtocolVersion = 1, Method = "project.input", Params = new()
            {
                ManifestPath = manifestPath, FormPath = workspace.FormPath, Xml = xml, DocumentVersion = 1, LogicalInput = choice
            }
        }, Protocol.JsonOptions));
        ServiceResponse unknown = await Configure("litheview.input.joystick").ConfigureAwait(false);
        Require(!unknown.Ok && unknown.Error?.Code == "InvalidInput", "An input that is neither a preset nor in the catalogue is refused.");
        ServiceResponse changed = await Configure("litheview.input.keyboard").ConfigureAwait(false);
        Require(changed.Ok && Result(changed).GetProperty("edits").GetArrayLength() == 2, "Changing to a catalogue input proposes a paired edit.");
        foreach (JsonElement edit in Result(changed).GetProperty("edits").EnumerateArray())
        {
            File.WriteAllText(edit.GetProperty("path").GetString()!, edit.GetProperty("after").GetString());
        }
        workspace = DesignerWorkspaceService.Open(manifestPath, surfaces, catalog).Workspace!;
        Require(workspace.ResolvedProject.Display.Input is { Pointer: false, Keys: true, Text: true, Wheel: false },
            "The keyboard replaces the mouse in the project's lock.");

        // A project that names its namespace and face exports every screen, and one index.
        File.WriteAllBytes(manifestPath, DesignerProjectCanonicalizer.Canonicalize(
            workspace.Manifest with { CppNamespace = "window_ui", DefaultFace = "dejavu-sans-14" }));
        workspace = DesignerWorkspaceService.Open(manifestPath, surfaces, catalog).Workspace!;
        ServiceResponse added = await service.HandleAsync(JsonSerializer.Serialize(new ServiceRequest
        {
            Id = ++_requestId, ProtocolVersion = 1, Method = "project.addScreen", Params = new()
            {
                ManifestPath = manifestPath, FormPath = workspace.FormPath, Xml = xml, DocumentVersion = 1, ScreenName = "Settings"
            }
        }, Protocol.JsonOptions)).ConfigureAwait(false);
        Require(added.Ok, "A namespaced project adds a screen: " + added.Error?.Message);
        File.WriteAllText(Result(added).GetProperty("formPath").GetString()!, Result(added).GetProperty("xml").GetString());
        File.WriteAllText(manifestPath, Result(added).GetProperty("after").GetString());
        ServiceResponse exported = await service.HandleAsync(JsonSerializer.Serialize(new ServiceRequest
        {
            Id = ++_requestId, ProtocolVersion = 1, Method = "export", Params = new()
            {
                ManifestPath = manifestPath, FormPath = workspace.FormPath, Xml = xml, DocumentVersion = 1, AllScreens = true
            }
        }, Protocol.JsonOptions)).ConfigureAwait(false);
        Require(exported.Ok, "Export all screens: " + exported.Error?.Message);
        string generated = Path.Combine(directory, "Generated");
        Require(File.ReadAllText(Path.Combine(generated, "CMakeLists.txt")).Contains("litheview_ui_window_ui", StringComparison.Ordinal) &&
            Directory.GetDirectories(generated).Length == 2,
            "One project target covers every generated screen.");
        ServiceResponse handlers = await service.HandleAsync(JsonSerializer.Serialize(new ServiceRequest
        {
            Id = ++_requestId, ProtocolVersion = 1, Method = "handlers", Params = new()
            {
                ManifestPath = manifestPath, FormPath = workspace.FormPath, Xml = xml, DocumentVersion = 1
            }
        }, Protocol.JsonOptions)).ConfigureAwait(false);
        Require(handlers.Ok && Result(handlers).GetProperty("baseType").GetString()!.StartsWith("lithe::generated::window_ui::", StringComparison.Ordinal),
            "Handlers derive from the form in the project's namespace.");
    }
}
