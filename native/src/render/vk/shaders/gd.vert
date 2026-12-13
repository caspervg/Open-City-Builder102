#version 450
// cGLGDriver's vertex shader (GLGDriver.cpp kVertexShader) for Vulkan: the same state block and arithmetic. The game's projections
// are OpenGL style (clip z in [-w, w]); Vulkan's clip z is [0, w], so z is remapped here and the depth values equal OpenGL's.
// The frame target is drawn with a negative viewport height, so OpenGL's y-up clip space lands top-down in it.
layout(std140, set = 0, binding = 0) uniform RenderState {
    mat4 world, view, projection, texMat0, texMat1;
    vec4 textureFactor, colorMul, ambient, lightDirection, lightDiffuse;
    uint stride, alphaRef, texMode, flags, alphaFunc, fvf, pad0, pad1;
} c;
// The game's viewport as an exact transform inside the full frame (x, y scale; x, y offset, applied in clip space).
layout(push_constant) uniform Push { vec4 viewport; } p;
layout(location = 0) in vec3 aPos;
layout(location = 1) in vec4 aColor;
layout(location = 2) in vec2 aUv0;
layout(location = 3) in vec2 aUv1;
layout(location = 0) out vec4 vColor;
layout(location = 1) out vec2 vUv0;
layout(location = 2) out vec2 vUv1;
void main() {
    vec4 eye = c.view * (c.world * vec4(aPos, 1.0));
    gl_Position = c.projection * eye;
    gl_Position.xy = gl_Position.xy * p.viewport.xy + p.viewport.zw * gl_Position.w;
    gl_Position.z = (gl_Position.z + gl_Position.w) * 0.5;
    gl_PointSize = 1.0;   // one pixel, as Direct3D 7 drew points
    vColor = aColor * c.colorMul;
    vUv0 = c.stride >= 24u || c.stride == 20u ? aUv0 : vec2(0.0);
    vUv1 = c.stride >= 32u ? aUv1 : vUv0;
    if ((c.texMode & 4u) != 0u) vUv0 = (c.texMat0 * vec4(eye.xyz, 1.0)).xy;
    else if ((c.texMode & 1u) != 0u) vUv0 = (c.texMat0 * vec4(vUv0, 0.0, 1.0)).xy;
    if ((c.texMode & 8u) != 0u) vUv1 = (c.texMat1 * vec4(eye.xyz, 1.0)).xy;
    else if ((c.texMode & 2u) != 0u) vUv1 = (c.texMat1 * vec4(vUv1, 0.0, 1.0)).xy;
}
