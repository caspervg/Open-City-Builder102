using System.Buffers.Binary;
using System.Text;
using System.Text.RegularExpressions;

namespace OpenCityBuilder.Launcher;

/// <summary>
/// Converts a PostScript Type 1 font (PFB) into an OpenType font with CFF outlines, in memory: the game's dialog fonts are
/// Type 1, which the window's text engine cannot read. Follows Adobe's "Adobe Type 1 Font Format" (eexec and charstring
/// encryption, the charstring operators, flex and hint replacement through OtherSubrs 0-3, seac) and "The Type 2 Charstring
/// Format" / "The Compact Font Format Specification" for the output. Hints are dropped; outlines, advance widths, names and the
/// font's bounding box (the line metrics FreeType gives a Type 1 font) are kept.
/// </summary>
public static class Type1Font
{
    sealed class Glyph
    {
        public required string Name;
        public int Width;
        public readonly List<(char Op, double[] P)> Path = [];   // 'M' x y, 'L' x y, 'C' x1 y1 x2 y2 x3 y3 (absolute)
    }

    /// <summary>The OpenType font, or null when <paramref name="pfb"/> is not a Type 1 font this reads.</summary>
    public static byte[]? ToOpenType(byte[] pfb)
    {
        try { return Convert(pfb); }
        catch (Exception e) when (e is FormatException or IndexOutOfRangeException or ArgumentException or InvalidOperationException) { return null; }
    }

    static byte[]? Convert(byte[] pfb)
    {
        // ---- segments: 0x80 type length(LE32) data ... (type 1 ASCII, 2 binary, 3 end)
        var clear = new StringBuilder();
        var binary = new MemoryStream();
        int at = 0;
        if (pfb.Length < 6 || pfb[0] != 0x80) return null;
        while (at + 2 <= pfb.Length && pfb[at] == 0x80 && pfb[at + 1] != 3)
        {
            int type = pfb[at + 1];
            int length = BinaryPrimitives.ReadInt32LittleEndian(pfb.AsSpan(at + 2, 4));
            at += 6;
            if (length < 0 || at + length > pfb.Length) return null;
            if (type == 1 && binary.Length == 0) clear.Append(Encoding.Latin1.GetString(pfb, at, length));
            else if (type == 2) binary.Write(pfb, at, length);
            at += length;
        }
        string header = clear.ToString();
        byte[] priv = Decrypt(binary.ToArray(), 55665, 4);

        string fontName = Match(header, @"/FontName\s*/(\S+)") ?? "Type1";
        string familyName = Match(header, @"/FamilyName\s*\((.*?)\)\s*readonly def") ?? fontName;
        string fullName = Match(header, @"/FullName\s*\((.*?)\)\s*readonly def") ?? fontName;
        string weight = Match(header, @"/Weight\s*\((.*?)\)\s*readonly def") ?? "Regular";
        double italicAngle = double.Parse(Match(header, @"/ItalicAngle\s*(-?[\d.]+)") ?? "0", System.Globalization.CultureInfo.InvariantCulture);
        double[] matrix = Numbers(Match(header, @"/FontMatrix\s*[\[{]([^\]}]*)[\]}]") ?? "0.001 0 0 0.001 0 0");
        double[] bbox = Numbers(Match(header, @"/FontBBox\s*[\[{]([^\]}]*)[\]}]") ?? "0 0 1000 1000");
        int unitsPerEm = matrix[0] > 0 ? (int)Math.Round(1 / matrix[0]) : 1000;

        // ---- private dict: lenIV, Subrs, CharStrings (binary charstrings follow "RD " / "-| ")
        int lenIV = int.TryParse(MatchBytes(priv, @"/lenIV\s+(\d+)"), out int l) ? l : 4;
        var subrs = new Dictionary<int, byte[]>();
        var charStrings = new Dictionary<string, byte[]>();
        int subrsAt = IndexOf(priv, "/Subrs");
        int charsAt = IndexOf(priv, "/CharStrings");
        if (charsAt < 0) return null;
        if (subrsAt >= 0)
        {
            int p = subrsAt;
            while (true)
            {
                int dup = IndexOf(priv, "dup ", p);
                if (dup < 0 || dup > charsAt) break;
                p = dup + 4;
                int index = ReadInt(priv, ref p), length = ReadInt(priv, ref p);
                SkipToken(priv, ref p);
                p++;   // the single space after RD
                subrs[index] = Decrypt(priv.AsSpan(p, length).ToArray(), 4330, lenIV);
                p += length;
            }
        }
        {
            int p = IndexOf(priv, "begin", charsAt);
            if (p < 0) return null;
            p += 5;
            while (true)
            {
                while (p < priv.Length && priv[p] != '/' && !StartsWith(priv, p, "end")) p++;
                if (p >= priv.Length || priv[p] != '/') break;
                int nameStart = ++p;
                while (p < priv.Length && priv[p] > ' ') p++;
                string name = Encoding.Latin1.GetString(priv, nameStart, p - nameStart);
                int length = ReadInt(priv, ref p);
                SkipToken(priv, ref p);
                p++;
                charStrings[name] = Decrypt(priv.AsSpan(p, length).ToArray(), 4330, lenIV);
                p += length;
            }
        }
        if (!charStrings.ContainsKey(".notdef")) return null;

        // ---- outlines
        var glyphs = new List<Glyph>();
        foreach (string name in charStrings.Keys.OrderBy(n => n == ".notdef" ? 0 : 1).ThenBy(n => n, StringComparer.Ordinal))
        {
            var glyph = new Glyph { Name = name };
            new Interpreter(charStrings, subrs).Run(charStrings[name], glyph, 0, 0, top: true);
            glyphs.Add(glyph);
        }

        // ---- Unicode mapping through the glyph names
        var cmap = new SortedDictionary<int, int>();
        for (int g = 0; g < glyphs.Count; g++)
            if (GlyphNames.Unicode(glyphs[g].Name) is int u && !cmap.ContainsKey(u)) cmap[u] = g;
        if (cmap.Count == 0) return null;

        return OpenTypeWriter.Write(new FontInfo(fontName, familyName, fullName, weight, italicAngle, unitsPerEm, bbox), glyphs, cmap);
    }

