"""Orthographic 3D Gaussian splatting on the CPU (PyTorch), fitted to the calibrated BAT views.

The experiment behind PLAN §5.3: can splats replace the mesh, or refine it? Under an orthographic camera a 3D
Gaussian projects exactly to a 2D Gaussian (Σ' = J Σ Jᵀ with a constant J, no EWA linearisation), so the BAT
cameras need no approximation. The image is cut into 8x8 px tiles. Each tile composites its front-most `kmax`
splats front to back, using dense tensors so that autograd supplies the backward pass (no custom kernels).

Appearance:
  rot  one RGB per rotation, because the BAT sun is locked to the view (as in the per-rotation atlases). Free
       cameras cross-fade the two nearest rotations.
  sh   spherical harmonics of the view direction (vanilla 3DGS). Orthography gives one direction per view.
  sun  one albedo per splat, lit as albedo * (ambient + sun * max(0, n.l) * visibility), with the known BAT sun
       of each rotation and the visibility from splat shadow maps (the EOGS / ShadowGS idea). The colour can no
       longer differ freely between rotations, so the geometry has to explain the differences. Free cameras
       get a sun that turns with them, as in every BAT render, so the lighting never pops.

Densification follows 3DGS-MCMC (Kheradmand et al., 2024): a fixed budget, with dead splats relocated onto live
ones and a little noise on nearly dead ones. The 2D filter and its opacity compensation follow Mip-Splatting
(Yu et al., 2024), and views coarser than `max_m_per_px` are rendered supersampled, then averaged down to
the BAT pixel.
"""
from __future__ import annotations

import math
import time

import numpy as np
import torch
import torch.nn.functional as tnf

from . import camera as cam

TILE = 8          # px; small tiles keep the per-tile splat lists short in this dense formulation
SH_C0 = 0.28209479177387814
SH_C1 = 0.4886025119029199
SH_C2 = (1.0925484305920792, -1.0925484305920792, 0.31539156525252005, -1.0925484305920792, 0.5462742152960396)


def quat_to_mat(q: torch.Tensor) -> torch.Tensor:
    q = q / q.norm(dim=-1, keepdim=True).clamp(min=1e-12)
    w, x, y, z = q.unbind(-1)
    return torch.stack([1 - 2 * (y * y + z * z), 2 * (x * y - w * z), 2 * (x * z + w * y),
                        2 * (x * y + w * z), 1 - 2 * (x * x + z * z), 2 * (y * z - w * x),
                        2 * (x * z - w * y), 2 * (y * z + w * x), 1 - 2 * (x * x + y * y)], -1).reshape(q.shape[:-1] + (3, 3))


def mat_to_quat(m: np.ndarray) -> np.ndarray:
    """(N,3,3) rotation matrices -> (N,4) quaternions (w, x, y, z)."""
    m = np.asarray(m, np.float64)
    t = np.einsum("nii->n", m)
    q = np.empty((len(m), 4))
    r = np.sqrt(np.maximum(1 + t, 1e-12)) / 2
    q[:, 0] = r
    q[:, 1] = (m[:, 2, 1] - m[:, 1, 2]) / (4 * r)
    q[:, 2] = (m[:, 0, 2] - m[:, 2, 0]) / (4 * r)
    q[:, 3] = (m[:, 1, 0] - m[:, 0, 1]) / (4 * r)
    bad = 1 + t < 1e-3                      # near 180 degrees: take the largest diagonal axis
    for i in np.nonzero(bad)[0]:
        a = int(np.argmax(np.diag(m[i])))
        b, c = (a + 1) % 3, (a + 2) % 3
        s = math.sqrt(max(1 + m[i, a, a] - m[i, b, b] - m[i, c, c], 1e-12)) * 2
        v = np.zeros(4)
        v[0] = (m[i, c, b] - m[i, b, c]) / s
        v[1 + a] = s / 4
        v[1 + b] = (m[i, b, a] + m[i, a, b]) / s
        v[1 + c] = (m[i, c, a] + m[i, a, c]) / s
        q[i] = v
    return q / np.linalg.norm(q, axis=1, keepdims=True)


