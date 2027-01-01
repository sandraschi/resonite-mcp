# resonite-mcp — Tool & API Reference

Moved out of README.md 2026-07-18 per fleet README_STRUCTURE standard.

> **Re-audit pending**: the tool inventory below dates from the 31-tool era and
> predates Agent Lab phases 1–6 (v0.5.0–v1.0.0: resonite_fleet, resonite_voice,
> Marble pipeline, VRM fleet ops, inventory adapter) and the 1.1.0 ResoniteLink
> protocol rewrite. Counts and mock/live status need re-verification against
> `src/resonite_mcp/tools/`. The ResoniteLink section below IS current (1.1.0).

## ResoniteLink (current, live-verified 2026-07-18)

Client implements upstream protocol **0.13.1** (see `docs/RESONITELINK_GUIDE.md`
for the capability table and live-verification record).

- `resonite_link_discover()` — LAN session discovery via UDP 12512. **Always use
  this instead of trusting the dashboard's displayed port.**
- `resonite_link_connect(host?, port?)` — connect; session metadata fetched on connect
- `resonite_link_spawn(...)` — creates named slots (template-URL spawning: not_implemented)
- `resonite_link_set(component_id, field, value)` / `resonite_link_get(component_id, field)`
- `resonite_link_call_method(...)` — sync method calls (protocol 0.11.0)
- `resonite_link_import_mesh_json(vertices, submeshes, bones?, blendshapes?)` —
  keeps texture coordinates, except with blendshapes (the result then carries a
  `warning`); returns an asset URL (`local://...`), not an entity ID.
- `resonite_link_spawn_mesh(vertices, submeshes, name?, pos_x/y/z?, color_r/g/b/a?)`
  — convenience: import + StaticMesh + MeshRenderer + optional PBS_Metallic
  material in one call. Live-verified 2026-07-18 as three manual steps, now wrapped.
- `resonite_link_import_texture(file_path)` — wire shape confirmed against
  upstream source, **not yet live-tested**. `file_path` resolves on the
  Resonite host machine.
- Python client (`resonite_mcp.resonite_link.ResoniteLinkClient`): full slot &
  component CRUD, reflection, batching, `rl_value`/`rl_ref`/`rl_auto`/`rl_list`
  helpers, plus `import_mesh_raw`/`import_mesh_json`/`import_texture_file`/`spawn_mesh` above.
- `resonite_link_depot_spawn(kind, name, pos_x/y/z?, scale?, dance?)` - spawns a depot model
  (.glb/.gltf/.vrm, with materials, pictures and skeleton; `dance` for human figures) or splat
  (.ply/.spz), or imports a depot texture.
- **Not in the protocol** (endpoints return not_implemented honestly): generic
  VRM/GLB/FBX file import, per-field-ref writes.
- **Not implemented client-side**: cubemap imports, and blendshapes over the
  binary mesh route.

## Session Management (4 tools)
- `resonite_session_start(session_name?, world_path?, avatar_slot?)`
- `resonite_session_status()`
- `resonite_session_end()`
- `resonite_world_load(world_path)` -- for `resrec:///` and `ressession:///` links it does
  the same as `resonite_worlds("open")`; other paths are sent over OSC

## Worlds (1 tool)
`resonite_worlds(operation, link?, query?, sort?, featured?, live?, tag?, owner?, updated_within_days?, page?, page_size?)`
- `search` -- full text over names, descriptions, tags and authors of all published worlds. Every word must
  appear and matches from its start; `"in quotes"` is a phrase, `-word` excludes. `sort`: relevance, visits,
  newest, updated, name, random. `live` keeps worlds with people in a public session now. The server holds a
  copy of the catalog in memory and refreshes it hourly (`catalog_as_of`)
- `wonderful` -- hand-picked beautiful worlds (`src/resonite_mcp/wonderful_worlds.json`) with live details
- `get` -- one world by link
- `open` -- open a world or join a session. **Starts Resonite on this PC.** Returns `sent_unconfirmed`
- `favorites`, `add_favorite`, `remove_favorite`, `history`, `clear_history` -- stored in `data/worlds.json`

HTTP: `GET /api/worlds`, `GET /api/worlds/wonderful`, `POST /api/worlds/open`,
`GET|POST|DELETE /api/worlds/favorites`, `GET|DELETE /api/worlds/history`.

## Essentials (1 tool)
`resonite_essentials(operation, link?, links?, query?, section?, folder?, sort?, picks_only?, port?, page?, page_size?)`
- `search` -- names, folders, authors and descriptions in the public Resonite Essentials folder. Same query rules
  as Worlds. `sort`: relevance, name, updated. The hand-picked avatars (`src/resonite_mcp/essentials_picks.json`)
  come first. The server keeps the list in memory for a day (`catalog_as_of`). Links into other users' folders are
  followed only inside Avatars; raw model files, licence texts and templates there are left out
- `bring_in` -- puts the item in front of the user, **in whichever world they are in**. Resonite must be running.
  Returns `sent_unconfirmed`
