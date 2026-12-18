"""Geometry from calibrated BAT views.

Stage 1  visual hull: carve a voxel grid with the exact silhouettes of every view (4 azimuths x up to
         4 elevations). Conservative (alpha dilated by one pixel), so it always contains the building.
Stage 2  inverse volume rendering (CPU, PyTorch): density + appearance voxel grids rendered with orthographic
         rays and fitted to the RGBA pixels of the zoom-5 views (premultiplied colour + alpha losses,
         per-view colour gain/bias for the view-locked sun, total variation and distortion priors).
         Coarse-to-fine. Density is masked by the hull, so only rays through the hull are traced.
Stage 3  surface: density threshold -> exterior flood fill -> solid occupancy -> marching cubes.
"""
from __future__ import annotations

import math
import time
from dataclasses import dataclass

import numpy as np
from scipy import ndimage

from . import camera as cam
from .bat import View


@dataclass
class Grid:
    lo: np.ndarray       # world position of the grid corner (x, y, z)
    vs: float            # voxel size
    shape: tuple         # (nz, ny, nx)

    @property
    def hi(self):
        return self.lo + self.vs * np.array([self.shape[2], self.shape[1], self.shape[0]])

    def centers(self):
        nz, ny, nx = self.shape
        z, y, x = np.meshgrid(np.arange(nz), np.arange(ny), np.arange(nx), indexing="ij")
        return np.stack([x, y, z], -1).reshape(-1, 3) * self.vs + self.lo + self.vs / 2


def grid_for_views(views: list[View], vs: float, pad: float = 1.0) -> Grid:
    pts = []
    for v in views:
        Rb = cam.s3d_to_building(v.rotation)
        for s in v.slices:
            pts.append(s.pos[np.unique(s.tris)] @ Rb.T)
    pts = np.concatenate(pts)
    lo = pts.min(0) - pad
    hi = pts.max(0) + pad
    lo[1] = min(lo[1], 0.0) - 0.25                # keep the ground plane inside
    n = np.ceil((hi - lo) / vs).astype(int)
    return Grid(lo, vs, (int(n[2]), int(n[1]), int(n[0])))


def visual_hull(views: list[View], grid: Grid, dilate_px: int = 1, alpha_thr: float = 0.02,
                min_views: int | None = None) -> np.ndarray:
    """Boolean (nz, ny, nx) grid: voxels whose centre projects inside every silhouette. A voxel is kept
    when its projection lands on a (dilated) foreground pixel of each view."""
    P = grid.centers()
    keep = np.ones(len(P), bool)
    for v in views:
        mask = v.rgba[..., 3] > alpha_thr
        if dilate_px:
            mask = ndimage.binary_dilation(mask, iterations=dilate_px)
        # a voxel is seen through the whole pixel footprint: dilate by half a voxel in pixels as well
        extra = int(math.ceil(0.5 * grid.vs / v.camera.scale))
        if extra:
            mask = ndimage.binary_dilation(mask, iterations=extra)
        s = v.camera.to_screen(P)
        xi = np.floor(s[:, 0]).astype(np.int64)
        yi = np.floor(s[:, 1]).astype(np.int64)
        inside = (xi >= 0) & (yi >= 0) & (xi < v.camera.width) & (yi < v.camera.height)
        ok = np.zeros(len(P), bool)
        ok[inside] = mask[yi[inside], xi[inside]]
        keep &= ok
    return keep.reshape(grid.shape)


# ------------------------------------------------------------------------------------------ optimisation

def _rays_for_view(v: View, hull: np.ndarray, grid: Grid, step: float):
    """Orthographic rays of every pixel whose ray passes through the hull, with the hull interval."""
    o, d = v.camera.rays()
    H, W = v.camera.height, v.camera.width
    o = o.reshape(-1, 3)
    d = d.reshape(-1, 3)
    rgba = v.rgba.reshape(-1, 4)
    # slab intersection with the grid box
    lo, hi = grid.lo, grid.hi
    with np.errstate(divide="ignore", invalid="ignore"):
        inv = 1.0 / d
        t0 = (lo - o) * inv
        t1 = (hi - o) * inv
    tmin = np.nanmax(np.minimum(t0, t1), axis=1)
    tmax = np.nanmin(np.maximum(t0, t1), axis=1)
    ok = tmax > tmin
    idx = np.nonzero(ok)[0]
    o, d, tmin, tmax, rgba = o[idx], d[idx], tmin[idx], tmax[idx], rgba[idx]
    # march through the hull to find the first / last occupied sample
    n = int(math.ceil((tmax - tmin).max() / step)) + 1
    first = np.full(len(idx), np.inf)
    last = np.full(len(idx), -np.inf)
    for k in range(n):
        t = tmin + k * step
        p = o + d * t[:, None]
        g = np.floor((p - grid.lo) / grid.vs).astype(np.int64)
        valid = (t <= tmax) & (g >= 0).all(1) & (g[:, 0] < grid.shape[2]) & (g[:, 1] < grid.shape[1]) & \
                (g[:, 2] < grid.shape[0])
        occ = np.zeros(len(t), bool)
        occ[valid] = hull[g[valid, 2], g[valid, 1], g[valid, 0]]
        first = np.where(occ & (t < first), t, first)
        last = np.where(occ & (t > last), t, last)
    hit = np.isfinite(first)
    pad = grid.vs
    return (o[hit], d[hit], first[hit] - pad, last[hit] + pad, rgba[hit])