    // ---- the Type 1 charstring interpreter (Type 1 spec chapter 6, flex chapter 8.3)

    sealed class Interpreter(Dictionary<string, byte[]> charStrings, Dictionary<int, byte[]> subrs)
    {
        readonly List<double> stack = [];
        readonly Stack<double> psStack = new();
        double x, y, sbx;
        bool flex;
        readonly List<(double X, double Y)> flexPoints = [];
        bool open;
        int depth;

        public void Run(byte[] cs, Glyph g, double dx, double dy, bool top)
        {
            if (++depth > 20) throw new InvalidOperationException("charstring recursion");
            int i = 0;
            while (i < cs.Length)
            {
                int b = cs[i++];
                if (b >= 32)
                {
                    if (b <= 246) stack.Add(b - 139);
                    else if (b <= 250) stack.Add((b - 247) * 256 + cs[i++] + 108);
                    else if (b <= 254) stack.Add(-(b - 251) * 256 - cs[i++] - 108);
                    else { stack.Add(BinaryPrimitives.ReadInt32BigEndian(cs.AsSpan(i, 4))); i += 4; }
                    continue;
                }
                if (b == 12) b = 100 + cs[i++];
                switch (b)
                {
                    case 13:   // hsbw: sbx wx
                        sbx = stack[0]; x = sbx + dx; y = dy; if (top) g.Width = (int)Math.Round(stack[1]); break;
                    case 107:  // sbw: sbx sby wx wy
                        sbx = stack[0]; x = sbx + dx; y = stack[1] + dy; if (top) g.Width = (int)Math.Round(stack[2]); break;
                    case 21: RMove(g, stack[0], stack[1]); break;
                    case 22: RMove(g, stack[0], 0); break;
                    case 4: RMove(g, 0, stack[0]); break;
                    case 5: Line(g, stack[0], stack[1]); break;
                    case 6: Line(g, stack[0], 0); break;
                    case 7: Line(g, 0, stack[0]); break;
                    case 8: Curve(g, stack[0], stack[1], stack[2], stack[3], stack[4], stack[5]); break;
                    case 30: Curve(g, 0, stack[0], stack[1], stack[2], stack[3], 0); break;   // vhcurveto
                    case 31: Curve(g, stack[0], 0, stack[1], stack[2], 0, stack[3]); break;   // hvcurveto
                    case 9: open = false; break;   // closepath (an outline closes itself)
                    case 14: stack.Clear(); depth--; return;   // endchar
                    case 1: case 3: case 101: case 102: break;   // hstem vstem dotsection vstem3 hstem3: hints
                    case 106:  // seac: asb adx ady bchar achar
                    {
                        double asb = stack[0], adx = stack[1], ady = stack[2];
                        string? baseName = GlyphNames.StandardEncoding((int)stack[3]), accentName = GlyphNames.StandardEncoding((int)stack[4]);
                        stack.Clear();
                        if (baseName is not null && charStrings.TryGetValue(baseName, out byte[]? baseCs))
                            new Interpreter(charStrings, subrs).Run(baseCs, g, 0, 0, top: false);
                        if (accentName is not null && charStrings.TryGetValue(accentName, out byte[]? accentCs))
                            new Interpreter(charStrings, subrs).Run(accentCs, g, sbx - asb + adx, ady, top: false);
                        depth--;
                        return;
                    }
                    case 112:  // div
                    {
                        double d = stack[^1], n = stack[^2];
                        stack.RemoveRange(stack.Count - 2, 2);
                        stack.Add(n / d);
                        continue;
                    }
                    case 10:   // callsubr: the arguments stay on the stack for the subroutine
                    {
                        int n = (int)stack[^1];
                        stack.RemoveAt(stack.Count - 1);
                        if (subrs.TryGetValue(n, out byte[]? sub)) Run(sub, g, dx, dy, top);
                        continue;
                    }
                    case 11: depth--; return;   // return
                    case 116:  // callothersubr: args... n othersubr#
                    {
                        int other = (int)stack[^1], n = (int)stack[^2];
                        stack.RemoveRange(stack.Count - 2, 2);
                        var args = stack.GetRange(stack.Count - n, n);
                        stack.RemoveRange(stack.Count - n, n);
                        switch (other)
                        {
                            case 1: flex = true; flexPoints.Clear(); break;
                            case 2: flexPoints.Add((x, y)); break;
                            case 0:   // end of flex (Type 1 spec 8.3): the reference point, then two curves of three points each
                            {
                                flex = false;
                                var p = flexPoints;
                                (double ex, double ey) = p.Count >= 7 ? p[6] : (x, y);
                                if (p.Count >= 7)
                                {
                                    CurveAbs(g, p[1].X, p[1].Y, p[2].X, p[2].Y, p[3].X, p[3].Y);
                                    CurveAbs(g, p[4].X, p[4].Y, p[5].X, p[5].Y, p[6].X, p[6].Y);
                                }
                                // Subr 0 pops the end point and sets it: given here in the glyph's own (offset) coordinates
                                psStack.Clear();
                                psStack.Push(ey);
                                psStack.Push(ex);
                                break;
                            }
                            // 3 (hint replacement) and the rest give their arguments back: pop then yields the hint subroutine
                            default: psStack.Clear(); for (int a = args.Count - 1; a >= 0; a--) psStack.Push(args[a]); break;
                        }
                        if (other == 1 || other == 2) psStack.Clear();
                        continue;
                    }
                    case 117:  // pop
                        stack.Add(psStack.Count > 0 ? psStack.Pop() : 0);
                        continue;
                    case 133:  // setcurrentpoint (after flex: the end point pop gave, already in this glyph's coordinates)
                        x = stack[0]; y = stack[1];
                        break;
                    case 0: case 2: case 15: case 16: case 17: case 18: case 19: case 20: case 23: case 24: case 25: case 26: case 27:
                    case 28: case 29: break;
                    default: break;
                }
                stack.Clear();
            }
            depth--;
        }

