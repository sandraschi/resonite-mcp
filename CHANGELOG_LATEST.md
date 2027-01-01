# resonite-mcp 1.3.0 - 2027-01-01

## New
- **Worlds page**: search Resonite's public worlds, browse a hand-picked list of beautiful ones, open a world or join a
  session, and keep favorites and a history.
- **Essentials page**: search Resonite's free library (avatars, furniture, tools, gadgets), bring an item into your world,
  and line up several avatars to choose from.
- **Model import**: VRM, GLB and glTF files come in with materials, pictures and skeleton. Human figures can dance; the
  dance runs inside Resonite and goes on without this server.
- **Gaussian splats**: `.ply` and `.spz` files can be placed in the world.
- **World Builder and Spawned pages**: build a furnished room, and see what the app has placed in the world.
- **Windows installer**: `resonite-mcp-1.3.0-setup.exe` has the dashboard and its server; no Python or Node needed. It is
  not signed, so Windows asks before the first run: **More info**, then **Run anyway**.

## Changed
- **Breaking:** commands sent over OSC now answer `sent_unconfirmed` instead of `success`, because Resonite never confirms
  them.
- Imports, inventory and status no longer report invented results.

## Good to know
- World, model and splat import need a session that you host, with ResoniteLink enabled.
- Normal maps, shine maps and face shapes of models are not imported. FBX and OBJ files must be converted to GLB first.
- Resonite needs a few minutes to process the pictures of a new model; until then it can look full of holes.
- You need no login for worlds, essentials and building. Contacts and messages need an extra cloud login:
  [Do I need to log in?](https://github.com/sandraschi/resonite-mcp/blob/master/docs/ONBOARDING.md#do-i-need-to-log-in) The app's
  Help page is wrong that this login is kept for 30 days: it is gone after a restart. Logging in through an AI client does
  not log in the dashboard.
- Searching the bundled guides does not work in the installed app.

Full list: [CHANGELOG.md](https://github.com/sandraschi/resonite-mcp/blob/master/CHANGELOG.md).
