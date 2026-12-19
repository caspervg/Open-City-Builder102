# From BAT to real 3D: research report and implementation plan

Status: proof of concept in `tools/bat3d` (Python, CPU only). It turns a BAT building from an SC4Model/.dat file
into a closed, textured mesh. That mesh holds up from any yaw and pitch and exports to glTF/OBJ and to a True3D
model package for the game. This document covers:

- what a BAT contains;
- what the literature offers;
- what the PoC does and how well it does it;
- the plan to take it to production quality.

## 1. The problem

A BAT building in SimCity 4 is not a 3D model. For each of the 5 zoom levels and 4 rotations, the BAT exporter
renders the building with the game camera. It keeps only the faces of the model that face that camera (the
"LOD"), cuts the render into tiles of at most 256 px, and maps each tile onto the LOD by projecting it from the
camera. The result looks perfect from exactly one direction per rotation.

The 3D camera DLL (memo33/sc4-3d-camera-dll) makes the game's camera yaw and pitch free (`CameraYaw`,
`CameraPitch`), but the projection stays orthographic. From any angle except the four canonical ones the LODs
come apart:

- walls disappear (they were never exported);
- the backs of the LOD faces show the front texture;
- the painted-on detail (balconies, setbacks, roof furniture) slides over the wrong geometry.

Even if the game switches to the nearest of the four rotations once the yaw has moved far enough, which is the
best case, the camera can still be up to 45° off the angle that LOD was made for. The model also pops every time
the rotation switches. Pitch is no help either: each zoom's LOD is made for one elevation. The PoC baseline is
that best case. For every camera it renders the LOD of the nearest rotation, and it still breaks up at ±45° yaw
and at low or high pitch. The goal is a real model that looks right from every angle, with the original BAT
pixels kept wherever they were seen.

## 2. What a BAT gives us

The useful observation: **a BAT is a perfectly calibrated multi-view capture.** None of it has to be estimated.

### 2.1 The camera, exactly

From the decompiled engine (`native/src/sc4/CameraControl.cpp`), cross-checked with BAT4Blender:

| zoom | pitch (elevation) | px per 16 m cell | metres per pixel |
|---|---|---|---|
| 1 | 30° | 8 | 2.613 |
| 2 | 35° | 16 | 1.307 |
| 3 | 40° | 32 | 0.653 |
| 4 | 45° | 73 | 0.286 |
| 5 | 45° | 146 | 0.143 |

- The projection is orthographic, with yaw −22.5° at every zoom. A cell's on-screen width is
  16·(cos 22.5° + sin 22.5°) = 20.905 m.
- Every rotation's S3D is stored in a frame with the camera at azimuth 67.5° and elevation = pitch.
- The S3D of rotation *r* contains the building turned by *r*·90°: `p_building = Ry(90°·r) · p_s3d`.
  This was verified on asymmetric LODs (obora 1, chlew 3).
- Instances are `base + zoom·0x100 + rotation·0x10`, with the tile in the low nibble for textures. Night
  textures are the same instance + 0x8000.

`bat3d/bat.py` refits the texture projection for every LOD slice by least squares (`uv = M·q + b` in
camera-plane metres):

- The fitted scale matches the nominal one within 0.5%.
- The residual is 0.5–1.2 texels.

Reassembled views line up pixel-exactly with the LOD geometry, so every pixel of every view is a known
orthographic ray in the building's own frame.

### 2.2 The view-locked sun

BAT4Max/BAT4Blender light the scene with a sun at (−474, −352, 575) in gmax coordinates, and the sun turns with
the camera for each rotation. In the S3D frame the sun is the fixed direction (−0.575, 0.698, 0.427): 44° up and
about 76° around from the camera. In the building frame it is therefore a different, known direction for each
rotation.

This has two consequences:

1. **The same wall has different baked lighting in different rotations.** A roof slope can be sunlit in
   rotation 0 and in shadow in rotation 1. A single "baked" texture cannot match all four rotations, and
   naive multi-view averaging smears the lighting.
2. **It is also a gift.** With 4 known light directions and known geometry, lighting can be separated from
   albedo, as in photometric stereo or satellite photogrammetry. The albedo can then be relit with any sun:
   a world-fixed sun for a free camera, or each rotation's own sun to reproduce the BAT exactly.

### 2.2.1 Two ways to texture one shape for a free camera