        void RMove(Glyph g, double ddx, double ddy)
        {
            x += ddx; y += ddy;
            if (flex) return;   // flex collects its points through othersubr 2
            g.Path.Add(('M', [x, y]));
            open = true;
        }

        void Line(Glyph g, double ddx, double ddy)
        {
            if (!open) { g.Path.Add(('M', [x, y])); open = true; }
            x += ddx; y += ddy;
            g.Path.Add(('L', [x, y]));
        }

        void Curve(Glyph g, double a, double b, double c, double d, double e, double f)
        {
            if (!open) { g.Path.Add(('M', [x, y])); open = true; }
            double x1 = x + a, y1 = y + b, x2 = x1 + c, y2 = y1 + d;
            x = x2 + e; y = y2 + f;
            g.Path.Add(('C', [x1, y1, x2, y2, x, y]));
        }

        void CurveAbs(Glyph g, double x1, double y1, double x2, double y2, double x3, double y3)
        {
            if (!open) { g.Path.Add(('M', [x, y])); open = true; }
            g.Path.Add(('C', [x1, y1, x2, y2, x3, y3]));
            x = x3; y = y3;
        }
    }

    // ---- helpers

    static byte[] Decrypt(byte[] data, int r, int skip)
    {
        const int c1 = 52845, c2 = 22719;
        var plain = new byte[data.Length];
        for (int i = 0; i < data.Length; i++)
        {
            byte c = data[i];
            plain[i] = (byte)(c ^ (r >> 8));
            r = ((c + r) * c1 + c2) & 0xffff;
        }
        return skip >= plain.Length ? [] : plain[skip..];
    }

