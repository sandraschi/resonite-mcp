# Onboarding — resonite-mcp

Get from zero to a talking Resonite bridge in ~10 minutes.

## What this is

MCP + HTTP bridge that lets AI agents control the Resonite social-VR platform:
avatars, worlds/sessions, inventory, ProtoFlux scripts, OSC, and asset import
(WorldLabs/Blender/Unity). You do NOT need VR hardware to run the server, but
live world control needs a running Resonite client.

## Prerequisites

- Python 3.12+, `uv` — `uv sync --group dev`
- Node 22+ (npm; webapp at `web_sota/`)
- Optional: Resonite (Steam id 2519830) for live control; Ollama (:11434) for chat

## Sanity check

```powershell
uv run python -m resonite_mcp --port 10979
Invoke-WebRequest http://127.0.0.1:10979/health -UseBasicParsing  # status ok
```

Then `./web_sota/start.ps1` — dashboard on :10978, backend :10979.

## Configuration

Set these as environment variables before the start; a `.env` file is not read. Variables that matter:

| Variable | Purpose |
|---|---|
| `RESONITE_USER_ID`, `RESONITE_TOKEN` | Cloud login, both needed: see [Do I need to log in?](#do-i-need-to-log-in) |
| `RESONITE_OSC_HOST/PORT` | OSC target, default 127.0.0.1:9000 |
| `MCP_PORT/MCP_HOST` | Backend bind, default 127.0.0.1:10979 |

No account or wrappee install is needed for guides/OSC-simulation paths; live
session tools need Resonite running and reachable.

## Do I need to log in?

Usually not. There are two separate logins:

| Login | What it is for |
|---|---|
| In Resonite itself | Your account, home world and avatars. This server never sees that login. |
| Cloud login of this server | Your contacts, messages, cloud records and cloud variables. Optional. |

**Works without the cloud login:**

- Searching worlds, the Essentials library and public sessions. Anyone may read those lists.
- Everything that acts in Resonite on your PC: opening and joining worlds, World Builder, importing models and splats,
  dancing. It goes through the running Resonite, where you are already logged in.

**If you do want contacts and messages**, the server needs your user id (`U-...`) and a token from Resonite:

1. In your AI client, call the tool `resonite_rest_login` with your Resonite name and password. Its answer contains
   `user_id` and `token`, and that server can use the cloud tools at once.
2. For the dashboard, set both as environment variables of your Windows account (Start menu, "Edit environment variables
   for your account"): `RESONITE_USER_ID` and `RESONITE_TOKEN`. Then close Resonite MCP and start it again.
3. The Cloud API page then shows "Login set: Yes". That means that both values are there, not that Resonite accepted
   them. The Contacts page shows whether it did.

Know before you do it:

- **Your password and the token become part of the chat** with your AI client. Skip the cloud login if you do not want
  that; there is no login form in the dashboard yet.
- **Treat the token like a password.** Whoever has it can use your account until it expires.
- **The tool login is gone when that server stops.** It is kept in memory only. Resonite accepts the token itself for
  about 30 days (24 hours with `remember_me=false`), so the environment variables last that long. Then log in again.
- **The AI client and the dashboard run separate servers.** A login in one does not log in the other.
- **Two-factor login is not supported:** the tool has no field for the code.

## Pitfalls

- Ports 10978/10979 must be free; `just kill-ports` clears zombies.
- Chat page needs Ollama on :11434 (direct fetch today; backend proxy planned).
- Companion Resonite mods (issue #3) are OPTIONAL and not required.