- **View-dependent (per rotation).** This is the practical default, in the spirit of the view-dependent texture
  mapping of Debevec's Façade (1996). The geometry is shared, and there is one atlas per rotation:
  - Atlas *r* takes rotation *r*'s own pixels wherever *r* saw the surface.
  - Everywhere else it takes the other views, relit to *r*'s sun with the fitted shading model.
  - A free camera uses the atlas of the nearest rotation. Within ±45° of a canonical angle the building is real
    3D, and at the canonical angle it reproduces the BAT, lighting and shadows included. Crossing a 45° boundary
    swaps only texture and lighting, never the shape.
  - It maps one-to-one onto the game's per-rotation S3D models (§6.1). A renderer that can blend can cross-fade
    the two nearest atlases by yaw instead of switching.
- **World-lit (one albedo).** The de-lit albedo is relit by one fixed sun, or by the renderer's own lights.
  There are no pops at all, at the cost of losing the BAT's exact look at the canonical angles. This is the
  choice for Open City Builder's own lighting (§6.2).

### 2.3 Inventory per building

- 20 RGBA views: 4 azimuths × 5 zooms. Zooms 4 and 5 share the 45° elevation, so there are 16 distinct
  directions. Only zoom 5 is sharp (0.14 m/px); zooms 1–3 mostly add silhouettes at 30/35/40°.
- 20 night views (+0x8000) when the BAT has them.
- The LOD geometry: a coarse hull, a free bounding volume.
- The exact camera and sun for every view.

What is never seen:

- surfaces hidden from all four 30–45° azimuths, such as courtyard floors, the undersides of overhangs and
  deep recesses;
- anything finer than the 0.14 m zoom-5 pixel.

## 3. Literature and libraries

A survey of recent open-access work, condensed. Every arXiv id cited here was checked against the arXiv API on
2026-12-18. †: licence or claim taken from a README, not checked further.

**No learned reconstructor accepts orthographic cameras.**

- Feed-forward multi-view models assume a central projection:
  - MapAnything (2509.13414)
  - VGGT (2503.11651) and VGGT-Ω (2605.15195)
  - DUSt3R (2312.14132) and MASt3R (2406.09756)
  - π³ (2507.13347)
  - Depth Anything 3 (2511.10647)
  - WorldMirror (2510.10726) and OmniVGGT (2511.10560)
- So do the large generators:
  - TRELLIS (2412.01506) and TRELLIS.2 (2512.14692)
  - Hunyuan3D 2.0, 2.1 and Omni (2501.12202, 2506.15442, 2509.21245)
  - SAM 3D (2511.16624)
- Feeding them a long-focal-length "almost orthographic" camera is out of distribution. Wonder3D (2310.15008)
  and Unique3D (2405.20343) work with orthographic views internally, but only at 0° elevation.

**The closest field is satellite photogrammetry.** It has the same structure: affine cameras, few views, a known
sun per image.

- S-NeRF (2104.09877) and Sat-NeRF (2203.08896) model albedo plus sun visibility under a per-image sun.
- EOGS (2412.13047), EOGS++ (2511.16542) and ShadowGS (2601.00939) do Gaussian splatting with affine cameras
  and shadow mapping from each image's sun direction.
- These are the templates for our de-lighting. gsplat (2409.06765) has an orthographic camera model if a GPU
  tier is wanted.

**Gaussian splatting specifically** (tested on BATs in §5.3):

- 3DGS (2308.04079) itself: sorted, alpha-blended anisotropic Gaussians. Under an orthographic camera the
  projection of a Gaussian is exact, which makes BATs an easy case for the renderer, not a hard one.
- Mip-Splatting (2311.16493) filters splats for the pixel size. SC4's zooms span 0.14 to 2.6 m per pixel, 18×,
  so this matters. 3DGS-MCMC (2404.09591) replaces the densification heuristics with a fixed budget.
- Few views: FSGS (2312.00451), DNGaussian (2403.06912) and CoR-GS (2405.12110) add monocular depth priors or
  co-regularisation. GaussianObject (2402.10259) starts from a visual hull, as we do.
- Surfaces and meshes: SuGaR (2311.12775), 2DGS (2403.17888), Gaussian Opacity Fields (2404.10772), PGSR
  (2406.06521, with planar priors that suit buildings) and MILo (2506.24096).
