#!/usr/bin/env python3
"""BAT building (SC4Model / .dat) -> textured 3D mesh.

    python scripts/bat2mesh.py "NYBT 41 Park Avenue01.SC4Model" --out out/nybt41 [--refine] [--vs 0.3]

Stages (docs/PLAN.md): calibrated views -> visual hull [-> inverse volume rendering] -> marching cubes ->
decimation -> UV atlas -> visibility-aware bake of the original BAT pixels (+ de-lighting, night) -> export
(.glb, .obj, True3D .SC4Model) and a fidelity report (the mesh rendered with the game camera against every
BAT view: silhouette IoU and PSNR).
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402

from bat3d import bake as bk  # noqa: E402
from bat3d import export, recon  # noqa: E402
from bat3d.bat import BatFamily  # noqa: E402
from bat3d.render import TexMesh, render  # noqa: E402


def simplify(V, F, faces):
    if len(F) <= faces:
        return V, F
    import fast_simplification
    V2, F2 = fast_simplification.simplify(V.astype(np.float32), F.astype(np.int32),
                                          target_reduction=1 - faces / len(F))
    return V2.astype(np.float64), F2.astype(np.int64)


def geometry(views, vs, refine=False, iters=(400, 800), log=print):
    t = time.time()
    if refine:
        vf = recon.VolumeFit(views, vs=vs, log=log).fit(iters=iters)
        grid = vf.grid
        occ = recon.solid_from_density(vf.density(), vs) & vf.hull
    else:
        grid = recon.grid_for_views(views, vs)
        occ = recon.visual_hull(views, grid)
    occ = recon.clip_below(occ, grid, y=-0.05)          # nothing carves underground: cut at the BAT's ground
    V, F = recon.mesh_from_occupancy(occ, grid, smooth=0.7)
    log(f"geometry: {'refined' if refine else 'visual hull'} {len(F)} faces ({time.time() - t:.1f}s)")
    return V, F, occ, grid


def fidelity(atlas, colour, views, albedo=None, shading=None, rotations=None, log=print):
    """Render the textured mesh with each BAT camera and compare with the BAT view itself: silhouette IoU,
    PSNR of the baked colour, and PSNR of the de-lit albedo relit with that rotation's own BAT sun."""
    from bat3d.bake import sun_for_view
    mesh = TexMesh(atlas.V, atlas.F, atlas.UV, colour, double_sided=False)
    white = TexMesh(atlas.V, atlas.F, atlas.UV, np.ones((2, 2, 4), np.float32), double_sided=False)
    lit = None
    if albedo is not None and shading is not None:
        lit = TexMesh(atlas.V, atlas.F, atlas.UV, np.dstack([albedo, np.ones(albedo.shape[:2])]).astype(np.float32),
                      lit=True, double_sided=False)

    def psnr(img, gt, m):
        mse = ((img[m] - gt[m]) ** 2).mean() if m.any() else np.nan
        return float(10 * np.log10(1 / max(mse, 1e-10)))

    rows = []
    for v in views:
        img = render([mesh], v.camera, ss=1, background=(0, 0, 0))
        cov = render([white], v.camera, ss=1, background=(0, 0, 0))[..., 0] > 0.5
        gt_a = v.rgba[..., 3] > 0.5
        both = cov & gt_a
        row = dict(zoom=v.zoom + 1, rotation=v.rotation, iou=float(both.sum() / max((cov | gt_a).sum(), 1)),
                   psnr=psnr(img, v.rgba[..., :3], both))
        if lit is not None:
            rel = render([lit], v.camera, ss=1, background=(0, 0, 0), light_dir=sun_for_view(v.rotation),
                         ambient=shading["ambient"], sun=shading["sun"], shadows=True)
            row["psnr_relit"] = psnr(rel, v.rgba[..., :3], both)
        if rotations and v.rotation in rotations:
            vd = TexMesh(atlas.V, atlas.F, atlas.UV, rotations[v.rotation], double_sided=False)
            row["psnr_view_dependent"] = psnr(render([vd], v.camera, ss=1, background=(0, 0, 0)), v.rgba[..., :3], both)
        rows.append(row)
    z5 = [r for r in rows if r["zoom"] == 5]
    log("fidelity (zoom 5): " + "  ".join(
        f"r{r['rotation']} IoU {r['iou']:.3f} PSNR {r['psnr']:.1f}" + (f"/{r['psnr_relit']:.1f} relit" if 'psnr_relit' in r else "")
        + (f"/{r['psnr_view_dependent']:.1f} view-dep." if 'psnr_view_dependent' in r else "")
        for r in z5))
    return rows


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("packages", nargs="+", help="SC4Model/.dat files holding the BAT's S3D models and FSH textures")
    ap.add_argument("--out", required=True, help="output prefix (directory/name)")
    ap.add_argument("--instance", type=lambda s: int(s, 0), help="base instance of the model family")
    ap.add_argument("--group", type=lambda s: int(s, 0), help="group of the S3D models")
    ap.add_argument("--vs", type=float, default=0.25, help="voxel size in metres")
    ap.add_argument("--refine", action="store_true", help="carve further with inverse volume rendering")
    ap.add_argument("--iters", type=int, nargs=2, default=(400, 800))
    ap.add_argument("--faces", type=int, default=12000, help="target triangle count")
    ap.add_argument("--tex", type=int, default=1024, help="atlas size")
    ap.add_argument("--no-sc4", action="store_true", help="skip the .SC4Model export")
    ap.add_argument("--hold-out", type=int, choices=range(4), metavar="R",
                    help="build from the other three rotations only; the report still scores all views, so the "
                         "views of rotation R measure how well the model predicts a view it never saw")
    a = ap.parse_args(argv)

    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    fam = BatFamily(a.packages, a.instance, a.group)
    views = fam.views()
    print(f"{len(views)} views of family group 0x{fam.group:08x} base 0x{fam.base:08x}")
    train = [v for v in views if v.rotation != a.hold_out]
    if a.hold_out is not None:
        print(f"holding out rotation {a.hold_out}: building from {len(train)} views")
    V, F, occ, grid = geometry(train, a.vs, a.refine, tuple(a.iters))
    V, F = simplify(V, F, a.faces)
    b = bk.bake(V, F, train, size=a.tex)
    at = b.atlas
    np.savez_compressed(f"{out}_mesh.npz", V=at.V, F=at.F, UV=at.UV, occ=occ, lo=grid.lo, vs=grid.vs)
    Image.fromarray(export._u8(b.colour)).save(f"{out}_day.png")
    if b.albedo is not None:
        Image.fromarray(export._u8(b.albedo)).save(f"{out}_albedo.png")
    if b.night is not None:
        Image.fromarray(export._u8(b.night)).save(f"{out}_night.png")
    for r, img in (b.rotations or {}).items():
        Image.fromarray(export._u8(img)).save(f"{out}_day_r{r}.png")
    for r, img in (b.rotations_night or {}).items():
        Image.fromarray(export._u8(img)).save(f"{out}_night_r{r}.png")
    export.save_glb(f"{out}.glb", at.V, at.F, at.UV, b.colour)
    export.save_obj(f"{out}.obj", at.V, at.F, at.UV, b.colour, name=out.name)
    if not a.no_sc4:
        day = b.rotations if b.rotations else b.colour
        night = b.rotations_night if b.rotations_night else b.night
        export.save_sc4model(f"{out}.SC4Model", at.V, at.F, at.UV, day, night, fam.base, fam.group)
    rows = fidelity(at, b.colour, views, b.albedo, b.shading, b.rotations)
    report = dict(packages=[str(p) for p in a.packages], group=f"0x{fam.group:08x}", base=f"0x{fam.base:08x}",
                  voxel=a.vs, refine=a.refine, hold_out=a.hold_out, faces=int(len(at.F)), vertices=int(len(at.V)),
                  atlas=a.tex,
                  seconds=round(time.time() - t0, 1), fidelity=rows,
                  shading={k: [round(float(x), 4) for x in v] for k, v in (b.shading or {}).items()})
    Path(f"{out}_report.json").write_text(json.dumps(report, indent=1))
    print(f"done in {report['seconds']}s: {len(at.F)} faces -> {out}.glb / .obj / .SC4Model")


if __name__ == "__main__":
    main()
