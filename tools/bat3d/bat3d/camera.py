"""Cameras: the exact SimCity 4 BAT/game camera and generic free cameras for novel views.

Facts used (see native/src/sc4/CameraControl.cpp and memo33/BAT4Blender):
  * orthographic projection, y up;
  * camera azimuth in the S3D frame of every BAT variant: 67.5 deg (direction (cos a, sin a) in (x, z));
  * elevation per zoom 1..5: 30, 35, 40, 45, 45 deg;
  * a 16 m cell is kViewportCellPixelWidth = 8, 16, 32, 73, 146 px wide on screen, and its on-screen width
    is 16 * (cos 22.5 + sin 22.5) m, so zoom 5 is ~6.98 px/m;
  * the S3D of rotation r holds the building turned by r * 90 deg: p_building = Ry(90 r) p_s3d with
    Ry(t): x' = x cos t + z sin t, z' = -x sin t + z cos t (checked against BAT bounds).
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

PITCH_DEG = (30.0, 35.0, 40.0, 45.0, 45.0)          # zoom 1..5 -> index 0..4
CELL_PX = (8, 16, 32, 73, 146)
CELL_SCREEN_M = 16.0 * (math.cos(math.radians(22.5)) + math.sin(math.radians(22.5)))   # 20.905 m
S3D_AZIMUTH_DEG = 67.5


def m_per_px(zoom: int) -> float:
    return CELL_SCREEN_M / CELL_PX[zoom]


def ry(theta: float) -> np.ndarray:
    c, s = math.cos(theta), math.sin(theta)
    return np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]], dtype=np.float64)


def s3d_to_building(rotation: int) -> np.ndarray:
    """3x3 matrix taking S3D coordinates of rotation variant `rotation` to the common building frame
    (= the frame of rotation 0)."""
    return ry(math.radians(90.0 * rotation))


def look_basis(back: np.ndarray, up=(0.0, 1.0, 0.0)) -> np.ndarray:
    """Rows: right, up, back (towards the viewer)."""
    back = np.asarray(back, np.float64)
    back = back / np.linalg.norm(back)
    right = np.cross(np.asarray(up, np.float64), back)
    if np.linalg.norm(right) < 1e-9:
        right = np.array([1.0, 0, 0])
    right /= np.linalg.norm(right)
    upv = np.cross(back, right)
    return np.stack([right, upv, back])


def direction(azimuth_deg: float, elevation_deg: float) -> np.ndarray:
    """Unit vector from the target towards the camera; azimuth measured from +x towards +z."""
    a, e = math.radians(azimuth_deg), math.radians(elevation_deg)
    return np.array([math.cos(a) * math.cos(e), math.sin(e), math.sin(a) * math.cos(e)])


@dataclass
class Camera:
    """A camera with rows R = (right, up, back). Orthographic: `scale` = metres per pixel.
    Perspective: `fov_y` in degrees and `eye` the camera position."""
    R: np.ndarray
    center: np.ndarray          # orthographic: world point at the image centre; perspective: the eye
    width: int
    height: int
    scale: float = 0.1
    ortho: bool = True
    fov_y: float = 40.0

    @property
    def back(self) -> np.ndarray:
        return self.R[2]

    def to_screen(self, P: np.ndarray) -> np.ndarray:
        """(N,3) world -> (N,4) [x_px, y_px, depth, w]."""
        q = (np.asarray(P, np.float64) - self.center) @ self.R.T
        out = np.empty((len(q), 4), np.float64)
        if self.ortho:
            out[:, 0] = self.width / 2 + q[:, 0] / self.scale
            out[:, 1] = self.height / 2 - q[:, 1] / self.scale
            out[:, 2] = -q[:, 2]
            out[:, 3] = 1.0
        else:
            f = 0.5 * self.height / math.tan(math.radians(self.fov_y) / 2)
            z = -q[:, 2]
            zs = np.where(np.abs(z) < 1e-6, 1e-6, z)
            out[:, 0] = self.width / 2 + f * q[:, 0] / zs
            out[:, 1] = self.height / 2 - f * q[:, 1] / zs
            out[:, 2] = z
            out[:, 3] = z
        return out

    def rays(self):
        """Per-pixel ray origins and directions (H, W, 3) in world space (pixel centres)."""
        ys, xs = np.mgrid[0:self.height, 0:self.width].astype(np.float64) + 0.5
        if self.ortho:
            o = (self.center[None, None, :]
                 + ((xs - self.width / 2) * self.scale)[..., None] * self.R[0]
                 - ((ys - self.height / 2) * self.scale)[..., None] * self.R[1])
            d = np.broadcast_to(-self.R[2], o.shape).copy()
        else:
            f = 0.5 * self.height / math.tan(math.radians(self.fov_y) / 2)
            dc = np.stack([(xs - self.width / 2) / f, -(ys - self.height / 2) / f, -np.ones_like(xs)], -1)
            d = dc @ self.R
            d /= np.linalg.norm(d, axis=-1, keepdims=True)
            o = np.broadcast_to(self.center, d.shape).copy()
        return o, d


def sc4_camera(zoom: int, rotation: int, center, width: int, height: int, building_frame: bool = True,
               scale: float | None = None, azimuth_offset: float = 0.0, pitch: float | None = None) -> Camera:
    """The game/BAT camera for a zoom (0..4) and rotation (0..3). In the building frame the camera of
    rotation r sits at azimuth 67.5 - 90 r degrees (the S3D of rotation r is the building turned by r*90)."""
    el = PITCH_DEG[zoom] if pitch is None else pitch
    back = direction(S3D_AZIMUTH_DEG + azimuth_offset, el)
    if building_frame:
        back = s3d_to_building(rotation) @ back
    return Camera(look_basis(back), np.asarray(center, np.float64), width, height,
                  m_per_px(zoom) if scale is None else scale, True)


def orbit_camera(target, azimuth_deg: float, elevation_deg: float, width: int, height: int,
                 scale: float = 0.1, ortho: bool = True, distance: float = 100.0, fov_y: float = 35.0) -> Camera:
    back = direction(azimuth_deg, elevation_deg)
    R = look_basis(back)
    target = np.asarray(target, np.float64)
    if ortho:
        return Camera(R, target, width, height, scale, True)
    return Camera(R, target + back * distance, width, height, scale, False, fov_y)