- Hybrids for thin parts: Gaussian Frosting (2403.14554, splats in a shell around a mesh), Textured Gaussians
  (2411.18625) and BBSplat (2411.08508).
- Extrapolation: Skyfall-GS (2510.15869, ECCV 2026) fits splats to satellite views and then uses diffusion to
  repair street-level views that no image saw. It is the generative counterpart for SC4's never-seen low
  angles, at GPU cost.

**Few-view object reconstruction:**

- GaussianObject (2402.10259) handles 4 views with masks and known poses, using a visual-hull init and
  diffusion repair.
- 2DGS (2403.17888) gives surface-aligned splats that mesh well.
- ReconViaGen (2510.23306), RecGen3D (2604.01479), Mix3R (2605.03359), Pixal3D (2605.10922) and GenSfM
  (2610.35522) blend reconstruction with generative priors. All of them assume perspective and self-posed
  cameras.

**Buildings and low-poly output:**

- City3D (2201.10276) fits footprint plus roof planes (2.5D), which suits most BATs.
- PolyFit (ICCV 2017) and Kinetic Shape Reconstruction (CGAL) select planes into a compact watertight mesh.
- "Low-poly Mesh Generation for Building Models" (SIGGRAPH 2022) runs silhouette visual hull → carving →
  simplification, almost exactly our stage 1. It ships only as an executable and Tencent patents appear to
  cover it†.
- Billboard clouds (Décoret 2003) and BBSplat (2411.08508) cover thin parts such as railings, trees and signs.

**Texturing and de-lighting:**

- mvs-texturing (Waechter et al., ECCV 2014; BSD) does MRF view selection plus seam levelling, the reference
  for our bake.
- IDArb (2412.12083) and MVInverse (2512.21003) decompose multi-view, multi-light captures into albedo.
- Olbedo (2602.22025) is an aerial albedo/shading dataset, the closest domain.
- Generative UV completion exists: TEXGen (2411.14740) and MV-Adapter (2412.03632). The unseen area of a BAT is
  small, though, so push-pull filling is enough for now.

**Differentiable rendering for refinement:**

- Mitsuba 3 (BSD) runs on the CPU via LLVM, has an orthographic sensor and includes Large Steps.
- PyTorch3D (BSD) has a CPU mesh rasteriser and orthographic cameras.
- nvdiffrast is GPU-only and under a non-commercial licence.

**Conclusion:** BATs need an exact-camera inverse-rendering pipeline with a physical sun model. Generative
models belong only in a GPU tier, as priors for what was never seen, and the original pixels must be baked back
on top of anything they produce.

## 4. Pipeline

| # | stage | PoC | how |
|---|---|---|---|
| 0 | decode | done | DBPF + QFS, S3D (all vertex formats), FSH (DXT1/3/5, 8888, 4444, 1555, 0565) |
| 1 | calibrate views | done | per-slice affine fit, canvas snapped to the texel lattice, building frame |
| 2 | visual hull | done | voxel carving with all 20 silhouettes, conservative (1 px + half a voxel dilation), cut at the ground |
| 3 | refinement | experiment | inverse volume rendering on CPU (§5.2); planned: photo-consistency and plane fitting (§7, M2) |
| 4 | surface | done | marching cubes, then quadric decimation (fast-simplification) |
| 5 | atlas | done | xatlas unwrap, then per-texel position and normal |
| 6 | bake | done | visibility-tested projection of the original pixels from every view, weight cosᵏ × zoom; push-pull fill of unseen texels |
| 7 | de-light | done | fit ambient + sun (RGB) on log-ratios of view pairs, with the sun direction per rotation and cast shadows from the mesh's own shadow maps; albedo = colour / shading |
| 7b | per-rotation atlases | done | one view-dependent atlas per rotation: its own pixels, the rest relit to its sun (§2.2.1) |
| 8 | night | done | the +0x8000 views baked into a night texture (blended and per rotation) |
| 9 | export | done | `.glb`, `.obj`, and a True3D `.SC4Model` (20 S3D + day and night FSH) |
| 10 | QA | done | render with each BAT camera: silhouette IoU, PSNR of the baked colour and of the relit albedo |

The whole PoC run takes 33–106 s per building on 4 CPU cores, fidelity renders included.

## 5. Results

