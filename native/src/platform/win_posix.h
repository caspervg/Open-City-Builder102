// The POSIX calls the game's sources make, for the Windows build (llvm-mingw: clang + libc++ for x86_64-w64-mingw32). The
// Windows build force-includes this header (-include platform/win_posix.h), so the sources keep their POSIX spelling; on
// every other target it is empty. Each shim does what the POSIX call does for the arguments the game passes.
#pragma once
#if defined(_WIN32)

#include <cstdlib>
#include <cstring>
#include <ctime>
#include <direct.h>
#include <io.h>
#include <string>
#include <sys/stat.h>
#include <sys/types.h>

// localtime_r / gmtime_r: the reentrant forms (MSVCRT's *_s take their arguments the other way round)
inline std::tm* localtime_r(const std::time_t* time, std::tm* out) { return localtime_s(out, time) == 0 ? out : nullptr; }
inline std::tm* gmtime_r(const std::time_t* time, std::tm* out) { return gmtime_s(out, time) == 0 ? out : nullptr; }

// setenv / unsetenv over _putenv_s (overwrite 0 keeps a value that is already set)
inline int setenv(const char* name, const char* value, int overwrite) {
    if (!overwrite && std::getenv(name)) return 0;
    return _putenv_s(name, value) == 0 ? 0 : -1;
}
inline int unsetenv(const char* name) { return _putenv_s(name, "") == 0 ? 0 : -1; }

// mkdir with a mode: Windows folders have no POSIX mode bits
inline int mkdir(const char* path, unsigned /*mode*/) { return _mkdir(path); }

#endif  // _WIN32
