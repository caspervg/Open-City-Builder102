"""bat3d: turn SimCity 4 BAT buildings (pre-rendered LOD + texture slices) into real textured 3D models.

Modules: dbpf (packages), s3d / fsh (models and textures), camera (the exact game/BAT camera), bat (calibrated
views of a model family), raster / render (CPU rasteriser and comparison renderer), recon (visual hull,
inverse volume rendering, meshing), bake (atlas, texture bake, de-lighting), export (glTF, OBJ, True3D package).
See docs/PLAN.md.
"""