Test assets: three freely downloadable BATs, never committed.

- "obora 1", a long barn with roof vents (wieśpack);
- "domek 25", a cottage (wieśpack);
- "NYBT 41 Park Avenue", an 86 m tower with setbacks, a recessed light court and night lights (Aaron Graham).

### 5.1 Fidelity at the canonical views

These numbers check that the reconstruction reproduces the BAT where ground truth exists: the four zoom-5 views
(means over the rotations). The free-angle renders, which are the actual goal, come from `scripts/compare.py`. They show the BAT LOD of the nearest rotation next to the
reconstruction at yaw +22.5°, +45° (the worst case, halfway between rotations) and +67.5°, at 15° and 70°
pitch, and in a 360° turntable, day and night.

| building | faces | atlas | time | IoU Z5 | IoU Z1–3 | PSNR one blended texture | PSNR relit albedo | PSNR per-rotation atlas |
|---|---|---|---|---|---|---|---|---|
| obora 1 | 8 000 | 1024² | 38 s | 0.955 | 0.897 | 19.2 dB | 24.4 dB | **29.7 dB** |
| domek 25 | 8 000 | 1024² | 33 s | 0.928 | 0.901 | 19.7 dB | 21.0 dB | **27.4 dB** |
| NYBT 41 | 20 000 | 2048² | 106 s | 0.957 | 0.923 | 20.4 dB | 22.4 dB | **27.2 dB** |

"Per-rotation atlas" is the view-dependent texture of §2.2.1, rendered at its own rotation. Times include the
fidelity renders and the four extra atlases.

What the numbers show:

- **Per-rotation atlases reproduce the BAT.** At its own canonical angle each atlas scores 26–32 dB against
  the original view, while the free-angle renders show the same shape from everywhere in between.
- **The view-locked-sun model is right.** One albedo texture, relit with each rotation's own sun and the mesh's
  own cast shadows, reproduces every rotation better than any single baked texture can. On the barn,
  rotations 1 and 3 go from 15.8 dB to 22.6 dB, because the roof slope facing the camera is in shadow there and
  lit in rotations 0 and 2. For a free camera the albedo is relit with one world-fixed sun, so the lighting stays
  consistent while orbiting.
- **The silhouettes match within the pixel footprint.** IoU 0.93–0.96 counts every anti-aliased edge pixel as
  an error.
- **Remaining errors are geometric, and they are the expected visual-hull ones:**
  - small roof furniture (vents) is extruded into ridges along the view rays;
  - the tower's recessed light court is filled in;
  - the crown has slanted facets where setbacks meet.

### 5.2 Refinement experiment (inverse volume rendering on CPU)

`recon.VolumeFit` carves the hull further by fitting density and albedo voxel grids to all 20 views. Each
rotation gets its own low-resolution log-shading grid, because the sun differs per rotation. The model uses
orthographic rays, premultiplied RGB + alpha losses, distortion and TV priors, and is coarse to fine.

On obora 1 (0.2 m voxels, 239×82×252, 169k rays, 500 iterations, 7.5 min on 4 cores):

- photometric L1 fell from 0.121 to 0.032;
- 4.7% of the hull was carved away;
- the vent ridges shrink a little, but flat surfaces pick up 1–2 voxel pits;
- smoothing the opacity before extraction trades the pits for blotches.

**Verdict: at CPU-affordable resolution this does not beat the hull on convex buildings.** The colour grid
(0.2 m) cannot hold the 0.14 m texture, so texture aliasing looks like photometric inconsistency. Stage 3 needs
methods that work at pixel resolution with a strong planar prior (M2 below), or a GPU tier.

### 5.3 Gaussian splatting experiment (orthographic 3DGS on CPU)

**Why splatting suits BATs.**

- Under an orthographic camera a 3D Gaussian projects to an exact 2D Gaussian, because the Jacobian is
  constant. The BAT cameras therefore need no approximation.
- The satellite recipe applies directly: EOGS and ShadowGS use one albedo per splat, a known sun per image, and
  shadow maps rendered from the splats themselves.

**Implementation** (`bat3d/splat.py`, `scripts/splat_fit.py`; PyTorch on the CPU, no custom kernels):

- **Rasterizer.** 8×8 px tiles. Each tile composites its splats front to back in dense tensors, and autograd
  gives the backward pass. It matches a brute-force per-pixel compositor to 2·10⁻⁷.
