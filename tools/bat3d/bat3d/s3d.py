"""S3D model resource (type 0x5AD0E817): parser (and a minimal writer for True3D output).

Parsed like native/src/s3d/S3DModel.cpp (cS3DResModelFactory::SerialRead): chunks 3DMD, HEAD, VERT, INDX,
PRIM, MATS, ANIM, PROP (>= 1.1), REGP (>= 1.2). Vertex groups are returned as numpy arrays of positions
(N, 3) and texture coordinates (N, 2).
"""
from __future__ import annotations

import struct
from dataclasses import dataclass, field

import numpy as np

_STRIDES = {0x20: 0xC, 0x21: 0x18, 0x22: 0x1C, 0x23: 0x20, 0x24: 0x28, 0x25: 0x24, 0x26: 0x2C,
            1: 0x10, 2: 0x14, 3: 0x1C, 10: 0x18, 11: 0x20}


def vertex_stride(fmt: int) -> int:
    """nRZSimGL::StandardVFStride (see native/src/s3d/S3DModel.cpp). Packed formats have the top bit set
    (e.g. 0x80004001 = one position + one texture coordinate set = 20 bytes)."""
    if fmt in _STRIDES:
        return _STRIDES[fmt]
    if fmt < 0x80000000:
        return 0xC
    f = fmt
    stride = ((f >> 0xB) & 0x78) + ((f >> 8) & 0x3C) + ((f >> 6) & 0xC) + (f & 3) * 0xC
    if f & 0xF:
        stride += (((f >> 0x12) & 0xF0) + ((f >> 5) & 4) + ((f >> 3) & 4) + (f & 0x1C)
                   + (0xC if (f >> 6) & 1 else 0) + ((f >> 0x12) & 0xF) * 0xC)
    return stride


@dataclass
class VertexGroup:
    fmt: int
    stride: int
    pos: np.ndarray      # (N, 3) float32
    uv: np.ndarray       # (N, 2) float32 (zeros if the format has none)


@dataclass
class TextureRef:
    instance: int
    wrap_u: int = 0
    wrap_v: int = 0
    name: str = ""


@dataclass
class Material:
    flags: int
    alpha_func: int
    depth_func: int
    src_blend: int
    dst_blend: int
    alpha_threshold: int
    material_class: int
    textures: list[TextureRef] = field(default_factory=list)

    # flag bits as used by the game's material manager
    @property
    def alpha_test(self) -> bool:
        return bool(self.flags & 0x01)

    @property
    def blend(self) -> bool:
        return bool(self.flags & 0x08)


@dataclass
class Mesh:
    name: str
    flags: int
    frames: list[tuple[int, int, int, int]]   # (vertex, index, primitive, material) group per frame


@dataclass
class Model:
    major: int
    minor: int
    vertex_groups: list[VertexGroup]
    index_groups: list[np.ndarray]
    primitive_groups: list[list[tuple[int, int, int]]]   # (type, first, count)
    materials: list[Material]
    meshes: list[Mesh]
    frame_count: int = 1

    def triangles(self, frame: int = 0):
        """Yield (positions (N,3), uvs (N,2), triangle indices (M,3), material) per mesh for a frame."""
        for m in self.meshes:
            if not m.frames:
                continue
            vg_i, ig_i, pg_i, mat_i = m.frames[min(frame, len(m.frames) - 1)]
            vg = self.vertex_groups[vg_i]
            idx = self.index_groups[ig_i]
            tris = []
            for ptype, first, count in self.primitive_groups[pg_i]:
                if ptype != 0:          # triangle lists only (all BAT and most True3D models)
                    continue
                t = idx[first:first + count - count % 3].reshape(-1, 3)
                tris.append(t)
            if not tris:
                continue
            tris = np.concatenate(tris).astype(np.int64)
            tris = tris[(tris < len(vg.pos)).all(axis=1)]
            yield vg.pos, vg.uv, tris, self.materials[mat_i]

    def bounds(self):
        lo = np.full(3, np.inf)
        hi = np.full(3, -np.inf)
        for pos, _, tris, _ in self.triangles():
            if len(tris):
                p = pos[np.unique(tris)]
                lo = np.minimum(lo, p.min(0))
                hi = np.maximum(hi, p.max(0))
        return lo, hi


