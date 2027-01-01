"""Rigged models, their dance, and Gaussian splats."""

import base64
import gzip
import json
import math
import struct
import time

import pytest
from fastapi.testclient import TestClient

from resonite_mcp import dance, http_server, model_import
from resonite_mcp.tools import depot
from resonite_mcp.utils.gltf_meshjson import gltf_to_mesh_json
from resonite_mcp.utils.raw_mesh import pack_mesh
from resonite_mcp.utils.splat_spz import SplatError, ply_to_spz

ORIGIN = {"x": 0, "y": 0, "z": 0}

# name: (parent, position relative to the parent). A T-pose that faces +Z like a VRM 1.0 file.
BODY = {
    "hips": (None, (0, 1.0, 0)),
    "spine": ("hips", (0, 0.1, 0)),
    "chest": ("spine", (0, 0.2, 0)),
    "neck": ("chest", (0, 0.2, 0)),
    "head": ("neck", (0, 0.1, 0)),
    "leftUpperArm": ("chest", (0.2, 0.15, 0)),
    "leftLowerArm": ("leftUpperArm", (0.3, 0, 0)),
    "leftHand": ("leftLowerArm", (0.25, 0, 0)),
    "rightUpperArm": ("chest", (-0.2, 0.15, 0)),
    "rightLowerArm": ("rightUpperArm", (-0.3, 0, 0)),
    "rightHand": ("rightLowerArm", (-0.25, 0, 0)),
    "leftUpperLeg": ("hips", (0.1, -0.05, 0)),
    "leftLowerLeg": ("leftUpperLeg", (0, -0.45, 0)),
    "leftFoot": ("leftLowerLeg", (0, -0.45, 0)),
    "rightUpperLeg": ("hips", (-0.1, -0.05, 0)),
    "rightLowerLeg": ("rightUpperLeg", (0, -0.45, 0)),
    "rightFoot": ("rightLowerLeg", (0, -0.45, 0)),
}


def write_rigged(tmp_path, *, root=None, names=None, vrm=1, extra_nodes=(), extra_meshes=(), name="cat.glb.gltf"):
    """A one-triangle skin on the BODY skeleton. Node 0 is the armature, nodes 1.. are the bones."""
    bones = list(BODY)
    blob = struct.pack("<9f", 0, 0, 0, 1, 0, 0, 0, 1, 2)
    blob += struct.pack("<12B", *(0, 1, 0, 0), *(2, 0, 0, 0), *(0, 0, 0, 0))
    blob += struct.pack("<12f", *(0.25, 0.75, 0, 0), *(1, 0, 0, 0), *(0, 0, 0, 0))
    binds = []
    for bone in bones:
        at, parent = [0.0, 0.0, 0.0], bone
        while parent:
            at = [a + b for a, b in zip(at, BODY[parent][1], strict=True)]
            parent = BODY[parent][0]
        binds += [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, -at[0], -at[1], -at[2], 1]
    blob += struct.pack(f"<{len(binds)}f", *binds)
    nodes = [{"name": "Armature", "children": [1], **(root or {})}]
    for bone, (_, at) in BODY.items():
        kids = [i + 1 for i, other in enumerate(bones) if BODY[other][0] == bone]
        nodes.append({"name": (names or {}).get(bone, bone), "translation": list(at), "children": kids})
    nodes.append({"mesh": 0, "skin": 0})
    nodes += extra_nodes
    human = {bone: i + 1 for i, bone in enumerate(bones)}
    extensions = {
        1: {"VRMC_vrm": {"humanoid": {"humanBones": {b: {"node": n} for b, n in human.items()}}}},
        0: {"VRM": {"humanoid": {"humanBones": [{"bone": b, "node": n} for b, n in human.items()]}}},
        None: {},
    }[vrm]
    sizes = [36, 12, 48, 64 * len(bones)]
    gltf = {
        "asset": {"version": "2.0"},
        "extensions": extensions,
        "buffers": [{"byteLength": len(blob), "uri": "data:;base64," + base64.b64encode(blob).decode()}],
        "bufferViews": [{"buffer": 0, "byteOffset": sum(sizes[:i]), "byteLength": s} for i, s in enumerate(sizes)],
        "accessors": [
            {"bufferView": 0, "componentType": 5126, "count": 3, "type": "VEC3"},
            {"bufferView": 1, "componentType": 5121, "count": 3, "type": "VEC4"},
            {"bufferView": 2, "componentType": 5126, "count": 3, "type": "VEC4"},
            {"bufferView": 3, "componentType": 5126, "count": len(bones), "type": "MAT4"},
        ],
        "meshes": [
            {"primitives": [{"attributes": {"POSITION": 0, "JOINTS_0": 1, "WEIGHTS_0": 2}}]},
            *extra_meshes,
        ],
        "nodes": nodes,
        "skins": [{"joints": list(human.values()), "inverseBindMatrices": 3}],
    }
    path = tmp_path / name
    path.write_text(json.dumps(gltf), encoding="utf-8")
    return path