- **Coarse zooms.** Mip-Splatting's 2D filter. Zooms 1–4 are rendered supersampled to about 0.15 m/px and
  averaged down to the BAT pixel. A first version had neither and capped each tile at 384 splats; it lost up to
  two thirds of the alpha at the coarse zooms and diverged.
- **Densification.** 3DGS-MCMC: a fixed budget of 60 000 splats, dead ones relocated, and noise on dying ones.
- **Initialisation.** Flat splats are sampled on the hull mesh and coloured from its atlases. A quarter are
  pushed up to 1.5 m inside, so the fit can choose a deeper surface.
- **Loss.** L1 + 0.2 D-SSIM over a random background colour, plus an alpha L1, for 3000 steps.

| mode | colour of a splat | free camera |
|---|---|---|
| `rot` | one RGB per rotation | cross-fade of the two nearest rotations |
| `sun` | one albedo × (ambient + sun · max(0, n·l_r) · visibility_r), with the known BAT sun of rotation r and visibility from splat shadow maps | a sun that turns with the camera, as in the BAT renderer |
| `sh` | spherical harmonics (degree 2) of the view direction, as in vanilla 3DGS | SH evaluated for the camera |

**Results on obora 1.** Zoom 5, mean of the four rotations. Fit times are wall clock on 2 of the 4 cores, with
other fits running at the same time.

| model | IoU | PSNR at the BAT's own views | time |
|---|---|---|---|
| mesh, baked per-rotation atlases (§5.1) | 0.955 | 29.7 dB | 38 s, whole pipeline |
| mesh, the same atlases optimised against the 20 views (control) | 0.955 | 45.6 dB | + 3 min |
| splats `rot` (59 344) | 0.994 | 35.2 dB | 37 min |
| splats `sun` (58 202) | 0.994 | 33.1 dB (the mesh's relit albedo: 24.4 dB) | 64 min |
| splats `sh` (59 948), 2000 steps | 0.993 | 34.0 dB | 45 min |

Hold-out test: rotation 1 is left out, and everything is rebuilt from the other 15 views.

| model | IoU at r1 | PSNR at r1 |
|---|---|---|
| mesh, albedo relit with r1's sun | 0.851 | 15.4 dB |
| splats `sun`, lit with r1's sun | 0.870 | 14.6 dB |

Free-angle renders: `scripts/compare.py --splats`, the same sheet and turntable as §5.1, with a row of plain
shapes (`--shape`: every model shaded white by its own normals).

What the experiment shows:

- **PSNR at the BAT's own views cannot rank 3D models.** The splats beat the mesh there by 3–6 dB, but simply
  optimising the mesh's atlases against the same 20 views gains 16 dB and makes the free-angle renders *worse*
  (speckled texels that are only right from the views they were fitted to). With 4 directions and a few hundred
  thousand pixels per direction, any model with enough parameters memorises the views. Only held-out views and
  free-angle renders measure the 3D model.
- **Away from the BAT views, every splat variant looks worse than the mesh.** At +22.5°, +45°, low and high
  pitch, `rot` shows coloured speckle, `sh` shows dark blotches and SH ringing (pink and green on the walls at
  15° pitch, where the degree-2 SH extrapolate), and `sun` shows shadow blotches and needle-like floaters on the
  ridge and edges. The mesh with per-rotation atlases stays clean, because a surface can only show its texture.
  This is the known sparse-view failure of 3DGS that FSGS, DNGaussian and CoR-GS try to regularise, and it is
  worse here because the four directions are 90° apart.
- **Splatting does not fix the geometry.** The shape rows show the hull's vent ridges unchanged in every
  variant, now with noisy surfaces. When the views disagree, the cheapest fix for the optimiser is colour: a
  colour per rotation (`rot`) or a view-dependent colour (`sh`) explains the disagreement, so the positions
  have no reason to move. Even `sun`, which shares one colour across rotations, keeps the ridges: four
  directions cannot tell a thin vent from a ridge along the view ray without a surface prior.
- **The hold-out view is predicted no better than by the mesh.** With rotation 1 left out, the sun splats
  start at 18.2 dB on it (initialised from the 15-view mesh) and fall steadily while they fit the other
  rotations: 16.6 dB after 500 steps, 15.5 after 1000, 15.0 after 1500 and 14.6 after 2000. Over the same
  steps the three training rotations climb from 22.1 to 33.3 dB. The 15-view mesh, relit with r1's sun, scores
  15.4 dB. The splats' silhouette is slightly better (IoU 0.870 against 0.851) and their colour slightly
  worse. Both models get the shadowed roof slope right, because both use the known sun. The mesh shows its vent
  ridges as bright streaks, and the splats break up at the gable and the ridge. Fitting the training views
  better made the unseen view worse, which is overfitting by definition.
- **Cost.** 37–64 min of CPU per small barn against 38 s for the whole mesh pipeline. On a GPU (gsplat) a fit
  of this size takes minutes, so cost alone would not rule splats out.
- **They cannot be shipped to the original game.** The 3D camera DLL changes the camera, but the game draws
  only S3D triangle meshes. Open City Builder could add a splat pass, but it targets Vulkan 1.1 and OpenGL 3.3
  (OpenGL 4.1 at most on macOS). Splats must be sorted back to front whenever the camera moves. GPU viewers sort
  in compute shaders, which OpenGL 3.3 lacks; WebGL viewers sort on the CPU in a worker thread instead. Splats
  would also need their own LOD. At zoom 1 the barn covers about 100 pixels, so all 58 000 splats would be
  sorted and blended into them, about 500 per pixel. Opaque triangles need no sort, and the depth test makes
  overdraw cheap. Shadows, night lights, picking and depth also come for free with triangles.

**Verdict.** The mesh with per-rotation atlases stays the shipping format. Splats are a good *fitting* tool
when there are dense views; with 4 directions they need the same priors as any other method. Two parts of the
experiment are worth keeping:

1. the exact orthographic rasteriser and the camera-locked sun model (`sun` mode), which re-lights consistently
   at any yaw with no pop;
2. the hold-out protocol: leave out one rotation, rebuild, and score it. M1 adopts it as the standard test.

A splat fit becomes worth another try inside M2 as a constrained optimiser: surfels (2DGS) or planar splats
(PGSR) on the M2 planes, with photometric-stereo normals and shadow carving as losses, scored on held-out
rotations. A GPU tier (M5) could add a diffusion prior for the unseen angles, as Skyfall-GS does for
satellite views.

## 6. Getting the models into the game

### 6.1 The original game with the 3D camera DLL

The DLL only changes the camera; the game still picks the S3D for the current zoom and rotation. The exported
`.SC4Model` therefore provides the building's full True3D family:

- **S3D models:** 20 entries at the same TGIs as the BAT's LODs (group of the family, instance
  `base + zoom·0x100 + rotation·0x10`). Each holds the reconstructed mesh turned by −90°·r into that rotation's
  S3D frame, so any rotation and yaw shows the same consistent building. The exported rotation-1 bounds match
  the original rotation-1 LOD's orientation.