def sh_colour(sh: torch.Tensor, d) -> torch.Tensor:
    """sh (N, (deg+1)^2, 3) evaluated for one unit direction d (3,), as 3DGS does (+0.5, clamped at 0)."""
    x, y, z = (float(v) for v in d)
    k = sh.shape[1]
    c = SH_C0 * sh[:, 0]
    if k > 1:
        c = c - SH_C1 * y * sh[:, 1] + SH_C1 * z * sh[:, 2] - SH_C1 * x * sh[:, 3]
    if k > 4:
        c = (c + SH_C2[0] * x * y * sh[:, 4] + SH_C2[1] * y * z * sh[:, 5]
             + SH_C2[2] * (2 * z * z - x * x - y * y) * sh[:, 6] + SH_C2[3] * x * z * sh[:, 7]
             + SH_C2[4] * (x * x - y * y) * sh[:, 8])
    return (c + 0.5).clamp(min=0)


def rotation_weights(azimuth_deg: float):
    """The two nearest rotations of a free camera azimuth (building frame) and their cross-fade weights."""
    t = ((cam.S3D_AZIMUTH_DEG - azimuth_deg) / 90.0) % 4.0
    r0 = int(math.floor(t)) % 4
    w1 = t - math.floor(t)
    return [(r0, 1 - w1), ((r0 + 1) % 4, w1)]


def camera_azimuth(camera: cam.Camera) -> float:
    b = camera.R[2]
    return math.degrees(math.atan2(b[2], b[0]))


def bat_sun(rotation: int | None = None, azimuth_deg: float | None = None) -> np.ndarray:
    """The BAT sun (towards the light, building frame) for a rotation, or for any camera azimuth with the sun
    turning with the camera as in the BAT renderer."""
    from .bake import SUN_S3D
    if rotation is not None:
        return cam.s3d_to_building(rotation) @ SUN_S3D
    return cam.ry(math.radians(cam.S3D_AZIMUTH_DEG - azimuth_deg)) @ SUN_S3D


