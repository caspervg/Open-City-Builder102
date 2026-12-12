using System.Text.RegularExpressions;

namespace OpenCityBuilder.Launcher;

/// <summary>An installed copy of the game: the PC game folder and where it came from.</summary>
public sealed record GameInstall(string Folder, string Source);

/// <summary>
/// Finds the player's PC game folders. A folder counts when it holds SimCity_1.dat (the name the game opens) and the
/// executable Apps/SimCity 4.exe. Looked in: every Steam library (native, Flatpak, Snap; libraryfolders.vdf lists the extra
/// ones, a Steam Deck's SD card among them) and the Wine prefixes of Wine, Lutris, Heroic, Bottles and PlayOnLinux, plus
/// Heroic's own GOG installs; on macOS also CrossOver and Whisky bottles; on Windows the Steam, GOG and Maxis registry entries.
/// Only reads the file system and the registry.
/// </summary>
public static class GameLocator
{
    const string SteamFolderName = "SimCity 4 Deluxe";

    public static bool IsGameFolder(string folder)
    {
        try
        {
            return File.Exists(Path.Combine(folder, "SimCity_1.dat")) &&
                   FindChild(Path.Combine(folder, "Apps"), "SimCity 4.exe", directory: false) is not null;
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException) { return false; }
    }

    /// <summary>The game folder at or below <paramref name="picked"/> (a picked prefix, drive_c or Steam folder), up to
    /// <paramref name="depth"/> levels down; null when none.</summary>
    public static string? FindGameFolderBelow(string picked, int depth = 5)
    {
        if (IsGameFolder(picked)) return picked;
        if (depth == 0) return null;
        foreach (string child in SafeDirectories(picked))
        {
            string name = Path.GetFileName(child);
            if (name is "windows" or "users" or "ProgramData" or "dosdevices" or "proc" or "sys" or "dev") continue;
            if (FindGameFolderBelow(child, depth - 1) is { } found) return found;
        }
        return null;
    }

    public static List<GameInstall> FindInstalls(string? home = null)
    {
        home ??= Environment.GetEnvironmentVariable("HOME") ?? Environment.GetFolderPath(Environment.SpecialFolder.UserProfile);
        var found = new List<GameInstall>();
        var seen = new HashSet<string>(StringComparer.Ordinal);
        void Add(string folder, string source)
        {
            string full;
            try { full = Path.GetFullPath(folder).TrimEnd('/'); } catch (Exception) { return; }
            string key = RealPath(full);
            if (IsGameFolder(full) && seen.Add(key)) found.Add(new GameInstall(full, source));
        }

        if (OperatingSystem.IsWindows())
        {
            foreach ((string folder, string source) in WindowsInstalls()) Add(folder, source);
            return found;
        }

        foreach (string library in SteamLibraries(home))
            Add(Path.Combine(library, "steamapps", "common", SteamFolderName), "Steam");

        foreach (string install in HeroicGogInstalls(home)) Add(install, "GOG (Heroic)");

        foreach ((string prefix, string source) in WinePrefixes(home))
            foreach (string folder in GameFoldersInPrefix(prefix)) Add(folder, source);

        return found;
    }

    // ---- Windows: Steam (registry + libraryfolders.vdf), GOG (registry, game id 1207664593), the disc / EA install (Maxis key) ----

