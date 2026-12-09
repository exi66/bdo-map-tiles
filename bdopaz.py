"""Reading Black Desert Online's PAZ archives: just enough to pull files out of the client.

The algorithms (meta layout, ICE cipher, the payload compression) are ported from
iSayZes/BDO-PAZ-Browser (MIT, (c) 2026 SayZes), which in turn ports kukdh1/PAZ-Unpacker's
`Crypt.cpp`. The game's files are only read.

    entries = read_meta(paz_dir / "pad00000.meta")   # every file of the client
    data = read_entry(paz_dir, entry)                 # one file, decrypted and decompressed

Layout of pad00000.meta: version u32, archive count u32, per archive (id, crc, size) u32 x3,
file count u32, per file seven u32 (path hash, folder index, name index, archive number, offset,
stored size, original size), then two ICE-encrypted blocks (u32 length + bytes): the folder
paths (`first name index u32, name count u32, NUL-terminated path`) and the NUL-separated names.
"""
from __future__ import annotations

import struct
from pathlib import Path
from typing import NamedTuple

import numpy as np


class Entry(NamedTuple):
    archive: str  # "pad00123.paz"
    path: str  # internal path, forward slashes
    offset: int
    stored_size: int
    size: int


# ---- ICE cipher (8-byte key, 8 rounds; no chaining, so all blocks run at once) ----

_SMOD = [[333, 313, 505, 369], [379, 375, 319, 391], [361, 445, 451, 397], [397, 425, 395, 505]]
_SXOR = [[0x83, 0x85, 0x9B, 0xCD], [0xCC, 0xA7, 0xAD, 0x41], [0x4B, 0x2E, 0xD4, 0x33], [0xEA, 0xCB, 0x2E, 0x04]]
_PBOX = [
    0x00000001, 0x00000080, 0x00000400, 0x00002000, 0x00080000, 0x00200000, 0x01000000, 0x40000000,
    0x00000008, 0x00000020, 0x00000100, 0x00004000, 0x00010000, 0x00800000, 0x04000000, 0x20000000,
    0x00000004, 0x00000010, 0x00000200, 0x00008000, 0x00020000, 0x00400000, 0x08000000, 0x10000000,
    0x00000002, 0x00000040, 0x00000800, 0x00001000, 0x00040000, 0x00100000, 0x02000000, 0x80000000,
]
_KEYROT = [0, 1, 2, 3, 2, 1, 3, 0, 1, 3, 2, 0, 3, 1, 0, 2]
ICE_KEY = bytes([0x51, 0xF3, 0x0F, 0x11, 0x04, 0x24, 0x6A, 0x00])


def _gf_mult(a: int, b: int, m: int) -> int:
    res = 0
    while b:
        if b & 1:
            res ^= a
        a <<= 1
        b >>= 1
        if a >= 256:
            a ^= m
    return res


def _gf_exp7(b: int, m: int) -> int:
    if b == 0:
        return 0
    x = _gf_mult(b, b, m)
    x = _gf_mult(b, x, m)
    x = _gf_mult(x, x, m)
    return _gf_mult(b, x, m)


def _perm32(x: int) -> int:
    res = 0
    for p in _PBOX:
        if x & 1:
            res |= p
        x >>= 1
        if not x:
            break
    return res


def _build_sboxes() -> list[np.ndarray]:
    boxes = [[0] * 1024 for _ in range(4)]
    for i in range(1024):
        col = (i >> 1) & 0xFF
        row = (i & 1) | ((i & 0x200) >> 8)
        for n, shift in enumerate((24, 16, 8, 0)):
            boxes[n][i] = _perm32((_gf_exp7(col ^ _SXOR[n][row], _SMOD[n][row]) << shift) & 0xFFFFFFFF)
    return [np.array(b, dtype=np.uint32) for b in boxes]


def _key_schedule(key: bytes) -> list[tuple[int, int, int]]:
    sched = [[0, 0, 0] for _ in range(8)]
    kb = [((key[i * 2] << 8) | key[i * 2 + 1]) & 0xFFFF for i in range(4)][::-1]
    for i in range(8):
        kr = _KEYROT[i]
        sk = sched[i]
        for j in range(15):
            idx = j % 3
            for k in range(4):
                n = (kr + k) & 3
                bit = kb[n] & 1
                sk[idx] = ((sk[idx] << 1) | bit) & 0xFFFFFFFF
                kb[n] = ((kb[n] >> 1) | ((bit ^ 1) << 15)) & 0xFFFF
    return [tuple(s) for s in sched]


_S0, _S1, _S2, _S3 = _build_sboxes()
_DECRYPT_KEYS = _key_schedule(ICE_KEY)[::-1]
_HALF = np.dtype(">u4")


def ice_decrypt(data: bytes) -> bytes:
    """Decrypt `data` (zero-padded to 8 bytes while running, cut back after)."""
    n = len(data)
    padded = data + b"\x00" * (-n % 8)
    words = np.frombuffer(padded, dtype=_HALF).astype(np.uint32)
    left, right = words[0::2], words[1::2]
    for k0, k1, k2 in _DECRYPT_KEYS:
        tl = ((right >> 16) & 0x3FF) | (((right >> 14) | (right << 18)) & 0xFFC00)
        tr = (right & 0x3FF) | ((right << 2) & 0xFFC00)
        al = np.uint32(k2) & (tl ^ tr)
        ar = al ^ tr ^ np.uint32(k1)
        al ^= tl ^ np.uint32(k0)
        left, right = right, left ^ (_S0[al >> 10] | _S1[al & 0x3FF] | _S2[ar >> 10] | _S3[ar & 0x3FF])
    out = np.empty(words.size, dtype=_HALF)
    out[0::2] = right
    out[1::2] = left
    return out.tobytes()[:n]