    static string? Match(string text, string pattern) => Regex.Match(text, pattern, RegexOptions.Singleline) is { Success: true } m ? m.Groups[1].Value : null;
    static string? MatchBytes(byte[] data, string pattern) => Match(Encoding.Latin1.GetString(data, 0, Math.Min(data.Length, 4096)), pattern);

    static double[] Numbers(string text) =>
        text.Split((char[])[' ', '\t', '\r', '\n'], StringSplitOptions.RemoveEmptyEntries)
            .Select(s => double.Parse(s, System.Globalization.CultureInfo.InvariantCulture)).ToArray();

    static int IndexOf(byte[] data, string token, int from = 0)
    {
        byte[] t = Encoding.Latin1.GetBytes(token);
        return data.AsSpan(from).IndexOf(t) is int i and >= 0 ? i + from : -1;
    }

    static bool StartsWith(byte[] data, int at, string token) => data.AsSpan(at).StartsWith(Encoding.Latin1.GetBytes(token));

    static int ReadInt(byte[] data, ref int p)
    {
        while (p < data.Length && data[p] <= ' ') p++;
        int start = p;
        while (p < data.Length && (data[p] is (byte)'-' || (data[p] >= '0' && data[p] <= '9'))) p++;
        return int.Parse(Encoding.Latin1.GetString(data, start, p - start), System.Globalization.CultureInfo.InvariantCulture);
    }

    static void SkipToken(byte[] data, ref int p)
    {
        while (p < data.Length && data[p] <= ' ') p++;
        while (p < data.Length && data[p] > ' ') p++;
    }

    internal sealed record FontInfo(string FontName, string FamilyName, string FullName, string Weight, double ItalicAngle, int UnitsPerEm, double[] BBox);

    // ---- the OpenType (CFF) writer

    static class OpenTypeWriter
    {
        public static byte[] Write(FontInfo info, List<Glyph> glyphs, SortedDictionary<int, int> cmap)
        {
            var charStrings = glyphs.Select(Type2).ToList();
            int xMin = (int)Math.Floor(info.BBox[0]), yMin = (int)Math.Floor(info.BBox[1]);
            int xMax = (int)Math.Ceiling(info.BBox[2]), yMax = (int)Math.Ceiling(info.BBox[3]);
            int advanceMax = glyphs.Max(g => g.Width);
            bool bold = info.Weight.Contains("Bold", StringComparison.OrdinalIgnoreCase) || info.FontName.Contains("Bold", StringComparison.OrdinalIgnoreCase);
            bool italic = info.ItalicAngle != 0 || info.FontName.Contains("Italic", StringComparison.OrdinalIgnoreCase);
            string subfamily = bold && italic ? "Bold Italic" : bold ? "Bold" : italic ? "Italic" : "Regular";

            var tables = new SortedDictionary<string, byte[]>(StringComparer.Ordinal)
            {
                ["CFF "] = Cff(info, glyphs, charStrings),
                ["OS/2"] = Os2(info, cmap, bold, italic, yMax, yMin, advanceMax),
                ["cmap"] = Cmap(cmap),
                ["head"] = Head(info, xMin, yMin, xMax, yMax, bold, italic),
                ["hhea"] = Hhea(yMax, yMin, advanceMax, glyphs.Count),
                ["hmtx"] = Hmtx(glyphs),
                ["maxp"] = Maxp(glyphs.Count),
                ["name"] = Name(info, subfamily),
                ["post"] = Post(info),
            };
            return Sfnt(tables);
        }

