"""Model import with the file's own materials, pictures and part placement."""

import base64
import json
import struct
from pathlib import Path

import pytest

from resonite_mcp import model_import
from resonite_mcp.utils.gltf_meshjson import gltf_to_mesh_json

PNG = b"\x89PNG\r\n\x1a\nfake"
JPG = b"\xff\xd8\xfffake"


def data_uri(blob, mime="application/octet-stream"):
    return f"data:{mime};base64," + base64.b64encode(blob).decode()


def write_gltf(tmp_path, *, materials=(), images=(), nodes=None, parts=None):
    """One triangle used by every part; `parts` is one list of material indices per mesh."""
    blob = struct.pack("<9f", 0, 0, 0, 1, 0, 0, 0, 1, 0) + struct.pack("<6f", *(0, 0) * 3)
    blob += struct.pack("<9f", *(1, 0, 0) * 3)
    parts = parts or [[0]]
    meshes = [
        {
            "primitives": [
                {"attributes": {"POSITION": 0, "TEXCOORD_0": 1, "NORMAL": 2}, **({} if m is None else {"material": m})}
                for m in part
            ]
        }
        for part in parts
    ]
    gltf = {
        "asset": {"version": "2.0"},
        "buffers": [{"byteLength": len(blob), "uri": data_uri(blob)}],
        "bufferViews": [
            {"buffer": 0, "byteOffset": 0, "byteLength": 36},
            {"buffer": 0, "byteOffset": 36, "byteLength": 24},
            {"buffer": 0, "byteOffset": 60, "byteLength": 36},
        ],
        "accessors": [
            {"bufferView": 0, "componentType": 5126, "count": 3, "type": "VEC3"},
            {"bufferView": 1, "componentType": 5126, "count": 3, "type": "VEC2"},
            {"bufferView": 2, "componentType": 5126, "count": 3, "type": "VEC3"},
        ],
        "meshes": meshes,
        "nodes": nodes if nodes is not None else [{"mesh": i} for i in range(len(meshes))],
        "materials": list(materials),
        "images": list(images),
        "textures": [{"source": i} for i in range(len(images))],
    }
    path = tmp_path / "model.gltf"
    path.write_text(json.dumps(gltf), encoding="utf-8")
    return path


def points(mesh):
    return [tuple(round(v["position"][k], 4) for k in "xyz") for v in mesh["vertices"]]


def pictured(index=0, **extra):
    return {"pbrMetallicRoughness": {"baseColorTexture": {"index": index}, "metallicFactor": 0}, **extra}


# -- Parts and placement -------------------------------------------------------


def test_parts_are_grouped_by_material(tmp_path):
    mesh = gltf_to_mesh_json(
        write_gltf(tmp_path, materials=[{"name": "wall"}, {"name": "roof"}], parts=[[1, 0], [1, None]])
    )
    assert [m["name"] for m in mesh["materials"]] == ["roof", "wall", "default"]
    assert [len(s["triangles"]) for s in mesh["submeshes"]] == [2, 1, 1]


def test_parts_are_placed_where_the_file_puts_them(tmp_path):
    nodes = [
        {"translation": [10, 0, 0], "children": [1, 2]},
        {"mesh": 0, "translation": [0, 5, 2]},
        {"mesh": 0, "scale": [2, 2, 2]},
    ]
    mesh = gltf_to_mesh_json(write_gltf(tmp_path, materials=[{}], nodes=nodes))
    assert points(mesh) == [(10, 5, -2), (11, 5, -2), (10, 6, -2), (10, 0, 0), (12, 0, 0), (10, 2, 0)]


def test_rotation_turns_normals_and_scale_does_not_stretch_them(tmp_path):
    quarter_turn = [0, 0, 0.5**0.5, 0.5**0.5]  # x axis becomes y axis
    nodes = [{"mesh": 0, "rotation": quarter_turn, "scale": [4, 1, 1]}]
    normal = gltf_to_mesh_json(write_gltf(tmp_path, materials=[{}], nodes=nodes))["vertices"][0]["normal"]
    assert [round(normal[k], 4) + 0 for k in "xyz"] == [0, 1, 0]


