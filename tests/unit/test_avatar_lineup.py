"""Line-up of avatars against a pretend world. Nothing is launched and no socket is opened."""

import math

import pytest

from resonite_mcp import avatar_lineup as lineup
from resonite_mcp import essentials
from resonite_mcp.resonite_link import rl_unwrap, rl_value

TILT = (0.5, 0.5, 0.5, 0.5)


def _slot(sid, name, pos=(0, 0, 0), rot=(0, 0, 0, 1), scale=1.0):
    return {
        "id": sid,
        "name": rl_value("string", name),
        "position": rl_value("float3", dict(zip("xyz", pos, strict=True))),
        "rotation": rl_value("floatQ", dict(zip("xyzw", rot, strict=True))),
        "scale": rl_value("float3", dict.fromkeys("xyz", scale)),
    }


class World:
    """Answers like ResoniteLink. Each launched avatar arrives in a tilted Holder, far off its own origin."""

    def __init__(self, users=1):
        self.tree = {
            "Root": [_slot("users", "Users")],
            "users": [_slot(f"u{n}", f"User <noparse=3>Ann{n} (ID2E0{n})") for n in range(users)]
            + [_slot("old", "Holder", (9, 9, 9))],
            "old": [_slot("old-child", "Cat")],
        }
        self.moved = {}
        self.names = {}
        self.silent = set()
        self.closed = False

    async def launch(self, uri):
        if uri in self.silent:
            return
        n = uri[-1]
        self.tree["users"].append(_slot(f"h{n}", "Holder", (0, 1, 1), TILT, 0.5))
        self.tree[f"h{n}"] = [_slot(f"a{n}", self.names.get(uri, f"Avatar {n}"), (0.3, -1, 2), TILT, 2.0)]
        self.tree[f"a{n}"] = [_slot(f"b{n}", "Armature", (5, 0, 0))]
        self.tree[f"b{n}"] = [
            _slot(f"l{n}", "foot.L", (-0.1, 0.1, 0)),
            _slot(f"r{n}", "foot.R", (0.1, 0.1, 0)),
            _slot(f"t{n}", "Head", (0, 1.7, 0)),
        ]

    async def get_children(self, sid):
        return self.tree.get(sid, [])

    async def update_slot(self, data):
        self.moved[data["id"]] = data

    async def disconnect(self):
        self.closed = True

    def place(self, n, point):
        """Where a point of avatar n ends up in the world after the move."""
        holder = self.moved[f"h{n}"]
        child = self.tree[f"h{n}"][0]
        local = [c * 2.0 for c in point]
        inner = lineup._rotate(lineup._quat(child), tuple(local))
        inner = tuple((a + b) * 0.5 for a, b in zip(inner, lineup._vec(child, "position", 0), strict=True))
        turned = lineup._rotate(lineup._quat(holder), inner)
        return tuple(a + b for a, b in zip(turned, lineup._vec(holder, "position", 0), strict=True))


def _item(n, section="Avatars"):
    return {"uri": f"resrec:///G-X/R-{n}", "name": f"Avatar {n}", "record_name": f"Avatar {n}", "section": section}


@pytest.fixture
def world(monkeypatch):
    world = World()

    async def find(link):
        return _item(link[-1])

    async def connect(_port):
        return world

    monkeypatch.setattr(essentials, "find", find)
    monkeypatch.setattr(essentials, "launch", world.launch)
    monkeypatch.setattr(essentials, "resonite_running", lambda: True)
    monkeypatch.setattr(lineup, "_connect", connect)
    monkeypatch.setattr(lineup, "POLL", 0.001)
    monkeypatch.setattr(lineup, "ARRIVAL_TIMEOUT", 0.2)
    return world


def _links(count):
    return [f"resrec:///G-X/R-{n}" for n in range(count)]


def test_spots_face_the_middle_and_keep_apart():
    spots = lineup.spots(12, 90)
    assert len(spots) == 12
    for x, z, yaw in spots:
        ahead = (math.sin(math.radians(yaw)), math.cos(math.radians(yaw)))
        r = math.hypot(x, z)
        assert (x + ahead[0] * r, z + ahead[1] * r) == pytest.approx((0, 0), abs=1e-6)
    gaps = [math.dist(a[:2], b[:2]) for i, a in enumerate(spots) for b in spots[:i]]
    assert min(gaps) > 1.0
    assert lineup.spots(1, 90)[0][:2] == pytest.approx((2.8, 0), abs=1e-6)


@pytest.mark.asyncio
async def test_avatars_end_up_upright_on_the_floor_facing_the_user(world):
    result = await lineup.line_up(_links(6))
    assert result["status"] == "done"
    assert len(result["placed"]) == 6
    for n in range(6):
        feet, head = world.place(n, (5, 0.1, 0)), world.place(n, (5, 1.7, 0))
        assert feet[1] == pytest.approx(0.02, abs=1e-6)
        assert head[1] - feet[1] == pytest.approx(1.6, abs=1e-6)
        assert (head[0], head[2]) == pytest.approx((feet[0], feet[2]), abs=1e-6)
        nose = world.place(n, (5, 1.7, 1))
        assert math.hypot(nose[0], nose[2]) == pytest.approx(math.hypot(head[0], head[2]) - 1, abs=1e-6)


@pytest.mark.asyncio
async def test_moves_only_what_it_brought_in(world):
    await lineup.line_up(_links(5))
    assert set(world.moved) == {f"h{n}" for n in range(5)}
    assert world.closed


@pytest.mark.asyncio
async def test_says_which_did_not_arrive(world):
    world.silent.add("resrec:///G-X/R-1")
    result = await lineup.line_up(_links(3))
    assert result["status"] == "partial"
    assert result["missing"] == ["Avatar 1"]
    world.silent.update(_links(3))
    with pytest.raises(RuntimeError, match="No avatar arrived"):
        await lineup.line_up(_links(3))


@pytest.mark.asyncio
async def test_other_names_count_only_when_the_user_is_alone(world):
    world.names["resrec:///G-X/R-0"] = "Something else"
    assert (await lineup.line_up(_links(1)))["status"] == "done"
    world.tree = World(users=2).tree
    world.moved.clear()
    with pytest.raises(RuntimeError, match="No avatar arrived"):
        await lineup.line_up(_links(1))
    assert world.moved == {}


@pytest.mark.asyncio
async def test_refuses_bad_requests(world, monkeypatch):
    for links in ([], _links(13)):
        with pytest.raises(ValueError, match="1 to 12"):
            await lineup.line_up(links)
    monkeypatch.setattr(essentials, "resonite_running", lambda: False)
    with pytest.raises(RuntimeError, match="not running"):
        await lineup.line_up(_links(1))

    async def chair(_link):
        return _item(0, "Assets")

    monkeypatch.setattr(essentials, "find", chair)
    with pytest.raises(ValueError, match="Only avatars"):
        await lineup.line_up(_links(1))


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("sessions", "text"),
    [
        ([], "Enable ResoniteLink"),
        ([{"linkPort": 1, "sessionName": "A"}, {"linkPort": 2, "sessionName": "B"}], "port 2"),
    ],
)
async def test_needs_exactly_one_resonitelink_world(monkeypatch, sessions, text):
    async def discover(_seconds):
        return sessions

    monkeypatch.setattr(lineup, "discover_sessions", discover)
    with pytest.raises(RuntimeError, match=text):
        await lineup._connect(None)


def test_slot_values_survive_the_encoders():
    assert rl_unwrap(_slot("x", "N", (1, 2, 3))["position"]) == {"x": 1, "y": 2, "z": 3}