# ---- payload compression ----

_U32 = struct.Struct("<I")
# Literal bytes to copy when the group header's low bits are zero, by (header & 0xF).
_LITERALS = (4, 0, 1, 0, 2, 0, 1, 0, 3, 0, 1, 0, 2, 0, 1, 0)


def _unpack(data: bytes, pos: int, last: int, size: int) -> bytes:
    """The BDO stream in data[pos:last + 1], decompressed to `size` bytes."""
    out = bytearray(size)
    o = 0
    group = 1
    out_last = size - 1
    literal_end = max(0, out_last - 10)
    unpack_u32 = _U32.unpack_from
    while True:
        while True:
            if group == 1:
                if pos + 3 > last:
                    raise ValueError("compressed stream ends inside a group header")
                group = unpack_u32(data, pos)[0]
                pos += 4
            if pos + 3 > last:
                raise ValueError("compressed stream ends early")
            head = unpack_u32(data, pos)[0]
            if not group & 1:
                break  # a literal run
            low = head & 3  # a back-reference: the low bits pick the encoding
            if low == 3:
                if (head & 0x7F) == 3:
                    back, length, pos = head >> 15, ((head >> 7) & 0xFF) + 3, pos + 4
                else:
                    back, length, pos = (head >> 7) & 0x1FFFF, ((head >> 2) & 0x1F) + 2, pos + 3
            elif low == 2:
                back, length, pos = (head & 0xFFFF) >> 6, ((head >> 2) & 0xF) + 3, pos + 2
            elif low == 1:
                back, length, pos = (head & 0xFFFF) >> 2, 3, pos + 2
            else:
                back, length, pos = (head & 0xFF) >> 2, 3, pos + 1
            if o - back < 0 or back < 3 or length > ((out_last - o - 3) & 0xFFFFFFFF):
                raise ValueError("bad back-reference")
            end = o + length
            src = o - back
            if back >= length:
                out[o:end] = out[src:src + length]
            else:  # the source overlaps the destination: it repeats its first `back` bytes
                out[o:end] = (out[src:o] * (length // back + 1))[:length]
            group >>= 1
            o = end
        if o >= literal_end:
            break
        n = _LITERALS[group & 0xF]
        out[o:o + n] = data[pos:pos + n]
        group >>= n
        o += n
        pos += n
    while o <= out_last:  # the tail, byte by byte
        if group == 1:
            pos += 4
            group = 0x80000000
        if pos > last:
            raise ValueError("compressed stream ends in the tail")
        out[o] = data[pos]
        o += 1
        pos += 1
        group >>= 1
    return bytes(out)


def _decompress(data: bytes, size: int) -> bytes:
    """Header: flags (0x01 compressed, 0x02 long), then two lengths (u32 long / u8 short)."""
    flags = data[0]
    if flags & 0x02:
        hsize, comp_len = 9, _U32.unpack_from(data, 1)[0]
    else:
        hsize, comp_len = 3, data[1]
    if flags & 0x80:
        raise ValueError("LZ4 payload (private server repack) is not supported")
    if not flags & 0x01:
        return data[hsize:hsize + size]
    return _unpack(data, hsize, min(comp_len, len(data)) - 1, size)


def read_entry(paz_dir: Path, entry: Entry) -> bytes:
    """The file's bytes: read from its archive, decrypted (not .dbss) and decompressed."""
    with open(Path(paz_dir) / entry.archive, "rb") as f:
        f.seek(entry.offset)
        raw = f.read(entry.stored_size)
    if len(raw) != entry.stored_size:
        raise ValueError(f"{entry.path}: archive is shorter than the meta says")
    if not entry.path.endswith(".dbss"):
        raw = ice_decrypt(raw)
    # A payload with a header is smaller than the file (compressed) or 9+ bytes larger (stored
    # behind the header); a plain one is the file itself, padded to 8 bytes at most.
    if entry.size > entry.stored_size or entry.stored_size >= entry.size + 9:
        raw = _decompress(raw, entry.size)
    return raw[:entry.size]


# ---- pad00000.meta ----

def read_meta(meta_path: Path) -> list[Entry]:
    """Every file of the client, from its pad00000.meta alone."""
    data = Path(meta_path).read_bytes()
    _version, archives = struct.unpack_from("<II", data, 0)
    pos = 8 + archives * 12
    (count,) = struct.unpack_from("<I", data, pos)
    pos += 4
    rows = np.frombuffer(data, dtype="<u4", count=count * 7, offset=pos).reshape(count, 7)
    pos += count * 28

    def block(at: int) -> tuple[bytes, int]:
        (length,) = struct.unpack_from("<I", data, at)
        return ice_decrypt(data[at + 4:at + 4 + length]), at + 4 + length

    folder_block, pos = block(pos)
    name_block, pos = block(pos)
    if pos != len(data):
        raise ValueError(f"{len(data) - pos} unexpected bytes after the name block")

    folders, at = [], 0
    end_of_records = len(folder_block.rstrip(b"\x00"))
    while at < end_of_records:
        end = folder_block.index(b"\x00", at + 8)
        folders.append(folder_block[at + 8:end].decode("utf-8", "replace"))
        at = end + 1
    names = [n.decode("utf-8", "replace") for n in name_block.split(b"\x00")]
    return [
        Entry(f"pad{int(a):05d}.paz", (folders[int(fo)] + names[int(na)]).replace("\\", "/"), int(off), int(st), int(sz))
        for _h, fo, na, a, off, st, sz in rows.tolist()
    ]


def client_version(meta_path: Path) -> int:
    """The client number: the first u32 of pad00000.meta."""
    with open(meta_path, "rb") as f:
        return struct.unpack("<I", f.read(4))[0]