def test_mirrored_parts_keep_their_front_side(tmp_path):
    plain = gltf_to_mesh_json(write_gltf(tmp_path, materials=[{}]))["submeshes"][0]["triangles"][0]
    nodes = [{"mesh": 0, "scale": [-1, 1, 1]}]
    mirrored = gltf_to_mesh_json(write_gltf(tmp_path, materials=[{}], nodes=nodes))
    assert mirrored["submeshes"][0]["triangles"][0] == {
        "vertex0Index": plain["vertex0Index"],
        "vertex1Index": plain["vertex2Index"],
        "vertex2Index": plain["vertex1Index"],
    }
    assert mirrored["vertices"][0]["normal"]["x"] == -1


def test_rigged_parts_ignore_their_node_as_gltf_demands(tmp_path):
    nodes = [{"mesh": 0, "skin": 0, "translation": [10, 0, 0]}]
    assert points(gltf_to_mesh_json(write_gltf(tmp_path, materials=[{}], nodes=nodes)))[0] == (0, 0, 0)


# -- Materials and pictures ----------------------------------------------------


def test_material_values_are_read(tmp_path):
    material = {
        "name": "lamp",
        "pbrMetallicRoughness": {"baseColorFactor": [0.5, 0.25, 0, 1], "metallicFactor": 0.1, "roughnessFactor": 0.3},
        "emissiveFactor": [1, 0.5, 0],
        "extensions": {"KHR_materials_emissive_strength": {"emissiveStrength": 2}},
        "alphaMode": "MASK",
        "alphaCutoff": 0.4,
        "doubleSided": True,
    }
    found = gltf_to_mesh_json(write_gltf(tmp_path, materials=[material]))["materials"][0]
    assert found == {
        "name": "lamp",
        "color": [0.5, 0.25, 0, 1],
        "metallic": 0.1,
        "smoothness": 0.7,
        "emissive": [2, 1, 0],
        "alpha": "MASK",
        "cutoff": 0.4,
        "double_sided": True,
        "picture": None,
        "emissive_picture": None,
    }


def test_pictures_come_from_inside_and_beside_the_file(tmp_path):
    (tmp_path / "my wood.jpg").write_bytes(JPG)
    images = [{"uri": data_uri(PNG, "image/png")}, {"uri": "my%20wood.jpg"}]
    mesh = gltf_to_mesh_json(write_gltf(tmp_path, materials=[pictured(0), pictured(1)], images=images, parts=[[0, 1]]))
    assert mesh["images"] == {0: (".png", PNG), 1: (".jpg", JPG)}
    assert [m["picture"] for m in mesh["materials"]] == [0, 1]
    assert mesh["warnings"] == []


@pytest.mark.parametrize("uri", ["../secret.png", "%2e%2e/secret.png", "https://example.com/a.png", "missing.png"])
def test_pictures_outside_the_model_folder_are_not_read(tmp_path, uri):
    (tmp_path / "secret.png").write_bytes(PNG)
    folder = tmp_path / "model"
    folder.mkdir()
    mesh = gltf_to_mesh_json(write_gltf(folder, materials=[pictured()], images=[{"uri": uri}]))
    assert mesh["images"] == {}
    assert mesh["materials"][0]["picture"] is None
    assert len(mesh["warnings"]) == 1


def test_unsupported_features_are_named(tmp_path):
    material = pictured(normalTexture={"index": 0})
    material["pbrMetallicRoughness"].update(metallicFactor=1, metallicRoughnessTexture={"index": 0})
    mesh = gltf_to_mesh_json(write_gltf(tmp_path, materials=[material], images=[{"uri": data_uri(PNG, "image/png")}]))
    assert mesh["materials"][0]["metallic"] == 0  # without its shine map, full metal would render near black
    assert any("normal" in w for w in mesh["warnings"])
    assert any("Shine" in w for w in mesh["warnings"])


# -- Spawning ------------------------------------------------------------------


class FakeClient:
    def __init__(self, bad_textures=False):
        self.bad_textures = bad_textures
        self.components = []
        self.pictures = []

    async def import_mesh_raw(self, vertices, submeshes, bones=None):
        return "local://m"

    async def add_slot(self, **slot):
        return "slot"

    async def import_texture_file(self, file_path):
        if self.bad_textures:
            raise RuntimeError("unreadable")
        path = Path(file_path)
        self.pictures.append((path.suffix, path.read_bytes(), path))
        return f"local://{len(self.pictures)}"

    async def add_component(self, slot_id, component_type, members):
        self.components.append((component_type.rsplit(".", 1)[1], members))
        return f"c{len(self.components)}"