- `line_up` -- brings in up to 12 avatars from `links` and stands them around the user. The world needs
  ResoniteLink, which only its host can enable. `port` is needed only when several worlds have it on
- `favorites`, `add_favorite`, `remove_favorite` -- stored in `data/essentials.json`

Nothing outside Resonite can equip an avatar: open its context menu there and choose Equip Avatar.

HTTP: `GET /api/essentials`, `POST /api/essentials/bring-in`, `POST|GET /api/essentials/line-up` (start, then poll),
`GET|POST|DELETE /api/essentials/favorites`.

## Avatar Control (3 tools)
All three return `sent_unconfirmed`: they need an `OSC_Receiver` you built in-world.
- `resonite_avatar_load(avatar_path, slot?, parameters?)`
- `resonite_parameter_set(parameter_name, value, avatar_slot?)`
- `resonite_protoflux_execute(script_name, parameters?)`

## Inventory Management (7 tools)
`resonite_inventory_list / search / spawn / upload / delete / share / info` —
need a custom in-world OSC responder; spawn/upload/delete/share return
`sent_unconfirmed`. Plus `inventory_status`, which uses a mock catalog only with
`RESONITE_INVENTORY_MODE=mock` (it no longer falls back to it silently).

## OSC Communication (8 tools)
`send_osc`, `start_osc_server`, `stop_osc_server`, `get_received_messages`,
`get_latest_message`, `get_osc_server_stats`, `clear_osc_message_buffer`,
`test_osc_echo`. OSC remains useful for high-frequency parameter streaming
(e.g. avatar parameters); ResoniteLink is the primary control path.

## Fleet & Voice (Agent Lab era)
- `resonite_fleet` portmanteau — inkscape UI import, blender/gimp bridges,
  Marble staging (`list_marble_staging`, `import_worldlabs_batch`,
  `run_marble_pipeline`), VRM fleet ops (`list_vrm_staging`, `import_vrm_batch`,
  `pull_blender_vrm`, `pull_avatar_vrm`), ProtoFlux presets.
- `resonite_voice` portmanteau — voice macros + HTTP bridge.

## Plugin Management (6 tools)
`plugin_list / load / unload / reload / discover / info`

## System (3 tools)
`help(level?, topic?)`, `status(level?, focus?)`, `health_check()`

## HTTP API additions (2026-09-20)

New since the inventory above — all live-verified:

- `GET /api/system` — live MCP tool manifest (name, description, parameters
  for each of the 87 registered tools). Backs the webapp Tools page and the
  dashboard's tool-count badge; enumerated from the FastMCP server object,
  no static copy.
- `GET /api/world-builder/presets` + `POST /api/world-builder/build` —
  procedural room builder (`src/resonite_mcp/world_builder.py`). Form takes
  name/style/size/furniture-set/origin; every piece spawns as a real slot
  (BoxMesh + MeshRenderer + PBS_Metallic, colliders on shell, grabbable
  furniture, lights on lamps) over ResoniteLink. Requires a live link
  connection (503 otherwise); per-piece slot IDs in the response.
- `POST /api/resonite/inventory/upload-file` - answers 501 not implemented:
  Resonite has no inventory upload over OSC or ResoniteLink. Drag the file
  into Resonite instead.
- `GET /api/apps`, `GET /api/apps/health`, `POST /api/apps/ensure` —
  fleet Apps hub (`src/resonite_mcp/services/`), vendored 2026-09-20:
  registry entries with webapp ports, health-dot proxy, click-to-open.

Known honestly-unavailable (verified 2026-09-20, not silently stubbed):
inventory folder creation and OSC round-trips report nothing back —
Resonite isn't answering inventory requests at all right now (even list
times out), so the webapp Folder buttons stay disabled with the reason in
the tooltip. Contacts listing needs cloud auth (`resonite_rest_login`
first); the Share dialog falls back to manual username entry.

## Usage Examples

```python
# ResoniteLink-first workflow (the modern path)
sessions = await resonite_link_discover()
await resonite_link_connect(host="localhost", port=sessions[0]["linkPort"])
# ... slot CRUD via the client / World Inspector

# Session + avatar (legacy tools)
await resonite_session_start(session_name="MySession")
await resonite_world_load("resrec:///U-Owner/R-record-id")  # starts Resonite
await resonite_avatar_load("my-avatar", slot=0)  # needs your own OSC receiver
await resonite_parameter_set("Happy", 0.8)

# OSC parameter streaming
await send_osc("127.0.0.1", 9000, "/avatar/parameters/CustomParam", [0.75])
```

## HTTP API

HTTP mode: `resonite-mcp --host 127.0.0.1 --port 10979` → interactive docs at
`/docs`. Endpoint families: `/rl/*` (ResoniteLink incl. `GET /rl/discover`),
`/osc/*`, `/resonite/session|avatar|world|inventory/*`, `/plugins/*`,
`POST /api/v1/tool` (Agent Lab bridge), `/metrics` (Prometheus), `/health`.
