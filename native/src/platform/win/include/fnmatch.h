// fnmatch for the Windows build (only on its include path): shell wildcard matching as POSIX fnmatch does it for the
// game's patterns: '*', '?', bracket expressions with ranges and '!' / '^' negation, '\' escapes; FNM_CASEFOLD compares
// without case. FNM_PATHNAME / FNM_PERIOD are accepted and not needed by the game's patterns (file names, no slashes).
#pragma once
#include <cctype>

#define FNM_NOMATCH 1
#define FNM_NOESCAPE 0x01
#define FNM_PATHNAME 0x02
#define FNM_PERIOD 0x04
#define FNM_CASEFOLD 0x10

inline int fnmatch(const char* pattern, const char* string, int flags) {
    auto fold = [flags](unsigned char c) { return (flags & FNM_CASEFOLD) ? std::tolower(c) : int(c); };
    const char* p = pattern;
    const char* s = string;
    const char* starP = nullptr;
    const char* starS = nullptr;
    while (*s) {
        if (*p == '*') { starP = ++p; starS = s; continue; }
        bool ok = false;
        const char* next = p + 1;
        if (*p == '?') ok = true;
        else if (*p == '[') {
            const char* q = p + 1;
            bool negate = *q == '!' || *q == '^';
            if (negate) ++q;
            bool hit = false;
            const int c = fold(static_cast<unsigned char>(*s));
            bool first = true;
            while (*q && (first || *q != ']')) {
                first = false;
                int lo = fold(static_cast<unsigned char>(*q)), hi = lo;
                if (q[1] == '-' && q[2] && q[2] != ']') { hi = fold(static_cast<unsigned char>(q[2])); q += 2; }
                if (c >= lo && c <= hi) hit = true;
                ++q;
            }
            if (*q == ']') { ok = hit != negate; next = q + 1; }
            else ok = *s == '[';   // no closing bracket: a literal '['
        } else {
            const char* lit = p;
            if (*p == '\\' && !(flags & FNM_NOESCAPE) && p[1]) { lit = p + 1; next = p + 2; }
            ok = *lit && fold(static_cast<unsigned char>(*lit)) == fold(static_cast<unsigned char>(*s));
        }
        if (ok) { p = next; ++s; continue; }
        if (!starP) return FNM_NOMATCH;
        p = starP;
        s = ++starS;
    }
    while (*p == '*') ++p;
    return *p ? FNM_NOMATCH : 0;
}
