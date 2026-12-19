#!/usr/bin/env python3
"""Render a BAT's own LOD next to a reconstruction from bat2mesh.py, from free camera angles.

The baseline is the best a free camera can do with the BAT itself: for every camera the LOD (and its
camera-facing texture slices) of the rotation whose canonical camera is nearest in yaw, as the game would pick
once the yaw has moved far enough. Its worst case is halfway between two rotations (yaw +-45 deg), plus a pop
whenever the rotation switches. --baseline fixed keeps the rotation-0 LOD for every camera instead.

    python scripts/compare.py BAT.SC4Model --recon out/nybt41 --sheet nybt41_sheet.png [--night] [--gif turntable.gif]
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np  # noqa: E402
from PIL import Image, ImageDraw, ImageFont  # noqa: E402

from bat3d import camera as cam  # noqa: E402
from bat3d.bat import BatFamily  # noqa: E402
from bat3d.render import TexMesh, render  # noqa: E402

# (label, azimuth, elevation) in the building frame; the game's rotation-0 camera sits at azimuth 67.5, 45 up
ANGLES = [("SC4 default view", 67.5, 45), ("yaw +22.5", 90.0, 45), ("yaw +45", 112.5, 45),
          ("yaw +67.5", 135.0, 45), ("low (15 deg), yaw +30", 97.5, 15), ("high (70 deg), yaw +45", 112.5, 70)]


def nearest_rotation(azimuth_deg: float) -> int:
    """The rotation whose canonical camera (azimuth 67.5 - 90 r in the building frame) is nearest in yaw."""
    return int(np.floor((cam.S3D_AZIMUTH_DEG - azimuth_deg) / 90.0 + 0.5)) % 4
DAY_BG, NIGHT_BG = (0.80, 0.84, 0.89), (0.06, 0.07, 0.11)


def baseline_meshes(fam: BatFamily, night=False, zoom=4, rotation=0):
    out = []
    for s in fam.slices(zoom, rotation):
        tex = s.tex_night if night and s.tex_night is not None else s.tex
        if tex is None:
            continue
        Rb = cam.s3d_to_building(rotation)
        out.append(TexMesh(s.pos @ Rb.T, s.tris, s.uv, tex.astype(np.float32) / 255.0))
    return out


def recon_mesh(prefix, night=False, albedo=False):
    d = np.load(f"{prefix}_mesh.npz")
    name = "night" if night else ("albedo" if albedo else "day")
    tex = np.asarray(Image.open(f"{prefix}_{name}.png").convert("RGBA"), np.float32) / 255.0
    return TexMesh(d["V"], d["F"], d["UV"], tex, lit=albedo, double_sided=False)


def frame(meshes, az, el, W, H, margin=1.08):
    V = np.concatenate([m.V for m in meshes])
    R = cam.look_basis(cam.direction(az, el))
    q = V @ R.T
    lo, hi = q.min(0), q.max(0)
    scale = max((hi[0] - lo[0]) / W, (hi[1] - lo[1]) / H) * margin
    centre = ((lo + hi) / 2) @ R
    return cam.Camera(R, centre, W, H, scale, True)


def label(img, text, size=15, fill=(20, 20, 20)):
    im = Image.fromarray(img)
    d = ImageDraw.Draw(im)
    try:
        font = ImageFont.load_default(size=size)
    except TypeError:
        font = ImageFont.load_default()
    d.text((6, 4), text, fill=fill, font=font)
    return np.asarray(im)


def to8(x):
    return (np.clip(x, 0, 1) * 255 + 0.5).astype(np.uint8)


class ViewDependent:
    """The reconstruction with one texture per rotation (bake.py `rotations`): a free camera shows the texture
    of the nearest rotation (what the game's per-rotation S3D models do), or cross-fades the two nearest."""

    def __init__(self, prefix, night=False):
        d = np.load(f"{prefix}_mesh.npz")
        kind = "night" if night else "day"
        self.sets = {}
        for r in range(4):
            f = Path(f"{prefix}_{kind}_r{r}.png")
            if f.exists():
                tex = np.asarray(Image.open(f).convert("RGBA"), np.float32) / 255.0
                self.sets[r] = [TexMesh(d["V"], d["F"], d["UV"], tex, double_sided=False)]
        self.mode = "nearest"

    def pick(self, az):
        r = nearest_rotation(az)
        return r, self.sets[r]

    def blend(self, az):
        t = ((cam.S3D_AZIMUTH_DEG - az) / 90.0) % 4.0
        r0 = int(np.floor(t)) % 4
        w1 = t - np.floor(t)
        return [(1 - w1, self.sets[r0]), (w1, self.sets[(r0 + 1) % 4])]


class SplatRow:
    """Gaussian splats from splat_fit.py. mode "switch" shows the nearest rotation's colours (like the per-rotation
    textures in the sheet), "blend" cross-fades the two nearest, and "shape" shows the splats' normals under a
    world-fixed sun (white, no shadows), to expose their geometry. Sun and SH splats need neither switch nor fade."""

    def __init__(self, path, mode="switch"):
        from bat3d import splat
        self.splat, self.sp, self.mode = splat, splat.Splats.load(path), mode
        self.V = self.sp.means.detach().numpy()

    def render(self, camera, bg, ss=2):
        import torch
        S, sp = self.splat, self.sp
        with torch.no_grad():
            if self.mode in ("blend", "switch"):
                rgb, _ = S.render_view(sp, camera, sp.colours(camera, blend=self.mode == "blend"), bg, ss)
                return rgb.numpy()
            c2 = cam.Camera(camera.R, camera.center, camera.width * ss, camera.height * ss, camera.scale / ss, True)
            _, acc, _, nrm = S.rasterize(sp, c2, torch.zeros(len(sp), 3), (0.0, 0.0, 0.0), extras=True)
            n = nrm / nrm.norm(dim=-1, keepdim=True).clamp(min=1e-6)
            k = 0.45 + 0.75 * (n @ torch.as_tensor(SHAPE_LIGHT, dtype=torch.float32)).clamp(min=0)
            img = (k * acc)[..., None] + (1 - acc)[..., None] * torch.as_tensor(bg, dtype=torch.float32)
            return torch.nn.functional.avg_pool2d(img.permute(2, 0, 1)[None], ss)[0].permute(1, 2, 0).numpy()


SHAPE_LIGHT = cam.direction(160, 50)
SPLAT_LABEL = {"rot": "splats, per-rotation colours", "sun": "sun splats, albedo + camera-locked sun",
               "sh": "SH splats, vanilla 3DGS colour"}


def shape_mesh(prefix):
    """The reconstruction in plain white under the same world-fixed sun as SplatRow's shape mode."""
    d = np.load(f"{prefix}_mesh.npz")
    return TexMesh(d["V"], d["F"], d["UV"], np.ones((2, 2, 4), np.float32), lit=True, double_sided=False)


class Baseline:
    """The BAT's own LODs, one set per rotation; pick() returns the set a free camera would show."""

    def __init__(self, fam, night=False, mode="nearest"):
        self.sets = {r: baseline_meshes(fam, night, rotation=r) for r in range(4)}
        self.mode = mode

    def pick(self, az):
        r = nearest_rotation(az) if self.mode == "nearest" else 0
        return r, self.sets[r]


def sheet(rows, W, H, angles=ANGLES, night=False, ss=2):
    """rows: list of (row label, meshes or Baseline, lighting kwargs). Each column's camera frames the union."""
    bg = NIGHT_BG if night else DAY_BG
    fg = (230, 230, 230) if night else (20, 20, 20)
    allm = [m for _, ms, _ in rows if isinstance(ms, list) for m in ms]
    if not allm:
        allm = [m for _, ms, _ in rows if isinstance(ms, ViewDependent) for m in ms.sets[0]]
    out_rows = []
    for rl, ms, kw in rows:
        tiles = []
        for ci, (al, az, el) in enumerate(angles):
            c = frame(allm, az, el, W, H)
            txt = (rl + " | " if ci == 0 else "") + al
            if isinstance(ms, SplatRow):
                if ms.mode == "switch" and ms.sp.mode == "rot":
                    txt += f" (col r{nearest_rotation(az)})"
                tiles.append(label(to8(ms.render(c, bg, ss)), txt, fill=fg))
                continue
            if isinstance(ms, Baseline):
                r, meshes = ms.pick(az)
                txt += f" (LOD r{r})"
            elif isinstance(ms, ViewDependent):
                r, meshes = ms.pick(az)
                txt += f" (tex r{r})"
            else:
                meshes = ms
            tiles.append(label(to8(render(meshes, c, ss=ss, background=bg, **kw)), txt, fill=fg))
        out_rows.append(np.concatenate(tiles, 1))
    return np.concatenate(out_rows, 0)


def turntable(base: Baseline, right, W, H, n=32, el=35.0, night=False, vd: ViewDependent | None = None,
              splats: SplatRow | None = None, margin=1.08):
    """Frames of a 360 deg orbit: BAT LOD of the nearest rotation | reconstruction (one texture), or with vd:
    BAT LOD | reconstruction switching to the nearest rotation's texture | cross-fading the two nearest.
    With splats: BAT LOD | mesh, cross-fade | splats, cross-fade. margin pads the framing of the reconstruction."""
    bg = NIGHT_BG if night else DAY_BG
    fg = (230, 230, 230) if night else (20, 20, 20)
    frames = []
    for k in range(n):
        az = 67.5 + 360.0 * k / n
        r, left = base.pick(az)
        ref = right if vd is None else vd.sets[0]
        c = frame(ref, az, el, W, H, margin)
        panes = [label(to8(render(left, c, ss=2, background=bg)), f"BAT LOD (rotation {r})", fill=fg)]
        if vd is None:
            panes.append(label(to8(render(right, c, ss=2, background=bg)), "reconstruction", fill=fg))
        else:
            rv, ms = vd.pick(az)
            if splats is None:
                panes.append(label(to8(render(ms, c, ss=2, background=bg)), f"rebuilt, switch (tex r{rv})", fill=fg))
            mix = sum(w * render(m, c, ss=2, background=bg) for w, m in vd.blend(az) if w > 1e-3)
            panes.append(label(to8(mix), "mesh, cross-fade" if splats else "rebuilt, cross-fade", fill=fg))
        if splats is not None:
            panes.append(label(to8(splats.render(c, bg, 2)), SPLAT_LABEL[splats.sp.mode].split(",")[0]
                               + (", cross-fade" if splats.sp.mode == "rot" else ""), fill=fg))
        frames.append(Image.fromarray(np.concatenate(panes, 1)))
    return frames


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("packages", nargs="+")
    ap.add_argument("--recon", action="append", default=[], help="bat2mesh output prefix (repeatable)")
    ap.add_argument("--names", nargs="*", help="row labels for the reconstructions")
    ap.add_argument("--sheet", help="write the comparison sheet here")
    ap.add_argument("--gif", help="write a turntable here (BAT LOD vs first reconstruction): .gif, or .webp for a "
                                  "smaller animated WebP")
    ap.add_argument("--margin", type=float, default=1.08,
                    help="turntable framing: 1 fits the reconstruction exactly; raise it for room around tall LODs")
    ap.add_argument("--night", action="store_true")
    ap.add_argument("--albedo", action="store_true", help="also show the de-lit albedo under a world-fixed sun")
    ap.add_argument("--view-dependent", action="store_true",
                    help="also show the per-rotation textures (sheet row; turntable panes switch / cross-fade)")
    ap.add_argument("--splats", action="append", default=[],
                    help="splat_fit.py output (<out>_splats.npz), repeatable: adds splat rows; the first one also "
                         "gets a turntable pane")
    ap.add_argument("--no-single", action="store_true", help="leave out the single-texture reconstruction row")
    ap.add_argument("--shape", action="store_true",
                    help="also show the plain shapes (mesh, and splats with --splats) under a world-fixed sun")
    ap.add_argument("--size", type=int, nargs=2, default=(300, 300))
    ap.add_argument("--baseline", choices=("nearest", "fixed"), default="nearest",
                    help="LOD of the nearest rotation per camera (default) or always rotation 0")
    a = ap.parse_args(argv)
    W, H = a.size
    fam = BatFamily(a.packages)
    names = a.names or [Path(p).name for p in a.recon]
    rows = [("BAT LOD", Baseline(fam, a.night, a.baseline), {})]
    vd = None
    for n, p in zip(names, a.recon):
        if not a.no_single:
            rows.append((n, [recon_mesh(p, a.night)], {}))
        if a.view_dependent:
            vd = vd or ViewDependent(p, a.night)
            rows.append((n + " (per-rotation textures)", ViewDependent(p, a.night), {}))
        if a.albedo and not a.night:
            rows.append((n + " (albedo, relit)", [recon_mesh(p, albedo=True)],
                         dict(light_dir=cam.direction(160, 50), ambient=0.55, sun=0.6)))
    srs = [SplatRow(f) for f in a.splats]
    for s in srs:
        rows.append((SPLAT_LABEL[s.sp.mode], s, {}))
    if a.shape:
        for n, p in zip(names, a.recon):
            rows.append((n + " shape", [shape_mesh(p)], dict(light_dir=SHAPE_LIGHT, shadows=False)))
        for f, s in zip(a.splats, srs):
            rows.append((SPLAT_LABEL[s.sp.mode].split(",")[0] + " shape", SplatRow(f, "shape"), {}))
    sr = SplatRow(a.splats[0], "blend") if a.splats else None
    if a.sheet:
        Image.fromarray(sheet(rows, W, H, night=a.night)).save(a.sheet)
        print("wrote", a.sheet)
    if a.gif and a.recon:
        frames = turntable(rows[0][1], rows[1][1], W, H, night=a.night, vd=vd, splats=sr, margin=a.margin)
        fmt = dict(quality=82, method=6) if a.gif.lower().endswith(".webp") else dict(optimize=True)
        frames[0].save(a.gif, save_all=True, append_images=frames[1:], duration=110, loop=0, **fmt)
        print("wrote", a.gif)


if __name__ == "__main__":
    main()
