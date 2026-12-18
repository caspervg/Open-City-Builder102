"""Load a BAT model family (5 zooms x 4 rotations of S3D + FSH) and recover the exact pre-rendered views.

For every S3D variant the texture coordinates of the LOD slices are an affine function of the
orthographic camera-plane coordinates. Fitting that map per slice gives the pixel size and the place of
every texture tile on the original BAT canvas, so the canvas can be re-assembled texel for texel (no
resampling) together with its calibrated camera. That turns a BAT into up to 16 calibrated RGBA views
(4 azimuths x 4 distinct elevations) plus the night renders.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from functools import lru_cache

import numpy as np

from . import camera as cam
from . import dbpf, fsh, s3d
from .raster import interpolate, rasterize

NIGHT_OFFSET = 0x8000


@dataclass
class Slice:
    pos: np.ndarray          # (N,3) S3D frame
    uv: np.ndarray           # (N,2)
    tris: np.ndarray         # (M,3)
    texture: int             # FSH instance
    tex: np.ndarray | None   # (h,w,4) uint8
    tex_night: np.ndarray | None


@dataclass
class View:
    zoom: int
    rotation: int
    rgba: np.ndarray                 # (H,W,4) float32, straight alpha, exactly the BAT pixels
    night: np.ndarray | None         # (H,W,4) float32 or None
    camera: cam.Camera               # building frame
    lod_depth: np.ndarray            # (H,W) depth of the LOD hull (inf = outside)
    scale_fit: float                 # fitted metres per pixel
    uv_residual: float               # max |uv - fit| in texels (sanity check)
    slices: list[Slice] = field(default_factory=list)


class BatFamily:
    def __init__(self, packages, base_instance: int | None = None, group: int | None = None):
        self.ps = packages if isinstance(packages, dbpf.PackageSet) else dbpf.PackageSet(packages)
        s3ds = self.ps.of_type(dbpf.TYPE_S3D)
        if base_instance is None:
            base_instance = min(k.instance for k in s3ds) & ~0xFFF
        if group is None:
            group = next(k.group for k in s3ds if (k.instance & ~0xFFF) == base_instance)
        self.group, self.base = group, base_instance

    def model(self, zoom: int, rotation: int) -> s3d.Model | None:
        data = self.ps.read(dbpf.TYPE_S3D, self.group, self.base + zoom * 0x100 + rotation * 0x10)
        return None if data is None else s3d.parse(data)

    @lru_cache(maxsize=None)
    def texture(self, instance: int) -> np.ndarray | None:
        for g in (self.group, dbpf.GROUP_BAT_TEXTURES):
            data = self.ps.read(dbpf.TYPE_FSH, g, instance)
            if data is not None:
                return fsh.decode(data)
        return None

    def slices(self, zoom: int, rotation: int) -> list[Slice]:
        m = self.model(zoom, rotation)
        if m is None:
            return []
        out = []
        for pos, uv, tris, mat in m.triangles():
            if not mat.textures:
                continue
            inst = mat.textures[0].instance
            out.append(Slice(pos.astype(np.float64), uv.astype(np.float64), tris, inst, self.texture(inst),
                             self.texture(inst + NIGHT_OFFSET)))
        return out

    def view(self, zoom: int, rotation: int, margin_px: int = 2) -> View | None:
        sl = [s for s in self.slices(zoom, rotation) if s.tex is not None and len(s.tris)]
        if not sl:
            return None
        R = cam.look_basis(cam.direction(cam.S3D_AZIMUTH_DEG, cam.PITCH_DEG[zoom]))   # S3D frame
        fits, scales, resid = [], [], 0.0
        for s in sl:
            q = s.pos @ R[:2].T                                           # camera-plane metres
            A = np.concatenate([q, np.ones((len(q), 1))], axis=1)
            X, *_ = np.linalg.lstsq(A, s.uv, rcond=None)                  # uv = [q 1] @ X
            M, b = X[:2].T, X[2]                                          # uv = M q + b
            th, tw = s.tex.shape[:2]
            resid = max(resid, float(np.abs(A @ X - s.uv).max() * max(tw, th)))
            fits.append((M, b))
            scales += [1.0 / (abs(M[0, 0]) * tw), 1.0 / (abs(M[1, 1]) * th)]
        scale = float(np.median(scales))
        # canvas: bounding box of the LOD in camera-plane coordinates, aligned to the texel lattice
        allq = np.concatenate([s.pos[np.unique(s.tris)] @ R[:2].T for s in sl])
        M0, b0 = fits[0]
        q_ref = np.linalg.solve(M0, np.array([0.5 / sl[0].tex.shape[1], 0.5 / sl[0].tex.shape[0]]) - b0)
        x0 = allq[:, 0].min() - margin_px * scale
        y1 = allq[:, 1].max() + margin_px * scale
        # snap so that texel centres land on pixel centres: X = (qx - qx0)/s = k + 0.5
        qx0 = q_ref[0] - scale * (0.5 + np.floor((q_ref[0] - x0) / scale))
        qy0 = q_ref[1] + scale * (0.5 + np.floor((y1 - q_ref[1]) / scale))
        W = int(np.ceil((allq[:, 0].max() + margin_px * scale - qx0) / scale))
        H = int(np.ceil((qy0 - (allq[:, 1].min() - margin_px * scale)) / scale))
        rgba = np.zeros((H, W, 4), np.float32)
        night = np.zeros((H, W, 4), np.float32) if any(s.tex_night is not None for s in sl) else None
        depth = np.full((H, W), np.inf, np.float32)
        for s, (M, b) in zip(sl, fits):
            q = s.pos @ R[:2].T
            d = -(s.pos @ R[2])
            scr = np.stack([(q[:, 0] - qx0) / scale, (qy0 - q[:, 1]) / scale, d, np.ones(len(q))], 1)
            tri, bary, z = rasterize(scr[s.tris].astype(np.float32), W, H)
            mask = (tri >= 0) & (z < depth)
            if not mask.any():
                continue
            uvp = interpolate(s.uv.astype(np.float32), s.tris, tri, bary)
            th, tw = s.tex.shape[:2]
            xi = np.clip(np.floor(uvp[..., 0] * tw).astype(np.int64), 0, tw - 1)
            yi = np.clip(np.floor(uvp[..., 1] * th).astype(np.int64), 0, th - 1)
            rgba[mask] = s.tex[yi[mask], xi[mask]].astype(np.float32) / 255.0
            if night is not None and s.tex_night is not None:
                nh, nw = s.tex_night.shape[:2]
                xn = np.clip(np.floor(uvp[..., 0] * nw).astype(np.int64), 0, nw - 1)
                yn = np.clip(np.floor(uvp[..., 1] * nh).astype(np.int64), 0, nh - 1)
                night[mask] = s.tex_night[yn[mask], xn[mask]].astype(np.float32) / 255.0
            depth[mask] = z[mask]
        # camera in the building frame; the canvas centre lies on the plane through the origin
        Rb = cam.s3d_to_building(rotation)
        qc = np.array([qx0 + W * scale / 2, qy0 - H * scale / 2])
        center_s3d = qc[0] * R[0] + qc[1] * R[1]
        camera = cam.Camera((Rb @ R.T).T, Rb @ center_s3d, W, H, scale, True)
        # depth is measured along -back: identical in both frames because the centre lies at depth 0
        return View(zoom, rotation, rgba, night, camera, depth, scale, resid, sl)

    def views(self, zooms=(4, 3, 2, 1, 0), rotations=(0, 1, 2, 3)) -> list[View]:
        out = []
        for z in zooms:
            for r in rotations:
                v = self.view(z, r)
                if v is not None:
                    out.append(v)
        return out

    def lod_building(self, zoom: int = 4, rotation: int = 0):
        """The LOD triangles of one variant (only camera-facing faces survive the BAT export) in the
        building frame, with their UVs and texture instances (for the baseline renderer)."""
        Rb = cam.s3d_to_building(rotation)
        return [(s.pos @ Rb.T, s.uv, s.tris, s.tex, s.tex_night) for s in self.slices(zoom, rotation)
                if s.tex is not None]