# -- Reading the skeleton --------------------------------------------------------


def test_rig_holds_bones_slots_and_human_bones(tmp_path):
    mesh = gltf_to_mesh_json(write_rigged(tmp_path, root={"scale": [0.01] * 3}), rig=True)
    rig = mesh["rig"]
    assert [s["name"] for s in rig["slots"]][:2] == ["Armature", "hips"]
    assert rig["slots"][0]["scale"] == [0.01] * 3  # armatures are often scaled: the slots must carry it
    assert all(s["parent"] is None or s["parent"] < i for i, s in enumerate(rig["slots"]))
    assert len(rig["bones"]) == len(rig["bone_slots"]) == len(BODY)
    assert rig["slots"][rig["humanoid"]["leftHand"]]["name"] == "leftHand"
    assert rig["bones"][0]["bindPose"]["m13"] == -1.0  # the file's own inverse bind of the hips


def test_rig_is_mirrored_like_the_mesh(tmp_path):
    turned = {"translation": [1, 2, 3], "rotation": [0.1, 0.2, 0.3, 0.9]}
    slot = gltf_to_mesh_json(write_rigged(tmp_path, root=turned), rig=True)["rig"]["slots"][0]
    assert slot["position"] == [1, 2, -3]
    assert slot["rotation"] == [-0.1, -0.2, 0.3, 0.9]


def test_node_matrix_becomes_position_rotation_scale(tmp_path):
    # column-major: scale 2, quarter turn around y, moved to (1, 2, 3)
    matrix = [0, 0, -2, 0, 0, 2, 0, 0, 2, 0, 0, 0, 1, 2, 3, 1]
    slot = gltf_to_mesh_json(write_rigged(tmp_path, root={"matrix": matrix}), rig=True)["rig"]["slots"][0]
    assert slot["position"] == [1, 2, -3]
    assert slot["scale"] == pytest.approx([2, 2, 2])
    assert slot["rotation"] == pytest.approx([0, -math.sqrt(0.5), 0, math.sqrt(0.5)])


def test_loose_parts_follow_the_node_they_hang_on(tmp_path):
    hat = {"mesh": 1, "name": "hat", "translation": [0, 0.3, 0]}
    path = write_rigged(tmp_path, extra_nodes=[hat], extra_meshes=[{"primitives": [{"attributes": {"POSITION": 0}}]}])
    gltf = json.loads(path.read_text(encoding="utf-8"))
    head = list(BODY).index("head") + 1
    gltf["nodes"][head]["children"] = [len(gltf["nodes"]) - 1]
    path.write_text(json.dumps(gltf), encoding="utf-8")
    mesh = gltf_to_mesh_json(path, rig=True)
    bone = mesh["vertices"][-1]["boneWeights"][0]["boneIndex"]
    slot = mesh["rig"]["slots"][mesh["rig"]["bone_slots"][bone]]
    assert slot["name"] == "hat"
    assert mesh["rig"]["slots"][slot["parent"]]["name"] == "head"


def test_model_without_skeleton_has_no_rig(tmp_path):
    path = write_rigged(tmp_path)
    gltf = json.loads(path.read_text(encoding="utf-8"))
    del gltf["nodes"][-1]["skin"]
    path.write_text(json.dumps(gltf), encoding="utf-8")
    assert "rig" not in gltf_to_mesh_json(path, rig=True)