async def test_spawn_attaches_one_material_per_part(tmp_path):
    materials = [
        pictured(name="wall"),
        pictured(name="leaves", alphaMode="MASK", doubleSided=True),
        {"name": "glass", "alphaMode": "BLEND", "pbrMetallicRoughness": {"baseColorFactor": [1, 1, 1, 0.2]}},
    ]
    path = write_gltf(tmp_path, materials=materials, images=[{"uri": data_uri(PNG, "image/png")}], parts=[[0, 1, 2]])
    client = FakeClient()
    result = await model_import.spawn_file(client, path, {"x": 0, "y": 0, "z": 0}, "house")

    assert result["slot_id"] == "slot"
    assert (result["materials"], result["pictures"], result["warnings"]) == (3, 1, [])
    kinds = [kind for kind, _ in client.components]
    assert kinds == [
        "StaticMesh",
        "StaticTexture2D",
        "PBS_Metallic",
        "PBS_DualSidedMetallic",
        "PBS_Metallic",
        "MeshRenderer",
    ]
    _, texture, wall, leaves, glass, renderer = (members for _, members in client.components)
    assert texture["URL"] == {"$type": "Uri", "value": "local://1"}
    assert wall["AlbedoTexture"]["targetId"] == leaves["AlbedoTexture"]["targetId"] == "c2"
    assert leaves["AlphaHandling"]["value"] == "AlphaClip"
    assert leaves["AlphaClip"]["value"] == 0.5
    assert glass["BlendMode"]["value"] == "Alpha"
    assert glass["AlbedoColor"]["value"] == {"r": 1, "g": 1, "b": 1, "a": 0.2, "profile": "Linear"}
    assert [e["targetId"] for e in renderer["Materials"]["elements"]] == ["c3", "c4", "c5"]

    suffix, content, path = client.pictures[0]
    assert (suffix, content) == (".png", PNG)
    assert not path.exists()


async def test_a_picture_resonite_refuses_leaves_the_plain_colour(tmp_path):
    path = write_gltf(tmp_path, materials=[pictured()], images=[{"uri": data_uri(PNG, "image/png")}])
    client = FakeClient(bad_textures=True)
    result = await model_import.spawn_file(client, path, {"x": 0, "y": 0, "z": 0}, "x")
    assert result["pictures"] == 0
    assert "unreadable" in result["warnings"][0]
    assert [kind for kind, _ in client.components] == ["StaticMesh", "PBS_Metallic", "MeshRenderer"]


async def test_both_import_entry_points_use_it(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from resonite_mcp import http_server
    from resonite_mcp.tools import depot

    write_gltf(tmp_path, materials=[pictured()], images=[{"uri": data_uri(PNG, "image/png")}])
    client = FakeClient()
    client.running = client.connected = True

    async def get_client():
        return client

    monkeypatch.setattr(depot, "get_client", get_client)
    monkeypatch.setitem(depot._DEPOTS["model"], "dir", tmp_path)
    monkeypatch.setattr(http_server, "_get_rl_client", lambda: client)
    monkeypatch.setattr("resonite_mcp.spawn_registry.record", lambda *a, **k: None)

    from_depot = await depot.resonite_link_depot_spawn("model", "model.gltf")
    assert (from_depot["status"], from_depot["pictures"]) == ("success", 1)

    answer = TestClient(http_server.app).post("/rl/world/spawn-model", json={"file_path": str(tmp_path / "model.gltf")})
    assert (answer.status_code, answer.json()["pictures"]) == (200, 1)


def test_decimating_keeps_every_part(tmp_path):
    from resonite_mcp.utils.decimate_meshjson import decimate_mesh_json

    mesh = gltf_to_mesh_json(write_gltf(tmp_path, materials=[{}, {}], parts=[[0, 1]]))
    small = decimate_mesh_json(mesh, 0.1)
    assert [len(s["triangles"]) for s in small["submeshes"]] == [1, 1]
