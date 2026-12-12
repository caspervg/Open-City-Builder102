using Avalonia;
using Avalonia.Media;
using Avalonia.Media.Fonts;

namespace OpenCityBuilder.Launcher;

/// <summary>
/// The game's own dialog fonts, read from the player's game folder (nothing of the game ships with the launcher): titles in
/// StocletITC TT Bold, text in Arta (the game's MessageHeader / MessageBody styles). The .mxf files are TrueType with a
/// header: "MXFN", a big-endian byte count and a key byte, then the font with that many leading bytes XORed with the key.
/// Until a game folder is known the window keeps its fallback fonts.
/// </summary>
public static class GameFonts
{
    static readonly Uri CollectionKey = new("fonts:OpenCityBuilderGame", UriKind.Absolute);
    static bool registered;
    static readonly bool Debug = Environment.GetEnvironmentVariable("OCB_LAUNCHER_DEBUG") is { Length: > 0 };

    /// <summary>The decoded font of an .mxf file, as OpenType (a Type 1 font converted); null when it cannot be read.</summary>
    /// <remarks>Also the launcher's --convert-font IN OUT (a check of the converter: compare OUT with IN through FreeType).</remarks>
    public static bool ConvertFile(string mxf, string output)
    {
        if (Decode(mxf) is not { } font) return false;
        File.WriteAllBytes(output, font);
        return true;
    }

    /// <summary>Decodes the fonts of <paramref name="gameFolder"/> and switches the window fonts to them (call on the UI
    /// thread; the files are small). False when they are missing; the fallback fonts stay.</summary>
    public static bool Apply(string gameFolder)
    {
        if (registered) return true;
        if (Application.Current is not { } app) return false;
        // added to the font manager first: a collection gets the platform font loader when it is added
        var collection = new GameFontCollection(CollectionKey);
        FontManager.Current.AddFontCollection(collection);
        registered = true;
        int loaded = 0;
        foreach (string name in new[] { "Arta.mxf", "Arta (Italic).mxf", "Stoclet ITC TT (Bold).mxf" })
        {
            byte[]? font = Decode(Path.Combine(gameFolder, "Fonts", name));
            bool added = font is not null && collection.Add(new MemoryStream(font));
            if (added) loaded++;
            if (Debug) Console.Error.WriteLine($"fonts: {name}: {(font is null ? "missing or unreadable" : added ? "added" : "refused")}");
        }
        if (loaded < 3) return false;
        app.Resources["BodyFont"] = new FontFamily(CollectionKey + "#Arta");
        app.Resources["TitleFont"] = new FontFamily(CollectionKey + "#StocletITC TT");
        if (Debug)
            foreach (FontFamily family in collection) Console.Error.WriteLine("fonts: family " + family.Name);
        return true;
    }

    public static byte[]? Decode(string path)
    {
        byte[] bytes;
        try { bytes = File.ReadAllBytes(path); } catch (Exception) { return null; }
        if (bytes.Length < 10 || bytes[0] != 'M' || bytes[1] != 'X' || bytes[2] != 'F' || bytes[3] != 'N') return null;
        long count = ((long)bytes[4] << 24) | ((long)bytes[5] << 16) | ((long)bytes[6] << 8) | bytes[7];
        byte key = bytes[8];
        byte[] font = bytes[9..];
        for (long i = 0; i < font.Length && i < count; i++) font[i] ^= key;
        // the dialog fonts are PostScript Type 1 (a PFB starts with segment marker 0x80 0x01): converted to OpenType
        return font.Length > 2 && font[0] == 0x80 && font[1] == 0x01 ? Type1Font.ToOpenType(font) : font;
    }

    sealed class GameFontCollection(Uri key) : FontCollectionBase
    {
        public override Uri Key { get; } = key;
        public bool Add(Stream font) => TryAddGlyphTypeface(font, out _);
    }
}