        static byte[] Type2(Glyph g)
        {
            var o = new List<byte>();
            Num(o, g.Width);   // nominalWidthX 0: the width is the first operand
            double cx = 0, cy = 0;
            foreach ((char op, double[] p) in g.Path)
            {
                if (op == 'M')
                {
                    Num(o, p[0] - cx); Num(o, p[1] - cy); o.Add(21);
                    cx = p[0]; cy = p[1];
                }
                else if (op == 'L') { Num(o, p[0] - cx); Num(o, p[1] - cy); o.Add(5); cx = p[0]; cy = p[1]; }
                else
                {
                    Num(o, p[0] - cx); Num(o, p[1] - cy); Num(o, p[2] - p[0]); Num(o, p[3] - p[1]); Num(o, p[4] - p[2]); Num(o, p[5] - p[3]);
                    o.Add(8);
                    cx = p[4]; cy = p[5];
                }
            }
            o.Add(14);
            return o.ToArray();
        }

        // a Type 2 number: integers in the compact forms, anything else as 16.16 fixed
        static void Num(List<byte> o, double v)
        {
            double r = Math.Round(v);
            if (Math.Abs(v - r) > 0.0005)
            {
                int f = (int)Math.Round(v * 65536);
                o.Add(255); o.Add((byte)(f >> 24)); o.Add((byte)(f >> 16)); o.Add((byte)(f >> 8)); o.Add((byte)f);
                return;
            }
            int i = (int)r;
            if (i >= -107 && i <= 107) o.Add((byte)(i + 139));
            else if (i >= 108 && i <= 1131) { i -= 108; o.Add((byte)((i >> 8) + 247)); o.Add((byte)i); }
            else if (i >= -1131 && i <= -108) { i = -i - 108; o.Add((byte)((i >> 8) + 251)); o.Add((byte)i); }
            else { o.Add(28); o.Add((byte)(i >> 8)); o.Add((byte)i); }
        }

        static byte[] Cff(FontInfo info, List<Glyph> glyphs, List<byte[]> charStrings)
        {
            // strings beyond the 391 standard ones: the glyph names (all custom: SID 391+), then the font's own strings
            var strings = new List<string>();
            int Sid(string s) { int i = GlyphNames.StandardStringIndex(s); if (i >= 0) return i; int j = strings.IndexOf(s); if (j < 0) { strings.Add(s); j = strings.Count - 1; } return 391 + j; }
            int fullSid = Sid(info.FullName), familySid = Sid(info.FamilyName), weightSid = Sid(info.Weight);
            var charset = new List<byte> { 0 };
            foreach (Glyph g in glyphs.Skip(1)) { int s = Sid(g.Name); charset.Add((byte)(s >> 8)); charset.Add((byte)s); }

            byte[] header = [1, 0, 4, 4];
            byte[] nameIndex = Index([Encoding.ASCII.GetBytes(info.FontName)]);
            byte[] stringIndex = Index(strings.Select(s => Encoding.Latin1.GetBytes(s)).ToList());
            byte[] globalSubrs = Index([]);
            byte[] charStringsIndex = Index(charStrings);
            byte[] privateDict = DictBytes([(0, 20)], [(0, 21)]);   // defaultWidthX 0, nominalWidthX 0

            // the top dict's offsets depend on its own size: written with 5-byte offsets so its size is fixed
            byte[] Top(int charsetAt, int charStringsAt, int privateAt) =>
                Concat(DictOp([fullSid], 2), DictOp([familySid], 3), DictOp([weightSid], 4),
                       DictOpReal(info.BBox, 5), DictOp32(charsetAt, 15), DictOp32(charStringsAt, 17),
                       DictOp([privateDict.Length]).Concat(Int32Operand(privateAt)).Concat(new byte[] { 18 }).ToArray());
            int topSize = Index([Top(0, 0, 0)]).Length;
            int charsetAt = header.Length + nameIndex.Length + topSize + stringIndex.Length + globalSubrs.Length;
            int charStringsAt = charsetAt + charset.Count;
            int privateAt = charStringsAt + charStringsIndex.Length;
            byte[] topIndex = Index([Top(charsetAt, charStringsAt, privateAt)]);
            return Concat(header, nameIndex, topIndex, stringIndex, globalSubrs, charset.ToArray(), charStringsIndex, privateDict);
        }

