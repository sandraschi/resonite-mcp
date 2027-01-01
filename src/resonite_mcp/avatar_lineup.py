"""Bring several avatars into Resonite and stand them in arcs, facing the user.

An avatar sent to Resonite arrives tilted, on top of the previous one. To sort
that out the world must have ResoniteLink switched on, which only its host can
do. Seen in Resonite on 2027-01-01:

- Each item arrives as a new slot named "Holder" with the avatar as its child,
  below the "Users" slot of the home world. Other worlds may use Root itself.
- An avatar's origin is not at its feet and often not even near its body, so
  foot and head bones are looked up to place it.
- Avatars stand upright along their own +Y and look along +Z. The few that look
  along +X are marked in essentials_picks.json.

Only slots that appear after our own request are ever moved.
"""

from __future__ import annotations

import asyncio
import logging
import math
import re
import time
from collections.abc import Callable
from typing import Any

from . import essentials
from .resonite_link import ResoniteLinkClient, ResoniteLinkError, discover_sessions, rl_unwrap, rl_value
from .worlds import plain_name

logger = logging.getLogger(__name__)

MAX_AVATARS = 12
BATCH = 4
ARRIVAL_TIMEOUT = 40.0
POLL = 0.5
DISCOVERY_SECONDS = 11.0
ROWS = ((6, 2.8, 0.0), (6, 3.9, 14.0))  # avatars, metres from the user, degrees of offset
STEP = 28.0
HEAD_HEIGHT = 1.4  # for avatars without feet
MAX_BONE_SLOTS = 600

NO_LINK = (
    "No ResoniteLink session found. In Resonite open the Dashboard, then Session, Settings, "
    "Enable ResoniteLink, and try again. Only the host of a world can do that."
)

Vec = tuple[float, float, float]
Quat = tuple[float, float, float, float]

_FOOT = re.compile(r"(left|right)[ _.]?foot( proxy)?|foot[._ ]?[lr]|[lr][._ ]?foot", re.I)
_HEAD = re.compile(r"head( proxy)?", re.I)

_busy = asyncio.Lock()


def _qmul(a: Quat, b: Quat) -> Quat:
    ax, ay, az, aw = a
    bx, by, bz, bw = b
    return (
        aw * bx + ax * bw + ay * bz - az * by,
        aw * by - ax * bz + ay * bw + az * bx,
        aw * bz + ax * by - ay * bx + az * bw,
        aw * bw - ax * bx - ay * by - az * bz,
    )


def _inverse(q: Quat) -> Quat:
    return (-q[0], -q[1], -q[2], q[3])


def _rotate(q: Quat, v: Vec) -> Vec:
    x, y, z, _ = _qmul(_qmul(q, (*v, 0.0)), _inverse(q))
    return (x, y, z)


def _yaw(degrees: float) -> Quat:
    """Turn around the vertical axis; 0 looks along +Z, 90 along +X."""
    half = math.radians(degrees) / 2
    return (0.0, math.sin(half), 0.0, math.cos(half))


def _vec(slot: dict[str, Any], field: str, default: float) -> Vec:
    v = rl_unwrap(slot.get(field)) or {}
    return (float(v.get("x", default)), float(v.get("y", default)), float(v.get("z", default)))


def _quat(slot: dict[str, Any]) -> Quat:
    v = rl_unwrap(slot.get("rotation")) or {}
    return (float(v.get("x", 0)), float(v.get("y", 0)), float(v.get("z", 0)), float(v.get("w", 1)))


def spots(count: int, heading: float) -> list[tuple[float, float, float]]:
    """(x, z, yaw) around the user for each avatar: two arcs centred on heading, everyone facing the middle."""
    result = []
    for size, radius, shift in ROWS:
        row = min(size, count - len(result))
        for i in range(row):
            angle = heading + shift + (i - (row - 1) / 2) * STEP
            x, z = radius * math.sin(math.radians(angle)), radius * math.cos(math.radians(angle))
            result.append((x, z, angle + 180))
    return result


