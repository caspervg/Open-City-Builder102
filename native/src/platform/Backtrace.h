// backtrace() / backtrace_symbols_fd() where the C library has them (glibc, macOS); elsewhere (musl, Windows) stand-ins that
// report no frames, so the debug traces built on them print nothing instead of failing to compile.
#pragma once
#if __has_include(<execinfo.h>)
#include <execinfo.h>
#define OCB_HAVE_BACKTRACE 1
#else
inline int backtrace(void**, int) { return 0; }
inline void backtrace_symbols_fd(void* const*, int, int) {}
#endif
