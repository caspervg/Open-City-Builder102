using System.Globalization;

namespace OpenCityBuilder.Launcher;

/// <summary>Glyph names for the Type 1 converter: Adobe StandardEncoding (seac's character codes) and the Adobe Glyph List
/// names of the Latin-1 and Windows-1252 sets with their Unicode values, plus the uniXXXX / uXXXX[XX] forms.</summary>
public static class GlyphNames
{
    // Adobe StandardEncoding, codes 32..255 (null = not encoded)
    static readonly string?[] Standard = BuildStandard();

    static string?[] BuildStandard()
    {
        var t = new string?[256];
        string[] ascii =
        [
            "space", "exclam", "quotedbl", "numbersign", "dollar", "percent", "ampersand", "quoteright", "parenleft", "parenright",
            "asterisk", "plus", "comma", "hyphen", "period", "slash", "zero", "one", "two", "three", "four", "five", "six", "seven",
            "eight", "nine", "colon", "semicolon", "less", "equal", "greater", "question", "at",
            "A", "B", "C", "D", "E", "F", "G", "H", "I", "J", "K", "L", "M", "N", "O", "P", "Q", "R", "S", "T", "U", "V", "W", "X", "Y", "Z",
            "bracketleft", "backslash", "bracketright", "asciicircum", "underscore", "quoteleft",
            "a", "b", "c", "d", "e", "f", "g", "h", "i", "j", "k", "l", "m", "n", "o", "p", "q", "r", "s", "t", "u", "v", "w", "x", "y", "z",
            "braceleft", "bar", "braceright", "asciitilde",
        ];
        for (int i = 0; i < ascii.Length; i++) t[32 + i] = ascii[i];
        (int Code, string Name)[] high =
        [
            (161, "exclamdown"), (162, "cent"), (163, "sterling"), (164, "fraction"), (165, "yen"), (166, "florin"), (167, "section"),
            (168, "currency"), (169, "quotesingle"), (170, "quotedblleft"), (171, "guillemotleft"), (172, "guilsinglleft"),
            (173, "guilsinglright"), (174, "fi"), (175, "fl"), (177, "endash"), (178, "dagger"), (179, "daggerdbl"),
            (180, "periodcentered"), (182, "paragraph"), (183, "bullet"), (184, "quotesinglbase"), (185, "quotedblbase"),
            (186, "quotedblright"), (187, "guillemotright"), (188, "ellipsis"), (189, "perthousand"), (191, "questiondown"),
            (193, "grave"), (194, "acute"), (195, "circumflex"), (196, "tilde"), (197, "macron"), (198, "breve"), (199, "dotaccent"),
            (200, "dieresis"), (202, "ring"), (203, "cedilla"), (205, "hungarumlaut"), (206, "ogonek"), (207, "caron"),
            (208, "emdash"), (225, "AE"), (227, "ordfeminine"), (232, "Lslash"), (233, "Oslash"), (234, "OE"), (235, "ordmasculine"),
            (241, "ae"), (245, "dotlessi"), (248, "lslash"), (249, "oslash"), (250, "oe"), (251, "germandbls"),
        ];
        foreach ((int code, string name) in high) t[code] = name;
        return t;
    }

    public static string? StandardEncoding(int code) => code is >= 0 and < 256 ? Standard[code] : null;

    /// <summary>The CFF standard string id of a name; -1 = stored as a custom string (always, here).</summary>
    public static int StandardStringIndex(string name) => -1;

    static readonly Dictionary<string, int> Agl = BuildAgl();

