// The bloom's two passes (phase 21, render/gd/ViewEffects.h), shared by both drivers; the includer defines BLOOM_BRIGHT or
// BLOOM_BLUR first and declares uSource, B0, B1 and fragColor. Both write a quarter-size target (half floats, so the glow
// does not band) addressed by gl_FragCoord, as the effects pass reads it back.
//   B0 = (source texel width, height, target texel width, height); B1 = (blur direction x, y in target texels, threshold, knee)
#ifdef BLOOM_BRIGHT
// A 4x4 block of the frame (four bilinear taps, each the mean of 2x2 texels), then a soft threshold: only the brightest parts
// glow, fading in over the knee.
void main() {
    vec2 uv = gl_FragCoord.xy * B0.zw;
    vec2 t = B0.xy;
    vec3 c = 0.25 * (texture(uSource, uv + vec2(-t.x, -t.y)).rgb + texture(uSource, uv + vec2(t.x, -t.y)).rgb +
                     texture(uSource, uv + vec2(-t.x, t.y)).rgb + texture(uSource, uv + vec2(t.x, t.y)).rgb);
    float bright = max(max(c.r, c.g), c.b);
    float soft = clamp(bright - B1.z + B1.w, 0.0, 2.0 * B1.w);
    soft = soft * soft / (4.0 * B1.w + 1e-4);
    float contribution = max(soft, bright - B1.z) / max(bright, 1e-4);
    fragColor = vec4(c * contribution, 1.0);
}
#endif
#ifdef BLOOM_BLUR
// A 9-tap Gaussian along one direction, as five bilinear taps.
void main() {
    vec2 uv = gl_FragCoord.xy * B0.zw;
    vec2 d = B1.xy * B0.zw;
    vec3 c = texture(uSource, uv).rgb * 0.2270270270;
    c += (texture(uSource, uv + d * 1.3846153846).rgb + texture(uSource, uv - d * 1.3846153846).rgb) * 0.3162162162;
    c += (texture(uSource, uv + d * 3.2307692308).rgb + texture(uSource, uv - d * 3.2307692308).rgb) * 0.0702702703;
    fragColor = vec4(c, 1.0);
}
#endif