class Splats(torch.nn.Module):
    def __init__(self, means, scales, quats, opacity, colours, mode="rot", shading=None, vis=None):
        super().__init__()
        f = lambda a: torch.as_tensor(np.asarray(a), dtype=torch.float32)  # noqa: E731
        self.mode = mode
        self.means = torch.nn.Parameter(f(means))
        self.log_scales = torch.nn.Parameter(torch.log(f(scales).clamp(min=1e-4)))
        self.quats = torch.nn.Parameter(f(quats))
        o = f(opacity).clamp(1e-4, 1 - 1e-4)
        self.opac = torch.nn.Parameter(torch.log(o / (1 - o)))
        c = f(colours)
        if mode in ("rot", "sun"):                          # rot (N,4,3) per rotation; sun (N,3) albedo
            c = c.clamp(1e-3, 1 - 1e-3)
            self.col = torch.nn.Parameter(torch.log(c / (1 - c)))
        else:                                               # (N, K, 3) SH coefficients
            self.col = torch.nn.Parameter(c)
        if mode == "sun":
            sh = shading or dict(ambient=[0.3, 0.32, 0.4], sun=[0.7, 0.68, 0.6])
            self.log_amb = torch.nn.Parameter(torch.log(f(sh["ambient"])))
            self.log_sun = torch.nn.Parameter(torch.log(f(sh["sun"])))
            self.lights = f(np.stack([bat_sun(r) for r in range(4)]))
            self.vis = f(vis) if vis is not None else torch.ones(len(c), 4)

    def __len__(self):
        return self.means.shape[0]

    def shade(self, camera: cam.Camera, light: torch.Tensor, vis: torch.Tensor) -> torch.Tensor:
        """albedo * (ambient + sun * max(0, n.l) * visibility), normals turned towards the camera."""
        n = self.normals()
        n = n * torch.where(n @ torch.as_tensor(camera.R[2], dtype=torch.float32) < 0, -1.0, 1.0)[:, None]
        ndl = (n @ light).clamp(min=0) * vis
        return torch.sigmoid(self.col) * (torch.exp(self.log_amb)[None] + torch.exp(self.log_sun)[None] * ndl[:, None])

    def colours(self, camera: cam.Camera, rotation: int | None = None, blend: bool = True) -> torch.Tensor:
        """Per-splat RGB for a camera. rot mode: the BAT rotation if given, else the nearest two cross-faded
        (or the nearest one only with blend=False). sun mode: that rotation's sun, else a camera-locked sun."""
        if self.mode == "sun":
            if rotation is not None:
                return self.shade(camera, self.lights[rotation], self.vis[:, rotation])
            light = torch.as_tensor(bat_sun(azimuth_deg=camera_azimuth(camera)), dtype=torch.float32)
            return self.shade(camera, light, sun_visibility(self, light))
        if self.mode == "rot":
            if rotation is not None:
                return torch.sigmoid(self.col[:, rotation])
            az = camera_azimuth(camera)
            if not blend:   # the nearest rotation, ties (yaw exactly +-45) resolved like compare.nearest_rotation
                r = int(math.floor((cam.S3D_AZIMUTH_DEG - az) / 90.0 + 0.5 + 1e-6)) % 4
                return torch.sigmoid(self.col[:, r])
            return sum(w * torch.sigmoid(self.col[:, r]) for r, w in rotation_weights(az) if w > 1e-4)
        return sh_colour(self.col, -camera.R[2])

    def update_visibility(self):
        with torch.no_grad():
            self.vis = torch.stack([sun_visibility(self, self.lights[r]) for r in range(4)], 1)

    def normals(self) -> torch.Tensor:
        """Unit axis of the smallest scale (the splat's surface normal)."""
        m = quat_to_mat(self.quats)
        i = torch.argmin(self.log_scales, dim=1)
        return m[torch.arange(len(self)), :, i]

    def state(self) -> dict:
        d = dict(means=self.means.detach().numpy(), scales=torch.exp(self.log_scales).detach().numpy(),
                 quats=self.quats.detach().numpy(), opacity=torch.sigmoid(self.opac).detach().numpy(),
                 mode=self.mode)
        d["colours"] = (self.col if self.mode == "sh" else torch.sigmoid(self.col)).detach().numpy()
        if self.mode == "sun":
            d.update(ambient=torch.exp(self.log_amb).detach().numpy(), sun=torch.exp(self.log_sun).detach().numpy(),
                     vis=self.vis.numpy())
        return d

    @classmethod
    def load(cls, path):
        d = np.load(path)
        mode = str(d["mode"])
        if mode == "sun":
            return cls(d["means"], d["scales"], d["quats"], d["opacity"], d["colours"], mode,
                       dict(ambient=d["ambient"], sun=d["sun"]), d["vis"])
        return cls(d["means"], d["scales"], d["quats"], d["opacity"], d["colours"], mode)

    def prune(self, min_opacity=0.005):
        keep = torch.sigmoid(self.opac).detach() >= min_opacity
        for n in ("means", "log_scales", "quats", "opac", "col"):
            setattr(self, n, torch.nn.Parameter(getattr(self, n).detach()[keep]))
        if self.mode == "sun":
            self.vis = self.vis[keep]
        return int((~keep).sum())


