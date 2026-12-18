"""Software renderer for comparisons: textured triangle meshes with alpha (depth peeling), optional
Lambert lighting with shadow mapping, supersampling, any orthographic or perspective camera."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from . import camera as cam
from .raster import downsample, interpolate, rasterize, sample


@dataclass
class TexMesh:
    V: np.ndarray                    # (n,3) building frame
    F: np.ndarray                    # (m,3)
    UV: np.ndarray                   # (n,2), v = 0 is the first texture row
    tex: np.ndarray                  # (h,w,4) float [0,1] straight alpha
    lit: bool = False                # True: tex is albedo, apply lighting; False: colours are baked
    emissive: np.ndarray | None = None   # (h,w,3) for night renders
    double_sided: bool = True
    filter: str = "bilinear"


def _face_normals(V, F):
    n = np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]])
    return n / np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-12)


def _vertex_normals(V, F):
    fn = np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]])
    vn = np.zeros_like(V)
    for k in range(3):
        np.add.at(vn, F[:, k], fn)
    return vn / np.maximum(np.linalg.norm(vn, axis=1, keepdims=True), 1e-12)


def shadow_map(meshes, light_dir, res=2048):
    """Orthographic shadow map along light_dir (unit vector towards the light)."""
    allv = np.concatenate([m.V for m in meshes])
    R = cam.look_basis(light_dir)
    q = allv @ R.T
    lo, hi = q.min(0), q.max(0)
    ext = max(hi[0] - lo[0], hi[1] - lo[1]) * 1.05 + 1e-3
    c = cam.Camera(R, ((lo + hi) / 2) @ R, res, res, ext / res, True)
    depth = np.full((res, res), np.inf, np.float32)
    for m in meshes:
        scr = c.to_screen(m.V).astype(np.float32)
        _, _, z = rasterize(scr[m.F], res, res)
        depth = np.minimum(depth, z)
    return c, depth


def render(meshes, camera: cam.Camera, ss: int = 2, layers: int = 6, background=(0.78, 0.82, 0.87),
           light_dir=None, ambient=0.45, sun=0.75, shadows=True, ground: float | None = None,
           ground_color=(0.55, 0.57, 0.52), night=False):
    """Returns (H, W, 3) float image. Alpha is composited front to back over up to `layers` peeled layers."""
    W, H = camera.width * ss, camera.height * ss
    c = cam.Camera(camera.R, camera.center, W, H, camera.scale / ss, camera.ortho, camera.fov_y)
    all_meshes = list(meshes)
    if ground is not None:
        allv = np.concatenate([m.V for m in meshes])
        lo, hi = allv.min(0), allv.max(0)
        pad = max(hi[0] - lo[0], hi[2] - lo[2]) * 0.6 + 4
        gv = np.array([[lo[0] - pad, ground, lo[2] - pad], [hi[0] + pad, ground, lo[2] - pad],
                       [hi[0] + pad, ground, hi[2] + pad], [lo[0] - pad, ground, hi[2] + pad]])
        gt = np.ones((2, 2, 4), np.float32)
        gt[..., :3] = ground_color
        all_meshes.append(TexMesh(gv, np.array([[0, 2, 1], [0, 3, 2]]), np.zeros((4, 2)), gt, lit=True))
    # concatenate everything into one triangle soup with a mesh id
    Vs, Fs, mid, off = [], [], [], 0
    for i, m in enumerate(all_meshes):
        Vs.append(m.V)
        Fs.append(m.F + off)
        mid.append(np.full(len(m.F), i))
        off += len(m.V)
    V = np.concatenate(Vs)
    F = np.concatenate(Fs)
    mid = np.concatenate(mid)
    scr = c.to_screen(V).astype(np.float32)
    tri_scr = scr[F]
    smap = None
    if light_dir is not None and shadows:
        smap = shadow_map(all_meshes, light_dir)
    out = np.zeros((H, W, 3), np.float32)
    trans = np.ones((H, W, 1), np.float32)
    prev = None
    fnorm = _face_normals(V, F)
    for _layer in range(layers):
        tri, bary, z = rasterize(tri_scr, W, H, prev_depth=prev, eps=1e-4)
        valid = tri >= 0
        if not valid.any():
            break
        col = np.zeros((H, W, 4), np.float32)
        for i, m in enumerate(all_meshes):
            sel = valid & (mid[np.maximum(tri, 0)] == i)
            if not sel.any():
                continue
            t = tri[sel] - (sum(len(x.F) for x in all_meshes[:i]))
            b = bary[sel]
            f = m.F[t]
            uv = ((1 - b[:, 0:1] - b[:, 1:2]) * m.UV[f[:, 0]] + b[:, 0:1] * m.UV[f[:, 1]]
                  + b[:, 1:2] * m.UV[f[:, 2]])
            rgba = sample(m.tex, uv, m.filter)
            if m.lit and light_dir is not None:
                n = fnorm[tri[sel]]
                # two-sided: flip normals facing away from the viewer
                view = camera.R[2] if camera.ortho else None
                if view is not None:
                    n = np.where((n @ view)[:, None] < 0, -n, n)
                diff = np.clip(n @ np.asarray(light_dir), 0, None)[:, None]
                if smap is not None:
                    P = ((1 - b[:, 0:1] - b[:, 1:2]) * V[F[tri[sel], 0]] + b[:, 0:1] * V[F[tri[sel], 1]]
                         + b[:, 1:2] * V[F[tri[sel], 2]])
                    sc, sd = smap
                    ps = sc.to_screen(P)
                    xi = np.clip(ps[:, 0].astype(np.int64), 0, sc.width - 1)
                    yi = np.clip(ps[:, 1].astype(np.int64), 0, sc.height - 1)
                    lit = ps[:, 2] <= sd[yi, xi] + 0.15
                    diff = diff * lit[:, None]
                k = (ambient + sun * diff) * (0.35 if night else 1.0)
                rgba = np.concatenate([rgba[:, :3] * k, rgba[:, 3:4]], 1)
            elif night:
                rgba = np.concatenate([rgba[:, :3] * 0.35, rgba[:, 3:4]], 1)
            if night and m.emissive is not None:
                em = sample(m.emissive, uv, m.filter)
                rgba = np.concatenate([np.clip(rgba[:, :3] + em, 0, 1), rgba[:, 3:4]], 1)
            col[sel] = rgba
        a = col[..., 3:4] * valid[..., None]
        out += trans * a * col[..., :3]
        trans *= (1 - a)
        prev = np.where(valid, z, np.inf).astype(np.float32) if prev is None else np.where(valid, z, prev)
        if trans.max() < 1e-3:
            break
    out += trans * np.asarray(background, np.float32)
    return downsample(out, ss)
