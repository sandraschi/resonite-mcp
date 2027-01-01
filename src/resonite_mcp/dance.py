"""A looping dance for a rigged human figure, played by Resonite itself.

keyframes() works the dance out for one skeleton; attach() stores it in the
world as keyframe drivers on a shared clock, so it keeps running (and is saved
with the world) after this client is gone. Deleting the "Dance" slot stops it.

The figure sways and bounces for eight beats, with its arms low at first and
waving overhead in the middle. Hair, clothes, fingers and face do not move.
"""

from __future__ import annotations

import math
from typing import Any

from .avatar_lineup import Quat, Vec, _inverse, _qmul, _rotate
from .resonite_link import rl_list, rl_ref, rl_value

BEATS = 8
STEPS = 32
BEATS_PER_MINUTE = 112
FX = "[FrooxEngine]FrooxEngine."

_LIMBS = [s + part for s in ("left", "right") for part in ("UpperArm", "LowerArm", "UpperLeg", "LowerLeg", "Foot")]
NEEDED = {"hips", *_LIMBS}


def _turn(axis: str, degrees: float) -> Quat:
    half = math.radians(degrees) / 2
    x, y, z = (math.sin(half) if a == axis else 0.0 for a in "xyz")
    return (x, y, z, math.cos(half))


def _transforms(
    rig: dict[str, Any], rotations: dict[int, Quat] | None = None, hips: Vec | None = None
) -> list[tuple[Vec, Quat, Vec]]:
    """Position, rotation and scale of every slot relative to the model, at rest or posed."""
    done: list[tuple[Vec, Quat, Vec]] = []
    for i, slot in enumerate(rig["slots"]):
        at, turn, size = tuple(slot["position"]), tuple(slot["rotation"]), tuple(slot["scale"])
        if hips is not None and i == rig["humanoid"]["hips"]:
            at = hips
        turn = (rotations or {}).get(i, turn)
        if slot["parent"] is not None:
            p_at, p_turn, p_size = done[slot["parent"]]
            moved = _rotate(p_turn, tuple(a * s for a, s in zip(at, p_size, strict=True)))
            at = tuple(a + b for a, b in zip(p_at, moved, strict=True))
            turn = _qmul(p_turn, turn)
            size = tuple(a * b for a, b in zip(size, p_size, strict=True))
        done.append((at, turn, size))
    return done


def world_positions(
    rig: dict[str, Any], rotations: dict[int, Quat] | None = None, hips: Vec | None = None
) -> list[Vec]:
    return [at for at, _, _ in _transforms(rig, rotations, hips)]


def _pose(beat: float, leg: float) -> tuple[dict[str, Quat], float]:
    """Turns per bone and the sideways hip shift, for a T-pose facing -Z with its left at +X."""
    bounce, side, twist = math.cos(2 * math.pi * beat), math.sin(math.pi * beat), math.cos(math.pi * beat)
    up = 0.5 - 0.5 * math.cos(2 * math.pi * beat / BEATS)
    up = up * up * (3 - 2 * up)  # 0: arms low, 1: arms overhead
    shift = 0.06 * leg * side
    lean, roll, yaw = math.degrees(shift / leg), 7 * side, 9 * twist
    turns = {
        "hips": _qmul(_turn("y", yaw), _turn("z", roll)),
        "spine": _turn("z", -roll * 0.8),
        "chest": _qmul(_turn("y", -yaw * 1.3), _turn("z", -roll * 0.5)),
        "neck": _turn("x", 4 * bounce),
        "head": _qmul(_turn("z", 7 * side), _turn("x", -5 * bounce)),
    }
    for name, sign in (("left", 1), ("right", -1)):
        bend = 9 * (1 + bounce) * (1 + 0.35 * sign * side)
        turns[name + "UpperLeg"] = _qmul(_turn("z", -roll - lean), _turn("x", bend))
        turns[name + "LowerLeg"] = _turn("x", -2 * bend)
        turns[name + "Foot"] = _qmul(_turn("x", bend), _turn("z", lean))
        swing = sign * side
        turns[name + "UpperArm"] = _qmul(
            _turn("y", sign * 20 * (1 - up) * swing), _turn("z", sign * (-64 * (1 - up) + 48 * up + 8 * swing))
        )
        turns[name + "LowerArm"] = _qmul(
            _turn("y", sign * (65 + 15 * swing) * (1 - up)), _turn("z", sign * up * (45 + 22 * swing))
        )
        turns[name + "Hand"] = _turn("z", sign * up * 15 * side)
    return turns, shift


