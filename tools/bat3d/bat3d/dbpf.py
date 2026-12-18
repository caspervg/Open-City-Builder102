"""DBPF 1.0 package reader (SimCity 4 .dat / .SC4Model / .SC4Desc / .SC4Lot) with QFS (RefPack)
decompression.

Mirrors native/src/dbpf/DBPFReader.cpp: a 0x60-byte header, an index of 5-dword entries
(type, group, instance, offset, size) at header+0x28, and a DIR record (type 0xE86B1EEF) that lists the
compressed entries with their uncompressed size.
"""
from __future__ import annotations

import struct
from dataclasses import dataclass
from pathlib import Path

TYPE_DIR = 0xE86B1EEF
TYPE_S3D = 0x5AD0E817
TYPE_FSH = 0x7AB50E44
TYPE_EXEMPLAR = 0x6534284A
GROUP_BAT_TEXTURES = 0x1ABE787D   # default texture group of building models


@dataclass(frozen=True)
class TGI:
    type: int
    group: int
    instance: int

    def __str__(self) -> str:
        return f"{self.type:08X}-{self.group:08X}-{self.instance:08X}"


@dataclass
class Entry:
    tgi: TGI
    offset: int
    size: int
    uncompressed_size: int = 0   # 0 = stored uncompressed


def qfs_decompress(src: bytes) -> bytes:
    """Decompress a QFS stream as stored in a DBPF record: u32 compressed size, 0x10FB, u24 BE size."""
    if len(src) < 9 or src[4] != 0x10 or src[5] != 0xFB:
        raise ValueError("not a QFS stream")
    out_size = (src[6] << 16) | (src[7] << 8) | src[8]
    out = bytearray(out_size)
    p, o, n = 9, 0, len(src)
    while p < n and o < out_size:
        c = src[p]
        p += 1
        plain = copy = off = 0
        if c < 0x80:
            b1 = src[p]; p += 1
            plain = c & 3
            copy = ((c & 0x1C) >> 2) + 3
            off = (((c & 0x60) << 3) | b1) + 1
        elif c < 0xC0:
            b1, b2 = src[p], src[p + 1]; p += 2
            plain = (b1 >> 6) & 3
            copy = (c & 0x3F) + 4
            off = (((b1 & 0x3F) << 8) | b2) + 1
        elif c < 0xE0:
            b1, b2, b3 = src[p], src[p + 1], src[p + 2]; p += 3
            plain = c & 3
            copy = (((c & 0x0C) << 6) | b3) + 5
            off = (((c & 0x10) << 12) | (b1 << 8) | b2) + 1
        elif c < 0xFC:
            plain = ((c & 0x1F) << 2) + 4
        else:
            plain = c & 3
        if plain:
            out[o:o + plain] = src[p:p + plain]
            p += plain
            o += plain
        if copy:
            start = o - off
            if off >= copy:                       # non-overlapping: slice copy
                out[o:o + copy] = out[start:start + copy]
            else:                                 # overlapping run: byte by byte
                for i in range(copy):
                    out[o + i] = out[start + i]
            o += copy
    if o != out_size:
        raise ValueError(f"QFS stream ended early ({o} of {out_size} bytes)")
    return bytes(out)


class Package:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.data = self.path.read_bytes()
        if self.data[:4] != b"DBPF":
            raise ValueError(f"{path}: not a DBPF file")
        self.major, self.minor = struct.unpack_from("<II", self.data, 4)
        count, off = struct.unpack_from("<II", self.data, 0x24)
        self.entries: list[Entry] = []
        for i in range(count):
            t, g, inst, eo, es = struct.unpack_from("<5I", self.data, off + 20 * i)
            self.entries.append(Entry(TGI(t, g, inst), eo, es))
        self.by_tgi = {e.tgi: e for e in self.entries}
        for d in self.entries:
            if d.tgi.type != TYPE_DIR:
                continue
            for q in range(0, d.size - 15, 16):
                t, g, inst, usize = struct.unpack_from("<4I", self.data, d.offset + q)
                e = self.by_tgi.get(TGI(t, g, inst))
                if e is not None:
                    e.uncompressed_size = usize

    def read(self, e: Entry | TGI) -> bytes:
        if isinstance(e, TGI):
            e = self.by_tgi[e]
        raw = self.data[e.offset:e.offset + e.size]
        if e.uncompressed_size and len(raw) >= 9 and raw[4] == 0x10 and raw[5] == 0xFB:
            return qfs_decompress(raw)
        return raw

    def of_type(self, type_id: int) -> list[Entry]:
        return [e for e in self.entries if e.tgi.type == type_id]


class PackageSet:
    """Several packages searched together (later packages win, as in a Plugins folder)."""

    def __init__(self, paths):
        self.packages = [Package(p) for p in paths]
        self.index: dict[TGI, tuple[Package, Entry]] = {}
        for pk in self.packages:
            for e in pk.entries:
                self.index[e.tgi] = (pk, e)

    def find(self, t: int, g: int, i: int):
        return self.index.get(TGI(t, g, i))

    def read(self, t: int, g: int, i: int) -> bytes | None:
        hit = self.find(t, g, i)
        return None if hit is None else hit[0].read(hit[1])

    def of_type(self, type_id: int) -> list[TGI]:
        return [k for k in self.index if k.type == type_id]


def write(path: str | Path, entries) -> None:
    """Write an uncompressed DBPF 1.0 package (index version 7.0) from (TGI, bytes) pairs. No DIR record is
    needed because nothing is compressed."""
    entries = list(entries)
    out = bytearray(0x60)
    out[0:4] = b"DBPF"
    struct.pack_into("<II", out, 4, 1, 0)                       # major, minor
    index = bytearray()
    for tgi, data in entries:
        index += struct.pack("<5I", tgi.type, tgi.group, tgi.instance, len(out), len(data))
        out += data
    off = len(out)
    out += index
    struct.pack_into("<I", out, 0x20, 7)                        # index major version
    struct.pack_into("<III", out, 0x24, len(entries), off, len(index))
    struct.pack_into("<I", out, 0x3C, 0)                        # index minor version
    Path(path).write_bytes(bytes(out))
