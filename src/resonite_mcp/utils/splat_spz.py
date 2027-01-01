"""Convert a Gaussian splat PLY (3DGS layout) to SPZ version 2, stdlib only.

Resonite's StaticGaussianSplat loads SPZ but refuses a raw PLY with
"Unsupported GaussianSplat stream" (live-checked 2027-01-01).

SPZ is a gzipped 16-byte header followed by one block per attribute:
positions (24-bit fixed point), opacity, colour, size, rotation, and the
view-dependent colour (spherical harmonics). PLY splats have y down and z
forward, SPZ has y up and z back, so y and z change sign throughout.
"""

from __future__ import annotations

import gzip
import math
import struct
import sys
from array import array
from collections.abc import Callable, Iterable
from pathlib import Path

_MAGIC = 0x5053474E  # "NGSP"
_NEEDED = ("x", "y", "z", "f_dc_0", "f_dc_1", "f_dc_2", "opacity", "scale_0", "scale_1", "scale_2")
_ROTATION = ("rot_1", "rot_2", "rot_3", "rot_0")  # x, y, z, w
_DEGREES = {0: 0, 9: 1, 24: 2, 45: 3}  # f_rest_* count -> spherical harmonics degree
# How each of the 15 harmonics reacts to flipping y and z.
_HARMONIC_SIGNS = (-1, -1, 1, -1, 1, 1, -1, 1, -1, 1, -1, -1, 1, -1, 1)


class SplatError(ValueError):
    """The file is not a splat this can convert."""


def _bytes(values: Iterable[float]) -> bytes:
    return bytes([0 if v < 0 else 255 if v > 255 else int(v + 0.5) for v in values])


def _read_columns(path: Path) -> Callable[[str], array]:
    """Return a function that gives one named property of every point."""
    raw = path.read_bytes()
    head, found, _ = raw[:65536].partition(b"end_header\n")
    lines = head.decode("latin-1").splitlines()
    if not found or lines[:2] != ["ply", "format binary_little_endian 1.0"]:
        raise SplatError("only binary little-endian PLY files can be converted")
    elements = [line.split() for line in lines if line.startswith("element ")]
    properties = [line.split() for line in lines if line.startswith("property ")]
    names = [p[-1] for p in properties]
    if [e[1] for e in elements] != ["vertex"] or not {*_NEEDED, *_ROTATION} <= set(names):
        raise SplatError("this PLY holds an ordinary mesh or point cloud, not a Gaussian splat")
    if any(p[1] not in ("float", "float32") for p in properties):
        raise SplatError("this Gaussian splat uses a compressed PLY layout that is not supported")
    count, start = int(elements[0][2]), len(head) + len(found)
    body = raw[start : start + count * len(names) * 4]
    if len(body) < count * len(names) * 4:
        raise SplatError("the file is cut off")
    data = array("f", body)
    if sys.byteorder == "big":
        data.byteswap()
    columns = {name: i for i, name in enumerate(names)}

    def column(name: str) -> array:
        return data[columns[name] :: len(names)] if name in columns else array("f")

    return column


def ply_to_spz(path: str | Path) -> bytes:
    """SPZ file content. The splat stands at height 0, centred over the origin.

    Raises SplatError for anything that is not a plain 3DGS PLY.
    """
    read = _read_columns(Path(path))
    shape = [read(name) for name in (*_NEEDED, *_ROTATION)]
    keep = [i for i, values in enumerate(zip(*shape, strict=True)) if all(map(math.isfinite, values))]
    if not keep:
        raise SplatError("it has no usable points")
    x, y, z, red, green, blue, opacity, *sizes = ([c[i] for i in keep] for c in shape)
    sizes, rotation = sizes[:3], sizes[3:]

    # The outermost 2% on each side are often stray points, so they do not count for the centre and the base.
    def edges(values: list[float]) -> tuple[float, float]:
        ordered, skip = sorted(values), len(values) // 50
        return ordered[skip], ordered[-1 - skip]

    middle_x, middle_z, base = sum(edges(x)) / 2, sum(edges(z)) / 2, edges(y)[1]
    places = ([v - middle_x for v in x], [base - v for v in y], [middle_z - v for v in z])
    reach = max(max(map(abs, axis)) for axis in places)
    bits = 12
    while bits and reach * (1 << bits) >= 1 << 23:
        bits -= 1
    if reach * (1 << bits) >= 1 << 23:
        raise SplatError("it is too large")

    def interleave(columns: list[bytes]) -> bytearray:
        block = bytearray(len(keep) * len(columns))
        for i, column in enumerate(columns):
            block[i :: len(columns)] = column
        return block

    # 24-bit little-endian integers: the low three bytes of each int32, which pack as 4 bytes.
    position_bytes = []
    for axis in places:
        packed = struct.pack(f"<{len(axis)}i", *(round(v * (1 << bits)) for v in axis))
        position_bytes += [packed[k::4] for k in range(3)]

    turned = [[], [], []]
    for qx, qy, qz, qw in zip(*rotation, strict=True):
        length = math.sqrt(qx * qx + qy * qy + qz * qz + qw * qw) or 1.0
        scale = 127.5 / (-length if qw < 0 else length)
        for column, value in zip(turned, (qx, -qy, -qz), strict=True):
            column.append(value * scale + 127.5)

    blocks = [
        interleave(position_bytes),
        _bytes(255 / (1 + math.exp(-min(max(v, -50.0), 50.0))) for v in opacity),
        interleave([_bytes(v * 0.15 * 255 + 127.5 for v in c) for c in (red, green, blue)]),
        interleave([_bytes((v + 10) * 16 for v in c) for c in sizes]),
        interleave([_bytes(c) for c in turned]),
    ]

    rest = 0
    while read(f"f_rest_{rest}"):
        rest += 1
    if rest not in _DEGREES:
        raise SplatError(f"it has {rest} view-dependent colour values, which is not a known layout")
    harmonics = []
    for k in range(rest // 3):
        factor = 128 * _HARMONIC_SIGNS[k]
        for channel in range(3):
            column = read(f"f_rest_{channel * (rest // 3) + k}")
            harmonics.append(_bytes((column[i] * factor + 128 if math.isfinite(column[i]) else 128) for i in keep))
    if harmonics:
        blocks.append(interleave(harmonics))

    header = struct.pack("<IIIBBBB", _MAGIC, 2, len(keep), _DEGREES[rest], bits, 0, 0)
    return gzip.compress(header + b"".join(blocks), 6)
