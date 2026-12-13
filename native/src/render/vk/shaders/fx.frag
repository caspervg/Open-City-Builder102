#version 450
#extension GL_GOOGLE_include_directive : require
// The effects pass (render/shaders/view_effects.glsl) for the Vulkan driver.
layout(set = 0, binding = 0) uniform sampler2D uScene;
layout(set = 0, binding = 1) uniform sampler2D uDepth;
layout(set = 0, binding = 2) uniform sampler2D uBloom;
layout(push_constant) uniform Params { vec4 p0, p1, p2, p3; } params;
layout(location = 0) out vec4 fragColor;
#define P0 params.p0
#define P1 params.p1
#define P2 params.p2
#define P3 params.p3
#define ROWS_UP -1.0
#include "../../shaders/view_effects.glsl"
