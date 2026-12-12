using System.Text.Json;
using System.Text.Json.Serialization;

namespace OpenCityBuilder.Launcher;

/// <summary>The launcher's choice, kept in $XDG_CONFIG_HOME/open-city-builder/launcher.json (~/.config/...).</summary>
public sealed class LauncherSettings
{
    public string? GameFolder { get; set; }

    static string FilePath
    {
        get
        {
            string? config = Environment.GetEnvironmentVariable("XDG_CONFIG_HOME");
            if (string.IsNullOrEmpty(config))
                config = Path.Combine(Environment.GetEnvironmentVariable("HOME") ?? Environment.GetFolderPath(Environment.SpecialFolder.UserProfile), ".config");
            return Path.Combine(config, "open-city-builder", "launcher.json");
        }
    }

    public static LauncherSettings Load()
    {
        try { return JsonSerializer.Deserialize(File.ReadAllText(FilePath), SettingsJson.Default.LauncherSettings) ?? new(); }
        catch (Exception) { return new(); }
    }

    public void Save()
    {
        string path = FilePath;
        Directory.CreateDirectory(Path.GetDirectoryName(path)!);
        string temp = path + ".tmp";
        File.WriteAllText(temp, JsonSerializer.Serialize(this, SettingsJson.Default.LauncherSettings));
        File.Move(temp, path, overwrite: true);
    }
}

[JsonSourceGenerationOptions(WriteIndented = true)]
[JsonSerializable(typeof(LauncherSettings))]
internal sealed partial class SettingsJson : JsonSerializerContext;
