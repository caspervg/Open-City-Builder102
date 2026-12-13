// The macOS app's executable, built universal (arm64 + x86_64): starts the launcher built for the architecture this slice runs as,
// open-city-builder-arm64 or open-city-builder-x86_64 next to it. A .NET single-file launcher cannot be made universal itself (its
// bundle is found by an offset from the start of the file, which a universal file moves), so the app carries one of each.
// On an Intel Mac, and on Apple Silicon when the app is set to open using Rosetta, the x86_64 slice runs and starts the Intel
// launcher, which starts the game as Intel too.
#include <mach-o/dyld.h>
#include <limits.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

int main(int argc, char** argv) {
    (void)argc;
    char self[PATH_MAX], path[PATH_MAX];
    uint32_t size = sizeof self;
    if (_NSGetExecutablePath(self, &size) != 0 || !realpath(self, path)) { fprintf(stderr, "launcher-start: own path unknown\n"); return 1; }
    char* slash = strrchr(path, '/');
    if (!slash) return 1;
#if defined(__arm64__)
    const char* name = "open-city-builder-arm64";
#else
    const char* name = "open-city-builder-x86_64";
#endif
    if ((size_t)(slash + 1 - path) + strlen(name) + 1 > sizeof path) return 1;
    strcpy(slash + 1, name);
    argv[0] = path;
    execv(path, argv);
    perror(path);
    return 1;
}
