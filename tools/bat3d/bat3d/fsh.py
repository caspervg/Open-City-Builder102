"""FSH texture container (type 0x7AB50E44) decoder, vectorised with numpy.

Layout as in native/src/s3d/FSH.cpp: "SHPI", u32 size, u32 entry count, u32 directory id, then entries
(char tag[4], u32 offset). Each frame: u8 code, u24 next-attachment offset, s16 width, s16 height,
u32 misc, then pixels. Codes: 0x60 DXT1, 0x61 DXT3, 0x62 DXT5, 0x78 RGB565, 0x7D ARGB8888, 0x7E ARGB1555,
0x7F RGB888, 0x6D ARGB4444.
"""
from __future__ import annotations

import struct

import numpy as np


def _rgb565(c: np.ndarray) -> np.ndarray:
    c = c.astype(np.uint32)
    r = ((c >> 11) & 31) * 255 // 31
    g = ((c >> 5) & 63) * 255 // 63
    b = (c & 31) * 255 // 31
    return np.stack([r, g, b], axis=-1).astype(np.int32)


def _colour_blocks(blocks: np.ndarray, dxt1: bool):
    """blocks: (n, 8) uint8 colour part. Returns palette (n, 4, 4) uint8 and 2-bit indices (n, 16)."""
    c0 = blocks[:, 0].astype(np.uint16) | (blocks[:, 1].astype(np.uint16) << 8)
    c1 = blocks[:, 2].astype(np.uint16) | (blocks[:, 3].astype(np.uint16) << 8)
    p0, p1 = _rgb565(c0), _rgb565(c1)
    n = len(blocks)
    pal = np.zeros((n, 4, 4), np.int32)
    pal[:, 0, :3], pal[:, 1, :3] = p0, p1
    pal[:, :, 3] = 255
    four = (~np.bool_(dxt1)) | (c0 > c1)
    pal[:, 2, :3] = np.where(four[:, None], (2 * p0 + p1) // 3, (p0 + p1) // 2)
    pal[:, 3, :3] = np.where(four[:, None], (p0 + 2 * p1) // 3, 0)
    if dxt1:
        pal[:, 3, 3] = np.where(four, 255, 0)
    bits = blocks[:, 4:8].copy().view("<u4").reshape(-1).astype(np.uint32)
    idx = (bits[:, None] >> (2 * np.arange(16, dtype=np.uint32))[None, :]) & 3
    return pal.astype(np.uint8), idx.astype(np.int64)


def _assemble(texels: np.ndarray, w: int, h: int) -> np.ndarray:
    """texels: (bh*bw, 16, 4) in block order -> (h, w, 4) image."""
    bw, bh = (w + 3) // 4, (h + 3) // 4
    img = texels.reshape(bh, bw, 4, 4, 4).transpose(0, 2, 1, 3, 4).reshape(bh * 4, bw * 4, 4)
    return img[:h, :w]


def decode_dxt(data: bytes, w: int, h: int, kind: int) -> np.ndarray:
    bw, bh = (w + 3) // 4, (h + 3) // 4
    bsize = 8 if kind == 1 else 16
    n = bw * bh
    raw = np.frombuffer(data, np.uint8, count=n * bsize).reshape(n, bsize)
    pal, idx = _colour_blocks(raw[:, bsize - 8:], dxt1=(kind == 1))
    texels = np.take_along_axis(pal, idx[:, :, None], axis=1)          # (n, 16, 4)
    if kind == 3:
        a = raw[:, :8]
        a4 = np.stack([a & 15, a >> 4], axis=-1).reshape(n, 16)
        texels[:, :, 3] = (a4 * 17).astype(np.uint8)
    elif kind == 5:
        a0 = raw[:, 0].astype(np.int32)
        a1 = raw[:, 1].astype(np.int32)
        tab = np.zeros((n, 8), np.int32)
        tab[:, 0], tab[:, 1] = a0, a1
        k = np.arange(1, 7)
        eight = a0 > a1
        tab8 = ((7 - k)[None, :] * a0[:, None] + k[None, :] * a1[:, None]) // 7
        k5 = np.arange(1, 5)
        tab6 = ((5 - k5)[None, :] * a0[:, None] + k5[None, :] * a1[:, None]) // 5
        tab[:, 2:8] = np.where(eight[:, None], tab8, np.concatenate(
            [tab6, np.zeros((n, 1), np.int32), np.full((n, 1), 255, np.int32)], axis=1))
        bits = np.zeros(n, np.uint64)
        for j in range(6):
            bits |= raw[:, 2 + j].astype(np.uint64) << np.uint64(8 * j)
        aidx = (bits[:, None] >> (np.uint64(3) * np.arange(16, dtype=np.uint64))[None, :]) & np.uint64(7)
        texels[:, :, 3] = np.take_along_axis(tab, aidx.astype(np.int64), axis=1).astype(np.uint8)
    return _assemble(texels, w, h)


def decode_frame(code: int, px: bytes, w: int, h: int) -> np.ndarray | None:
    n = w * h
    if code == 0x60:
        return decode_dxt(px, w, h, 1)
    if code == 0x61:
        return decode_dxt(px, w, h, 3)
    if code == 0x62:
        return decode_dxt(px, w, h, 5)
    if code == 0x7D:
        a = np.frombuffer(px, np.uint8, count=4 * n).reshape(h, w, 4)
        return a[:, :, [2, 1, 0, 3]].copy()
    if code == 0x7F:
        a = np.frombuffer(px, np.uint8, count=3 * n).reshape(h, w, 3)
        out = np.full((h, w, 4), 255, np.uint8)
        out[:, :, :3] = a[:, :, [2, 1, 0]]
        return out
    if code in (0x78, 0x7E, 0x6D):
        v = np.frombuffer(px, "<u2", count=n).reshape(h, w).astype(np.uint32)
        out = np.full((h, w, 4), 255, np.uint8)
        if code == 0x78:
            out[:, :, :3] = _rgb565(v)
        elif code == 0x7E:
            out[:, :, 0] = ((v >> 10) & 31) * 255 // 31
            out[:, :, 1] = ((v >> 5) & 31) * 255 // 31
            out[:, :, 2] = (v & 31) * 255 // 31
            out[:, :, 3] = np.where(v & 0x8000, 255, 0)
        else:
            out[:, :, 0] = ((v >> 8) & 15) * 17
            out[:, :, 1] = ((v >> 4) & 15) * 17
            out[:, :, 2] = (v & 15) * 17
            out[:, :, 3] = ((v >> 12) & 15) * 17
        return out
    return None


def decode(data: bytes, frame: int = 0) -> np.ndarray | None:
    """Decode the top mip level of one frame of an FSH file to an (h, w, 4) RGBA uint8 array."""
    if data[:4] != b"SHPI":
        return None
    count = struct.unpack_from("<I", data, 8)[0]
    if frame >= count:
        return None
    _tag, off = struct.unpack_from("<4sI", data, 16 + 8 * frame)
    code = data[off]
    w, h = struct.unpack_from("<hh", data, off + 4)
    if w <= 0 or h <= 0:
        return None
    return decode_frame(code, data[off + 16:], w, h)


# ---------------------------------------------------------------------------------------------- writer

def encode_argb8888(rgba: np.ndarray, tag: bytes = b"0000") -> bytes:
    """Write a single-frame, single-mip uncompressed 32-bit FSH (code 0x7D)."""
    h, w, _ = rgba.shape
    px = rgba[:, :, [2, 1, 0, 3]].astype(np.uint8).tobytes()
    # 16-byte frame header: code + u24 next attachment, width, height, centre x/y, misc (pos + mip count)
    frame = struct.pack("<I", 0x7D) + struct.pack("<hh", w, h) + struct.pack("<II", 0, 0) + px
    header = b"SHPI" + struct.pack("<II4s", 16 + 8 + len(frame), 1, b"G264")
    return header + tag + struct.pack("<I", 24) + frame
