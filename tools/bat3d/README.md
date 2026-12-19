# bat3d

Turns a BAT building (the pre-rendered "LOD + texture slices" models of SimCity 4) into a real, closed, textured
3D model that looks right from any camera yaw and pitch, for the 3D camera DLL and for Open City Builder's own
renderer. Python, CPU only.

- **[docs/PLAN.md](docs/PLAN.md)**: research report and implementation plan. It covers what a BAT contains,
  the literature, PoC results, game integration and milestones.
- `scripts/bat2mesh.py`: BAT package → `.glb`, `.obj`, True3D `.SC4Model` and a fidelity report.
- `scripts/compare.py`: the BAT's LOD of the nearest rotation next to the reconstruction from free angles
  (sheet PNG, turntable GIF or animated WebP, day or night). `--view-dependent` adds the per-rotation
  textures, switched or cross-faded by yaw. `--splats` adds fitted Gaussian splats, and `--shape` the plain
  shapes.
- `scripts/splat_fit.py`: the Gaussian-splatting experiment (PLAN §5.3). It fits orthographic 3D Gaussians
  to the BAT views on the CPU (`bat3d/splat.py`, PyTorch), starting from a `bat2mesh.py` result. Colours are
  per rotation, lit by the BAT sun from one albedo, or vanilla SH. Writes `.npz`, a standard 3DGS `.ply`, and
  the same fidelity report. `--hold-out R` (also in `bat2mesh.py`) leaves rotation R out, to score a view the
  model never saw.
- `scripts/s3d_check.cpp`: parses S3D files with the engine's loader (`native/src/s3d/S3DModel.cpp`).

```sh
pip install -r requirements.txt
python scripts/bat2mesh.py "My Building.SC4Model" --out out/my_building
python scripts/compare.py "My Building.SC4Model" --recon out/my_building --view-dependent --albedo --sheet out/sheet.png --gif out/turntable.gif
# optional, 30-60 min on a 4-core CPU; needs torch:
python scripts/splat_fit.py "My Building.SC4Model" --init out/my_building --out out/my_building_sun --mode sun --flat 1
python scripts/compare.py "My Building.SC4Model" --recon out/my_building --view-dependent --splats out/my_building_sun_splats.npz --shape --sheet out/splats.png
```

Pipeline: exact game camera → calibrated views → visual hull → marching cubes + decimation → xatlas atlas →
bake of the original pixels with visibility → de-lighting with the BAT's view-locked sun → one day/night atlas
per rotation (its own pixels, gaps filled from the other rotations relit to its sun) → export.

Keep BAT files and converted models out of this repository. They belong to their authors.
