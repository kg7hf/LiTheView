// SPDX-FileCopyrightText: 2026 Paul R. Decker
// SPDX-License-Identifier: GPL-3.0-only

namespace LitheView.Designer.Core.Profiles;

// The logical-input catalogue is the JSON files under profiles/logical-inputs. A catalogue entry
// describes the input devices a target offers (a keyboard, a mouse with a wheel, a touch panel);
// a project keeps a locked snapshot of the one it was created with.
public static class LogicalInputCatalog
{
    public static IReadOnlyList<LogicalInputConfigurationLoadResult> Load(string directory)
    {
        ArgumentException.ThrowIfNullOrWhiteSpace(directory);
        if (!Directory.Exists(directory))
        {
            return [];
        }
        return [.. Directory.EnumerateFiles(directory, "*.json")
            .Select(LogicalInputConfigurationLoader.LoadFile)
            .Where(item => item.IsValid)
            .OrderBy(item => item.Configuration!.Id, StringComparer.Ordinal)];
    }

    public static LogicalInputConfigurationProfile? Find(IEnumerable<LogicalInputConfigurationLoadResult> catalog, string id)
    {
        ArgumentNullException.ThrowIfNull(catalog);
        return catalog.Select(item => item.Configuration).FirstOrDefault(item => item?.Id == id);
    }
}
