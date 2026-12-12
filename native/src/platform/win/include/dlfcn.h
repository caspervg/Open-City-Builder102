// dlfcn for the Windows build (only on its include path): dlopen / dlsym / dlclose / dlerror over LoadLibrary /
// GetProcAddress / FreeLibrary, dladdr over GetModuleHandleEx (the module and its base; symbol names are not resolved).
#pragma once
#include "ocb_windows.h"

#define RTLD_LAZY 1
#define RTLD_NOW 2
#define RTLD_LOCAL 0
#define RTLD_GLOBAL 0x100

typedef struct {
    const char* dli_fname;
    void* dli_fbase;
    const char* dli_sname;
    void* dli_saddr;
} Dl_info;

inline char* dlerror() {
    static char text[256];
    const DWORD error = GetLastError();
    if (!error) return nullptr;
    FormatMessageA(FORMAT_MESSAGE_FROM_SYSTEM | FORMAT_MESSAGE_IGNORE_INSERTS, nullptr, error, 0, text, sizeof text, nullptr);
    SetLastError(0);
    return text;
}
inline void* dlopen(const char* path, int) { return reinterpret_cast<void*>(path ? LoadLibraryA(path) : GetModuleHandleA(nullptr)); }
inline void* dlsym(void* module, const char* name) { return reinterpret_cast<void*>(GetProcAddress(static_cast<HMODULE>(module), name)); }
inline int dlclose(void* module) { return FreeLibrary(static_cast<HMODULE>(module)) ? 0 : -1; }
inline int dladdr(const void* address, Dl_info* info) {
    HMODULE module = nullptr;
    if (!GetModuleHandleExA(GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS | GET_MODULE_HANDLE_EX_FLAG_UNCHANGED_REFCOUNT,
                            static_cast<LPCSTR>(address), &module))
        return 0;
    static thread_local char name[MAX_PATH];
    GetModuleFileNameA(module, name, MAX_PATH);
    info->dli_fname = name;
    info->dli_fbase = module;
    info->dli_sname = nullptr;
    info->dli_saddr = nullptr;
    return 1;
}
