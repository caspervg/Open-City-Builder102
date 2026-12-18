"""ctypes wrapper around raster.c plus small helpers (attribute interpolation, texture sampling,
depth peeling)."""
from __future__ import annotations

import ctypes
import hashlib
import os
import subprocess
import tempfile
from pathlib import Path

import numpy as np

_HERE = Path(__file__).resolve().parent
_lib = None


def _load():
    global _lib
    if _lib is not None:
        return _lib
    src = _HERE / "raster.c"
    digest = hashlib.sha1(src.read_bytes()).hexdigest()[:12]
    cache = Path(os.environ.get("BAT3D_CACHE", Path(tempfile.gettempdir()) / "bat3d-cache"))
    cache.mkdir(parents=True, exist_ok=True)
    so = cache / f"raster-{digest}.so"
    if not so.exists():
        subprocess.check_call(["cc", "-O3", "-march=native", "-ffast-math", "-shared", "-fPIC", str(src),
                               "-o", str(so), "-lm"])
    lib = ctypes.CDLL(str(so))
    f = lib.bat3d_rasterize
    f.restype = ctypes.c_int
    f.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
                  ctypes.c_void_p, ctypes.c_void_p, ctypes.c_float, ctypes.c_int]
    _lib = lib
    return lib


def rasterize(screen_tris: np.ndarray, width: int, height: int, prev_depth: np.ndarray | None = None,
              eps: float = 1e-4, cull: bool = False):
    """screen_tris: (T, 3, 4) float32 [x_px, y_px, depth, w]. Returns (tri_id (H,W) int32 with -1 = empty,
    bary (H,W,2) float32, depth (H,W) float32 with inf = empty)."""
    lib = _load()
    v = np.ascontiguousarray(screen_tris, dtype=np.float32)
    z = np.full((height, width), np.inf, np.float32)
    tri = np.full((height, width), -1, np.int32)
    bary = np.zeros((height, width, 2), np.float32)
    prev = None if prev_depth is None else np.ascontiguousarray(prev_depth, dtype=np.float32)
    lib.bat3d_rasterize(width, height, len(v), v.ctypes.data, z.ctypes.data, tri.ctypes.data, bary.ctypes.data,
                        None if prev is None else prev.ctypes.data, float(eps), int(cull))
    return tri, bary, z


def interpolate(attr: np.ndarray, faces: np.ndarray, tri: np.ndarray, bary: np.ndarray) -> np.ndarray:
    """attr: (V, C) per-vertex attribute, faces: (T, 3). Returns (H, W, C) (zeros where empty)."""
    valid = tri >= 0
    out = np.zeros(tri.shape + (attr.shape[1],), np.float32)
    t = tri[valid]
    f = faces[t]
    b1 = bary[valid][:, 0:1]
    b2 = bary[valid][:, 1:2]
    out[valid] = (1 - b1 - b2) * attr[f[:, 0]] + b1 * attr[f[:, 1]] + b2 * attr[f[:, 2]]
    return out


def sample(tex: np.ndarray, uv: np.ndarray, mode: str = "bilinear", v_down: bool = True) -> np.ndarray:
    """Sample an (h, w, C) float texture at uv (..., 2) in [0,1]; v_down: v = 0 is the first row."""
    h, w = tex.shape[:2]
    x = uv[..., 0] * w - 0.5
    y = (uv[..., 1] if v_down else 1.0 - uv[..., 1]) * h - 0.5
    if mode == "nearest":
        xi = np.clip(np.floor(x + 0.5).astype(np.int64), 0, w - 1)
        yi = np.clip(np.floor(y + 0.5).astype(np.int64), 0, h - 1)
        return tex[yi, xi]
    x0 = np.floor(x).astype(np.int64)
    y0 = np.floor(y).astype(np.int64)
    fx = (x - x0)[..., None]
    fy = (y - y0)[..., None]
    x0c, x1c = np.clip(x0, 0, w - 1), np.clip(x0 + 1, 0, w - 1)
    y0c, y1c = np.clip(y0, 0, h - 1), np.clip(y0 + 1, 0, h - 1)
    return ((tex[y0c, x0c] * (1 - fx) + tex[y0c, x1c] * fx) * (1 - fy)
            + (tex[y1c, x0c] * (1 - fx) + tex[y1c, x1c] * fx) * fy)


def downsample(img: np.ndarray, k: int) -> np.ndarray:
    if k == 1:
        return img
    h, w = img.shape[:2]
    h2, w2 = h // k, w // k
    return img[:h2 * k, :w2 * k].reshape(h2, k, w2, k, *img.shape[2:]).mean(axis=(1, 3))