def test_points_no_triangle_uses_are_left_out(tmp_path):
    path = write_rigged(tmp_path)
    gltf = json.loads(path.read_text(encoding="utf-8"))
    index = base64.b64encode(struct.pack("<3H", 2, 0, 2)).decode()
    gltf["buffers"].append({"byteLength": 6, "uri": "data:;base64," + index})
    gltf["bufferViews"].append({"buffer": 1, "byteLength": 6})
    gltf["accessors"].append({"bufferView": 4, "componentType": 5123, "count": 3, "type": "SCALAR"})
    gltf["meshes"][0]["primitives"][0]["indices"] = 4
    path.write_text(json.dumps(gltf), encoding="utf-8")
    mesh = gltf_to_mesh_json(path)
    assert [v["position"]["z"] for v in mesh["vertices"]] == [0, -2]
    assert list(mesh["submeshes"][0]["triangles"][0].values()) == [1, 1, 0]


def test_bone_weights_are_packed_between_uvs_and_indices():
    five = [{"boneIndex": i, "weight": w} for i, w in enumerate((0.1, 0.4, 0.2, 0.2, 0.1))]
    vertices = [
        {"position": ORIGIN, "uv0": {"$type": "2D", "uv": {"x": 7, "y": 8}}, "boneWeights": five},
        {"position": ORIGIN, "boneWeights": []},
    ]
    triangles = [{"$type": "trianglesFlat", "vertexIndices": [0, 1, 0]}]
    bones = [{"name": str(i), "bindPose": {}} for i in range(5)]
    header, data = pack_mesh(vertices, triangles, bones=bones)
    assert header["boneWeightCount"] == 4
    assert header["bones"] == bones
    weights = struct.unpack("<" + "if" * 8, data[24 + 16 : -12])
    assert weights[0:7:2] == (1, 2, 3, 0)  # strongest four
    assert sum(weights[1:8:2]) == pytest.approx(1)
    assert weights[8:10] == (0, 1.0)  # a point without weights would collapse, so it follows the first bone


# -- The dance -------------------------------------------------------------------


def frames(tmp_path, **kwargs):
    rig = gltf_to_mesh_json(write_rigged(tmp_path, **kwargs), rig=True)["rig"]
    return rig, dance.keyframes(rig)


@pytest.mark.parametrize(
    "kwargs",
    [
        {},
        {"vrm": 0, "root": {"rotation": [0, 1, 0, 0]}},  # faces the other way, as VRM 0 files do
        {"root": {"scale": [0.01] * 3}},
        {"root": {"rotation": [0, math.sqrt(0.5), 0, math.sqrt(0.5)]}},
    ],
)
def test_dance_keeps_a_foot_on_the_ground_and_raises_the_hands(tmp_path, kwargs):
    rig, moves = frames(tmp_path, **kwargs)
    size = kwargs.get("root", {}).get("scale", [1])[0]
    human = rig["humanoid"]
    rest = dance.world_positions(rig)
    floor = rest[human["leftFoot"]][1]
    heights = []
    for i in range(dance.STEPS + 1):
        at = dance.world_positions(rig, {s: v[i] for s, v in moves["rotations"].items()}, moves["hips"][i])
        feet = [at[human[f]] for f in ("leftFoot", "rightFoot")]
        assert min(f[1] for f in feet) == pytest.approx(floor, abs=1e-4)
        for foot, side in zip(feet, ("leftFoot", "rightFoot"), strict=True):
            assert math.dist(foot, rest[human[side]]) < 0.12 * size
        heights.append(min(at[human[h]][1] for h in ("leftHand", "rightHand")) - at[human["head"]][1])
    assert max(heights) > 0.1 * size
    assert min(heights) < -0.3 * size
    assert all(v[0] == pytest.approx(v[-1]) for v in (*moves["rotations"].values(), moves["hips"]))


def test_common_bone_names_work_without_vrm(tmp_path):
    names = {"hips": "mixamorig:Hips", "leftUpperArm": "mixamorig:LeftArm", "leftLowerArm": "mixamorig:LeftForeArm"}
    names |= {"leftUpperLeg": "mixamorig:LeftUpLeg", "leftLowerLeg": "mixamorig:LeftLeg"}
    names |= {"rightUpperArm": "RightArm", "rightLowerArm": "RightForeArm"}
    names |= {"rightUpperLeg": "RightUpLeg", "rightLowerLeg": "RightLeg", "leftFoot": "LeftFoot"}
    names |= {"rightFoot": "RightFoot", "spine": "Spine", "head": "Head"}
    rig, moves = frames(tmp_path, vrm=None, names=names)
    assert rig["slots"][rig["humanoid"]["leftLowerArm"]]["name"] == "mixamorig:LeftForeArm"
    assert moves is not None


