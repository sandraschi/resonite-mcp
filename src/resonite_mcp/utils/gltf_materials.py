"""Read materials and pictures from a glTF file, in plain values.

Supported: base colour, its picture, glow and its picture, metal and roughness
values, cut-out and see-through parts, two-sided parts. Everything else that
changes how a model looks is named in the warnings instead of being dropped
silently.
"""

from __future__ import annotations

import base64
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import unquote

# First bytes -> file ending. Resonite picks its reader by the ending.
_PICTURE_KINDS = ((b"\x89PNG", ".png"), (b"\xff\xd8\xff", ".jpg"), (b"RIFF", ".webp"))


def _read_picture(image: dict[str, Any], base_dir: Path, buffer_view: Callable[[int], bytes]) -> tuple[str, bytes]:
    """(file ending, content) of one image. Raises ValueError when it can't be used."""
    uri = image.get("uri")
    if "bufferView" in image:
        content = buffer_view(image["bufferView"])
    elif not uri:
        raise ValueError("it has no data")
    elif uri.startswith("data:"):
        content = base64.b64decode(uri.partition(",")[2])
    else:
        # A model file must not be able to pull in files from elsewhere on this PC.
        path = (base_dir / unquote(uri)).resolve()
        if not path.is_relative_to(base_dir.resolve()) or not path.is_file():
            raise ValueError("it is not in the model's folder")
        content = path.read_bytes()
    for start, suffix in _PICTURE_KINDS:
        if content.startswith(start):
            return suffix, content
    raise ValueError("only PNG, JPG and WebP are supported")


def read_materials(
    gltf: dict[str, Any], used: list[int | None], base_dir: Path, buffer_view: Callable[[int], bytes]
) -> tuple[list[dict[str, Any]], dict[int, tuple[str, bytes]], list[str]]:
    """Return (one material per entry of `used`, pictures by image index, warnings)."""
    images: dict[int, tuple[str, bytes]] = {}
    failed: set[int] = set()
    warnings: list[str] = []

    def warn(text: str) -> None:
        if text not in warnings:
            warnings.append(text)

    def picture(ref: dict[str, Any] | None) -> int | None:
        if ref is None:
            return None
        if "KHR_texture_transform" in ref.get("extensions", {}):
            warn("Shifted or scaled pictures are placed without that adjustment.")
        if ref.get("texCoord", 0) != 0:
            warn("Pictures on a second set of texture positions use the first set.")
        texture = gltf["textures"][ref["index"]]
        index = texture.get("source", texture.get("extensions", {}).get("EXT_texture_webp", {}).get("source"))
        if index is None:
            warn("Pictures in a compressed format (such as KTX2) are left out.")
            return None
        if index not in images and index not in failed:
            try:
                images[index] = _read_picture(gltf["images"][index], base_dir, buffer_view)
            except ValueError as exc:
                failed.add(index)
                warn(f"Picture {index} left out: {exc}.")
        return index if index in images else None

    materials = []
    for material_index in used:
        source = {} if material_index is None else gltf["materials"][material_index]
        pbr = source.get("pbrMetallicRoughness", {})
        metallic, smoothness = pbr.get("metallicFactor", 1.0), round(1 - pbr.get("roughnessFactor", 1.0), 6)
        if "metallicRoughnessTexture" in pbr:
            # The values only scale the map. Without it, full metal would render near black.
            metallic, smoothness = 0.0, 0.25
            warn("Shine maps (metal and roughness) are not used.")
        elif material_index is None:
            metallic = 0.0
        if "normalTexture" in source:
            warn("Surface relief (normal maps) is not used.")
        extensions = source.get("extensions", {})
        strength = extensions.get("KHR_materials_emissive_strength", {}).get("emissiveStrength", 1)
        materials.append(
            {
                "name": source.get("name") or ("default" if material_index is None else f"material {material_index}"),
                "color": list(pbr.get("baseColorFactor", [1.0, 1.0, 1.0, 1.0])),
                "metallic": metallic,
                "smoothness": smoothness,
                "emissive": [v * strength for v in source.get("emissiveFactor", [0.0, 0.0, 0.0])],
                "alpha": source.get("alphaMode", "OPAQUE"),
                "cutoff": source.get("alphaCutoff", 0.5),
                "double_sided": source.get("doubleSided", False),
                "picture": picture(pbr.get("baseColorTexture")),
                "emissive_picture": picture(source.get("emissiveTexture")),
            }
        )
    return materials, images, warnings
