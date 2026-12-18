// Parse S3D files with the engine's own loader (native/src/s3d/S3DModel.cpp) and print a summary.
// Build: c++ -std=c++20 -O1 -I../../native/src s3d_check.cpp ../../native/src/s3d/S3DModel.cpp -o s3d_check
#include "s3d/S3DModel.h"

#include <cstdio>
#include <fstream>
#include <iterator>
#include <vector>

int main(int argc, char** argv) {
    int bad = 0;
    for (int i = 1; i < argc; ++i) {
        std::ifstream f(argv[i], std::ios::binary);
        std::vector<std::uint8_t> data((std::istreambuf_iterator<char>(f)), std::istreambuf_iterator<char>());
        s3d::Model m;
        const bool ok = m.Parse(data.data(), data.size());
        float lo[3] = {}, hi[3] = {};
        const bool bounds = ok && m.GetBounds(lo, hi);
        std::size_t verts = 0, tris = 0;
        for (const auto& g : m.vertexGroups) verts += g.count;
        for (const auto& g : m.indexGroups) tris += g.size() / 3;
        std::printf("%s: %s v%d.%d meshes=%zu vertexGroups=%zu verts=%zu tris=%zu mats=%zu",
                    argv[i], ok ? "OK" : "PARSE FAILED", m.major, m.minor, m.meshes.size(),
                    m.vertexGroups.size(), verts, tris, m.materials.size());
        if (!m.materials.empty()) {
            const auto& mat = m.materials[0];
            std::printf(" mat0{flags=0x%x alpha=%d depth=%d blend=%d/%d thr=0x%x tex=0x%08x}", mat.flags,
                        mat.alphaFunc, mat.depthFunc, mat.srcBlend, mat.dstBlend, mat.alphaThreshold,
                        mat.textures.empty() ? 0u : mat.textures[0].instance);
        }
        if (bounds) std::printf(" bounds=[%.2f %.2f %.2f]..[%.2f %.2f %.2f]", lo[0], lo[1], lo[2], hi[0], hi[1], hi[2]);
        std::printf("\n");
        bad += !ok;
    }
    return bad ? 1 : 0;
}
