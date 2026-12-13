#include "render/vk/VkApi.h"

namespace vkapi {

bool LoadGlobal(Functions& fn, PFN_vkGetInstanceProcAddr getInstanceProcAddr) {
    fn = Functions{};
    fn.vkGetInstanceProcAddr = getInstanceProcAddr;
    if (!getInstanceProcAddr) return false;
#define OCB_VK_LOAD(name) fn.name = reinterpret_cast<PFN_##name>(getInstanceProcAddr(nullptr, #name));
    OCB_VK_GLOBAL(OCB_VK_LOAD)
#undef OCB_VK_LOAD
    return fn.vkCreateInstance != nullptr;
}

void LoadInstance(Functions& fn, VkInstance instance) {
#define OCB_VK_LOAD(name) fn.name = reinterpret_cast<PFN_##name>(fn.vkGetInstanceProcAddr(instance, #name));
    OCB_VK_INSTANCE(OCB_VK_LOAD)
#undef OCB_VK_LOAD
}

void LoadDevice(Functions& fn, VkDevice device) {
#define OCB_VK_LOAD(name) fn.name = reinterpret_cast<PFN_##name>(fn.vkGetDeviceProcAddr(device, #name));
    OCB_VK_DEVICE(OCB_VK_LOAD)
#undef OCB_VK_LOAD
}

const char* ResultName(VkResult r) {
    switch (r) {
    case VK_SUCCESS: return "VK_SUCCESS";
    case VK_NOT_READY: return "VK_NOT_READY";
    case VK_TIMEOUT: return "VK_TIMEOUT";
    case VK_SUBOPTIMAL_KHR: return "VK_SUBOPTIMAL_KHR";
    case VK_ERROR_OUT_OF_HOST_MEMORY: return "VK_ERROR_OUT_OF_HOST_MEMORY";
    case VK_ERROR_OUT_OF_DEVICE_MEMORY: return "VK_ERROR_OUT_OF_DEVICE_MEMORY";
    case VK_ERROR_INITIALIZATION_FAILED: return "VK_ERROR_INITIALIZATION_FAILED";
    case VK_ERROR_DEVICE_LOST: return "VK_ERROR_DEVICE_LOST";
    case VK_ERROR_LAYER_NOT_PRESENT: return "VK_ERROR_LAYER_NOT_PRESENT";
    case VK_ERROR_EXTENSION_NOT_PRESENT: return "VK_ERROR_EXTENSION_NOT_PRESENT";
    case VK_ERROR_FEATURE_NOT_PRESENT: return "VK_ERROR_FEATURE_NOT_PRESENT";
    case VK_ERROR_INCOMPATIBLE_DRIVER: return "VK_ERROR_INCOMPATIBLE_DRIVER";
    case VK_ERROR_FORMAT_NOT_SUPPORTED: return "VK_ERROR_FORMAT_NOT_SUPPORTED";
    case VK_ERROR_SURFACE_LOST_KHR: return "VK_ERROR_SURFACE_LOST_KHR";
    case VK_ERROR_OUT_OF_DATE_KHR: return "VK_ERROR_OUT_OF_DATE_KHR";
    default: return "VK_ERROR (other)";
    }
}

}  // namespace vkapi
