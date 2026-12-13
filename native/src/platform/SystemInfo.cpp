#include "platform/SystemInfo.h"

#include <fstream>
#include <string>

#if defined(_WIN32)
#include <windows.h>
#elif defined(__APPLE__)
#include <sys/sysctl.h>
#include <sys/utsname.h>
#else
#include <sys/utsname.h>
#endif

// The build script compiles this file with OCB_VERSION_STRING / OCB_BUILD_ID_STRING when it knows them.
#ifndef OCB_VERSION_STRING
#define OCB_VERSION_STRING "dev"
#endif
#ifndef OCB_BUILD_ID_STRING
#define OCB_BUILD_ID_STRING "unknown"
#endif

namespace platform {

const char* BuildVersion() { return OCB_VERSION_STRING; }
const char* BuildId() { return OCB_BUILD_ID_STRING; }

namespace {

std::string Trim(std::string s) {
    while (!s.empty() && (s.back() == ' ' || s.back() == '\t' || s.back() == '\r' || s.back() == '\n')) s.pop_back();
    std::size_t start = 0;
    while (start < s.size() && (s[start] == ' ' || s[start] == '\t')) ++start;
    return s.substr(start);
}

#if !defined(_WIN32) && !defined(__APPLE__)
// os-release's PRETTY_NAME (the value may be quoted)
std::string DistributionName() {
    for (const char* path : {"/etc/os-release", "/usr/lib/os-release"}) {
        std::ifstream in(path);
        for (std::string line; std::getline(in, line);) {
            if (line.rfind("PRETTY_NAME=", 0) != 0) continue;
            std::string value = line.substr(12);
            if (value.size() >= 2 && (value.front() == '"' || value.front() == '\'')) value = value.substr(1, value.size() - 2);
            return value;
        }
    }
    return "Linux";
}
#endif

}  // namespace

std::string OperatingSystemName() {
#if defined(_WIN32)
    // GetVersionEx reports the version the manifest declares; RtlGetVersion reports the real one.
    using RtlGetVersionFn = LONG(WINAPI*)(OSVERSIONINFOW*);
    OSVERSIONINFOW info{};
    info.dwOSVersionInfoSize = sizeof info;
    if (HMODULE ntdll = GetModuleHandleW(L"ntdll.dll"))
        if (auto get = reinterpret_cast<RtlGetVersionFn>(reinterpret_cast<void*>(GetProcAddress(ntdll, "RtlGetVersion"))); get && get(&info) == 0)
            return "Windows " + std::to_string(info.dwMajorVersion) + "." + std::to_string(info.dwMinorVersion) + "." +
                   std::to_string(info.dwBuildNumber);
    return "Windows";
#elif defined(__APPLE__)
    char release[64] = {};
    std::size_t size = sizeof release;
    std::string name = "macOS";
    if (sysctlbyname("kern.osproductversion", release, &size, nullptr, 0) == 0) name += " " + std::string(release);
    return name;
#else
    std::string name = DistributionName();
    utsname uts{};
    if (uname(&uts) == 0) name += " (kernel " + std::string(uts.release) + ")";
    return name;
#endif
}

std::string ProcessorName() {
#if defined(_WIN32)
    wchar_t value[256] = {};
    DWORD size = sizeof value;
    if (RegGetValueW(HKEY_LOCAL_MACHINE, L"HARDWARE\\DESCRIPTION\\System\\CentralProcessor\\0", L"ProcessorNameString",
                     RRF_RT_REG_SZ, nullptr, value, &size) != ERROR_SUCCESS)
        return {};
    std::string name;
    for (const wchar_t* c = value; *c; ++c) name += *c < 128 ? char(*c) : '?';
    return Trim(name);
#elif defined(__APPLE__)
    char brand[256] = {};
    std::size_t size = sizeof brand;
    return sysctlbyname("machdep.cpu.brand_string", brand, &size, nullptr, 0) == 0 ? Trim(brand) : std::string();
#else
    std::ifstream in("/proc/cpuinfo");
    for (std::string line; std::getline(in, line);)
        if (line.rfind("model name", 0) == 0)
            if (const auto colon = line.find(':'); colon != std::string::npos) return Trim(line.substr(colon + 1));
    return {};
#endif
}

}  // namespace platform