class VolumeFit:
    """Carve the visual hull further with inverse volume rendering (CPU, PyTorch).

    Appearance model, per sample point x seen from a view of rotation r:
        rgb_r(x) = albedo(x) * exp(S_r(x))
    albedo is a full-resolution grid shared by every view; S_r is a low-resolution log-shading grid per
    rotation (3 channels). All zooms of one rotation share the BAT sun, so S_r is exact for Lambertian
    surfaces up to its resolution, while texture detail has to agree across rotations through the shared
    albedo: that cross-rotation agreement is what carves concavities the silhouettes cannot.
    Density starts as the (solid) hull and can only be lowered inside it."""

    def __init__(self, views: list[View], train_views: list[View] | None = None, vs: float = 0.25,
                 coarse: int = 2, seed: int = 0, log=print):
        import torch
        self.torch = torch
        torch.manual_seed(seed)
        np.random.seed(seed)
        self.log = log
        self.views = views
        self.train_views = train_views or views
        self.vs_fine, self.coarse = vs, coarse
        self.grid = grid_for_views(views, vs)
        t = time.time()
        self.hull = visual_hull(views, self.grid)
        self.log(f"grid {self.grid.shape} @ {vs} m, hull {self.hull.mean() * 100:.1f}% ({time.time() - t:.1f}s)")

    # --- helpers -----------------------------------------------------------------------------------
    def _norm_coords(self, pts, grid):
        torch = self.torch
        lo = torch.as_tensor(grid.lo, dtype=torch.float32)
        hi = torch.as_tensor(grid.hi, dtype=torch.float32)
        return ((pts - lo) / (hi - lo)) * 2 - 1

    def _resample(self, t, src: Grid, dst: Grid):
        """Trilinear resample of a (1, C, z, y, x) tensor from one grid onto the voxel centres of another."""
        torch = self.torch
        F = torch.nn.functional
        P = torch.as_tensor(dst.centers(), dtype=torch.float32)
        c = self._norm_coords(P, src).view(1, 1, 1, -1, 3)
        out = F.grid_sample(t, c, mode="bilinear", padding_mode="border", align_corners=False)
        return out.view(1, t.shape[1], *dst.shape)

    def fit(self, iters=(500, 900), batch=4096, samples=160, lr=0.05, max_depth=8.0, shade_factor=4,
            w_alpha=0.5, w_dist=1e-3, tv_sigma=2e-4, tv_albedo=2e-5, tv_shade=2e-2, w_shade_mean=1e-2):
        torch = self.torch
        F = torch.nn.functional
        g_f = self.grid
        hull_f = torch.as_tensor(self.hull, dtype=torch.float32)[None, None]
        shape_c = tuple(int(math.ceil(s / self.coarse)) for s in g_f.shape)
        g_c = Grid(g_f.lo, g_f.vs * self.coarse, shape_c)
        hull_c = (F.adaptive_max_pool3d(F.pad(hull_f, (0, shape_c[2] * self.coarse - g_f.shape[2],
                                                       0, shape_c[1] * self.coarse - g_f.shape[1],
                                                       0, shape_c[0] * self.coarse - g_f.shape[0])),
                                         shape_c) > 0).float()
        shape_s = tuple(int(math.ceil(s / shade_factor)) for s in g_f.shape)
        g_s = Grid(g_f.lo, g_f.vs * shade_factor, shape_s)

        # rays (only pixels whose ray meets the hull), truncated to max_depth behind the first hull voxel
        t0 = time.time()
        rays = [_rays_for_view(v, self.hull, g_f, g_f.vs * 0.5) for v in self.train_views]
        O = torch.as_tensor(np.concatenate([r[0] for r in rays]), dtype=torch.float32)
        D = torch.as_tensor(np.concatenate([r[1] for r in rays]), dtype=torch.float32)
        T0 = np.concatenate([r[2] for r in rays])
        T1 = np.minimum(np.concatenate([r[3] for r in rays]), T0 + max_depth)
        T0 = torch.as_tensor(T0, dtype=torch.float32)
        T1 = torch.as_tensor(T1, dtype=torch.float32)
        RGBA = torch.as_tensor(np.concatenate([r[4] for r in rays]), dtype=torch.float32)
        VID = torch.as_tensor(np.concatenate([np.full(len(r[0]), i) for i, r in enumerate(rays)]))
        ROT = torch.as_tensor(np.array([v.rotation for v in self.train_views]))[VID]
        self.log(f"{len(O)} training rays from {len(self.train_views)} views ({time.time() - t0:.1f}s)")

        nv = len(self.train_views)
        gain = torch.ones(nv, 3, requires_grad=True)
        shd = torch.zeros(1, 12, *shape_s, requires_grad=True)
        sig = torch.where(hull_c > 0, torch.full_like(hull_c, 0.5), torch.full_like(hull_c, -8.0))
        sig.requires_grad_(True)
        col = self._init_colour(g_c, hull_c[0, 0].numpy() > 0).requires_grad_(True)

        stages = [(g_c, hull_c, iters[0]), (g_f, hull_f, iters[1])]
        hist = []
        for si, (g, hull, n_it) in enumerate(stages):
            if si > 0:
                sig = self._resample(sig.detach(), g_c, g)
                sig = torch.where(hull > 0, sig, torch.full_like(sig, -8.0)).requires_grad_(True)
                col = self._resample(col.detach(), g_c, g).requires_grad_(True)
            opt = torch.optim.Adam([{"params": [sig, col], "lr": lr},
                                    {"params": [shd], "lr": lr},
                                    {"params": [gain], "lr": 0.005}])
            t_start = time.time()
            for it in range(n_it):
                sel = torch.randint(0, len(O), (batch,))
                o, d, ta, tb, rgba, vi, rot = O[sel], D[sel], T0[sel], T1[sel], RGBA[sel], VID[sel], ROT[sel]
                u = (torch.arange(samples, dtype=torch.float32)[None] + torch.rand(batch, samples)) / samples
                t = ta[:, None] + (tb - ta)[:, None] * u
                delta = ((tb - ta) / samples)[:, None]
                pts = o[:, None] + d[:, None] * t[..., None]
                c = self._norm_coords(pts, g).view(1, batch, samples, 1, 3)
                s_raw = F.grid_sample(sig, c, mode="bilinear", align_corners=False).view(batch, samples)
                hmask = F.grid_sample(hull, c, mode="nearest", align_corners=False).view(batch, samples)
                sigma = F.softplus(s_raw) * hmask * (4.0 / g.vs)
                alb = torch.sigmoid(F.grid_sample(col, c, mode="bilinear", align_corners=False)
                                    .view(3, batch, samples).permute(1, 2, 0))
                cs = self._norm_coords(pts, g_s).view(1, batch, samples, 1, 3)
                sh = F.grid_sample(shd, cs, mode="bilinear", padding_mode="border", align_corners=False)
                sh = sh.view(4, 3, batch, samples).permute(2, 0, 3, 1)[torch.arange(batch), rot]   # (B, S, 3)
                rgb = alb * torch.exp(sh)
                alpha = 1 - torch.exp(-sigma * delta)
                trans = torch.cumprod(torch.cat([torch.ones(batch, 1), 1 - alpha + 1e-7], 1), 1)[:, :-1]
                w = alpha * trans
                acc = w.sum(1)
                pred = (w[..., None] * rgb).sum(1) * gain[vi]
                target = rgba[:, :3] * rgba[:, 3:4]
                loss_rgb = torch.sqrt((pred - target) ** 2 + 1e-4).mean()
                loss_a = (acc - rgba[:, 3]).abs().mean()
                wc = torch.cumsum(w, 1) - w
                wt = torch.cumsum(w * t, 1) - w * t
                loss_d = (2 * w * (t * wc - wt)).sum(1).mean() + (w ** 2 * delta).sum(1).mean() / 3
                loss = loss_rgb + w_alpha * loss_a + w_dist * loss_d
                loss = loss + tv_sigma * self._tv(sig, 48) + tv_albedo * self._tv(col, 48) + tv_shade * self._tv(shd, 64)
                loss = loss + w_shade_mean * (shd.view(4, 3, -1).mean(0) ** 2).mean() + 1e-2 * ((gain - 1) ** 2).mean()
                opt.zero_grad(set_to_none=True)
                loss.backward()
                opt.step()
                with torch.no_grad():
                    gain.clamp_(0.7, 1.4)
                    shd.clamp_(-3, 2)
                hist.append((si, it, loss_rgb.item(), loss_a.item()))
                if it % 100 == 0 or it == n_it - 1:
                    self.log(f"  stage {si} it {it:4d} rgb {loss_rgb.item():.4f} a {loss_a.item():.4f} "
                             f"dist {loss_d.item():.4f}  ({(time.time() - t_start) / (it + 1):.2f}s/it)")
        self.sigma_raw = sig.detach()
        self.albedo_raw = col.detach()
        self.shade = shd.detach()
        self.shade_grid = g_s
        self.gain = gain.detach()
        self.history = hist
        return self

    def _tv(self, grid_t, crop):
        _, _, Z, Y, X = grid_t.shape
        cz, cy, cx = min(crop, Z), min(crop, Y), min(crop, X)
        z0 = np.random.randint(0, Z - cz + 1)
        y0 = np.random.randint(0, Y - cy + 1)
        x0 = np.random.randint(0, X - cx + 1)
        g = grid_t[:, :, z0:z0 + cz, y0:y0 + cy, x0:x0 + cx]
        return ((g[:, :, 1:] - g[:, :, :-1]) ** 2).mean() + ((g[:, :, :, 1:] - g[:, :, :, :-1]) ** 2).mean() + \
            ((g[:, :, :, :, 1:] - g[:, :, :, :, :-1]) ** 2).mean()

    def _init_colour(self, g: Grid, hull: np.ndarray):
        """Mean colour of each voxel's projections (logit space), grey where unseen."""
        torch = self.torch
        P = g.centers()
        acc = np.zeros((len(P), 3))
        cnt = np.zeros(len(P))
        for v in self.train_views:
            s = v.camera.to_screen(P)
            xi = np.floor(s[:, 0]).astype(np.int64)
            yi = np.floor(s[:, 1]).astype(np.int64)
            ins = (xi >= 0) & (yi >= 0) & (xi < v.camera.width) & (yi < v.camera.height)
            px = np.zeros((len(P), 4))
            px[ins] = v.rgba[yi[ins], xi[ins]]
            acc += px[:, :3] * px[:, 3:4]
            cnt += px[:, 3]
        colr = np.where(cnt[:, None] > 0, acc / np.maximum(cnt[:, None], 1e-6), 0.5)
        colr = np.clip(colr, 0.02, 0.98)
        logit = np.log(colr / (1 - colr)).reshape(*g.shape, 3).transpose(3, 0, 1, 2)
        return torch.as_tensor(np.ascontiguousarray(logit[None]), dtype=torch.float32)

    # --- results -------------------------------------------------------------------------------------
    def density(self) -> np.ndarray:
        torch = self.torch
        F = torch.nn.functional
        sig = F.softplus(self.sigma_raw) * torch.as_tensor(self.hull, dtype=torch.float32)[None, None]
        return (sig * (4.0 / self.grid.vs))[0, 0].numpy()

    def albedo(self) -> np.ndarray:
        return (1 / (1 + np.exp(-self.albedo_raw[0].numpy()))).transpose(1, 2, 3, 0)