- **Format:** S3D 1.5, vertex format 2 (position + UV), 16-bit indices (meshes are split at 65 535 vertices).
  The material is opaque with depth test and write, back-face culling and texturing (flags 0xaa). That is the
  bit layout the engine's `cS3DMaterialManager` and dbpf-mcp's `build_s3d` use; the original LODs use the same
  plus alpha test (0xab).
- **Textures:** one view-dependent atlas per rotation in the BAT texture group 0x1ABE787D, at instance
  `base | 0xF00 | r << 4`. That zoom nibble is never used by BAT tiles. The S3D models of rotation *r* use
  atlas *r*. Each night twin is at +0x8000. When the game switches rotation as the yaw passes ±45°, only the
  texture changes, never the shape, and each canonical angle looks like the BAT.
- **Verification so far:** `scripts/s3d_check.cpp` builds against `native/src/s3d/S3DModel.cpp`, and all 20
  exported models parse with the engine's own loader. It has **not yet been loaded in the running game**; that
  is the first item of M4.
- **Lighting:** this vertex format has no normals, so the game cannot shade the model. The texture must carry
  the lighting, which is the baked day colour, or the albedo relit with whatever sun the player should see.

### 6.2 Open City Builder's own renderer

The README roadmap lists "replacing or adding buildings, props and textures from a model". A native path can load
`.glb` directly and use the **albedo** with the renderer's own lighting, shadows and ambient occlusion. That
avoids baked-in lighting entirely, and the night texture can drive emission.