class _R:
    def __init__(self, b: bytes):
        self.b, self.p = b, 0

    def u8(self):
        v = self.b[self.p]; self.p += 1; return v

    def u16(self):
        v = struct.unpack_from("<H", self.b, self.p)[0]; self.p += 2; return v

    def s16(self):
        v = struct.unpack_from("<h", self.b, self.p)[0]; self.p += 2; return v

    def u32(self):
        v = struct.unpack_from("<I", self.b, self.p)[0]; self.p += 4; return v

    def f32(self):
        v = struct.unpack_from("<f", self.b, self.p)[0]; self.p += 4; return v

    def tag(self, t: bytes):
        got = self.b[self.p:self.p + 4]; self.p += 4
        if got != t:
            raise ValueError(f"S3D: expected {t!r}, got {got!r} at {self.p - 4}")

    def raw(self, n):
        v = self.b[self.p:self.p + n]; self.p += n
        if len(v) != n:
            raise ValueError("S3D: truncated")
        return v

    def cstr(self, n):
        return self.raw(n).split(b"\0", 1)[0].decode("latin-1")


def parse(data: bytes) -> Model:
    r = _R(data)
    r.tag(b"3DMD"); r.u32()
    r.tag(b"HEAD"); r.u32()
    major, minor = r.u16(), r.u16()
    old_vertex_format = major == 1 and minor < 4

    r.tag(b"VERT"); r.u32()
    vgs = []
    for _ in range(r.u32()):
        r.u16()                                  # flags
        count = r.u16()
        if old_vertex_format:
            fmt, stride = r.u16(), r.u16()
        else:
            fmt = r.u32()
            stride = vertex_stride(fmt)
        raw = np.frombuffer(r.raw(stride * count), dtype=np.uint8).reshape(count, stride) if count else \
            np.zeros((0, stride), np.uint8)
        pos = raw[:, 0:12].copy().view(np.float32).reshape(-1, 3) if count else np.zeros((0, 3), np.float32)
        uv_off = 16 if stride >= 24 else 12
        if stride >= uv_off + 8 and count:
            uv = raw[:, uv_off:uv_off + 8].copy().view(np.float32).reshape(-1, 2)
        else:
            uv = np.zeros((count, 2), np.float32)
        vgs.append(VertexGroup(fmt, stride, pos, uv))

    r.tag(b"INDX"); r.u32()
    igs = []
    for _ in range(r.u32()):
        r.u16()
        esize = r.u16()
        n = r.u16()
        if esize == 2 and n:
            igs.append(np.frombuffer(r.raw(2 * n), dtype=np.uint16).astype(np.int64))
        else:
            igs.append(np.zeros(0, np.int64))

    r.tag(b"PRIM"); r.u32()
    pgs = []
    for _ in range(r.u32()):
        n = r.u16()
        pgs.append([(r.u32(), r.u32(), r.u32()) for _ in range(n)])

    r.tag(b"MATS"); r.u32()
    new_tex_fields = not (major < 2 and (major != 1 or minor < 5))
    mats = []
    for _ in range(r.u32()):
        m = Material(r.u32(), r.u8(), r.u8(), r.u8(), r.u8(), r.u16(), r.u32())
        r.u8()                                   # reserved
        for _ in range(r.u8()):
            inst = r.u32()
            wu, wv = r.u8(), r.u8()
            if new_tex_fields:
                r.u8(); r.u8()                   # mag / min filter
            r.u16(); r.u16()                     # anim rate / mode
            name = r.cstr(r.u8())
            m.textures.append(TextureRef(inst, wu, wv, name))
        mats.append(m)

    r.tag(b"ANIM"); r.u32()
    frame_count = r.u16()
    r.u16(); r.u16(); r.u32(); r.f32()           # rate, play mode, flags, displacement
    meshes = []
    for _ in range(r.u16()):
        nlen = r.u8()
        flags = r.u8()
        name = r.cstr(nlen)
        frames = [struct.unpack("<4H", r.raw(8)) for _ in range(frame_count)]
        if any(f[0] >= len(vgs) or f[1] >= len(igs) or f[2] >= len(pgs) or f[3] >= len(mats) for f in frames):
            break
        meshes.append(Mesh(name, flags, frames))
    return Model(major, minor, vgs, igs, pgs, mats, meshes, frame_count)