    [System.Runtime.Versioning.SupportedOSPlatform("windows")]
    static IEnumerable<(string Folder, string Source)> WindowsInstalls()
    {
        static string? Read(Microsoft.Win32.RegistryKey root, string key, string value)
        {
            try { using var k = root.OpenSubKey(key); return k?.GetValue(value) as string; } catch (Exception) { return null; }
        }
        var hklm = Microsoft.Win32.Registry.LocalMachine; var hkcu = Microsoft.Win32.Registry.CurrentUser;
        var results = new List<(string, string)>();
        string? steam = Read(hkcu, @"Software\Valve\Steam", "SteamPath") ?? Read(hklm, @"SOFTWARE\WOW6432Node\Valve\Steam", "InstallPath");
        if (steam is not null)
        {
            var libraries = new List<string> { steam };
            libraries.AddRange(LibraryPaths(Path.Combine(steam, "steamapps", "libraryfolders.vdf")));
            foreach (string library in libraries) results.Add((Path.Combine(library, "steamapps", "common", SteamFolderName), "Steam"));
        }
        foreach (string key in new[] { @"SOFTWARE\WOW6432Node\GOG.com\Games\1207664593", @"SOFTWARE\GOG.com\Games\1207664593" })
            if (Read(hklm, key, "path") is { } gog) results.Add((gog, "GOG"));
        foreach (string key in new[] { @"SOFTWARE\WOW6432Node\Maxis\SimCity 4", @"SOFTWARE\Maxis\SimCity 4" })
            if (Read(hklm, key, "Install Dir") is { } disc) results.Add((disc, "Disc / EA"));
        string programs = Environment.GetFolderPath(Environment.SpecialFolder.ProgramFilesX86);
        results.Add((Path.Combine(programs, "Maxis", "SimCity 4 Deluxe"), "Disc / EA"));
        results.Add((Path.Combine(Path.GetPathRoot(programs) ?? "C:\\", "GOG Games", "SimCity 4 Deluxe Edition"), "GOG"));
        return results;
    }

    // ---- Steam ----

    static IEnumerable<string> SteamLibraries(string home)
    {
        string[] roots =
        [
            Path.Combine(home, ".steam", "steam"),
            Path.Combine(home, ".steam", "root"),
            Path.Combine(home, ".local", "share", "Steam"),
            Path.Combine(home, ".var", "app", "com.valvesoftware.Steam", ".local", "share", "Steam"),
            Path.Combine(home, ".var", "app", "com.valvesoftware.Steam", "data", "Steam"),
            Path.Combine(home, "snap", "steam", "common", ".local", "share", "Steam"),
            Path.Combine(home, "Library", "Application Support", "Steam"),   // macOS
        ];
        var libraries = new List<string>();
        foreach (string root in roots)
        {
            if (!Directory.Exists(root)) continue;
            libraries.Add(root);
            foreach (string vdf in new[] { Path.Combine(root, "steamapps", "libraryfolders.vdf"), Path.Combine(root, "config", "libraryfolders.vdf") })
                libraries.AddRange(LibraryPaths(vdf));
        }
        return libraries;
    }

    static readonly Regex VdfPath = new("^\\s*\"path\"\\s*\"(?<p>(?:[^\"\\\\]|\\\\.)*)\"", RegexOptions.Compiled);

    /// <summary>The "path" values of a libraryfolders.vdf (KeyValues text: backslashes escaped).</summary>
    public static IEnumerable<string> LibraryPaths(string vdf)
    {
        string[] lines;
        try { lines = File.ReadAllLines(vdf); } catch (Exception) { yield break; }
        foreach (string line in lines)
            if (VdfPath.Match(line) is { Success: true } m)
                yield return m.Groups["p"].Value.Replace("\\\\", "\\");
    }

    // ---- Heroic (GOG installs of the Windows game sit outside the prefix) ----

    static readonly Regex JsonInstallPath = new("\"install_path\"\\s*:\\s*\"(?<p>(?:[^\"\\\\]|\\\\.)*)\"", RegexOptions.Compiled);

    static IEnumerable<string> HeroicGogInstalls(string home)
    {
        string[] configs =
        [
            Path.Combine(home, ".config", "heroic", "gog_store", "installed.json"),
            Path.Combine(home, ".var", "app", "com.heroicgameslauncher.hgl", "config", "heroic", "gog_store", "installed.json"),
        ];
        foreach (string config in configs)
        {
            string text;
            try { text = File.ReadAllText(config); } catch (Exception) { continue; }
            foreach (Match m in JsonInstallPath.Matches(text)) yield return Regex.Unescape(m.Groups["p"].Value);
        }
        foreach (string dir in SafeDirectories(Path.Combine(home, "Games", "Heroic"))) yield return dir;
    }

    // ---- Wine prefixes ----

