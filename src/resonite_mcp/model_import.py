"""Bring a model (glTF, GLB, VRM) or a Gaussian splat (PLY, SPZ) into the world."""

from __future__ import annotations

import asyncio
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

from . import dance as dance_moves
from .resonite_link import rl_list, rl_ref, rl_value
from .utils.gltf_meshjson import gltf_to_mesh_json
from .utils.splat_spz import ply_to_spz

FX = "[FrooxEngine]FrooxEngine."
MODEL_EXTENSIONS = {".glb", ".gltf", ".vrm"}
SPLAT_EXTENSIONS = {".ply", ".spz"}


class ImportFileError(ValueError):
    """The file itself is the problem: wrong type, damaged or not convertible."""


def _color(rgb: list[float], alpha: float = 1.0) -> dict[str, Any]:
    # glTF colour values are linear
    return rl_value("colorX", {"r": rgb[0], "g": rgb[1], "b": rgb[2], "a": alpha, "profile": "Linear"})


def _enum(value: str, enum_type: str) -> dict[str, Any]:
    return {"$type": "enum", "value": value, "enumType": enum_type}


def _material(material: dict[str, Any], textures: dict[int, str]) -> tuple[str, dict[str, Any]]:
    """Component type and members for one material."""
    members = {
        "AlbedoColor": _color(material["color"][:3], material["color"][3]),
        "EmissiveColor": _color(material["emissive"]),
        "Metallic": rl_value("float", material["metallic"]),
        "Smoothness": rl_value("float", material["smoothness"]),
    }
    for member, key in (("AlbedoTexture", "picture"), ("EmissiveMap", "emissive_picture")):
        if material[key] in textures:
            members[member] = rl_ref(textures[material[key]])
    masked, blended = material["alpha"] == "MASK", material["alpha"] == "BLEND"
    if material["double_sided"]:
        if masked or blended:
            members["AlphaHandling"] = _enum("AlphaClip" if masked else "AlphaBlend", "AlphaHandling")
        if masked:
            members["AlphaClip"] = rl_value("float", material["cutoff"])
        return FX + "PBS_DualSidedMetallic", members
    if masked or blended:
        members["BlendMode"] = _enum("Cutout" if masked else "Alpha", "BlendMode")
    if masked:
        members["AlphaCutoff"] = rl_value("float", material["cutoff"])
    return FX + "PBS_Metallic", members


async def _convert(convert: Callable[..., Any], path: Path, **options: Any) -> Any:
    try:
        return await asyncio.to_thread(convert, path, **options)
    except Exception as exc:  # a damaged file can trip the reader anywhere
        raise ImportFileError(f"Could not convert {path.name}: {exc or type(exc).__name__}") from exc


async def _add_materials(client: Any, slot: str, mesh: dict[str, Any], warnings: list[str]) -> tuple[list[str], int]:
    """Add the pictures and one material per part. Returns (material ids, picture count)."""
    textures: dict[int, str] = {}
    with tempfile.TemporaryDirectory(prefix="resonite-mcp-") as folder:
        for index, (suffix, content) in mesh["images"].items():
            file = Path(folder) / f"{index}{suffix}"
            file.write_bytes(content)
            try:
                url = await client.import_texture_file(str(file))  # Resonite keeps its own copy
            except Exception as exc:
                warnings.append(f"Resonite could not read picture {index}: {exc}")
                continue
            textures[index] = await client.add_component(slot, FX + "StaticTexture2D", {"URL": rl_value("Uri", url)})
    return [await client.add_component(slot, *_material(m, textures)) for m in mesh["materials"]], len(textures)


async def _add_bone_slots(client: Any, slot: str, rig: dict[str, Any]) -> list[str]:
    """Recreate the skeleton under the model's slot. Returns the slot ids in rig order."""
    ids: list[str] = []
    for bone in rig["slots"]:
        ids.append(
            await client.add_slot(
                name=bone["name"],
                parent_id=slot if bone["parent"] is None else ids[bone["parent"]],
                position=dict(zip("xyz", bone["position"], strict=True)),
                rotation=dict(zip("xyzw", bone["rotation"], strict=True)),
                scale=dict(zip("xyz", bone["scale"], strict=True)),
            )
        )
    return ids