def keyframes(rig: dict[str, Any]) -> dict[str, Any] | None:
    """{"rotations": {slot: STEPS + 1 local rotations}, "hips": STEPS + 1 local hip positions}.

    None when the skeleton lacks the bones of a human figure.
    """
    human: dict[str, int] = rig["humanoid"]
    if not human.keys() >= NEEDED:
        return None
    rest = _transforms(rig)
    spot = {name: rest[slot][0] for name, slot in human.items()}
    leg = spot["leftUpperLeg"][1] - spot["leftFoot"][1]
    if leg <= 0:
        return None
    # Which way is the figure's left? Files face either way.
    left = [a - b for a, b in zip(spot["leftUpperLeg"], spot["rightUpperLeg"], strict=True)]
    facing = _turn("y", math.degrees(math.atan2(-left[2], left[0])))
    # Arms rarely rest exactly level: measure them, so that they end up where the dance wants them.
    level: dict[str, Quat] = {}
    for name, sign in (("left", 1), ("right", -1)):
        arm = [a - b for a, b in zip(spot[name + "LowerArm"], spot[name + "UpperArm"], strict=True)]
        x, y, _ = _rotate(_inverse(facing), tuple(arm))
        level[name] = _turn("z", sign * math.degrees(math.atan2(y, sign * x)))

    hips = human["hips"]
    parent = rig["slots"][hips]["parent"]
    p_turn, p_size = rest[parent][1:] if parent is not None else ((0.0, 0.0, 0.0, 1.0), (1.0, 1.0, 1.0))

    def moved_hips(offset: Vec) -> Vec:
        local = _rotate(_inverse(p_turn), offset)
        return tuple(a + b / s for a, b, s in zip(rig["slots"][hips]["position"], local, p_size, strict=True))

    rotations: dict[int, list[Quat]] = {human[name]: [] for name in _pose(0, leg)[0] if name in human}
    places: list[Vec] = []
    floor = min(spot["leftFoot"][1], spot["rightFoot"][1])
    for step in range(STEPS + 1):
        turns, shift = _pose(BEATS * step / STEPS, leg)
        frame: dict[int, Quat] = {}
        for name, turn in turns.items():
            if name not in human:
                continue
            slot = human[name]
            side = "left" if name.startswith("left") else "right"
            if name.endswith("UpperArm"):
                turn = _qmul(turn, _inverse(level[side]))
            elif name.endswith(("LowerArm", "Hand")):
                turn = _qmul(_qmul(level[side], turn), _inverse(level[side]))
            turn = _qmul(_qmul(facing, turn), _inverse(facing))
            # The turn is given in the model's axes; the slot wants it in its parent's.
            above = rig["slots"][slot]["parent"]
            above = rest[above][1] if above is not None else (0.0, 0.0, 0.0, 1.0)
            local = _qmul(_qmul(_qmul(_inverse(above), turn), above), tuple(rig["slots"][slot]["rotation"]))
            before = rotations[slot][-1] if rotations[slot] else local
            if sum(a * b for a, b in zip(local, before, strict=True)) < 0:  # same turn, shorter way round
                local = tuple(-v for v in local)
            frame[slot] = local
            rotations[slot].append(local)
        x, _, z = _rotate(facing, (shift, 0.0, 0.0))
        feet = world_positions(rig, frame, moved_hips((x, 0.0, z)))
        drop = min(feet[human["leftFoot"]][1], feet[human["rightFoot"]][1]) - floor
        places.append(moved_hips((x, -drop, z)))
    return {"rotations": rotations, "hips": places}


async def attach(client: Any, model_slot: str, slots: list[str], rig: dict[str, Any]) -> bool:
    """Make a spawned model dance. `slots` are the Resonite slots of rig["slots"]. False if it can't."""
    moves = keyframes(rig)
    if moves is None:
        return False
    box = await client.add_slot(name="Dance", parent_id=model_slot)
    drives = []

    async def drive(slot: int, field: str, values: list[tuple[float, ...]], kind: str) -> None:
        target = (await client.get_slot(slots[slot]))["data"][field]["id"]
        points = [
            {
                "$type": "syncObject",
                "members": {
                    "Position": rl_value("float", i / STEPS),
                    "Value": rl_value(kind, dict(zip("xyzw", v, strict=False))),
                },
            }
            for i, v in enumerate(values)
        ]
        driver = await client.add_component(
            box,
            f"{FX}ValueGradientDriver<{kind}>",
            {"Interpolate": rl_value("bool", True), "Points": rl_list(points)},
        )
        await client.update_component(driver, {"Target": rl_ref(target)})
        drives.append((await client.get_component(driver))["data"]["members"]["Progress"]["id"])

    for slot, values in moves["rotations"].items():
        await drive(slot, "rotation", values, "floatQ")
    await drive(rig["humanoid"]["hips"], "position", moves["hips"], "float3")

    spread = await client.add_component(
        box, FX + "ValueMultiDriver<float>", {"Drives": rl_list([rl_ref(d) for d in drives])}
    )
    value = (await client.get_component(spread))["data"]["members"]["Value"]["id"]
    await client.add_component(
        box,
        FX + "Panner1D",
        {
            "_target": rl_ref(value),
            "_speed": rl_value("float", BEATS_PER_MINUTE / 60 / BEATS),
            "_repeat": rl_value("float", 1.0),
        },
    )
    return True
