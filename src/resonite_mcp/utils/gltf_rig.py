"""Read a glTF skeleton as Resonite slots and bones.

Every joint, and every node above one, becomes a slot with the node's own
position, rotation and scale. A bone is one joint of one skin together with
the file's inverse bind matrix; several bones may share a slot, because skins
may share joints. Parts without a skin hang on a bone of their own, made from
the node that shows them.

Z is negated throughout, like the mesh (see gltf_meshjson.py).
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable
from typing import Any

# Names other tools give the bones a dance needs: Mixamo, Ready Player Me and the like.
_COMMON_NAMES = {
    "hips": "hips",
    "spine": "spine",
    "spine1": "chest",
    "neck": "neck",
    "head": "head",
    **{
        side + theirs: side + ours
        for side in ("left", "right")
        for theirs, ours in (
            ("arm", "UpperArm"),
            ("forearm", "LowerArm"),
            ("hand", "Hand"),
            ("upleg", "UpperLeg"),
            ("leg", "LowerLeg"),
            ("foot", "Foot"),
        )
    },
}


def _local(node: dict[str, Any]) -> tuple[list[float], list[float], list[float]]:
    """Position, rotation (x, y, z, w) and scale of a node, relative to its parent."""
    if "matrix" not in node:
        return (
            list(node.get("translation", [0.0, 0.0, 0.0])),
            list(node.get("rotation", [0.0, 0.0, 0.0, 1.0])),
            list(node.get("scale", [1.0, 1.0, 1.0])),
        )
    flat = node["matrix"]  # column-major
    axes = [flat[i * 4 : i * 4 + 3] for i in range(3)]
    scale = [math.hypot(*axis) or 1.0 for axis in axes]
    (a, b, c), (d, e, f), (g, h, i) = ([v / s for v in axis] for axis, s in zip(axes, scale, strict=True))
    if a * (e * i - f * h) - b * (d * i - f * g) + c * (d * h - e * g) < 0:  # mirrored
        scale[0], a, b, c = -scale[0], -a, -b, -c
    w, x, y, z = (
        math.sqrt(max(0.0, 1 + s)) / 2 for s in (a + e + i, a - e - i, e - a - i, i - a - e)
    )  # sizes; the signs follow from the largest one
    largest = max(w, x, y, z)
    if largest == w:
        x, y, z = math.copysign(x, f - h), math.copysign(y, g - c), math.copysign(z, b - d)
    elif largest == x:
        w, y, z = math.copysign(w, f - h), math.copysign(y, b + d), math.copysign(z, g + c)
    elif largest == y:
        w, x, z = math.copysign(w, g - c), math.copysign(x, b + d), math.copysign(z, f + h)
    else:
        w, x, y = math.copysign(w, b - d), math.copysign(x, g + c), math.copysign(y, f + h)
    return list(flat[12:15]), [x, y, z, w], scale


def _human_nodes(gltf: dict[str, Any]) -> dict[str, int]:
    """VRM bone name -> node, from the VRM data or else from common node names."""
    extensions = gltf.get("extensions", {})
    if "VRMC_vrm" in extensions:
        return {k: v["node"] for k, v in extensions["VRMC_vrm"]["humanoid"]["humanBones"].items()}
    if "VRM" in extensions:
        return {b["bone"]: b["node"] for b in extensions["VRM"]["humanoid"]["humanBones"]}
    found: dict[str, int] = {}
    for i, node in enumerate(gltf.get("nodes", [])):
        name = re.sub(r"[^a-z0-9]", "", node.get("name", "").rpartition(":")[2].lower())
        if name in _COMMON_NAMES:
            found.setdefault(_COMMON_NAMES[name], i)
    return found


class RigReader:
    """Collects the bones a mesh asks for. `matrices(accessor)` returns 16 column-major floats per joint."""

    def __init__(self, gltf: dict[str, Any], parents: dict[int, int], matrices: Callable[[int], list[Any]]) -> None:
        self._gltf, self._parents, self._matrices = gltf, parents, matrices
        self._bones: list[dict[str, Any]] = []
        self._bone_nodes: list[int] = []
        self._skins: dict[int, int] = {}

    def skin(self, index: int) -> int:
        """Number of the skin's first bone; its joints follow in order."""
        if index not in self._skins:
            self._skins[index] = len(self._bones)
            skin = self._gltf["skins"][index]
            binds = self._matrices(skin["inverseBindMatrices"]) if "inverseBindMatrices" in skin else None
            for k, node in enumerate(skin["joints"]):
                self._add(node, binds[k] if binds else None)
        return self._skins[index]

    def part(self, node: int) -> int:
        """A bone for a part without a skin, so that it moves with the node showing it."""
        self._add(node, None)
        return len(self._bones) - 1

    def _add(self, node: int, bind: Any | None) -> None:
        m = bind or [1.0, 0, 0, 0, 0, 1.0, 0, 0, 0, 0, 1.0, 0, 0, 0, 0, 1.0]
        pose = {
            f"m{r}{c}": float(m[c * 4 + r]) * (-1 if (r == 2) != (c == 2) else 1) for r in range(4) for c in range(4)
        }
        self._bones.append({"name": self._gltf["nodes"][node].get("name", f"bone {node}"), "bindPose": pose})
        self._bone_nodes.append(node)

    def result(self) -> dict[str, Any]:
        """{"slots" (parents first), "bones", "bone_slots" (slot per bone), "humanoid" (bone name -> slot)}"""
        slot_of: dict[int, int] = {}
        slots: list[dict[str, Any]] = []

        def add(node: int) -> int:
            chain = []
            at: int | None = node
            while at is not None and at not in slot_of:
                chain.append(at)
                at = self._parents.get(at)
            for n in reversed(chain):
                (x, y, z), (qx, qy, qz, qw), scale = _local(self._gltf["nodes"][n])
                parent = self._parents.get(n)
                slot_of[n] = len(slots)
                slots.append(
                    {
                        "name": self._gltf["nodes"][n].get("name", f"bone {n}"),
                        "parent": None if parent is None else slot_of[parent],
                        "position": [x, y, -z],
                        "rotation": [-qx, -qy, qz, qw],
                        "scale": scale,
                    }
                )
            return slot_of[node]

        bone_slots = [add(node) for node in self._bone_nodes]
        humanoid = {name: slot_of[node] for name, node in _human_nodes(self._gltf).items() if node in slot_of}
        return {"slots": slots, "bones": self._bones, "bone_slots": bone_slots, "humanoid": humanoid}
