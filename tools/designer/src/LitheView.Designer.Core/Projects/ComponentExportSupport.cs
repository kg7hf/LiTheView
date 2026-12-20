// SPDX-FileCopyrightText: 2026 Paul R. Decker
// SPDX-License-Identifier: GPL-3.0-only

using System.Text;
using LitheView.Designer.Core.Documents;
using LitheView.Designer.Core.IO;
using LitheView.Designer.Core.Preview;

namespace LitheView.Designer.Core.Projects;

internal static class ComponentExportSupport
{
    // Where one component's generated code lives. A project that names itself (CppNamespace) nests every
    // namespace and target under that name and always gives each screen its own directory; a project
    // that does not keeps the historical names exactly.
    internal readonly record struct ComponentNames(string? Project, string Symbol, bool Scoped)
    {
        private string ProjectPart => Project is null ? string.Empty : "::" + Project;

        // form.hpp, and the application's dispatch<Form>Action functions.
        internal string FormNamespace => "lithe::generated" + ProjectPart;

        // display.hpp and resources.hpp: one namespace per screen when there are several.
        internal string AssetsNamespace => FormNamespace + (Scoped ? "::assets::" + Symbol : string.Empty);

        internal string AliasNamespace => "lithe::simulator" + ProjectPart + (Scoped ? "::" + Symbol : string.Empty);

        internal string TargetName => Project is not null ? "litheview_" + Project + "_" + Symbol
            : Scoped ? "litheview_generated_" + Symbol : "litheview_generated_component";

        internal string TargetAlias => Project is not null ? "LitheView::Ui::" + Project + "::" + Symbol
            : Scoped ? "LitheView::Form" + Symbol : "LitheView::GeneratedComponent";

        internal string? ProjectTarget => Project is null ? null : "litheview_ui_" + Project;

        internal string? ProjectTargetAlias => Project is null ? null : "LitheView::Ui::" + Project;
    }

    // Retags the library namespace of a generated header; the generators write lithe::generated.
    internal static byte[] Retag(byte[] header, string @namespace) =>
        Encoding.UTF8.GetBytes(Encoding.UTF8.GetString(header)
            .Replace("namespace lithe::generated", "namespace " + @namespace, StringComparison.Ordinal));

    internal static byte[] ProductConfiguration(ComponentNames names, SurfaceInputRequirements requirements, BuiltInFace? face)
    {
        static string Boolean(bool value) => value ? "true" : "false";
        string font = face is null ? string.Empty : $$"""

            // The face the project draws with unless a view names its own. The component target links the
            // library that provides it.
            inline const lithe::Font& defaultFont() noexcept
            {
                return lithe::{{face.EntryPoint}}();
            }
            """;
        string text = $$"""
            // Portable UI aliases; the consuming application owns behavior and devices.
            #pragma once
            #include "display.hpp"
            #include "form.hpp"
            #include "resources.hpp"
            #include "lithe/font.hpp"
            #include "lithe/surface_layout.hpp"
            #include <array>

            namespace {{names.AliasNamespace}}
            {
            using Configuration = {{names.AssetsNamespace}}::DisplayConfiguration;
            using Form = {{names.FormNamespace}}::{{names.Symbol}};
            using SelectedResources = {{names.AssetsNamespace}}::SelectedResources;
            inline constexpr lithe::SurfaceInputRequirements kInputRequirements{
                {{Boolean(requirements.Activation)}}, {{Boolean(requirements.Navigation)}}, {{Boolean(requirements.Text)}}};
            inline constexpr std::array<lithe::SurfacePlacementPolicy, 0U> kPlacement{};

            // The input contract. The input this UI was designed for must offer what its form needs,
            // and a target that declares the input it really provides checks the same requirements:
            //   static_assert(kTargetProvidesInput<kTargetInput>);
            static_assert(lithe::validateSurfaceInput(Configuration::kInput, kInputRequirements).has_value(),
                          "This UI needs an input (activation, navigation or text) that its logical-input catalogue entry does not provide.");
            template <lithe::LogicalInputConfiguration Provided>
            inline constexpr bool kTargetProvidesInput = lithe::validateSurfaceInput(Provided, kInputRequirements).has_value();{{font}}
            } // namespace {{names.AliasNamespace}}
            """;
        return Encoding.UTF8.GetBytes(text.Replace("\r\n", "\n", StringComparison.Ordinal) + "\n");
    }

    internal static void GuardOutputLocation(DesignerWorkspace workspace, string directory)
    {
        GeneratedFileAccess.RejectReparsePath(directory);
        string root = Path.TrimEndingDirectorySeparator(Path.GetFullPath(workspace.ProjectDirectory));
        StringComparison comparison = OperatingSystem.IsWindows() ? StringComparison.OrdinalIgnoreCase : StringComparison.Ordinal;
        if (root.Equals(directory, comparison) || root.StartsWith(directory + Path.DirectorySeparatorChar, comparison))
        {
            throw new ArgumentException("The output directory must not replace the source project or its parents.");
        }
        foreach (string protectedPath in new[] { "forms", "profiles", "resources" })
        {
            string path = Path.Combine(root, protectedPath);
            if (directory.Equals(path, comparison) || directory.StartsWith(path + Path.DirectorySeparatorChar, comparison))
            {
                throw new ArgumentException("Choose a separate output directory, outside source forms, profiles and resources.");
            }
        }
    }

}