        static byte[] DictBytes(params (int Value, int Op)[][] entries) =>
            Concat(entries.SelectMany(e => e).Select(e => DictOp([e.Value], e.Op)).ToArray());

        static byte[] DictOp(int[] values, int op = -1)
        {
            var o = new List<byte>();
            foreach (int v in values) o.AddRange(Int32Operand(v));
            if (op >= 0) { if (op >= 1200) { o.Add(12); o.Add((byte)(op - 1200)); } else o.Add((byte)op); }
            return o.ToArray();
        }

        static byte[] DictOp32(int value, int op) => [.. Int32Operand(value), (byte)op];

        static byte[] Int32Operand(int v) => [29, (byte)(v >> 24), (byte)(v >> 16), (byte)(v >> 8), (byte)v];

        static byte[] DictOpReal(double[] values, int op)
        {
            var o = new List<byte>();
            foreach (double v in values)
            {
                double r = Math.Round(v);
                if (Math.Abs(v - r) < 0.0005) { o.AddRange(Int32Operand((int)r)); continue; }
                string s = v.ToString("0.#####", System.Globalization.CultureInfo.InvariantCulture);
                var nibbles = new List<int>();
                foreach (char c in s) nibbles.Add(c == '.' ? 0xa : c == '-' ? 0xe : c - '0');
                nibbles.Add(0xf);
                if (nibbles.Count % 2 == 1) nibbles.Add(0xf);
                o.Add(30);
                for (int i = 0; i < nibbles.Count; i += 2) o.Add((byte)((nibbles[i] << 4) | nibbles[i + 1]));
            }
            o.Add((byte)op);
            return o.ToArray();
        }

        static byte[] Index(List<byte[]> items)
        {
            var o = new List<byte> { (byte)(items.Count >> 8), (byte)items.Count };
            if (items.Count == 0) return o.ToArray();
            o.Add(4);   // 4-byte offsets
            int offset = 1;
            foreach (byte[] item in items) { o.AddRange(BE32(offset)); offset += item.Length; }
            o.AddRange(BE32(offset));
            foreach (byte[] item in items) o.AddRange(item);
            return o.ToArray();
        }

        static byte[] Os2(FontInfo info, SortedDictionary<int, int> cmap, bool bold, bool italic, int ascender, int descender, int advanceMax)
        {
            var o = new List<byte>();
            o.AddRange(BE16(4));                                  // version
            o.AddRange(BE16(advanceMax / 2));                     // xAvgCharWidth (approximate)
            o.AddRange(BE16(bold ? 700 : 400));                   // usWeightClass
            o.AddRange(BE16(5));                                  // usWidthClass
            o.AddRange(BE16(0));                                  // fsType: installable
            foreach (int v in new[] { 650, 600, 0, 75, 650, 600, 0, 350, 50, 250 }) o.AddRange(BE16(v * info.UnitsPerEm / 1000));   // sub/superscript, strikeout
            o.AddRange(BE16(0));                                  // sFamilyClass
            o.AddRange(new byte[10]);                             // panose
            o.AddRange(BE32(1)); o.AddRange(BE32(0)); o.AddRange(BE32(0)); o.AddRange(BE32(0));   // ulUnicodeRange: Basic Latin
            o.AddRange("OCB "u8.ToArray());                       // achVendID
            o.AddRange(BE16((italic ? 1 : 0) | (bold ? 0x20 : 0) | (!bold && !italic ? 0x40 : 0) | 0x80));   // fsSelection (USE_TYPO_METRICS)
            o.AddRange(BE16(Math.Min(cmap.Keys.First(), 0xffff)));
            o.AddRange(BE16(Math.Min(cmap.Keys.Last(), 0xffff)));
            o.AddRange(BE16(ascender)); o.AddRange(BE16(descender)); o.AddRange(BE16(0));   // typo ascender, descender, line gap
            o.AddRange(BE16(Math.Max(ascender, 0))); o.AddRange(BE16(Math.Max(-descender, 0)));   // win ascent, descent
            o.AddRange(BE32(1)); o.AddRange(BE32(0));             // code page ranges: Latin 1
            o.AddRange(BE16(ascender / 2)); o.AddRange(BE16(ascender * 7 / 10));   // sxHeight, sCapHeight (approximate)
            o.AddRange(BE16(0)); o.AddRange(BE16(32)); o.AddRange(BE16(1));        // default char, break char, max context
            return o.ToArray();
        }

