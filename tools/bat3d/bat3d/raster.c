// Minimal CPU triangle rasterizer for bat3d (built on first use through ctypes).
//
// Works like nvdiffrast's rasterize op: for every pixel it stores the id of the nearest triangle, the
// perspective-correct barycentrics (b1, b2) of the pixel centre and its depth. Optional depth peeling:
// with `prev` != NULL only fragments farther than prev[pixel] + eps are accepted, which yields the next
// layer for alpha compositing.
//
// Vertices are given per triangle in screen space: x, y in pixels (pixel centres at +0.5), z = depth
// (smaller is nearer) and w = clip-space w (1 for orthographic views).
#include <math.h>
#include <stddef.h>
#include <stdint.h>

static inline float edge(float ax, float ay, float bx, float by, float px, float py) {
    return (bx - ax) * (py - ay) - (by - ay) * (px - ax);
}

int bat3d_rasterize(int W, int H, int ntri, const float* v, float* zbuf, int32_t* tri, float* bary,
                    const float* prev, float eps, int cull) {
    int written = 0;
    for (int t = 0; t < ntri; ++t) {
        const float* a = v + (size_t)t * 12;
        const float* b = a + 4;
        const float* c = a + 8;
        if (a[3] <= 0 || b[3] <= 0 || c[3] <= 0) continue;        // behind the camera (no clipping)
        float area = edge(a[0], a[1], b[0], b[1], c[0], c[1]);
        if (fabsf(area) < 1e-12f) continue;
        if (cull && area < 0) continue;                         // cull = 1: keep counter-clockwise only
        float minx = fminf(a[0], fminf(b[0], c[0])), maxx = fmaxf(a[0], fmaxf(b[0], c[0]));
        float miny = fminf(a[1], fminf(b[1], c[1])), maxy = fmaxf(a[1], fmaxf(b[1], c[1]));
        int x0 = (int)floorf(minx), x1 = (int)ceilf(maxx), y0 = (int)floorf(miny), y1 = (int)ceilf(maxy);
        if (x0 < 0) x0 = 0;
        if (y0 < 0) y0 = 0;
        if (x1 > W - 1) x1 = W - 1;
        if (y1 > H - 1) y1 = H - 1;
        if (x0 > x1 || y0 > y1) continue;
        float inv = 1.0f / area;
        float iwa = 1.0f / a[3], iwb = 1.0f / b[3], iwc = 1.0f / c[3];
        for (int y = y0; y <= y1; ++y) {
            float py = y + 0.5f;
            for (int x = x0; x <= x1; ++x) {
                float px = x + 0.5f;
                float w0 = edge(b[0], b[1], c[0], c[1], px, py) * inv;
                float w1 = edge(c[0], c[1], a[0], a[1], px, py) * inv;
                float w2 = 1.0f - w0 - w1;
                // inclusive edges with a tiny tolerance; ties are resolved by depth
                if (w0 < -1e-6f || w1 < -1e-6f || w2 < -1e-6f) continue;
                float z = w0 * a[2] + w1 * b[2] + w2 * c[2];
                size_t i = (size_t)y * W + x;
                if (prev && !(z > prev[i] + eps)) continue;
                if (z >= zbuf[i]) continue;
                zbuf[i] = z;
                tri[i] = t;
                // perspective-correct barycentrics
                float p0 = w0 * iwa, p1 = w1 * iwb, p2 = w2 * iwc, s = p0 + p1 + p2;
                bary[2 * i] = p1 / s;
                bary[2 * i + 1] = p2 / s;
                ++written;
            }
        }
    }
    return written;
}