## 7. Implementation plan

Effort is in developer-weeks for one person who knows the codebase.

**M1. Evaluation harness (1 wk)**

- Make synthetic BATs from known meshes: OSM-style procedural buildings, CC0 building models. Render them
  through the exact SC4 rig with the BAT sun (`render.py` already has orthographic cameras, the sun and shadow
  maps), and write real LOD + FSH files with the existing writers.
- Run the pipeline on them and score Chamfer distance, normal consistency, and PSNR/LPIPS from 24 free views.
- On real BATs, hold out the zoom 1–3 views (30/35/40°) or a whole rotation (as in §5.3), rebuild, and score
  the model on what it did not see. Scores at views a model was fitted to do not count (§5.3).
- Accept when the harness reproduces this report's numbers and gives a single score per building.

**M2. Geometry v2: a reconstruction algorithm made for BATs (3–4 wk)**

Generic methods use none of what makes a BAT special. The algorithm should be built around the cues only a
BAT has. Each cue below comes with the technique it borrows.

| cue (BAT-specific) | what it constrains | technique |
|---|---|---|
| exact orthographic cameras, 16 directions | everything: no pose estimation, and any view pair rectifies *exactly* (affine) | s2p-style affine rectification; plane sweep |
| alpha silhouettes | outer shape (an upper bound) | visual hull (done) |
| same-rotation zoom pairs (30/35/40/45°): identical lighting | depth of recesses and setbacks by direct photo-consistency, no lighting model; small 5–15° baselines | plane-sweep / PatchMatch stereo with NCC |
| cross-rotation pairs, 90° apart: different *known* suns | albedo consistency after relighting with the fitted shading model | Sat-NeRF / EOGS-style shading model |
| four known sun directions | per-texel normals where ≥3 rotations see a surface (roofs); walls get 2 constraints plus a vertical prior | photometric stereo (Woodham 1980), as in multi-date satellite photometric stereo |
| cast shadows from a known sun | occluder heights (setbacks, balconies, overhangs). Where the ground plate is visible, a building's shadow on it is its **silhouette seen from the sun**: up to four more silhouette directions per building | shadow carving (Savarese et al., IJCV 2007); ShadowGS |
| night renders (+0x8000) | lit windows are sharp, lighting-independent features that must line up across rotations: facade positions and depths | feature correspondence on the emissive layer |
| the LOD mesh and the lot | bounding volume and footprint on the 16 m grid | used as a prior and a bound |
| architecture | planar facades and roofs, Manhattan axes (BATs sit on the lot grid), vertical walls | piecewise-planar stereo (Sinha et al. 2009; Furukawa et al. 2009), PolyFit / KSR |

**Representation and solver.** Most BATs are "2.5D plus relief": a roof over a footprint, with facades that are
planar up to balconies and recesses.

1. Candidates: generate candidate planes from the hull surface, the photometric-stereo normals, the shadow
   constraints and the LOD faces.
2. Labelling: choose a plane per footprint cell and per facade cell with an MRF solved by graph cuts. The data
   term sums the cues above; the smoothness term favours few planes.
3. Shell: extrude the labelling into a watertight shell and intersect it with the hull. Exact silhouettes stay
   a hard constraint.
4. Relief: add relief as per-facade offset maps.
5. Exceptions: buildings that fail the 2.5D test (domes, overhangs, organic shapes) keep the carved voxel
   surface or go to the GPU tier (M5).

Every cue is cheap on a CPU, because cameras and suns are known in closed form.

**Uncertainty.** Every texel and cell records which cue decided it:

- own-rotation pixels;
- another rotation relit;
- inferred from a prior;
- never seen.

The view-dependent atlases already fill each rotation's unseen surfaces from the other rotations (§2.2.1). The
uncertainty map decides where generative fill (M5) is allowed, and it is shipped next to the model for QA.

**Thin parts** (railings, antennas, trees on the lot) become textured alpha-cutout cards, as billboard clouds.

**Accept:**

- on synthetic data, Chamfer error 30% below the hull and novel-view PSNR better than the hull;
- the vent ridges, light court and crown facets fixed on the three test buildings;
- each cue's contribution measured by ablation on the M1 harness.

**M3. Texture v2 (2 wk)**

- MRF view selection with seam levelling (mvs-texturing), so each face takes its sharpest zoom-5 view instead
  of a blend.
