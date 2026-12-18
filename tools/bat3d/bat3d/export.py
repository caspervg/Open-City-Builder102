"""Write a reconstructed building out.

* glTF binary (.glb) and Wavefront OBJ for Blender and other engines.
* An SC4 model package: the 20 True3D S3D models of a building family (5 zooms x 4 rotations, at the TGIs of
  the BAT's own LOD models, so a package that loads after the original replaces them) plus the day texture and
  its night twin (+0x8000) in the BAT texture group. Every S3D shows the building turned by -90 deg x rotation,
  because the game keeps its camera fixed in the model's frame (see camera.py) and turns the model instead.

Atlas UVs use v = 0 for the first texture row, like S3D and glTF; OBJ gets v flipped.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image

from . import camera as cam
from . import dbpf, fsh, s3d

TEXTURE_SLOT = 0xF00         # zoom nibble 0xF is never used by BAT LOD textures: a free instance for the atlas


def _u8(img):
    return (np.clip(img, 0, 1) * 255 + 0.5).astype(np.uint8)


def save_obj(path, V, F, UV, texture_rgba, name="model"):
    path = Path(path)
    tex_name = path.stem + ".png"
    Image.fromarray(_u8(texture_rgba)).save(path.with_name(tex_name))
    path.with_suffix(".mtl").write_text(f"newmtl {name}\nKa 1 1 1\nKd 1 1 1\nKs 0 0 0\nillum 1\nmap_Kd {tex_name}\n")
    with open(path, "w") as f:
        f.write(f"mtllib {path.stem}.mtl\no {name}\n")
        f.write("".join(f"v {x:.4f} {y:.4f} {z:.4f}\n" for x, y, z in V))
        f.write("".join(f"vt {u:.6f} {1 - v:.6f}\n" for u, v in UV))
        f.write(f"usemtl {name}\n")
        f.write("".join(f"f {a}/{a} {b}/{b} {c}/{c}\n" for a, b, c in F + 1))


def save_glb(path, V, F, UV, base_rgba, emissive_rgb=None):
    import trimesh
    from trimesh.visual.material import PBRMaterial
    mat = PBRMaterial(baseColorTexture=Image.fromarray(_u8(base_rgba[..., :3])), metallicFactor=0.0,
                      roughnessFactor=1.0, doubleSided=False)
    if emissive_rgb is not None:
        mat.emissiveTexture = Image.fromarray(_u8(emissive_rgb))
        mat.emissiveFactor = [1.0, 1.0, 1.0]
    # trimesh's glTF exporter flips v itself (it stores OpenGL-style uvs), so hand it v-up coordinates
    uv_gl = np.stack([UV[:, 0], 1 - UV[:, 1]], 1)
    mesh = trimesh.Trimesh(V, F, visual=trimesh.visual.TextureVisuals(uv=uv_gl, material=mat), process=False)
    mesh.export(path)


def _split(V, F, UV, limit=65535):
    """Split a mesh into pieces with fewer than 65536 vertices each (S3D indices are 16 bit)."""
    out, start = [], 0
    while start < len(F):
        used, end = {}, start
        while end < len(F):
            new = [i for i in F[end] if i not in used]
            if len(used) + len(new) > limit:
                break
            for i in new:
                used[i] = len(used)
            end += 1
        idx = np.fromiter(used.keys(), np.int64)
        remap = np.vectorize(used.get)
        out.append((V[idx], UV[idx], remap(F[start:end])))
        start = end
    return out


def s3d_family(V, F, UV, texture_instance, zooms=(0, 1, 2, 3, 4), alpha="opaque"):
    """{(zoom, rotation): S3D bytes} for a building mesh in the building frame. texture_instance is one FSH
    instance, or {rotation: instance} for view-dependent textures (one atlas per rotation)."""
    pieces = _split(np.asarray(V, np.float64), np.asarray(F, np.int64), np.asarray(UV, np.float64))
    models = {}
    for r in range(4):
        Rb = cam.s3d_to_building(r)                      # p_building = Rb p_s3d  ->  P_s3d = P_building Rb
        tex = texture_instance[r] if isinstance(texture_instance, dict) else texture_instance
        meshes = [dict(pos=p @ Rb, uv=uv, tris=t, texture=tex, alpha=alpha, name=f"bat3d{k}")
                  for k, (p, uv, t) in enumerate(pieces)]
        data = s3d.write(meshes)
        for z in zooms:
            models[(z, r)] = data
    return models


def save_sc4model(path, V, F, UV, day_rgba, night_rgba, base_instance, group, texture_instance=None):
    """Package the True3D family and its textures. base_instance is the family's instance with the zoom and
    rotation nibbles cleared (BatFamily.base).

    day_rgba / night_rgba: one atlas for every rotation, or {rotation: atlas} for view-dependent textures. Then
    the S3D models of rotation r use atlas r (instance base | 0xF00 | r << 4): when the game switches rotation,
    only the texture and its baked lighting change, never the shape."""
    base = base_instance & ~0xFFF
    first = texture_instance if texture_instance is not None else base | TEXTURE_SLOT
    if isinstance(day_rgba, dict):
        tex = {r: first + 0x10 * r for r in day_rgba}
        days = {tex[r]: day_rgba[r] for r in day_rgba}
        nights = {tex[r]: night_rgba[r] for r in night_rgba} if isinstance(night_rgba, dict) else {}
    else:
        tex = first
        days = {first: day_rgba}
        nights = {first: night_rgba} if night_rgba is not None else {}
    entries = []
    for (z, r), data in sorted(s3d_family(V, F, UV, tex).items()):
        entries.append((dbpf.TGI(dbpf.TYPE_S3D, group, base + z * 0x100 + r * 0x10), data))
    for inst, img in days.items():
        px = _u8(img)
        px[..., 3] = 255
        entries.append((dbpf.TGI(dbpf.TYPE_FSH, dbpf.GROUP_BAT_TEXTURES, inst), fsh.encode_argb8888(px)))
    for inst, img in nights.items():
        px = _u8(img)
        px[..., 3] = 255
        entries.append((dbpf.TGI(dbpf.TYPE_FSH, dbpf.GROUP_BAT_TEXTURES, inst + 0x8000), fsh.encode_argb8888(px)))
    dbpf.write(path, entries)
    return entries
