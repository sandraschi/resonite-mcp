"""Pack a mesh-JSON mesh for ResoniteLink's binary route (importMeshRawData).

Resonite's JSON route loses texture coordinates: "uv0" is an unknown field it
ignores, and the documented "uvs" list fails with "UV channel 0 is already
configured with 0 dimensions". The binary route keeps them.

Layout, from upstream ImportMeshRawData.cs (ComputeBufferOffsets), all
little-endian 32-bit: positions, normals, tangents, colors, each UV channel,
four (bone index, weight) pairs per vertex when there are bones,
then the indices of each submesh. Blendshapes are not packed here.
"""

from __future__ import annotations

import struct
from typing import Any


def _channels(vertex: dict[str, Any]) -> list[dict[str, Any]]:
    """UV channels of a vertex: our "uv0" key, or upstream's "uvs" list."""
    return vertex.get("uvs") or ([vertex["uv0"]] if "uv0" in vertex else [])


def _indices(submesh: dict[str, Any]) -> tuple[dict[str, Any], list[int]]:
    """Header entry and flat index list of one submesh."""
    kind = submesh.get("$type")
    if kind == "points":
        flat = submesh["vertexIndices"]
        return {"$type": "points", "pointCount": len(flat)}, flat
    if kind == "triangles":
        flat = [t[k] for t in submesh["triangles"] for k in ("vertex0Index", "vertex1Index", "vertex2Index")]
    elif kind == "trianglesFlat":
        flat = submesh["vertexIndices"]
    else:
        raise ValueError(f"Unknown submesh type {kind!r}")
    if len(flat) % 3:
        raise ValueError(f"{len(flat)} triangle indices, not a multiple of 3")
    return {"$type": "triangles", "triangleCount": len(flat) // 3}, flat


def _bone_weights(vertex: dict[str, Any]) -> list[float]:
    """Exactly four (bone, weight) pairs, strongest first, adding up to 1: uneven counts garble the skin."""
    strongest = sorted(vertex.get("boneWeights") or [], key=lambda b: -b["weight"])[:4]
    total = sum(b["weight"] for b in strongest)
    if not total:
        strongest, total = [{"boneIndex": 0, "weight": 1.0}], 1.0
    pairs = [v for b in strongest for v in (b["boneIndex"], b["weight"] / total)]
    return pairs + [0, 0.0] * (4 - len(strongest))


def pack_mesh(
    vertices: list[dict[str, Any]], submeshes: list[dict[str, Any]], bones: list[dict[str, Any]] | None = None
) -> tuple[dict[str, Any], bytes]:
    """Return (message fields, binary payload). Raises ValueError for a bad mesh.

    An attribute is sent when any vertex has it; vertices without it get zeros.
    `bones` are {"name", "bindPose"} with INVERSE bind matrices.
    """
    if any("position" not in v for v in vertices):
        raise ValueError("Every vertex needs a position")

    payload = bytearray()

    def add(values: list[dict[str, float] | None], keys: str) -> None:
        flat = [v[k] if v else 0.0 for v in values for k in keys]
        payload.extend(struct.pack(f"<{len(flat)}f", *flat))

    add([v["position"] for v in vertices], "xyz")
    has = {}
    for name, keys in (("normal", "xyz"), ("tangent", "xyzw"), ("color", "rgba")):
        values = [v.get(name) for v in vertices]
        has[name] = any(values)
        if has[name]:
            add(values, keys)

    uvs = [_channels(v) for v in vertices]
    if any(c.get("$type") != "2D" for channels in uvs for c in channels):
        raise ValueError("Only 2D texture coordinates are supported")
    channel_count = max(map(len, uvs), default=0)
    for i in range(channel_count):
        add([c[i]["uv"] if i < len(c) else None for c in uvs], "xy")

    if bones:
        weights = [_bone_weights(v) for v in vertices]
        if any(not 0 <= w[i] < len(bones) for w in weights for i in (0, 2, 4, 6)):
            raise ValueError(f"A vertex follows a bone outside the {len(bones)} bones")
        payload.extend(struct.pack("<" + "if" * 4 * len(vertices), *(x for w in weights for x in w)))

    entries = []
    for submesh in submeshes:
        entry, flat = _indices(submesh)
        if any(not 0 <= i < len(vertices) for i in flat):
            raise ValueError(f"A submesh points outside the {len(vertices)} vertices")
        entries.append(entry)
        payload.extend(struct.pack(f"<{len(flat)}i", *flat))

    header = {
        "vertexCount": len(vertices),
        "hasNormals": has["normal"],
        "hasTangents": has["tangent"],
        "hasColors": has["color"],
        "boneWeightCount": 4 if bones else 0,
        "uvChannelDimensions": [2] * channel_count,
        "submeshes": entries,
    }
    if bones:
        header["bones"] = bones
    return header, bytes(payload)
