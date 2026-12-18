"""Texture baking: project the original BAT pixels onto a reconstructed mesh.

For every texel of an xatlas UV atlas we know its 3D position and normal; we project it into each
calibrated view, keep it if it is visible there (depth test against the mesh rendered in that view) and
blend the views with weights that favour frontal, high-resolution observations. Optional de-lighting
uses the view-locked BAT sun: the same facade is lit differently in each rotation, which lets us fit
ambient + sun intensities and divide them out (photometric-stereo style).
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from . import camera as cam
from .bat import View
from .raster import interpolate, rasterize, sample

# Sun of the BAT renderer in the S3D frame (BAT4Max/gmax rig: "south" sun at (-474, -352, 575) in its
# z-up world, mapped like the rotation-0 export (x, z, -y)). The sun turns with the camera, so in the
# S3D frame it is the same for every rotation.
SUN_S3D = np.array([-474.0, 575.0, 352.0]) / np.linalg.norm([-474.0, 575.0, 352.0])


def sun_for_view(rotation: int, sun_s3d=SUN_S3D) -> np.ndarray:
    return cam.s3d_to_building(rotation) @ sun_s3d


@dataclass
class Atlas:
    V: np.ndarray      # (n,3)
    F: np.ndarray      # (m,3)
    UV: np.ndarray     # (n,2) v=0 first row
    size: int


def unwrap(V, F, size=1024, padding=4) -> Atlas:
    import xatlas
    atlas = xatlas.Atlas()
    atlas.add_mesh(V.astype(np.float32), F.astype(np.uint32))
    co = xatlas.ChartOptions()
    co.max_iterations = 2
    po = xatlas.PackOptions()
    po.resolution = size
    po.padding = padding
    po.bilinear = True
    po.bruteForce = False
    atlas.generate(co, po)
    vmap, idx, uv = atlas[0]
    return Atlas(V[vmap].astype(np.float64), idx.astype(np.int64), uv.astype(np.float64), size)


def texel_geometry(atlas: Atlas):
    """Rasterise the mesh in UV space: per-texel position, normal and coverage mask."""
    n = atlas.size
    uvs = np.concatenate([atlas.UV * n, np.zeros((len(atlas.UV), 1)), np.ones((len(atlas.UV), 1))], 1)
    tri, bary, _ = rasterize(uvs[atlas.F].astype(np.float32), n, n)
    mask = tri >= 0
    P = interpolate(atlas.V.astype(np.float32), atlas.F, tri, bary)
    fn = np.cross(atlas.V[atlas.F[:, 1]] - atlas.V[atlas.F[:, 0]], atlas.V[atlas.F[:, 2]] - atlas.V[atlas.F[:, 0]])
    fn /= np.maximum(np.linalg.norm(fn, axis=1, keepdims=True), 1e-12)
    N = np.zeros((n, n, 3), np.float32)
    N[mask] = fn[tri[mask]]
    return P, N, mask, tri


def depth_in_view(V, F, view: View):
    scr = view.camera.to_screen(V).astype(np.float32)
    _, _, z = rasterize(scr[F], view.camera.width, view.camera.height)
    return z


def push_pull(img: np.ndarray, mask: np.ndarray, levels: int = 10) -> np.ndarray:
    """Fill texels outside `mask` with a smooth extension of the known ones (pull-push pyramid)."""
    img = img.astype(np.float32)
    w = mask.astype(np.float32)[..., None]
    pyr = [(img * w, w)]
    for _ in range(levels):
        c, ww = pyr[-1]
        h, wd = c.shape[:2]
        if h < 2 or wd < 2:
            break
        c2 = c[:h // 2 * 2, :wd // 2 * 2].reshape(h // 2, 2, wd // 2, 2, -1).sum((1, 3))
        w2 = ww[:h // 2 * 2, :wd // 2 * 2].reshape(h // 2, 2, wd // 2, 2, -1).sum((1, 3))
        pyr.append((c2, w2))
    c, ww = pyr[-1]
    fill = c / np.maximum(ww, 1e-6)
    for c, ww in reversed(pyr[:-1]):
        h, wd = c.shape[:2]
        up = np.repeat(np.repeat(fill, 2, 0), 2, 1)
        up = np.pad(up, ((0, h - up.shape[0]), (0, wd - up.shape[1]), (0, 0)), mode="edge")[:h, :wd]
        known = c / np.maximum(ww, 1e-6)
        a = np.clip(ww, 0, 1)
        fill = known * a + up * (1 - a)
    return np.where(mask[..., None], img, fill)


@dataclass
class Bake:
    atlas: Atlas
    colour: np.ndarray        # (n,n,4) lit colour as seen in the BAT (blended)
    albedo: np.ndarray | None # (n,n,3) de-lit
    night: np.ndarray | None  # (n,n,4)
    coverage: np.ndarray      # (n,n) total weight
    shading: dict | None
    rotations: dict | None = None        # {r: (n,n,4)} view-dependent day texture for rotation r
    rotations_night: dict | None = None  # {r: (n,n,4)} the same for the night views


def bake(V, F, views: list[View], size=1024, sharpness=4.0, zoom_weight=None, delight=True,
         atlas: Atlas | None = None, per_rotation=True, prefer=30.0, log=print) -> Bake:
    """Bake the original BAT pixels onto an atlas of the mesh.

    colour:     one blend of every view (each texel's lighting comes from whichever views saw it best).
    albedo:     colour with the view-locked sun divided out (needs delight).
    rotations:  view-dependent textures, one per rotation r: rotation r's own pixels wherever r saw the surface
                (weighted `prefer` times higher), every other view relit to r's sun elsewhere, so texture r shows
                exactly the BAT's rotation r and stays consistently lit on the sides r never saw. A free camera
                uses the texture of the nearest rotation, or cross-fades the two nearest.
    """
    atlas = atlas or unwrap(V, F, size)
    P, N, mask, _ = texel_geometry(atlas)
    n = atlas.size
    zoom_weight = zoom_weight or {4: 1.0, 3: 0.2, 2: 0.04, 1: 0.01, 0: 0.003}
    Pm, Nm = P[mask].astype(np.float64), N[mask].astype(np.float64)
    obs = []                                     # per view: (weights, colour rgba, night rgba, rotation)
    for v in views:
        depth = depth_in_view(atlas.V, atlas.F, v)
        s = v.camera.to_screen(Pm)
        H, W = v.camera.height, v.camera.width
        xi = np.clip(np.floor(s[:, 0]).astype(np.int64), 0, W - 1)
        yi = np.clip(np.floor(s[:, 1]).astype(np.int64), 0, H - 1)
        inside = (s[:, 0] >= 0) & (s[:, 1] >= 0) & (s[:, 0] < W) & (s[:, 1] < H)
        tol = max(2.0 * v.camera.scale, 0.15)
        # visible if no surface lies clearly in front; sample a 3x3 neighbourhood minimum for robustness
        dmin = depth.copy()
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                dmin = np.minimum(dmin, np.roll(np.roll(depth, dy, 0), dx, 1))
        vis = inside & (s[:, 2] <= np.maximum(depth[yi, xi], dmin[yi, xi] + tol) + tol)
        cosang = np.clip(Nm @ v.camera.back, 0, 1)
        uv = np.stack([s[:, 0] / W, s[:, 1] / H], 1)
        rgba = sample(v.rgba, uv)
        w = vis * cosang ** sharpness * zoom_weight.get(v.zoom, 0.01) * rgba[:, 3]
        night = sample(v.night, uv) if v.night is not None else None
        obs.append((w, rgba, night, v.rotation))
    Wt = np.stack([o[0] for o in obs])                       # (V, T)
    C = np.stack([o[1] for o in obs])                        # (V, T, 4)
    wsum = Wt.sum(0)
    col = (Wt[..., None] * C).sum(0) / np.maximum(wsum[:, None], 1e-9)
    colour = np.zeros((n, n, 4), np.float32)
    colour[mask] = col
    colour[mask, 3] = np.where(wsum > 0, 1.0, 0.0)
    known = np.zeros((n, n), bool)
    known[mask] = wsum > 0
    log(f"bake: {mask.sum()} texels, {known.sum() / max(mask.sum(), 1) * 100:.1f}% seen")
    night_tex = None
    if any(o[2] is not None for o in obs):
        Cn = np.stack([o[2] if o[2] is not None else np.zeros_like(o[1]) for o in obs])
        coln = (Wt[..., None] * Cn).sum(0) / np.maximum(wsum[:, None], 1e-9)
        night_tex = np.zeros((n, n, 4), np.float32)
        night_tex[mask] = coln
        night_tex[..., :3] = push_pull(night_tex[..., :3], known)
        night_tex[..., 3] = mask
    albedo, shading, vis = None, None, None
    if delight:
        vis = {r: sun_visibility(atlas.V, atlas.F, Pm, sun_for_view(r)) for r in sorted({o[3] for o in obs})}
        albedo, shading = _delight(Wt, C, Nm, obs, mask, n, known, log, vis)
    colour[..., :3] = push_pull(colour[..., :3], known)
    colour[..., 3] = mask
    cov = np.zeros((n, n), np.float32)
    cov[mask] = wsum
    rot_day, rot_night = None, None
    if per_rotation:
        rot_day, rot_night = _per_rotation(Wt, C, obs, Nm, mask, n, known, shading, vis, prefer)
    return Bake(atlas, colour, albedo, night_tex, cov, shading, rot_day, rot_night)


def _per_rotation(Wt, C, obs, Nm, mask, n, known, shading, vis, prefer):
    rots = [o[3] for o in obs]

    def shade(r):                                           # (T, 3) BAT shading of every texel under r's sun
        if shading is None:
            return None
        ndl = np.clip(Nm @ sun_for_view(r), 0, None) * (vis[r] if vis is not None else 1.0)
        return shading["ambient"][None] + shading["sun"][None] * ndl[:, None]

    S = {r: shade(r) for r in sorted(set(rots))}
    day, night = {}, {}
    for r in sorted(set(rots)):
        num = np.zeros((len(Nm), 3))
        numn = np.zeros((len(Nm), 3))
        den = np.zeros(len(Nm))
        for i, o in enumerate(obs):
            w = Wt[i] * (prefer if rots[i] == r else 1.0)
            c = C[i, :, :3]
            if rots[i] != r and S[r] is not None:            # relight view i to rotation r's sun
                c = c * S[r] / np.maximum(S[rots[i]], 0.05)
            num += w[:, None] * c
            den += w
            if o[2] is not None:
                numn += w[:, None] * o[2][:, :3]
        for out, acc in ((day, num), (night, numn)):
            tex = np.zeros((n, n, 4), np.float32)
            tex[mask, :3] = np.clip(acc / np.maximum(den[:, None], 1e-9), 0, 1)
            tex[..., :3] = push_pull(tex[..., :3], known)
            tex[..., 3] = mask
            out[r] = tex
    if not any(o[2] is not None for o in obs):
        night = None
    return day, night


def sun_visibility(V, F, P, light_dir, res=2048, bias=0.12):
    """True where texel positions P see the sun along light_dir (shadow map of the mesh itself)."""
    from .render import TexMesh, shadow_map
    sc, sd = shadow_map([TexMesh(V, F, np.zeros((len(V), 2)), np.ones((1, 1, 4), np.float32))], light_dir, res)
    ps = sc.to_screen(P)
    xi = np.clip(ps[:, 0].astype(np.int64), 0, sc.width - 1)
    yi = np.clip(ps[:, 1].astype(np.int64), 0, sc.height - 1)
    return ps[:, 2] <= sd[yi, xi] + bias


def _delight(Wt, C, Nm, obs, mask, n, known, log, vis=None):
    """Fit colour = albedo * (ambient + sun * max(0, n.l_v)) with the view-locked sun l_v.
    The ratio between two views of the same texel only depends on the shading, so ambient/sun (RGB) are
    found by least squares on log-ratios; then albedo = colour / shading, blended over views."""
    from scipy.optimize import least_squares
    L = np.stack([sun_for_view(o[3]) for o in obs])                  # (V, 3)
    ndl = np.clip(Nm @ L.T, 0, None).T                                # (V, T)
    if vis is not None:                                               # cast shadows of the reconstruction
        ndl = ndl * np.stack([vis[o[3]] for o in obs])
    seen = Wt > 1e-6
    pairs = []
    for i in range(len(obs)):
        for j in range(i + 1, len(obs)):
            both = seen[i] & seen[j]
            if both.sum() > 50:
                k = np.nonzero(both)[0]
                k = k[np.random.default_rng(0).permutation(len(k))[:4000]]
                pairs.append((i, j, k))
    if not pairs:
        return None, None

    def resid(x):
        amb, sun = x[:3], x[3:]
        out = []
        for i, j, k in pairs:
            si = amb[None] + sun[None] * ndl[i, k][:, None]
            sj = amb[None] + sun[None] * ndl[j, k][:, None]
            ci = np.clip(C[i, k, :3], 1e-3, 1)
            cj = np.clip(C[j, k, :3], 1e-3, 1)
            r = (np.log(ci) - np.log(cj)) - (np.log(si) - np.log(sj))
            out.append((r * np.sqrt(np.minimum(Wt[i, k], Wt[j, k]))[:, None]).ravel())
        return np.concatenate(out)

    # scale is not observable from ratios: fix ambient + sun = 1 per channel softly through a prior
    def resid_all(x):
        return np.concatenate([resid(x), 10 * (x[:3] + x[3:] - 1.0)])

    sol = least_squares(resid_all, np.array([0.5, 0.5, 0.5, 0.5, 0.5, 0.5]), bounds=(0.02, 2.0), loss="soft_l1")
    amb, sun = sol.x[:3], sol.x[3:]
    log(f"delight: ambient {np.round(amb, 3)} sun {np.round(sun, 3)}")
    S = amb[None, None] + sun[None, None] * ndl[..., None]          # (V, T, 3)
    # views where the texel is lit carry more signal than shadowed ones: weight by the shading itself
    Ws = Wt[..., None] * S
    alb = (Ws * (C[..., :3] / S)).sum(0) / np.maximum(Ws.sum(0), 1e-9)
    albedo = np.zeros((n, n, 3), np.float32)
    albedo[mask] = np.clip(alb, 0, 1.5)
    albedo = push_pull(albedo, known)
    return albedo, {"ambient": amb, "sun": sun}
