"""Mesh import over the binary route (importMeshRawData).

The JSON route drops texture coordinates: Resonite ignores "uv0" and fails on
"uvs". These tests lock the binary layout of upstream ImportMeshRawData.cs
(ComputeBufferOffsets) and the rule that the payload directly follows its
message.
"""

import asyncio
import base64
import json
import struct

import pytest

from resonite_mcp.resonite_link import ResoniteLinkClient, ResoniteLinkError
from resonite_mcp.tools import resonite_link as link_tools
from resonite_mcp.utils.gltf_meshjson import gltf_to_mesh_json
from resonite_mcp.utils.raw_mesh import pack_mesh


def vert(x, y, z, **extra):
    return {"position": {"x": x, "y": y, "z": z}, **extra}


def uv0(x, y):
    return {"$type": "2D", "uv": {"x": x, "y": y}}


TRIANGLE = [{"$type": "triangles", "triangles": [{"vertex0Index": 0, "vertex1Index": 1, "vertex2Index": 2}]}]
NORMAL = {"x": 0, "y": 0, "z": 1}
TEXTURED = [
    vert(0, 0, 0, normal=NORMAL, uv0=uv0(0, 0)),
    vert(1, 0, 0, normal=NORMAL, uv0=uv0(1, 0)),
    vert(0, 1, 0, normal=NORMAL, uv0=uv0(0, 0.5)),
]


class RecordingWS:
    """Answers each request once it is complete (binary ones after their payload)."""

    def __init__(self):
        self.frames = []
        self.client = None

    async def send(self, raw):
        await asyncio.sleep(0)  # let other tasks run, as a real socket does
        self.frames.append(raw)
        msg = json.loads(self.frames[-2] if isinstance(raw, bytes) else raw)
        if msg["$type"] == "importMeshRawData" and not isinstance(raw, bytes):
            return
        self.client._pending[msg["messageId"]].set_result(
            {"success": True, "assetURL": "local://m.meshx", "entityId": "Reso_1"}
        )


@pytest.fixture
def client():
    c = ResoniteLinkClient()
    c.ws = RecordingWS()
    c.ws.client = c
    c.running = True
    return c


def test_layout_is_positions_normals_uvs_then_indices():
    header, payload = pack_mesh(TEXTURED, TRIANGLE)
    assert header == {
        "vertexCount": 3,
        "hasNormals": True,
        "hasTangents": False,
        "hasColors": False,
        "boneWeightCount": 0,
        "uvChannelDimensions": [2],
        "submeshes": [{"$type": "triangles", "triangleCount": 1}],
    }
    assert payload == (
        struct.pack("<9f", 0, 0, 0, 1, 0, 0, 0, 1, 0)
        + struct.pack("<9f", *(0, 0, 1) * 3)
        + struct.pack("<6f", 0, 0, 1, 0, 0, 0.5)
        + struct.pack("<3i", 0, 1, 2)
    )


def test_tangents_and_colors_sit_between_normals_and_uvs():
    tangent, color = {"x": 1, "y": 0, "z": 0, "w": -1}, {"r": 0.25, "g": 0.5, "b": 0.75, "a": 1}
    header, payload = pack_mesh([vert(0, 0, 0, normal=NORMAL, tangent=tangent, color=color, uv0=uv0(0.5, 1))], [])
    assert header["hasTangents"] and header["hasColors"]
    assert payload == struct.pack("<16f", 0, 0, 0, 0, 0, 1, 1, 0, 0, -1, 0.25, 0.5, 0.75, 1, 0.5, 1)


def test_bare_positions_need_no_optional_blocks():
    header, payload = pack_mesh([vert(1, 2, 3)], [])
    assert not header["hasNormals"]
    assert header["uvChannelDimensions"] == []
    assert payload == struct.pack("<3f", 1, 2, 3)


def test_vertices_without_uv_get_zero_when_others_have_one():
    _, payload = pack_mesh([vert(0, 0, 0), vert(0, 0, 0, uv0=uv0(1, 1))], [])
    assert payload[24:] == struct.pack("<4f", 0, 0, 1, 1)


def test_upstream_uvs_list_works_too_with_several_channels():
    header, payload = pack_mesh([vert(0, 0, 0, uvs=[uv0(0.1, 0.2), uv0(0.3, 0.4)])], [])
    assert header["uvChannelDimensions"] == [2, 2]
    assert payload[12:] == struct.pack("<4f", 0.1, 0.2, 0.3, 0.4)


def test_flat_triangles_and_points():
    submeshes = [
        {"$type": "trianglesFlat", "vertexIndices": [0, 1, 2]},
        {"$type": "points", "vertexIndices": [2, 0]},
    ]
    header, payload = pack_mesh([vert(0, 0, 0)] * 3, submeshes)
    assert header["submeshes"] == [
        {"$type": "triangles", "triangleCount": 1},
        {"$type": "points", "pointCount": 2},
    ]
    assert payload[36:] == struct.pack("<5i", 0, 1, 2, 2, 0)