def test_no_dance_without_a_human_skeleton(tmp_path):
    assert frames(tmp_path, vrm=None)[1] is None


# -- Spawning --------------------------------------------------------------------


class FakeClient:
    running = connected = True

    def __init__(self, fail_on=None):
        self.fail_on = fail_on
        self.slots, self.components, self.updates, self.removed, self.files = {}, {}, [], [], []
        self.mesh = None

    async def import_mesh_raw(self, vertices, submeshes, bones=None):
        self.mesh = pack_mesh(vertices, submeshes, bones)
        return "local://mesh"

    async def add_slot(self, name="Slot", parent_id=None, position=None, rotation=None, scale=None):
        slot = f"s{len(self.slots)}"
        self.slots[slot] = {"name": name, "parent": parent_id, "position": position, "scale": scale}
        return slot

    async def get_slot(self, slot_id):
        return {"data": {"rotation": {"id": slot_id + ".rotation"}, "position": {"id": slot_id + ".position"}}}

    async def remove_slot(self, slot_id):
        self.removed.append(slot_id)

    async def import_texture_file(self, file_path):
        with open(file_path, "rb") as file:
            self.files.append((file_path, file.read()))
        return "local://file"

    async def add_component(self, slot_id, component_type, members):
        kind = component_type.rsplit("FrooxEngine.", 1)[1]
        if kind == self.fail_on:
            raise RuntimeError("no such part")
        component = f"c{len(self.components)}"
        self.components[component] = (kind, slot_id, members)
        return component

    async def update_component(self, component_id, members):
        self.updates.append((component_id, members))

    async def get_component(self, component_id):
        return {"data": {"members": {m: {"id": f"{component_id}.{m}"} for m in ("Progress", "Value")}}}

    def kinds(self, kind):
        return [(c, members) for c, (k, _, members) in self.components.items() if k == kind]


async def test_rigged_model_gets_bone_slots_and_a_skinned_renderer(tmp_path):
    client = FakeClient()
    result = await model_import.spawn_file(client, write_rigged(tmp_path), ORIGIN, "Cat", parent_id="P", scale=2)
    assert client.slots["s0"] == {
        "name": "Cat", "parent": "P", "position": ORIGIN, "scale": {"x": 2, "y": 2, "z": 2},
    }  # fmt: skip
    by_name = {s["name"]: (i, s["parent"]) for i, s in client.slots.items()}
    assert by_name["Armature"][1] == "s0"
    assert by_name["leftHand"][1] == by_name["leftLowerArm"][0]
    ((renderer, members),) = client.kinds("SkinnedMeshRenderer")
    assert [b["targetId"] for b in members["Bones"]["elements"]] == [by_name[b][0] for b in BODY]
    assert result["renderer_id"] == renderer
    assert result["bones"] == len(BODY)
    assert client.mesh[0]["boneWeightCount"] == 4
    assert result["dancing"] is False
    assert not client.kinds("Panner1D")


async def test_dance_runs_on_parts_inside_resonite(tmp_path):
    client = FakeClient()
    result = await model_import.spawn_file(client, write_rigged(tmp_path), ORIGIN, "Cat", dance=True)
    assert result["dancing"] is True
    turns = client.kinds("ValueGradientDriver<floatQ>")
    targets = {members["Target"]["targetId"] for _, members in client.updates if "Target" in members}
    assert len(targets) == len(turns) + len(client.kinds("ValueGradientDriver<float3>"))
    assert len(turns[0][1]["Points"]["elements"]) == dance.STEPS + 1
    ((spread, members),) = client.kinds("ValueMultiDriver<float>")
    assert len(members["Drives"]["elements"]) == len(targets)
    ((_, clock),) = client.kinds("Panner1D")
    assert clock["_target"]["targetId"] == f"{spread}.Value"


async def test_a_model_that_cannot_dance_still_comes_in(tmp_path):
    client = FakeClient()
    result = await model_import.spawn_file(client, write_rigged(tmp_path, vrm=None), ORIGIN, "x", dance=True)
    assert result["dancing"] is False
    assert any("dance" in w for w in result["warnings"])


async def test_a_failed_import_leaves_nothing_behind(tmp_path):
    client = FakeClient(fail_on="SkinnedMeshRenderer")
    with pytest.raises(RuntimeError):
        await model_import.spawn_file(client, write_rigged(tmp_path), ORIGIN, "x")
    assert client.removed == ["s0"]


# -- Splats ----------------------------------------------------------------------