async def _spawn_model(client: Any, path: Path, add_root: Callable[[], Any], dance: bool) -> dict[str, Any]:
    mesh = await _convert(gltf_to_mesh_json, path, rig=True)
    rig, warnings = mesh.get("rig"), list(mesh["warnings"])
    bones = rig["bones"] if rig else None
    asset_url = await client.import_mesh_raw(mesh["vertices"], mesh["submeshes"], bones=bones)
    slot = await add_root()
    static_mesh = await client.add_component(slot, FX + "StaticMesh", {"URL": rl_value("Uri", asset_url)})
    materials, pictures = await _add_materials(client, slot, mesh, warnings)
    members = {"Mesh": rl_ref(static_mesh), "Materials": rl_list([rl_ref(m) for m in materials])}
    dancing = False
    if rig:
        slots = await _add_bone_slots(client, slot, rig)
        members["Bones"] = rl_list([rl_ref(slots[i]) for i in rig["bone_slots"]])
        renderer = await client.add_component(slot, FX + "SkinnedMeshRenderer", members)
        dancing = dance and await dance_moves.attach(client, slot, slots, rig)
    else:
        renderer = await client.add_component(slot, FX + "MeshRenderer", members)
    if dance and not dancing:
        warnings.append("It can't dance: the file has no human skeleton that this recognises.")
    return {
        "kind": "model",
        "slot_id": slot,
        "asset_url": asset_url,
        "static_mesh_id": static_mesh,
        "renderer_id": renderer,
        "materials": len(materials),
        "pictures": pictures,
        "bones": len(bones or []),
        "dancing": dancing,
        "warnings": warnings,
    }


async def _spawn_splat(client: Any, path: Path, add_root: Callable[[], Any], dance: bool) -> dict[str, Any]:
    if path.suffix.lower() == ".spz":
        asset_url = await client.import_texture_file(str(path))  # takes any file, not only pictures
    else:
        content = await _convert(ply_to_spz, path)
        with tempfile.TemporaryDirectory(prefix="resonite-mcp-") as folder:
            file = Path(folder) / f"{path.stem}.spz"
            file.write_bytes(content)
            asset_url = await client.import_texture_file(str(file))
    slot = await add_root()
    splat = await client.add_component(slot, FX + "StaticGaussianSplat", {"URL": rl_value("Uri", asset_url)})
    renderer = await client.add_component(slot, FX + "GaussianSplatRenderer", {"GaussianSplat": rl_ref(splat)})
    return {
        "kind": "splat",
        "slot_id": slot,
        "asset_url": asset_url,
        "renderer_id": renderer,
        "dancing": False,
        "warnings": ["A splat can't dance."] if dance else [],
    }


async def spawn_file(
    client: Any,
    path: str | Path,
    position: dict[str, float],
    name: str,
    *,
    parent_id: str | None = None,
    scale: float = 1.0,
    dance: bool = False,
) -> dict[str, Any]:
    """Spawn a model or splat file with everything that could be taken from it.

    Models keep their materials, pictures, part placement and skeleton. With
    `dance`, a human figure loops a dance that runs inside Resonite. A PLY
    splat stands on `position`; an SPZ keeps its own origin.

    The result has "kind" ("model" or "splat"), "slot_id", "dancing" and
    "warnings" (what was left out). Raises ImportFileError for a bad file. If
    Resonite refuses something halfway, what was added is removed again.
    """
    path = Path(path)
    suffix = path.suffix.lower()
    if suffix not in MODEL_EXTENSIONS | SPLAT_EXTENSIONS:
        allowed = ", ".join(sorted(MODEL_EXTENSIONS | SPLAT_EXTENSIONS))
        raise ImportFileError(f"Unsupported file type {suffix!r} (use {allowed}).")
    roots: list[str] = []

    async def add_root() -> str:
        size = {"x": scale, "y": scale, "z": scale}
        roots.append(await client.add_slot(name=name, parent_id=parent_id, position=position, scale=size))
        return roots[0]

    spawn = _spawn_model if suffix in MODEL_EXTENSIONS else _spawn_splat
    try:
        return await spawn(client, path, add_root, dance)
    except Exception:
        for slot in roots:
            await client.remove_slot(slot)
        raise