@pytest.mark.parametrize(
    ("vertices", "submeshes", "message"),
    [
        ([vert(0, 0, 0)], TRIANGLE, "outside"),
        ([vert(0, 0, 0)], [{"$type": "trianglesFlat", "vertexIndices": [0, 0]}], "multiple of 3"),
        ([vert(0, 0, 0)], [{"$type": "quads"}], "quads"),
        ([vert(0, 0, 0, uv0={"$type": "3D", "uv": {"x": 0, "y": 0, "z": 0}})], [], "2D"),
        ([{"normal": NORMAL}], [], "position"),
    ],
)
def test_bad_meshes_are_refused_before_sending(vertices, submeshes, message):
    with pytest.raises(ValueError, match=message):
        pack_mesh(vertices, submeshes)


async def test_payload_directly_follows_its_message_under_load(client):
    await asyncio.gather(
        client.import_mesh_raw(TEXTURED, TRIANGLE),
        client.request_session_data(),
        client.import_mesh_raw(TEXTURED, TRIANGLE),
        client.request_session_data(),
    )
    frames = client.ws.frames
    assert len(frames) == 6
    for i, frame in enumerate(frames):
        is_raw = isinstance(frame, str) and json.loads(frame)["$type"] == "importMeshRawData"
        assert is_raw == (i + 1 < len(frames) and isinstance(frames[i + 1], bytes))


async def test_import_mesh_raw_returns_url_and_reports_bad_mesh(client):
    assert await client.import_mesh_raw(TEXTURED, TRIANGLE) == "local://m.meshx"
    with pytest.raises(ResoniteLinkError, match="outside"):
        await client.import_mesh_raw([vert(0, 0, 0)], TRIANGLE)
    assert len(client.ws.frames) == 2


async def test_spawn_mesh_keeps_texture_coordinates(client):
    await client.spawn_mesh(TEXTURED, TRIANGLE)
    assert json.loads(client.ws.frames[0])["uvChannelDimensions"] == [2]
    assert client.ws.frames[1] == pack_mesh(TEXTURED, TRIANGLE)[1]


async def test_import_tool_uses_binary_route_unless_it_has_blendshapes(client, monkeypatch):
    async def get_client():
        return client

    monkeypatch.setattr(link_tools, "get_client", get_client)
    plain = await link_tools.resonite_link_import_mesh_json(TEXTURED, TRIANGLE)
    assert plain == {"status": "success", "asset_url": "local://m.meshx"}
    assert json.loads(client.ws.frames[0])["$type"] == "importMeshRawData"

    client.ws.frames.clear()
    bones = [{"name": "root", "bindPose": {}}]
    assert await link_tools.resonite_link_import_mesh_json(TEXTURED, TRIANGLE, bones=bones) == plain
    assert json.loads(client.ws.frames[0])["bones"] == bones

    client.ws.frames.clear()
    shapes = [{"name": "smile"}]
    faces = await link_tools.resonite_link_import_mesh_json(TEXTURED, TRIANGLE, blendshapes=shapes)
    assert json.loads(client.ws.frames[0])["$type"] == "importMeshJSON"
    assert "texture coordinates" in faces["warning"]


def test_gltf_uvs_are_flipped_to_resonites_bottom_left_origin(tmp_path):
    blob = struct.pack("<9f", 0, 0, 0, 1, 0, 0, 0, 1, 0) + struct.pack("<6f", 0, 0, 1, 0.25, 0.5, 1)
    gltf = {
        "asset": {"version": "2.0"},
        "buffers": [
            {
                "byteLength": len(blob),
                "uri": "data:application/octet-stream;base64," + base64.b64encode(blob).decode(),
            }
        ],
        "bufferViews": [
            {"buffer": 0, "byteOffset": 0, "byteLength": 36},
            {"buffer": 0, "byteOffset": 36, "byteLength": 24},
        ],
        "accessors": [
            {"bufferView": 0, "componentType": 5126, "count": 3, "type": "VEC3"},
            {"bufferView": 1, "componentType": 5126, "count": 3, "type": "VEC2"},
        ],
        "meshes": [{"primitives": [{"attributes": {"POSITION": 0, "TEXCOORD_0": 1}}]}],
        "nodes": [{"mesh": 0}],
        "scenes": [{"nodes": [0]}],
    }
    path = tmp_path / "tri.gltf"
    path.write_text(json.dumps(gltf), encoding="utf-8")
    vertices = gltf_to_mesh_json(path)["vertices"]
    assert [(v["uv0"]["uv"]["x"], v["uv0"]["uv"]["y"]) for v in vertices] == [(0, 1), (1, 0.75), (0.5, 0)]