- Robust IRLS de-lighting with per-texel shadow masks (the basic version is done) and per-material ambient
  occlusion.
- Separate the ground-plate shadow from the lot texture.
- Emissive = night − night-ambient × albedo, for engines that light the model.
- Accept: relit PSNR ≥ 25 dB at all canonical views on the test set, and no visible seams in free renders.

**M4. Game integration (2 wk)**

- Load the exported family in the game with sc4-3d-camera-dll and in Open City Builder; fix whatever the engine
  objects to (material flags, texture size limits, bounds, exemplar fields).
- DXT1/DXT5 encoding: the NYBT package is 41 MB with 8888 textures and would be about 5 MB as DXT.
- A per-zoom LOD chain via UV-preserving decimation (e.g. meshoptimizer), to cut triangles at zooms 1–3.
- A CLI that converts a whole Plugins folder and leaves the exemplars alone. dbpf-grep / dbpf-mcp can find the
  model families and render QA previews (`render_s3d_png`).
- Accept: converted buildings render correctly at all yaws and pitches in both engines, at a frame-time cost
  measured on a 100-building test city.

**M5. GPU tier, optional (3–4 wk)**

- For landmarks and organic shapes: an orthographic 2DGS fit in gsplat with the sun and shadow model of §5.3
  (`sun` mode), constrained by the M2 cues, then meshed (2DGS, GOF or MILo extraction) and re-baked. §5.3
  shows that unconstrained splats overfit the four directions, so a fit must win on held-out rotations, not
  on its own views. The alternative is nvdiffrast/Mitsuba mesh refinement with Large Steps against all 20
  views.
- Generative completion of never-seen parts with TRELLIS.2 (MIT). Align it to the visual hull (yaw in 90°
  steps, scale, translation), carve it with the silhouettes, and re-bake the original pixels on top.
- Accept: hold-out PSNR above the CPU pipeline on the 10 hardest buildings of the test set.

**M6. Scale-out (ongoing)**

- Batch conversion with the QA scores from stage 10.
- Route low scores (IoU < 0.9, relit PSNR < 20 dB) to manual review or the GPU tier.

## 8. Risks and licences

- **Content rights.** Converted BATs are derivative works of their authors' models. The tool should run locally
  on a player's own plugins, and converted third-party models should not be redistributed without the author's
  permission. No game data or third-party BAT is in this repository.
- **What was never seen stays invented.** Courtyards, overhang undersides and the far side of deep recesses
  get filled colour (or generated content in M5). The QA scores only measure what the BAT shows.
- **Lighting.** BAT lighting is camera-locked, so any single texture is a compromise. Albedo + relighting is
  the fix (demonstrated here). In the original game the relit texture fixes the sun direction for good.
- **Model licences.**
  - Hunyuan3D's community licence excludes the EU, UK and South Korea and forbids training other models on its
    outputs.
  - nvdiffrast and the MoGe/DSINE weights are non-commercial.
  - Prefer MIT, BSD and Apache components: TRELLIS.2, gsplat, Mitsuba 3, xatlas, CGAL (GPL or commercial).
- **Patents.** The SIGGRAPH 2022 low-poly building method appears to be covered by Tencent patents
  (US11900544, US12094060)†. Get legal review before copying it closely; the PoC's hull + decimation is textbook
  visual-hull reconstruction.

## 9. Reproducing the PoC

```sh
cd tools/bat3d
python -m venv .venv && . .venv/bin/activate
pip install numpy scipy scikit-image pillow torch xatlas fast-simplification trimesh
python scripts/bat2mesh.py "/path/to/NYBT 41 Park Avenue01.SC4Model" --out out/nybt41 --vs 0.3 --faces 20000 --tex 2048
python scripts/compare.py  "/path/to/NYBT 41 Park Avenue01.SC4Model" --recon out/nybt41 --view-dependent --albedo --sheet out/nybt41.png --gif out/nybt41.gif
c++ -std=c++20 -I../../native/src scripts/s3d_check.cpp ../../native/src/s3d/S3DModel.cpp -o s3d_check   # parse exports
```

- `raster.c` is compiled on first use with the system C compiler. Set `BAT3D_CACHE` to choose where the
  library goes.
- `recon.VolumeFit` is used only with `bat2mesh.py --refine`.