async def _bones(client: Any, avatar: dict[str, Any], scale: Vec) -> tuple[list[Vec], list[Vec]]:
    """Foot and head positions in the holder's own axes, its scale included."""
    feet: list[Vec] = []
    heads: list[Vec] = []

    def below(parent: tuple[Vec, Quat, Vec], slot: dict[str, Any]) -> tuple[Vec, Quat, Vec]:
        pos, rot, sc = parent
        local = _vec(slot, "position", 0)
        x, y, z = _rotate(rot, (local[0] * sc[0], local[1] * sc[1], local[2] * sc[2]))
        own = _vec(slot, "scale", 1)
        return (
            (pos[0] + x, pos[1] + y, pos[2] + z),
            _qmul(rot, _quat(slot)),
            (sc[0] * own[0], sc[1] * own[1], sc[2] * own[2]),
        )

    level = [(avatar["id"], below(((0.0, 0.0, 0.0), (0.0, 0.0, 0.0, 1.0), scale), avatar))]
    visited = 0
    while level and visited < MAX_BONE_SLOTS and not (len(feet) >= 2 and heads):
        deeper = []
        for start in range(0, len(level), 8):
            chunk = level[start : start + 8]
            visited += len(chunk)
            for (_, transform), children in zip(
                chunk, await asyncio.gather(*(client.get_children(i) for i, _ in chunk)), strict=True
            ):
                for child in children:
                    at = below(transform, child)
                    name = plain_name(rl_unwrap(child.get("name")))
                    if _FOOT.fullmatch(name):
                        feet.append(at[0])
                    elif _HEAD.fullmatch(name):
                        heads.append(at[0])
                    deeper.append((child["id"], at))
        level = deeper
    return feet, heads


def _pose(
    feet: list[Vec],
    heads: list[Vec],
    avatar: dict[str, Any],
    forward: str,
    spot: tuple[float, float, float],
    floor: Vec,
) -> tuple[Vec, Quat]:
    """Holder position and rotation that put the avatar upright on its spot."""
    x, z, yaw = spot
    stand = _yaw(yaw - 90) if forward == "x" else _yaw(yaw)
    rotation = _qmul(stand, _inverse(_quat(avatar)))
    turned = [_rotate(rotation, p) for p in feet or heads] or [(0.0, 0.0, 0.0)]
    low = min(p[1] for p in turned)
    wanted = floor[1] + (HEAD_HEIGHT if heads and not feet else 0.02)
    mid_x = sum(p[0] for p in turned) / len(turned)
    mid_z = sum(p[2] for p in turned) / len(turned)
    return (floor[0] + x - mid_x, wanted - low, floor[2] + z - mid_z), rotation


async def _containers(client: Any) -> list[str]:
    """Where spawned items can show up: Root, and "Users" in the home world."""
    top = await client.get_children("Root")
    return ["Root", *(s["id"] for s in top if rl_unwrap(s.get("name")) == "Users")]


async def _slots(client: Any, containers: list[str]) -> dict[str, dict[str, Any]]:
    lists = await asyncio.gather(*(client.get_children(c) for c in containers))
    return {s["id"]: s for slots in lists for s in slots}


async def _bring(
    client: Any, containers: list[str], items: list[dict[str, Any]], known: set[str], alone: bool
) -> list[tuple[dict[str, Any], dict[str, Any], dict[str, Any]]]:
    """Send a batch and wait for it. Returns (item, holder, avatar) for everything that arrived.

    Unless the user is alone in the world, a slot with another name may be somebody else's and is left out.
    """
    for item in items:
        await essentials.launch(item["uri"])
        await asyncio.sleep(POLL)
    waiting = list(items)
    arrived: list[tuple[dict[str, Any], dict[str, Any]]] = []
    deadline = time.monotonic() + ARRIVAL_TIMEOUT
    while len(arrived) < len(items) and time.monotonic() < deadline:
        for sid, slot in (await _slots(client, containers)).items():
            if sid in known or rl_unwrap(slot.get("name")) != "Holder":
                continue
            # It is empty for a moment while the avatar loads.
            if children := await client.get_children(sid):
                known.add(sid)
                arrived.append((slot, children[0]))
        if len(arrived) < len(items):
            await asyncio.sleep(POLL)

    result, unnamed = [], []
    for holder, avatar in arrived:
        name = plain_name(rl_unwrap(avatar.get("name"))).casefold()
        # The longest match wins: "Experiment" also starts "Experiment with 3D Mouth".
        matches = [i for i in waiting if name.startswith(i["record_name"].casefold())]
        if matches:
            item = max(matches, key=lambda i: len(i["record_name"]))
            waiting.remove(item)
            result.append((item, holder, avatar))
        else:
            unnamed.append((holder, avatar))
    if alone:
        # Some avatars are called differently inside. What is left over belongs together.
        result += [(item, holder, avatar) for item, (holder, avatar) in zip(list(waiting), unnamed, strict=False)]
    return result