def solid_from_density(sigma: np.ndarray, vs: float, opacity: float = 0.5, close_iters: int = 1) -> np.ndarray:
    """Threshold per-voxel opacity, close small holes, flood-fill the exterior from the grid border and
    return the solid occupancy (exterior = False)."""
    occ = (1 - np.exp(-sigma * vs)) > opacity
    if close_iters:
        occ = ndimage.binary_closing(occ, iterations=close_iters)
    free = ~occ
    lab, _ = ndimage.label(free)
    border = set(np.unique(np.concatenate([lab[0].ravel(), lab[-1].ravel(), lab[:, 0].ravel(), lab[:, -1].ravel(),
                                           lab[:, :, 0].ravel(), lab[:, :, -1].ravel()])))
    border.discard(0)
    exterior = np.isin(lab, list(border))
    return ~exterior


def clip_below(occ: np.ndarray, grid: Grid, y: float = 0.0) -> np.ndarray:
    """Drop voxels whose centre lies below height y (silhouettes never carve below the ground plane)."""
    yc = grid.lo[1] + (np.arange(grid.shape[1]) + 0.5) * grid.vs
    out = occ.copy()
    out[:, yc < y, :] = False
    return out


def mesh_from_occupancy(occ: np.ndarray, grid: Grid, smooth: float = 0.8):
    """Marching cubes on a (smoothed) occupancy grid; returns V (n,3) in world space and F (m,3)."""
    from skimage import measure
    f = ndimage.gaussian_filter(occ.astype(np.float32), smooth) if smooth else occ.astype(np.float32)
    f = np.pad(f, 1)
    verts, faces, _, _ = measure.marching_cubes(f, 0.5)
    verts = verts - 1                                # undo the pad; verts are (z, y, x) voxel indices
    V = grid.lo + (verts[:, ::-1] + 0.5) * grid.vs
    F = faces.copy()                                 # skimage winding is outward after the (z,y,x)->(x,y,z) swap
    return V, F