        static byte[] Cmap(SortedDictionary<int, int> cmap)
        {
            // format 4 for the BMP: one segment per code point (a few hundred), then the 0xffff terminator
            var codes = cmap.Keys.Where(c => c < 0xffff).ToList();
            int segCount = codes.Count + 1;
            var sub = new List<byte>();
            sub.AddRange(BE16(4)); sub.AddRange(BE16(0)); sub.AddRange(BE16(0));
            int searchRange = 2 * (1 << (int)Math.Floor(Math.Log2(segCount)));
            sub.AddRange(BE16(segCount * 2)); sub.AddRange(BE16(searchRange));
            sub.AddRange(BE16((int)Math.Log2(searchRange / 2))); sub.AddRange(BE16(segCount * 2 - searchRange));
            foreach (int c in codes) sub.AddRange(BE16(c));
            sub.AddRange(BE16(0xffff));
            sub.AddRange(BE16(0));
            foreach (int c in codes) sub.AddRange(BE16(c));
            sub.AddRange(BE16(0xffff));
            foreach (int c in codes) sub.AddRange(BE16((cmap[c] - c) & 0xffff));
            sub.AddRange(BE16(1));
            foreach (int _ in codes) sub.AddRange(BE16(0));
            sub.AddRange(BE16(0));
            byte[] body = sub.ToArray();
            BinaryPrimitives.WriteUInt16BigEndian(body.AsSpan(2), (ushort)body.Length);
            var o = new List<byte>();
            o.AddRange(BE16(0)); o.AddRange(BE16(2));
            o.AddRange(BE16(0)); o.AddRange(BE16(3)); o.AddRange(BE32(20));   // Unicode BMP
            o.AddRange(BE16(3)); o.AddRange(BE16(1)); o.AddRange(BE32(20));   // Windows Unicode BMP
            o.AddRange(body);
            return o.ToArray();
        }

        static byte[] Head(FontInfo info, int xMin, int yMin, int xMax, int yMax, bool bold, bool italic)
        {
            var o = new List<byte>();
            o.AddRange(BE32(0x00010000)); o.AddRange(BE32(0x00010000));   // version, fontRevision
            o.AddRange(BE32(0));                                           // checkSumAdjustment (filled in last)
            o.AddRange(BE32(0x5F0F3CF5));
            o.AddRange(BE16(0x000B));                                      // flags: baseline at 0, integer ppem
            o.AddRange(BE16(info.UnitsPerEm));
            o.AddRange(new byte[16]);                                      // created, modified
            o.AddRange(BE16(xMin)); o.AddRange(BE16(yMin)); o.AddRange(BE16(xMax)); o.AddRange(BE16(yMax));
            o.AddRange(BE16((bold ? 1 : 0) | (italic ? 2 : 0)));
            o.AddRange(BE16(8)); o.AddRange(BE16(2)); o.AddRange(BE16(0)); o.AddRange(BE16(0));
            return o.ToArray();
        }

        static byte[] Hhea(int ascender, int descender, int advanceMax, int count)
        {
            var o = new List<byte>();
            o.AddRange(BE32(0x00010000));
            o.AddRange(BE16(ascender)); o.AddRange(BE16(descender)); o.AddRange(BE16(0));
            o.AddRange(BE16(advanceMax));
            o.AddRange(new byte[6]);                                       // min left / right side bearing, xMaxExtent
            o.AddRange(BE16(1)); o.AddRange(BE16(0)); o.AddRange(BE16(0)); // caret
            o.AddRange(new byte[8]);
            o.AddRange(BE16(0));                                           // metricDataFormat
            o.AddRange(BE16(count));
            return o.ToArray();
        }

