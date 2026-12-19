#!/usr/bin/env python3
"""Fit orthographic Gaussian splats to a BAT's views (CPU), starting from a bat2mesh.py reconstruction.

Writes <out>_splats.npz, <out>_splats_r0.ply (standard 3DGS layout, rotation-0 colours) and
<out>_splats_report.json (IoU and PSNR per BAT view, as in bat2mesh's report).

    python scripts/splat_fit.py BAT.SC4Model --init out/obora_1 --out out/obora_1 --splats 60000 --iters 3000
    python scripts/splat_fit.py BAT.SC4Model --init out/obora_1 --out out/obora_1_sh --mode sh
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np  # noqa: E402
import torch  # noqa: E402
from PIL import Image  # noqa: E402

from bat3d import splat  # noqa: E402
from bat3d.bat import BatFamily  # noqa: E402


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("packages", nargs="+")
    ap.add_argument("--init", required=True, help="bat2mesh output prefix (mesh + per-rotation atlases)")
    ap.add_argument("--out", required=True)
    ap.add_argument("--mode", choices=("rot", "sh", "sun"), default="rot",
                    help="per-rotation colours, view-direction SH (vanilla 3DGS), or albedo lit by the BAT sun")
    ap.add_argument("--sh-degree", type=int, default=2)
    ap.add_argument("--splats", type=int, default=60000)
    ap.add_argument("--iters", type=int, default=3000)
    ap.add_argument("--inward", type=float, default=1.5, help="push some initial splats up to this far inside")
    ap.add_argument("--inward-frac", type=float, default=0.25)
    ap.add_argument("--flat", type=float, default=0.0, help="weight of the 2DGS-like flatness prior")
    ap.add_argument("--lam-opac", type=float, default=0.002)
    ap.add_argument("--lam-scale", type=float, default=0.002)
    ap.add_argument("--relocate-every", type=int, default=100, help="3DGS-MCMC relocation period (0: off)")
    ap.add_argument("--noise", type=float, default=0.5, help="3DGS-MCMC position noise on dying splats")
    ap.add_argument("--lr-pos", type=float, default=4e-3)
    ap.add_argument("--eval-every", type=int, default=250, help="score the zoom-5 views every N steps")
    ap.add_argument("--threads", type=int, default=4)
    ap.add_argument("--hold-out", type=int, choices=range(4), metavar="R",
                    help="fit the other three rotations only; the report still scores all views")
    a = ap.parse_args(argv)
    torch.set_num_threads(a.threads)
    t0 = time.time()
    fam = BatFamily(a.packages)
    views = fam.views()
    d = np.load(f"{a.init}_mesh.npz")
    load = lambda f: np.asarray(Image.open(f).convert("RGBA"), np.float32) / 255.0  # noqa: E731
    shading = None
    if a.mode == "sun":       # albedo atlas and bake's ambient/sun fit
        texs = [load(f"{a.init}_albedo.png")]
        shading = json.loads(Path(f"{a.init}_report.json").read_text()).get("shading")
    else:
        texs = [load(f"{a.init}_day_r{r}.png") for r in range(4)]
    sp = splat.init_from_mesh(d["V"], d["F"], d["UV"], texs, a.splats, np.random.default_rng(0), a.inward,
                              a.inward_frac, a.mode, a.sh_degree, shading)
    print(f"{len(views)} views, {len(sp)} splats from {a.init}_mesh.npz ({a.mode})", flush=True)
    train = [v for v in views if v.rotation != a.hold_out]
    hist = splat.fit(sp, train, iters=a.iters, lam_flat=a.flat, lam_opac=a.lam_opac, lam_scale=a.lam_scale,
                     relocate_every=a.relocate_every, noise=a.noise, lr_pos=a.lr_pos, eval_every=a.eval_every,
                     eval_views=views,
                     log=lambda s: print(s, flush=True))
    pruned = sp.prune()
    fit_s = time.time() - t0
    rows = splat.fidelity(sp, views)
    np.savez_compressed(f"{a.out}_splats.npz", **sp.state())
    splat.write_ply(sp, f"{a.out}_splats_r0.ply")
    z5 = [r for r in rows if r["zoom"] == 5]
    mesh = {}
    rep = Path(f"{a.init}_report.json")
    if rep.exists():
        mesh = {(r["zoom"], r["rotation"]): r for r in json.loads(rep.read_text())["fidelity"]}
    for r in z5:
        m = mesh.get((5, r["rotation"]), {})
        print(f"zoom 5 r{r['rotation']}: splats IoU {r['iou']:.3f} PSNR {r['psnr']:.1f}"
              + (f" | mesh IoU {m['iou']:.3f} PSNR (own-rotation atlas) {m.get('psnr_view_dependent', float('nan')):.1f}"
                 if m else ""))
    report = dict(packages=[str(p) for p in a.packages], init=a.init, mode=a.mode, hold_out=a.hold_out,
                  splats=len(sp), pruned=pruned,
                  iters=a.iters, seconds=round(fit_s, 1), final_l1=float(np.mean(hist[-100:])), fidelity=rows)
    Path(f"{a.out}_splats_report.json").write_text(json.dumps(report, indent=1))
    print(f"done in {fit_s:.0f}s: {len(sp)} splats -> {a.out}_splats.npz", flush=True)


if __name__ == "__main__":
    main()