BASE = ["x", "y", "z", "f_dc_0", "f_dc_1", "f_dc_2", "opacity"]
SHAPE = ["scale_0", "scale_1", "scale_2", "rot_0", "rot_1", "rot_2", "rot_3"]


def write_ply(tmp_path, points, rest=0, names=None, name="plant.ply"):
    names = names or [*BASE, *[f"f_rest_{i}" for i in range(rest)], *SHAPE]
    head = ["ply", "format binary_little_endian 1.0", f"element vertex {len(points)}"]
    head += [f"property float {n}" for n in names] + ["end_header\n"]
    path = tmp_path / name
    path.write_bytes("\n".join(head).encode() + b"".join(struct.pack(f"<{len(p)}f", *p) for p in points))
    return path


def point(x=0.0, y=0.0, z=0.0, rest=(), rot=(1, 0, 0, 0)):
    return [x, y, z, 1.0, 0.0, -1.0, 0.0, *rest, -3.0, -4.0, -5.0, *rot]


def unpack(data):
    raw = gzip.decompress(data)
    magic, version, count, degree, bits, _, _ = struct.unpack("<IIIBBBB", raw[:16])
    assert (magic, version) == (0x5053474E, 2)
    places = [
        int.from_bytes(raw[16 + i * 3 : 19 + i * 3], "little", signed=True) / (1 << bits) for i in range(count * 3)
    ]
    return count, degree, [tuple(places[i : i + 3]) for i in range(0, len(places), 3)], raw[16 + count * 9 :]


def test_splat_stands_upright_on_its_spot(tmp_path):
    # PLY splats have y pointing down: y=2 is the lowest point.
    count, degree, places, rest = unpack(ply_to_spz(write_ply(tmp_path, [point(1, 2, 3), point(3, 0, 5)])))
    assert (count, degree) == (2, 0)
    assert places == [(-1, 0, 1), (1, 2, -1)]
    assert rest[0:2] == bytes([128, 128])  # half see-through
    assert rest[2:5] == bytes([166, 128, 89])  # colour
    assert rest[8:11] == bytes([112, 96, 80])  # size


def test_splat_rotation_and_reflections_follow_the_flip(tmp_path):
    s = math.sqrt(0.5)
    rest = [0.5, 0.25, -0.5] + [0.0] * 6  # red: y, z, x
    *_, tail = unpack(ply_to_spz(write_ply(tmp_path, [point(rest=rest, rot=(-s, 0, s, 0))], rest=9)))
    assert list(tail[7:10]) == [128, 218, 128]
    assert [tail[10 + i * 3] for i in range(3)] == [64, 96, 64]


