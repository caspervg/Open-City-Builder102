using System.Globalization;
using System.Text.RegularExpressions;

namespace OpenCityBuilder.Launcher;

/// <summary>One autosave: the game's own save of a city, made every few minutes of play into
/// &lt;save folder&gt;/Autosaves/&lt;region&gt;/&lt;city file name&gt; YYYY-MM-DD HH.MM.SS.sc4 (the game's app/NativeAutoSave.cpp), never over the
/// city's own file.</summary>
public sealed record AutoSave(string Region, string CityFile, DateTime Time, string Path, bool Manual = false)
{
    /// <summary>The city's name as the region shows it ("City - Kensington" -> "Kensington").</summary>
    public string City => CityFile.StartsWith("City - ", StringComparison.Ordinal) ? CityFile["City - ".Length..] : CityFile;
    public string When => Time.ToString("yyyy-MM-dd  HH:mm:ss", CultureInfo.InvariantCulture);
    /// <summary>The list's second line: when, and for a save a restore set aside, that it was the player's own.</summary>
    public string Detail => Manual ? When + "   (your save, kept when an autosave was restored)" : When;
}

public static partial class AutoSaves
{
    [GeneratedRegex(@"^(?<city>.+) (?<stamp>\d{4}-\d{2}-\d{2} \d{2}\.\d{2}\.\d{2})(?<manual> manual)?\.sc4$")]
    private static partial Regex Name();

    /// <summary>Every autosave in the save folder, and the player's saves restores set aside, the newest first. Reads the disk: call it off the UI thread.</summary>
    public static List<AutoSave> Find(string saveFolder)
    {
        var found = new List<AutoSave>();
        string root = System.IO.Path.Combine(saveFolder, "Autosaves");
        if (!Directory.Exists(root)) return found;
        foreach (string regionFolder in Directory.EnumerateDirectories(root))
            foreach (string file in Directory.EnumerateFiles(regionFolder, "*.sc4"))
            {
                Match match = Name().Match(System.IO.Path.GetFileName(file));
                if (!match.Success) continue;
                if (!DateTime.TryParseExact(match.Groups["stamp"].Value, "yyyy-MM-dd HH.mm.ss", CultureInfo.InvariantCulture,
                                            DateTimeStyles.None, out DateTime time))
                    continue;
                found.Add(new AutoSave(System.IO.Path.GetFileName(regionFolder), match.Groups["city"].Value, time, file,
                                       match.Groups["manual"].Success));   // " manual": the player's save a restore set aside
            }
        found.Sort((a, b) => b.Time.CompareTo(a.Time));
        return found;
    }

    /// <summary>Puts an autosave back as the city's save: the city's file now is copied aside first (as
    /// "&lt;city file name&gt; &lt;now&gt; manual.sc4" beside the autosaves), then the autosave is copied over it. Refused when the city's
    /// file is gone (the city was renamed or deleted since): writing it back would add a second city to that region tile.
    /// Returns null when done, else why not. Writes the disk: call it off the UI thread, with the game not running.</summary>
    public static string? Restore(AutoSave save, string saveFolder)
    {
        string city = System.IO.Path.Combine(saveFolder, "Regions", save.Region, save.CityFile + ".sc4");
        if (!File.Exists(save.Path)) return "The autosave is gone: " + save.Path;
        if (!File.Exists(city))
            return $"{save.City} is no longer in the {save.Region} region under that name (renamed or deleted since this autosave), " +
                   "so it was not restored.";
        try
        {
            string kept = System.IO.Path.Combine(System.IO.Path.GetDirectoryName(save.Path)!,
                                                 $"{save.CityFile} {DateTime.Now.ToString("yyyy-MM-dd HH.mm.ss", CultureInfo.InvariantCulture)} manual.sc4");
            File.Copy(city, kept, overwrite: true);
            File.Copy(save.Path, city, overwrite: true);
            return null;
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException)
        {
            return "The autosave could not be restored: " + e.Message;
        }
    }
}