        static byte[] Hmtx(List<Glyph> glyphs)
        {
            var o = new List<byte>();
            foreach (Glyph g in glyphs)
            {
                double minX = g.Path.Count == 0 ? 0 : g.Path.SelectMany(p => p.P.Where((_, i) => i % 2 == 0)).Min();
                o.AddRange(BE16(g.Width)); o.AddRange(BE16((int)Math.Floor(minX)));
            }
            return o.ToArray();
        }

        static byte[] Maxp(int count) => [.. BE32(0x00005000), .. BE16(count)];

        static byte[] Name(FontInfo info, string subfamily)
        {
            var records = new List<(int Id, string Text)>
            {
                (1, info.FamilyName), (2, subfamily), (3, info.FontName), (4, info.FullName), (5, "Version 1.0"), (6, info.FontName),
            };
            var strings = new List<byte>();
            var o = new List<byte>();
            o.AddRange(BE16(0)); o.AddRange(BE16(records.Count)); o.AddRange(BE16(6 + 12 * records.Count));
            foreach ((int id, string text) in records)
            {
                byte[] utf16 = Encoding.BigEndianUnicode.GetBytes(text);
                o.AddRange(BE16(3)); o.AddRange(BE16(1)); o.AddRange(BE16(0x409)); o.AddRange(BE16(id));
                o.AddRange(BE16(utf16.Length)); o.AddRange(BE16(strings.Count));
                strings.AddRange(utf16);
            }
            o.AddRange(strings);
            return o.ToArray();
        }

        static byte[] Post(FontInfo info)
        {
            var o = new List<byte>();
            o.AddRange(BE32(0x00030000));
            o.AddRange(BE32((int)Math.Round(info.ItalicAngle * 65536)));
            o.AddRange(BE16(-100)); o.AddRange(BE16(50));
            o.AddRange(new byte[20]);
            return o.ToArray();
        }

        static byte[] Sfnt(SortedDictionary<string, byte[]> tables)
        {
            int n = tables.Count;
            int searchRange = 16 * (1 << (int)Math.Floor(Math.Log2(n)));
            var o = new List<byte>();
            o.AddRange("OTTO"u8.ToArray());
            o.AddRange(BE16(n)); o.AddRange(BE16(searchRange)); o.AddRange(BE16((int)Math.Log2(searchRange / 16))); o.AddRange(BE16(n * 16 - searchRange));
            int offset = 12 + 16 * n;
            var body = new List<byte>();
            int headAt = 0;
            foreach ((string tag, byte[] data) in tables)
            {
                if (tag == "head") headAt = offset;
                o.AddRange(Encoding.ASCII.GetBytes(tag)); o.AddRange(BE32((int)Checksum(data))); o.AddRange(BE32(offset)); o.AddRange(BE32(data.Length));
                body.AddRange(data);
                while (body.Count % 4 != 0) body.Add(0);
                offset = 12 + 16 * n + body.Count;
            }
            o.AddRange(body);
            byte[] font = o.ToArray();
            uint adjust = 0xB1B0AFBA - Checksum(font);
            BinaryPrimitives.WriteUInt32BigEndian(font.AsSpan(headAt + 8), adjust);
            return font;
        }

        static uint Checksum(byte[] data)
        {
            uint sum = 0;
            for (int i = 0; i < data.Length; i += 4)
            {
                uint v = 0;
                for (int j = 0; j < 4; j++) v = (v << 8) | (i + j < data.Length ? data[i + j] : 0u);
                sum += v;
            }
            return sum;
        }

        static byte[] BE16(int v) => [(byte)(v >> 8), (byte)v];
        static byte[] BE32(int v) => [(byte)(v >> 24), (byte)(v >> 16), (byte)(v >> 8), (byte)v];
        static byte[] Concat(params byte[][] parts) => parts.SelectMany(p => p).ToArray();
    }
}
