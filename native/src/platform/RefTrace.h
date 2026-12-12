// Reference-count tracing for leak hunts. SC4_REFTRACE=Name[,Name...] names the classes whose AddRef / Release print one line
// each: "reftrace <class> <object> +1|-1 -> <count after> from <frame1> ... <frame10>". With SC4_NOASLR the frames
// symbolize against the binary at 0x555555554000 (scratch/s95/refbalance.py charges each reference to the function that asked
// for it). Off, the check is one cached flag per class.
#pragma once
#include <cstdio>
#include <cstdlib>
#include <cstring>
#if defined(__GLIBC__)
#include "platform/Backtrace.h"
#endif

namespace platform {

inline bool RefTraceOn(const char* className) {
    const char* list = std::getenv("SC4_REFTRACE");
    if (!list || !*list) return false;
    const std::size_t length = std::strlen(className);
    for (const char* p = list; (p = std::strstr(p, className)) != nullptr; p += length) {
        const bool startOk = p == list || p[-1] == ',';
        const bool endOk = p[length] == '\0' || p[length] == ',';
        if (startOk && endOk) return true;
    }
    return false;
}

inline void RefTracePrint(const char* className, const void* object, const char* op, unsigned long after) {
    void* frames[12] = {};
    int n = 0;
#if defined(__GLIBC__)
    n = backtrace(frames, 12);
#endif
    // frames 2..11: the caller of AddRef / Release and nine more (deep enough to see past resource-cache layers)
    std::fprintf(stderr, "reftrace %s %p %s -> %lu from", className, object, op, after);
    for (int i = 2; i < 12; ++i) std::fprintf(stderr, " %p", i < n ? frames[i] : nullptr);
    std::fprintf(stderr, "\n");
}

}  // namespace platform

// In AddRef / Release, before the count changes: OCB_REFTRACE("cMyClass", "+1", refCount_ + 1);
#define OCB_REFTRACE(className, op, after)                                                                        \
    do {                                                                                                          \
        static const bool ocbRefTraceOn = ::platform::RefTraceOn(className);                                    \
        if (ocbRefTraceOn) ::platform::RefTracePrint(className, this, op, static_cast<unsigned long>(after));    \
    } while (0)

// The same for a count only known after the change (a base class's AddRef / Release); OBJECT is `this` taken before a Release.
#define OCB_REFTRACE_AFTER(className, object, op, after)                                                          \
    do {                                                                                                          \
        static const bool ocbRefTraceOn = ::platform::RefTraceOn(className);                                    \
        if (ocbRefTraceOn) ::platform::RefTracePrint(className, object, op, static_cast<unsigned long>(after)); \
    } while (0)