    static Dictionary<string, int> BuildAgl()
    {
        var map = new Dictionary<string, int>(StringComparer.Ordinal);
        for (int c = 32; c < 127; c++)
            if (Standard[c] is { } n) map[n] = c;
        map["quoteright"] = 0x2019; map["quoteleft"] = 0x2018; map["quotesingle"] = 0x27; map["grave"] = 0x60;
        (string Name, int Code)[] more =
        [
            ("exclamdown", 0xA1), ("cent", 0xA2), ("sterling", 0xA3), ("currency", 0xA4), ("yen", 0xA5), ("brokenbar", 0xA6),
            ("section", 0xA7), ("dieresis", 0xA8), ("copyright", 0xA9), ("ordfeminine", 0xAA), ("guillemotleft", 0xAB),
            ("logicalnot", 0xAC), ("hyphen", 0x2D), ("registered", 0xAE), ("macron", 0xAF), ("degree", 0xB0), ("plusminus", 0xB1),
            ("twosuperior", 0xB2), ("threesuperior", 0xB3), ("acute", 0xB4), ("mu", 0xB5), ("paragraph", 0xB6),
            ("periodcentered", 0xB7), ("cedilla", 0xB8), ("onesuperior", 0xB9), ("ordmasculine", 0xBA), ("guillemotright", 0xBB),
            ("onequarter", 0xBC), ("onehalf", 0xBD), ("threequarters", 0xBE), ("questiondown", 0xBF),
            ("Agrave", 0xC0), ("Aacute", 0xC1), ("Acircumflex", 0xC2), ("Atilde", 0xC3), ("Adieresis", 0xC4), ("Aring", 0xC5),
            ("AE", 0xC6), ("Ccedilla", 0xC7), ("Egrave", 0xC8), ("Eacute", 0xC9), ("Ecircumflex", 0xCA), ("Edieresis", 0xCB),
            ("Igrave", 0xCC), ("Iacute", 0xCD), ("Icircumflex", 0xCE), ("Idieresis", 0xCF), ("Eth", 0xD0), ("Ntilde", 0xD1),
            ("Ograve", 0xD2), ("Oacute", 0xD3), ("Ocircumflex", 0xD4), ("Otilde", 0xD5), ("Odieresis", 0xD6), ("multiply", 0xD7),
            ("Oslash", 0xD8), ("Ugrave", 0xD9), ("Uacute", 0xDA), ("Ucircumflex", 0xDB), ("Udieresis", 0xDC), ("Yacute", 0xDD),
            ("Thorn", 0xDE), ("germandbls", 0xDF),
            ("agrave", 0xE0), ("aacute", 0xE1), ("acircumflex", 0xE2), ("atilde", 0xE3), ("adieresis", 0xE4), ("aring", 0xE5),
            ("ae", 0xE6), ("ccedilla", 0xE7), ("egrave", 0xE8), ("eacute", 0xE9), ("ecircumflex", 0xEA), ("edieresis", 0xEB),
            ("igrave", 0xEC), ("iacute", 0xED), ("icircumflex", 0xEE), ("idieresis", 0xEF), ("eth", 0xF0), ("ntilde", 0xF1),
            ("ograve", 0xF2), ("oacute", 0xF3), ("ocircumflex", 0xF4), ("otilde", 0xF5), ("odieresis", 0xF6), ("divide", 0xF7),
            ("oslash", 0xF8), ("ugrave", 0xF9), ("uacute", 0xFA), ("ucircumflex", 0xFB), ("udieresis", 0xFC), ("yacute", 0xFD),
            ("thorn", 0xFE), ("ydieresis", 0xFF),
            // Windows-1252 0x80-0x9F and the rest of StandardEncoding
            ("Euro", 0x20AC), ("quotesinglbase", 0x201A), ("florin", 0x192), ("quotedblbase", 0x201E), ("ellipsis", 0x2026),
            ("dagger", 0x2020), ("daggerdbl", 0x2021), ("circumflex", 0x2C6), ("perthousand", 0x2030), ("Scaron", 0x160),
            ("guilsinglleft", 0x2039), ("OE", 0x152), ("Zcaron", 0x17D), ("quotedblleft", 0x201C), ("quotedblright", 0x201D),
            ("bullet", 0x2022), ("endash", 0x2013), ("emdash", 0x2014), ("tilde", 0x2DC), ("trademark", 0x2122), ("scaron", 0x161),
            ("guilsinglright", 0x203A), ("oe", 0x153), ("zcaron", 0x17E), ("Ydieresis", 0x178), ("fraction", 0x2044),
            ("fi", 0xFB01), ("fl", 0xFB02), ("breve", 0x2D8), ("dotaccent", 0x2D9), ("ring", 0x2DA), ("hungarumlaut", 0x2DD),
            ("ogonek", 0x2DB), ("caron", 0x2C7), ("Lslash", 0x141), ("lslash", 0x142), ("dotlessi", 0x131), ("minus", 0x2212),
            ("nbspace", 0xA0), ("sfthyphen", 0xAD), ("space", 0x20),
        ];
        foreach ((string name, int code) in more) map[name] = code;
        return map;
    }

    public static int? Unicode(string name)
    {
        if (Agl.TryGetValue(name, out int u)) return u;
        if (name.StartsWith("uni", StringComparison.Ordinal) && name.Length == 7 &&
            int.TryParse(name.AsSpan(3), NumberStyles.HexNumber, CultureInfo.InvariantCulture, out u)) return u;
        if (name.StartsWith('u') && name.Length is >= 5 and <= 7 &&
            int.TryParse(name.AsSpan(1), NumberStyles.HexNumber, CultureInfo.InvariantCulture, out u)) return u;
        return null;
    }
}