async def _connect(port: int | None) -> Any:
    if port is None:
        found = {s["linkPort"]: s for s in await discover_sessions(DISCOVERY_SECONDS)}
        if not found:
            raise RuntimeError(NO_LINK)
        if len(found) > 1:
            names = ", ".join(f"{plain_name(s.get('sessionName'))} (port {p})" for p, s in found.items())
            raise RuntimeError(f"Several worlds have ResoniteLink on: {names}. Say which port to use.")
        port = next(iter(found))
    client = ResoniteLinkClient(port=port)
    if not await client.connect():
        raise RuntimeError(f"Could not connect to ResoniteLink on port {port}. {NO_LINK}")
    return client


async def line_up(
    links: list[str], port: int | None = None, progress: Callable[[str], None] = lambda _text: None
) -> dict[str, Any]:
    """Bring in up to 12 avatars and arrange them. Raises ValueError or RuntimeError with a message for the user."""
    links = list(dict.fromkeys(links))
    if not 1 <= len(links) <= MAX_AVATARS:
        raise ValueError(f"Choose 1 to {MAX_AVATARS} avatars.")
    items = [await essentials.find(link) for link in links]
    if wrong := [i["name"] for i in items if i["section"] != "Avatars"]:
        raise ValueError(f"Only avatars can be lined up, not: {', '.join(wrong)}")
    if _busy.locked():
        raise RuntimeError("A line-up is already running.")
    async with _busy:
        if not await asyncio.to_thread(essentials.resonite_running):
            raise RuntimeError("Resonite is not running.")
        progress("Looking for your world")
        client = await _connect(port)
        try:
            return await _line_up(client, items, progress)
        except ResoniteLinkError as exc:
            raise RuntimeError(f"ResoniteLink failed part way: {exc}") from exc
        finally:
            await client.disconnect()


async def _line_up(client: Any, items: list[dict[str, Any]], progress: Callable[[str], None]) -> dict[str, Any]:
    forward = {link: p.get("forward", "z") for link, p in essentials.picks().items()}
    containers = await _containers(client)
    before = await _slots(client, containers)
    known = set(before)
    users = [s for s in before.values() if re.match(r"User .*\(ID\w+\)$", plain_name(rl_unwrap(s.get("name"))))]
    arrivals: list[tuple[dict[str, Any], dict[str, Any], dict[str, Any]]] = []
    for start in range(0, len(items), BATCH):
        batch = items[start : start + BATCH]
        progress(f"Bringing in {start + 1} to {start + len(batch)} of {len(items)}")
        came = await _bring(client, containers, batch, known, alone=len(users) == 1)
        arrivals += came
        if not came:
            break
    if not arrivals:
        raise RuntimeError(
            "No avatar arrived in the world that has ResoniteLink on. "
            "If you are in another world, they may have appeared there instead."
        )

    drops = [_vec(h, "position", 0) for _, h, _ in arrivals]
    drop = (sum(d[0] for d in drops) / len(drops), 0.0, sum(d[2] for d in drops) / len(drops))
    # Items appear in front of the user, which also tells where the user is looking.
    floor = _vec(users[0], "position", 0) if len(users) == 1 else drop
    dx, dz = drop[0] - floor[0], drop[2] - floor[2]
    heading = math.degrees(math.atan2(dx, dz)) if math.hypot(dx, dz) > 0.1 else 0.0

    arrivals.sort(key=lambda a: items.index(a[0]))
    placed, guessed = [], []
    for (item, holder, avatar), spot in zip(arrivals, spots(len(arrivals), heading), strict=True):
        progress(f"Placing {item['name']}")
        feet, heads = await _bones(client, avatar, _vec(holder, "scale", 1))
        if not feet and not heads:
            guessed.append(item["name"])
        position, rotation = _pose(feet, heads, avatar, forward.get(item["uri"], "z"), spot, floor)
        await client.update_slot(
            {
                "id": holder["id"],
                "position": rl_value("float3", dict(zip("xyz", position, strict=True))),
                "rotation": rl_value("floatQ", dict(zip("xyzw", rotation, strict=True))),
            }
        )
        placed.append(item["name"])
    missing = [i["name"] for i in items if i["name"] not in placed]
    message = f"Lined up {len(placed)} of {len(items)} avatar(s). To wear one, open its context menu, Equip Avatar."
    if missing:
        message += f" Did not arrive in time: {', '.join(missing)}."
    if guessed:
        message += f" No bones found, so the height is a guess: {', '.join(guessed)}."
    return {"status": "partial" if missing else "done", "message": message, "placed": placed, "missing": missing}