# ---------------------------------------------------------------------------------------------- writer

def write(meshes, version=(1, 5)) -> bytes:
    """Write a static S3D model.

    meshes: list of dicts with keys pos (N,3) float, uv (N,2) float, tris (M,3) int (< 65536 vertices),
    texture (FSH instance id), alpha ('opaque' | 'cutout' | 'blend'), name.
    """
    major, minor = version
    vert, indx, prim, mats, anim = [], [], [], [], []
    for m in meshes:
        pos = np.asarray(m["pos"], np.float32)
        uv = np.asarray(m["uv"], np.float32)
        n = len(pos)
        assert n < 65536
        buf = np.concatenate([pos, uv], axis=1).astype(np.float32).tobytes()
        vert.append(struct.pack("<HHI", 0, n, 2) + buf)
        idx = np.asarray(m["tris"], np.uint16).reshape(-1)
        indx.append(struct.pack("<HHH", 0, 2, len(idx)) + idx.tobytes())
        prim.append(struct.pack("<H", 1) + struct.pack("<III", 0, 0, len(idx)))
        alpha = m.get("alpha", "opaque")
        # Material flag bits as the engine reads them (cS3DMaterialManager; dbpf-mcp's build_s3d uses the same):
        # 0x01 alpha test, 0x02 depth test, 0x08 back-face culling, 0x10 blending, 0x20 texturing, 0x80 depth writes.
        flags = 0x02 | 0x20 | (0x08 if m.get("cull", True) else 0)
        alpha_func, depth_func, src, dst, thresh = 4, 3, 1, 0, 0x7FFF      # GREATER, LEQUAL, ONE, ZERO
        if alpha == "opaque":
            flags |= 0x80
        elif alpha == "cutout":                    # as Maxis' BAT models
            flags |= 0x01 | 0x80
        elif alpha == "blend":
            flags |= 0x01 | 0x10
            src, dst, thresh = 4, 5, 0             # SRC_ALPHA, INV_SRC_ALPHA
        else:
            raise ValueError(f"alpha must be opaque, cutout or blend, not {alpha!r}")
        name = m.get("tex_name", "").encode("latin-1")[:255]
        wrap = 3 if m.get("wrap") == "repeat" else 2
        tex = struct.pack("<IBBBBHHB", m["texture"], wrap, wrap, 1, 1, 0, 0, len(name)) + name
        mats.append(struct.pack("<IBBBBHIBB", flags, alpha_func, depth_func, src, dst, thresh, 0, 0, 1) + tex)
    for i, m in enumerate(meshes):
        nm = m.get("name", f"mesh{i}").encode("latin-1")[:255]
        anim.append(struct.pack("<BB", len(nm), 0) + nm + struct.pack("<4H", i, i, i, i))

    def chunk(tag, body, count=None):
        payload = (struct.pack("<I", count) if count is not None else b"") + body
        return tag + struct.pack("<I", len(payload) + 8) + payload

    head = chunk(b"HEAD", struct.pack("<HH", major, minor))
    body = (head + chunk(b"VERT", b"".join(vert), len(vert)) + chunk(b"INDX", b"".join(indx), len(indx))
            + chunk(b"PRIM", b"".join(prim), len(prim)) + chunk(b"MATS", b"".join(mats), len(mats))
            + chunk(b"ANIM", struct.pack("<HHHIfH", 1, 0, 0, 0, 0.0, len(anim)) + b"".join(anim))
            + chunk(b"PROP", b"", 0) + chunk(b"REGP", b"", 0))
    return b"3DMD" + struct.pack("<I", len(body) + 8) + body