    static IEnumerable<(string Prefix, string Source)> WinePrefixes(string home)
    {
        yield return (Path.Combine(home, ".wine"), "Wine");
        foreach (string dir in SafeDirectories(Path.Combine(home, "Games"))) yield return (dir, "Wine");
        foreach (string dir in SafeDirectories(Path.Combine(home, "Games", "Heroic", "Prefixes"))) yield return (dir, "Wine (Heroic)");
        foreach (string dir in SafeDirectories(Path.Combine(home, "Games", "Heroic", "Prefixes", "default"))) yield return (dir, "Wine (Heroic)");
        foreach (string dir in SafeDirectories(Path.Combine(home, ".local", "share", "bottles", "bottles"))) yield return (dir, "Wine (Bottles)");
        foreach (string dir in SafeDirectories(Path.Combine(home, ".var", "app", "com.usebottles.bottles", "data", "bottles", "bottles"))) yield return (dir, "Wine (Bottles)");
        foreach (string dir in SafeDirectories(Path.Combine(home, ".PlayOnLinux", "wineprefix"))) yield return (dir, "Wine (PlayOnLinux)");
        foreach (string prefix in LutrisPrefixes(home)) yield return (prefix, "Wine (Lutris)");
        // macOS: CrossOver and Whisky bottles are Wine prefixes
        foreach (string dir in SafeDirectories(Path.Combine(home, "Library", "Application Support", "CrossOver", "Bottles"))) yield return (dir, "CrossOver");
        foreach (string dir in SafeDirectories(Path.Combine(home, "Library", "Containers", "com.isaacmarovitz.Whisky", "Bottles"))) yield return (dir, "Whisky");
    }

    static readonly Regex YamlPrefix = new("^\\s*prefix:\\s*(?<p>.+?)\\s*$", RegexOptions.Compiled | RegexOptions.Multiline);

    static IEnumerable<string> LutrisPrefixes(string home)
    {
        string[] gameDirs =
        [
            Path.Combine(home, ".config", "lutris", "games"),
            Path.Combine(home, ".local", "share", "lutris", "games"),
            Path.Combine(home, ".var", "app", "net.lutris.Lutris", "config", "lutris", "games"),
            Path.Combine(home, ".var", "app", "net.lutris.Lutris", "data", "lutris", "games"),
        ];
        foreach (string dir in gameDirs)
        {
            string[] files;
            try { files = Directory.GetFiles(dir, "*.yml"); } catch (Exception) { continue; }
            foreach (string file in files)
            {
                string text;
                try { text = File.ReadAllText(file); } catch (Exception) { continue; }
                foreach (Match m in YamlPrefix.Matches(text))
                {
                    string p = m.Groups["p"].Value.Trim('"', '\'');
                    yield return p.StartsWith("~/", StringComparison.Ordinal) ? Path.Combine(home, p[2..]) : p;
                }
            }
        }
    }

    /// <summary>The game folders inside one Wine prefix: drive_c/GOG Games/*, drive_c/Games/*, drive_c/Program Files*/*/*.</summary>
    public static IEnumerable<string> GameFoldersInPrefix(string prefix)
    {
        string driveC = Path.Combine(prefix, "drive_c");
        if (!Directory.Exists(driveC)) yield break;
        foreach (string top in new[] { "GOG Games", "Games" })
            foreach (string dir in SafeDirectories(Path.Combine(driveC, top))) yield return dir;
        foreach (string programs in new[] { "Program Files (x86)", "Program Files" })
            foreach (string publisher in SafeDirectories(Path.Combine(driveC, programs)))
            {
                yield return publisher;
                foreach (string dir in SafeDirectories(publisher)) yield return dir;
            }
    }

    // ---- helpers ----

    static IEnumerable<string> SafeDirectories(string dir)
    {
        try { return Directory.Exists(dir) ? Directory.GetDirectories(dir) : []; }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException) { return []; }
    }

    static string? FindChild(string dir, string name, bool directory)
    {
        if (!Directory.Exists(dir)) return null;
        string exact = Path.Combine(dir, name);
        if (directory ? Directory.Exists(exact) : File.Exists(exact)) return exact;
        IEnumerable<string> entries = directory ? Directory.EnumerateDirectories(dir) : Directory.EnumerateFiles(dir);
        return entries.FirstOrDefault(e => string.Equals(Path.GetFileName(e), name, StringComparison.OrdinalIgnoreCase));
    }

    static string RealPath(string path)
    {
        try { return new DirectoryInfo(path).ResolveLinkTarget(returnFinalTarget: true)?.FullName ?? path; }
        catch (Exception) { return path; }
    }
}