def rasterize(sp: Splats, camera: cam.Camera, colours: torch.Tensor, bg=(0.0, 0.0, 0.0), kmax: int = 4096,
              extras: bool = False, groups: int = 12):
    """Render splats with an orthographic camera. Returns rgb (H,W,3) composited over bg, alpha (H,W) and, with
    extras, the expected depth (H,W) and normal (H,W,3)."""
    W, H = camera.width, camera.height
    R = torch.as_tensor(camera.R, dtype=torch.float32)
    q = (sp.means - torch.as_tensor(camera.center, dtype=torch.float32)) @ R.T
    s = float(camera.scale)
    u = W / 2 + q[:, 0] / s
    v = H / 2 - q[:, 1] / s
    depth = -q[:, 2]
    M = quat_to_mat(sp.quats) * torch.exp(sp.log_scales)[:, None, :]
    J = torch.stack([R[0] / s, -R[1] / s])                       # exact: the projection is affine
    JM = torch.matmul(J, M)                                      # (N,2,3)
    S = JM @ JM.transpose(1, 2)
    a, b, c = S[:, 0, 0], S[:, 0, 1], S[:, 1, 1]
    det0 = (a * c - b * b).clamp(min=1e-12)
    a2, c2 = a + 0.3, c + 0.3                                    # 2D low-pass filter, 0.3 px^2
    det = a2 * c2 - b * b
    comp = torch.sqrt(det0 / det)                                # Mip-Splatting opacity compensation
    conA, conB, conC = c2 / det, -b / det, a2 / det
    op = torch.sigmoid(sp.opac) * comp

    N = len(sp)
    TW, TH = (W + TILE - 1) // TILE, (H + TILE - 1) // TILE
    with torch.no_grad():
        mid = 0.5 * (a2 + c2)
        lam = mid + torch.sqrt((mid * mid - det).clamp(min=0.01))
        rad = (3.0 * torch.sqrt(lam)).clamp(max=64.0)
        vis = (u + rad >= 0) & (u - rad < W) & (v + rad >= 0) & (v - rad < H) & (op >= 1 / 255)
        tx0 = torch.floor((u - rad) / TILE).clamp(0, TW - 1).long()
        tx1 = torch.floor((u + rad) / TILE).clamp(0, TW - 1).long()
        ty0 = torch.floor((v - rad) / TILE).clamp(0, TH - 1).long()
        ty1 = torch.floor((v + rad) / TILE).clamp(0, TH - 1).long()
        nx = tx1 - tx0 + 1
        n = nx * (ty1 - ty0 + 1) * vis
        total = int(n.sum())
    if total == 0:
        rgb = torch.as_tensor(bg, dtype=torch.float32).expand(H, W, 3).clone()
        z = torch.zeros(H, W)
        return (rgb, z, z, torch.zeros(H, W, 3)) if extras else (rgb, z)
    with torch.no_grad():
        gid = torch.repeat_interleave(torch.arange(N), n)
        local = torch.arange(total) - (torch.cumsum(n, 0) - n)[gid]
        tid = (ty0[gid] + local // nx[gid]) * TW + tx0[gid] + local % nx[gid]
        rank = torch.empty(N, dtype=torch.long)
        rank[torch.argsort(depth.detach())] = torch.arange(N)
        order = torch.argsort(tid * N + rank[gid])
        tid, gid = tid[order], gid[order]
        counts = torch.bincount(tid, minlength=TW * TH)
        tstart = torch.cumsum(counts, 0) - counts
        active = torch.nonzero(counts > 0).squeeze(1)
        kc = counts[active].clamp(max=kmax)
        perm = torch.argsort(kc)
    pad = lambda t, val: torch.cat([t, torch.full((1,) + t.shape[1:], val, dtype=t.dtype)])  # noqa: E731
    ue, ve = pad(u, -1e6), pad(v, -1e6)
    Ae, Be, Ce, oe = pad(conA, 1.0), pad(conB, 0.0), pad(conC, 1.0), pad(op, 0.0)
    ce = pad(colours, 0.0)
    if extras:
        de = pad(depth, 0.0)
        nr = sp.normals()
        facing = torch.where(nr @ R[2] < 0, -1.0, 1.0)            # turn each normal towards the viewer
        ne = pad(nr * facing[:, None], 0.0)
    pl = torch.arange(TILE * TILE)
    pxl, pyl = (pl % TILE).float() + 0.5, (pl // TILE).float() + 0.5
    P = TILE * TILE
    out_t, out_rgb, out_a, out_d, out_n = [], [], [], [], []
    for chunk in torch.tensor_split(perm, min(groups, len(perm))):
        if len(chunk) == 0:
            continue
        tiles = active[chunk]
        K = int(kc[chunk].max())
        ar = torch.arange(K)
        valid = ar[None, :] < kc[chunk][:, None]
        g = torch.where(valid, gid[(tstart[tiles][:, None] + ar[None, :]).clamp(max=total - 1)], N)
        px = (tiles % TW).float()[:, None] * TILE + pxl[None, :]
        py = (tiles // TW).float()[:, None] * TILE + pyl[None, :]
        dx = px[:, None, :] - ue[g][:, :, None]
        dy = py[:, None, :] - ve[g][:, :, None]
        power = -0.5 * (Ae[g][..., None] * dx * dx + Ce[g][..., None] * dy * dy) - Be[g][..., None] * dx * dy
        alpha = (oe[g][..., None] * torch.exp(power.clamp(max=0.0))).clamp(max=0.99)
        alpha = alpha * (alpha >= 1 / 255)
        logT = torch.cumsum(torch.log1p(-alpha), dim=1)
        Tb = torch.exp(torch.cat([torch.zeros(len(tiles), 1, P), logT[:, :-1]], 1))
        wgt = alpha * Tb                                          # (T,K,P)
        out_t.append(tiles)
        out_rgb.append(torch.bmm(wgt.transpose(1, 2), ce[g]))     # (T,P,3)
        out_a.append(wgt.sum(1))
        if extras:
            out_d.append(torch.bmm(wgt.transpose(1, 2), de[g][..., None])[..., 0])
            out_n.append(torch.bmm(wgt.transpose(1, 2), ne[g]))
    tiles = torch.cat(out_t)

    def assemble(parts, ch):
        canvas = torch.zeros(TW * TH, P, ch)
        canvas = canvas.index_put((tiles,), torch.cat(parts).reshape(len(tiles), P, ch))
        img = canvas.reshape(TH, TW, TILE, TILE, ch).permute(0, 2, 1, 3, 4).reshape(TH * TILE, TW * TILE, ch)
        return img[:H, :W]

    rgb = assemble(out_rgb, 3)
    acc = assemble(out_a, 1)[..., 0]
    rgb = rgb + (1 - acc)[..., None] * torch.as_tensor(bg, dtype=torch.float32)
    if not extras:
        return rgb, acc
    dep = assemble(out_d, 1)[..., 0] / acc.clamp(min=1e-6)
    nrm = assemble(out_n, 3)
    return rgb, acc, dep, nrm


def sun_visibility(sp: Splats, light, res: float = 0.12, bias: float = 0.3, tau: float = 0.08) -> torch.Tensor:
    """Per-splat sun visibility from a splat shadow map: an orthographic render along the light whose expected
    depth (where it is opaque) is compared softly with each splat's own depth. No gradient."""
    with torch.no_grad():
        lv = np.asarray(light, np.float64)
        Rl = cam.look_basis(lv / np.linalg.norm(lv))              # back = towards the light
        P = sp.means.numpy().astype(np.float64)
        q = P @ Rl.T
        lo, hi = q.min(0), q.max(0)
        W, H = int(math.ceil((hi[0] - lo[0]) / res)) + 8, int(math.ceil((hi[1] - lo[1]) / res)) + 8
        centre = ((lo + hi) / 2) @ Rl
        c = cam.Camera(Rl, centre, W, H, res, True)
        _, acc, dep, _ = rasterize(sp, c, torch.zeros(len(sp), 3), extras=True)
        D = torch.where(acc > 0.5, dep, torch.full_like(dep, float("inf")))
        qs = (sp.means - torch.as_tensor(centre, dtype=torch.float32)) @ torch.as_tensor(Rl, dtype=torch.float32).T
        xi = (W / 2 + qs[:, 0] / res).floor().long().clamp(0, W - 1)
        yi = (H / 2 - qs[:, 1] / res).floor().long().clamp(0, H - 1)
        return torch.sigmoid((D[yi, xi] + bias + qs[:, 2]) / tau)   # splat depth is -qs_z


def supersample(camera: cam.Camera, max_m_per_px: float) -> int:
    return max(1, int(math.ceil(camera.scale / max_m_per_px - 1e-6)))


def render_view(sp: Splats, camera: cam.Camera, colours, bg=(0.0, 0.0, 0.0), ss: int = 1, **kw):
    """Render at ss x the resolution and average down (premultiplied), like the BAT renderer's anti-aliasing."""
    if ss == 1:
        return rasterize(sp, camera, colours, bg, **kw)
    c2 = cam.Camera(camera.R, camera.center, camera.width * ss, camera.height * ss, camera.scale / ss, True)
    rgb, acc = rasterize(sp, c2, colours, (0.0, 0.0, 0.0), **kw)
    pool = lambda t: tnf.avg_pool2d(t.permute(2, 0, 1)[None], ss)[0].permute(1, 2, 0)  # noqa: E731
    rgb, acc = pool(rgb), pool(acc[..., None])[..., 0]
    return rgb + (1 - acc)[..., None] * torch.as_tensor(bg, dtype=torch.float32), acc


def _ssim(x, y, win=11, sigma=1.5):
    """SSIM of (H,W,3) images in [0,1]."""
    g = torch.exp(-((torch.arange(win) - win // 2).float() ** 2) / (2 * sigma * sigma))
    g = (g / g.sum())
    k = (g[:, None] * g[None, :]).expand(3, 1, win, win).contiguous()
    x, y = x.permute(2, 0, 1)[None], y.permute(2, 0, 1)[None]
    f = lambda t: tnf.conv2d(t, k, padding=win // 2, groups=3)  # noqa: E731
    mx, my = f(x), f(y)
    sxx, syy, sxy = f(x * x) - mx * mx, f(y * y) - my * my, f(x * y) - mx * my
    c1, c2 = 0.01 ** 2, 0.03 ** 2
    return (((2 * mx * my + c1) * (2 * sxy + c2)) / ((mx * mx + my * my + c1) * (sxx + syy + c2))).mean()


def init_from_mesh(V, F, UV, textures, n: int, rng: np.random.Generator, inward: float = 0.0,
                   inward_frac: float = 0.0, mode: str = "rot", sh_degree: int = 2, shading=None):
    """Splats sampled on a textured mesh: flat discs aligned with the faces, coloured from the per-rotation
    atlases (sun mode: from the albedo atlas, with bake's ambient/sun fit as `shading`). A fraction can be
    pushed up to `inward` metres inside, so the fit can choose a deeper surface."""
    V, F = np.asarray(V, np.float64), np.asarray(F)
    e1, e2 = V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]]
    cr = np.cross(e1, e2)
    area = np.linalg.norm(cr, axis=1) / 2
    nf = cr / np.maximum(2 * area[:, None], 1e-12)
    fi = rng.choice(len(F), n, p=area / area.sum())
    r1, r2 = np.sqrt(rng.random(n)), rng.random(n)
    w = np.stack([1 - r1, r1 * (1 - r2), r1 * r2], 1)
    P = np.einsum("nk,nkj->nj", w, V[F[fi]])
    uv = np.einsum("nk,nkj->nj", w, np.asarray(UV, np.float64)[F[fi]])
    nrm = nf[fi]
    k = rng.random(n) < inward_frac
    P[k] -= nrm[k] * rng.random(k.sum())[:, None] * inward
    cols = []
    for tex in textures:
        h, wd = tex.shape[:2]
        xi = np.clip((uv[:, 0] * wd).astype(int), 0, wd - 1)
        yi = np.clip((uv[:, 1] * h).astype(int), 0, h - 1)
        cols.append(tex[yi, xi, :3])
    cols = np.stack(cols, 1)                                   # (n, 4, 3), or (n, 1, 3) for an albedo
    spacing = math.sqrt(area.sum() / n)
    t1 = np.cross(nrm, np.where(np.abs(nrm[:, 1:2]) < 0.9, [[0, 1, 0]], [[1, 0, 0]]))
    t1 /= np.linalg.norm(t1, axis=1, keepdims=True)
    t2 = np.cross(nrm, t1)
    quats = mat_to_quat(np.stack([t1, t2, nrm], 2))           # columns: tangent, bitangent, normal
    scales = np.tile([spacing * 0.7, spacing * 0.7, spacing * 0.1], (n, 1))
    opac = np.full(n, 0.5)
    if mode == "rot":
        colours = cols
    elif mode == "sun":
        colours = cols.mean(1)
    else:
        colours = np.zeros((n, (sh_degree + 1) ** 2, 3))
        colours[:, 0] = (cols.mean(1) - 0.5) / SH_C0
    return Splats(P, scales, quats, opac, colours, mode, shading)


def fit(sp: Splats, views, iters: int = 3000, max_m_per_px: float = 0.15, lr_pos: float = 4e-3,
        lam_ssim: float = 0.2, lam_alpha: float = 0.5, lam_opac: float = 0.002, lam_scale: float = 0.002,
        lam_flat: float = 0.0, relocate_every: int = 100, noise: float = 0.5, seed: int = 0, log=print,
        kmax: int = 4096, eval_every: int = 0, eval_views=None):
    """Fit to the BAT views (straight-alpha RGBA). Each step renders one view, chosen with probability
    proportional to sqrt(pixels), over a random background colour so that alpha is learnt too. With
    eval_every, the zoom-5 views (of eval_views, default the training views) are scored every that many steps."""
    z5 = [v for v in (eval_views or views) if v.zoom == 4]

    def evaluate(it):
        rows = fidelity(sp, z5, max_m_per_px)
        per = "  ".join(f"r{r['rotation']} {r['psnr']:.1f}" for r in rows)
        log(f"  eval {it:5d}: zoom-5 PSNR {np.mean([r['psnr'] for r in rows]):.2f} dB ({per}), "
            f"IoU {np.mean([r['iou'] for r in rows]):.3f}")
    rng = np.random.default_rng(seed)
    torch.manual_seed(seed)
    data = []
    for v in views:
        rgba = torch.as_tensor(v.rgba)
        data.append((v, rgba[..., :3], rgba[..., 3], supersample(v.camera, max_m_per_px)))
    p = np.array([math.sqrt(v.rgba.shape[0] * v.rgba.shape[1]) for v in views])
    p /= p.sum()
    groups = [dict(params=[sp.means], lr=lr_pos), dict(params=[sp.log_scales], lr=5e-3),
              dict(params=[sp.quats], lr=1e-3), dict(params=[sp.opac], lr=5e-2),
              dict(params=[sp.col], lr=2.5e-3 if sp.mode == "sh" else 1e-2)]
    if sp.mode == "sun":
        groups.append(dict(params=[sp.log_amb, sp.log_sun], lr=2e-3))
    opt = torch.optim.Adam(groups, eps=1e-15)
    t0 = time.time()
    hist = []
    for it in range(iters):
        frac = it / max(iters - 1, 1)
        opt.param_groups[0]["lr"] = lr_pos * (0.01 ** frac)          # exponential decay to 1%
        if sp.mode == "sun" and it % 50 == 0:
            sp.update_visibility()
        v, gt_rgb, gt_a, ss = data[rng.choice(len(data), p=p)]
        bg = torch.rand(3)
        cols = sp.colours(v.camera) if sp.mode == "sh" else sp.colours(v.camera, v.rotation)
        rgb, acc = render_view(sp, v.camera, cols, bg, ss, kmax=kmax)
        gt = gt_rgb * gt_a[..., None] + (1 - gt_a[..., None]) * bg
        l1 = (rgb - gt).abs().mean()
        loss = (1 - lam_ssim) * l1 + lam_ssim * (1 - _ssim(rgb, gt)) + lam_alpha * (acc - gt_a).abs().mean()
        sc = torch.exp(sp.log_scales)
        loss = loss + lam_opac * torch.sigmoid(sp.opac).mean() + lam_scale * sc.mean()
        if lam_flat:
            loss = loss + lam_flat * sc.min(dim=1).values.mean()
        opt.zero_grad(set_to_none=True)
        loss.backward()
        opt.step()
        with torch.no_grad():
            sp.log_scales.clamp_(max=math.log(3.0))
            o = torch.sigmoid(sp.opac)
            # 3DGS-MCMC noise: nearly dead splats wander (scaled by their own covariance)
            if noise:
                gate = torch.sigmoid(-100 * (o - 0.005))[:, None]
                Mx = quat_to_mat(sp.quats) * torch.exp(sp.log_scales)[:, None, :]
                sp.means += noise * gate * (Mx @ torch.randn(len(sp), 3, 1))[..., 0]
            if relocate_every and it > 0 and it % relocate_every == 0 and it < iters - 300:
                _relocate(sp, opt, rng)
        hist.append(l1.item())
        if it % 250 == 0 or it == iters - 1:
            log(f"  it {it:5d}  L1 {np.mean(hist[-50:]):.4f}  alive {(torch.sigmoid(sp.opac) > 0.005).sum().item()}"
                f"/{len(sp)}  {time.time() - t0:.0f}s")
        if eval_every and (it % eval_every == 0 or it == iters - 1):
            evaluate(it)
    return hist


def _relocate(sp: Splats, opt, rng, thr: float = 0.005):
    o = torch.sigmoid(sp.opac)
    dead = torch.nonzero(o < thr).squeeze(1)
    alive = torch.nonzero(o >= thr).squeeze(1)
    if len(dead) == 0 or len(alive) == 0:
        return
    pr = o[alive].numpy().astype(np.float64)
    pick = rng.choice(len(alive), len(dead), p=pr / pr.sum())
    tgt = alive[torch.as_tensor(pick)]
    copies = torch.bincount(tgt, minlength=len(sp)).float() + 1
    new_o = 1 - (1 - o[tgt]) ** (1 / copies[tgt])               # MCMC: the copies together keep the opacity
    for name in ("means", "log_scales", "quats", "col"):
        t = getattr(sp, name)
        t.data[dead] = t.data[tgt]
    if sp.mode == "sun":
        sp.vis[dead] = sp.vis[tgt]
    sp.opac.data[dead] = torch.log(new_o / (1 - new_o))
    sp.opac.data[tgt] = torch.log(new_o / (1 - new_o))
    idx = torch.cat([dead, tgt])
    for group in opt.param_groups:
        for prm in group["params"]:
            st = opt.state.get(prm)
            if st and prm.shape[0] == len(sp):      # per-splat parameters only, not the global shading
                st["exp_avg"][idx] = 0
                st["exp_avg_sq"][idx] = 0


def fidelity(sp: Splats, views, max_m_per_px: float = 0.15):
    """The same metrics as bat2mesh.fidelity: silhouette IoU at alpha 0.5 and PSNR of the colour where both the
    model and the BAT are opaque (un-premultiplied), per BAT view."""
    rows = []
    with torch.no_grad():
        if sp.mode == "sun":
            sp.update_visibility()
        for v in views:
            cols = sp.colours(v.camera) if sp.mode == "sh" else sp.colours(v.camera, v.rotation)
            rgb, acc = render_view(sp, v.camera, cols, (0.0, 0.0, 0.0), supersample(v.camera, max_m_per_px))
            rgb, acc = rgb.numpy(), acc.numpy()
            m_gs, m_gt = acc > 0.5, v.rgba[..., 3] > 0.5
            both = m_gs & m_gt
            col = rgb / np.maximum(acc[..., None], 1e-6)
            mse = ((col[both] - v.rgba[..., :3][both]) ** 2).mean() if both.any() else np.nan
            rows.append(dict(zoom=v.zoom + 1, rotation=v.rotation,
                             iou=float(both.sum() / max((m_gs | m_gt).sum(), 1)),
                             psnr=float(10 * np.log10(1 / max(mse, 1e-10)))))
    return rows


def write_ply(sp: Splats, path, rotation: int = 0):
    """Standard 3DGS .ply (INRIA layout, SH degree 0) with one rotation's colours, y up as in the building frame."""
    st = sp.state()
    if sp.mode == "rot":
        cols = st["colours"][:, rotation]
    elif sp.mode == "sun":
        with torch.no_grad():
            cols = sp.colours(cam.sc4_camera(4, rotation, (0, 0, 0), 1, 1), rotation).clamp(0, 1).numpy()
    else:
        cols = st["colours"][:, 0] * SH_C0 + 0.5
    dc = (np.clip(cols, 1e-3, 1) - 0.5) / SH_C0
    o = np.clip(st["opacity"], 1e-4, 1 - 1e-4)
    rows = np.concatenate([st["means"], np.zeros_like(st["means"]), dc, np.log(o / (1 - o))[:, None],
                           np.log(st["scales"]), st["quats"]], 1).astype("<f4")
    names = ["x", "y", "z", "nx", "ny", "nz", "f_dc_0", "f_dc_1", "f_dc_2", "opacity", "scale_0", "scale_1",
             "scale_2", "rot_0", "rot_1", "rot_2", "rot_3"]
    head = "ply\nformat binary_little_endian 1.0\nelement vertex %d\n" % len(rows)
    head += "".join(f"property float {n}\n" for n in names) + "end_header\n"
    with open(path, "wb") as fh:
        fh.write(head.encode())
        fh.write(rows.tobytes())