def test_big_splat_converts_fast_and_stray_points_do_not_lift_it(tmp_path):
    points = [point(i % 100 / 10, i // 200 / 10, 1) for i in range(20000)]  # 10 wide, lowest at y=10
    points += [point(500, 900, -700)] * 20
    path = write_ply(tmp_path, points)
    started = time.perf_counter()
    _, _, places, _ = unpack(ply_to_spz(path))
    assert time.perf_counter() - started < 5  # real scans have 100,000 points and more
    assert abs(places[19999][1]) < 0.3
    assert abs(places[0][0] + 5) < 0.3


def test_broken_points_are_skipped(tmp_path):
    path = write_ply(tmp_path, [point(1), point(float("nan")), point(3)])
    assert unpack(ply_to_spz(path))[0] == 2


@pytest.mark.parametrize("names", [["x", "y", "z"], ["x", "y", "z", "red", "green", "blue"]])
def test_ordinary_ply_is_refused_by_name(tmp_path, names):
    with pytest.raises(SplatError, match="Gaussian splat"):
        ply_to_spz(write_ply(tmp_path, [[0.0] * len(names)], names=names))


def test_cut_off_ply_is_refused(tmp_path):
    path = write_ply(tmp_path, [point(), point()])
    path.write_bytes(path.read_bytes()[:-8])
    with pytest.raises(SplatError, match="cut off"):
        ply_to_spz(path)


async def test_splat_spawns_with_its_renderer(tmp_path):
    client = FakeClient()
    result = await model_import.spawn_file(client, write_ply(tmp_path, [point()]), ORIGIN, "Plant", scale=3)
    ((splat, _),) = client.kinds("StaticGaussianSplat")
    ((_, members),) = client.kinds("GaussianSplatRenderer")
    assert members["GaussianSplat"]["targetId"] == splat
    assert client.files[0][0].endswith(".spz")
    assert unpack(client.files[0][1])[0] == 1
    assert result["slot_id"] == "s0"
    assert client.slots["s0"]["scale"]["x"] == 3


async def test_spz_goes_in_unchanged(tmp_path):
    path = tmp_path / "a.spz"
    path.write_bytes(b"as is")
    client = FakeClient()
    await model_import.spawn_file(client, path, ORIGIN, "a")
    assert client.files == [(str(path), b"as is")]


async def test_unknown_file_types_are_refused(tmp_path):
    with pytest.raises(model_import.ImportFileError, match="fbx"):
        await model_import.spawn_file(FakeClient(), tmp_path / "a.fbx", ORIGIN, "a")


# -- Web routes and depot tool -----------------------------------------------------


@pytest.fixture
def web(monkeypatch):
    client = FakeClient()
    spawned = []
    monkeypatch.setattr(http_server, "_get_rl_client", lambda: client)
    monkeypatch.setattr("resonite_mcp.spawn_registry.record", lambda *a, **k: spawned.append((a, k)))
    api = TestClient(http_server.app)
    api.fake, api.spawned = client, spawned
    return api


def test_library_spawn_route_takes_models_and_splats(web, tmp_path):
    cat = {"file_path": str(write_rigged(tmp_path)), "dance": True, "scale": 0.5, "target_slot": "P"}
    answer = web.post("/rl/world/spawn-model", json=cat)
    assert (answer.status_code, answer.json()["dancing"]) == (200, True)
    assert web.fake.slots["s0"]["parent"] == "P"
    assert web.fake.slots["s0"]["scale"]["x"] == 0.5
    plant = {"file_path": str(write_ply(tmp_path, [point()]))}
    assert web.post("/rl/world/spawn-model", json=plant).status_code == 200
    assert [a[0] for a, _ in web.spawned] == ["model", "splat"]


def test_dropped_file_is_imported_and_cleaned_up(web, tmp_path):
    path = write_ply(tmp_path, [point()])
    answer = web.post(
        "/rl/world/inject-file",
        files={"file": ("../../evil/plant.ply", path.read_bytes())},
        data={"target_slot": "P", "pos_y": "1.5", "scale": "2"},
    )
    assert answer.status_code == 200, answer.text
    assert web.fake.slots["s0"] == {
        "name": "plant", "parent": "P", "position": {"x": 0, "y": 1.5, "z": 0}, "scale": {"x": 2, "y": 2, "z": 2},
    }  # fmt: skip
    assert not any(p.exists() for p in map(http_server.Path, [web.fake.files[0][0]]))


@pytest.mark.parametrize(("name", "content"), [("a.fbx", b"x"), ("bad.ply", b"ply\nend_header\n"), ("bad.glb", b"no")])
def test_dropped_file_that_cannot_work_says_why(web, name, content):
    answer = web.post("/rl/world/inject-file", files={"file": (name, content)})
    assert answer.status_code == 400
    assert name in answer.json()["detail"] or ".fbx" in answer.json()["detail"]


def test_library_lists_only_what_can_be_spawned(web, tmp_path, monkeypatch):
    for name in ("a.glb", "b.ply", "c.spz", "d.fbx", "e.blend"):
        (tmp_path / name).write_bytes(b"x")
    monkeypatch.setitem(http_server.ASSET_CATEGORIES, "splats", tmp_path)
    files = web.get("/rl/world/asset-files?category=splats").json()["files"]
    assert [f["filename"] for f in files] == ["a.glb", "b.ply", "c.spz"]


async def test_depot_spawns_splats_and_dancers(tmp_path, monkeypatch):
    client = FakeClient()

    async def get_client():
        return client

    monkeypatch.setattr(depot, "get_client", get_client)
    for kind in ("model", "splat"):
        monkeypatch.setitem(depot._DEPOTS[kind], "dir", tmp_path)
    write_ply(tmp_path, [point()])
    write_rigged(tmp_path, name="cat.gltf")
    splat = await depot.resonite_link_depot_spawn("splat", "plant.ply", scale=2)
    assert (splat["status"], splat["kind"]) == ("success", "splat")
    cat = await depot.resonite_link_depot_spawn("model", "cat.gltf", dance=True)
    assert (cat["status"], cat["dancing"]) == ("success", True)
