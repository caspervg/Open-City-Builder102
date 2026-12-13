#version 450
#extension GL_GOOGLE_include_directive : require
// The bloom's bright pass (render/shaders/bloom.glsl) for the Vulkan driver.
#define BLOOM_BRIGHT 1
layout(set = 0, binding = 0) uniform sampler2D uSource;
layout(push_constant) uniform Params { vec4 b0, b1; } params;
layout(location = 0) out vec4 fragColor;
#define B0 params.b0
#define B1 params.b1
#include "../../shaders/bloom.glsl"
