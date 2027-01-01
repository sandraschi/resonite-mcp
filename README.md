# 🎭 Resonite MCP & Dashboard

<p align="center">
  <a href="https://github.com/casey/just"><img src="https://img.shields.io/badge/just-ready_to_go-7c5cfc?style=flat-square&logo=just&logoColor=white" alt="Just"></a>
  <a href="https://github.com/astral-sh/ruff"><img src="https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/ruff/main/assets/badge/v2.json" alt="Ruff"></a>
  <a href="https://python.org"><img src="https://img.shields.io/badge/Python-3.12+-3776AB?style=flat-square&logo=python&logoColor=white" alt="Python"></a>
  <a href="https://github.com/PrefectHQ/fastmcp"><img src="https://img.shields.io/badge/FastMCP-3.4-7c5cfc?style=flat-square" alt="FastMCP"></a>
  <img src="https://img.shields.io/badge/ResoniteLink-0.13.1_live--verified-22c55e?style=flat-square" alt="ResoniteLink live-verified">
  <a href="https://opensource.org/licenses/MIT"><img src="https://img.shields.io/badge/License-MIT-yellow.svg" alt="MIT"></a>
</p>

**Talk to your virtual world.**

Resonite MCP is an integration bridge and state-of-the-art web dashboard that connects AI assistants to the **Resonite** social VR platform. Using natural language, you can command your world, customize your avatar, inspect your sessions, and control your telemetry directly through chat.

## Install

**Windows app (recommended):** download `resonite-mcp-{version}-setup.exe` from [Releases](https://github.com/sandraschi/resonite-mcp/releases) and run it. It contains the dashboard and its server; you need neither Python nor Node. The installer comes with version 1.3.0 and later; 1.2.0 and older have only the Claude Desktop bundle.

The installer is not signed, so Windows may show "Windows protected your PC". Click **More info**, then **Run anyway**.

**Claude Desktop:** download `resonite-mcp-{version}.mcpb` from [Releases](https://github.com/sandraschi/resonite-mcp/releases) and open it, or run:

```powershell
irm https://github.com/sandraschi/resonite-mcp/releases/latest/download/install.ps1 | iex
```

Other AI clients, updating and removing: [INSTALL.md](INSTALL.md). Running from source: [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md).

---

## ✨ Key Features

* 🤖 **AI Assistant Integration (MCP)**: Use natural language with your AI chat client to build and edit objects and slots in your live session over ResoniteLink, and to send OSC commands to receivers you built yourself.
* 🧬 **Avatar & Biometric Tuning**: Send avatar parameters (smoothing, eye tracking, lipsync, expressions) over OSC. Send-only: your avatar needs an `OSC_Receiver` that uses them, and nothing is read back.
* 👥 **Socials & Contacts**: Check who is online and join a friend's session with one click (needs a Resonite cloud login).
* 🧭 **Worlds**: Full-text search of Resonite's public world catalog with sorting and filters, browse a hand-picked list of beautiful worlds, open a world or join a running session in Resonite, and keep favorites and a history. No login needed.
* 🪑 **Essentials**: Search Resonite's free library of avatars, furniture, tools and gadgets with pictures, star what you like, put an item into the world you are in, and line up several avatars to choose from. No login needed.
* 📦 **In-World Spawning**: Spawn shapes, lights, 3D models (VRM, GLB, glTF) and Gaussian splats into your session over ResoniteLink, and make human figures dance. Inventory search and spawn need your own in-world OSC responder; browsing the real cloud inventory from the dashboard is planned.
* 🏠 **World Builder**: Assemble a furnished room in your live session from a form — 5 styles, 3 sizes, 4 furniture sets, spawned piece-by-piece over ResoniteLink with a full build report.
* 📥 **Asset Downloads**: No official marketplace exists, so the page collects the real sources instead — Unity exporter, mod tools, model libraries, community links — plus the import path into Resonite.
* 🛰️ **Fleet Apps Hub**: On a development PC with a fleet registry, lists its webapps with health dots and click-to-open. Without one the page says so.
* 🎨 **Visual Dashboard & Gallery**: Monitor connection health, inspect the world's node tree, and browse a gallery of the screenshots in `web_sota/public/screenshots`.

### What works today

| Feature | State | Notes |
|---|---|---|
| ResoniteLink: slots, components, meshes, World Builder, 2D map | Implemented | You must host the session and enable ResoniteLink |
| Public session list | Implemented | No login needed |
| Contacts, cloud records, cloud variables | Implemented | Needs a Resonite cloud login |
| Avatar parameters, ProtoFlux triggers, voice macros, inventory actions | Partial | Sent over OSC; answers say `sent_unconfirmed`. Works only with an `OSC_Receiver` you built in-world |
| WorldLabs, Blender and Unity assets | Partial | Files are fetched to this PC; drag them into Resonite to import |
| World catalog, Wonderful Worlds list, favorites, history | Implemented | No login needed. Search covers names, descriptions, tags and authors in a copy refreshed hourly; history covers what you opened through this app |
| Opening worlds, joining sessions | Partial | Hands the link to Resonite on this PC (Windows only) and says `sent_unconfirmed`. Tried with Resonite already running; starting Resonite this way is not yet tried |
| Essentials library: search, favorites, bring an item in | Implemented | No login needed. Resonite must be running on this PC (Windows only); the item appears in the world you are in, and Resonite does not confirm it |
| Line up avatars | Implemented | You must host the world and enable ResoniteLink. Equipping is done by hand in Resonite |
| Model import: VRM, GLB, glTF | Implemented | You must host the world and enable ResoniteLink. Brings materials, pictures and skeleton; normal maps, shine maps and face shapes are left out. Models arrive as objects, not as avatars you can wear |
| Dancing models | Implemented | Human figures (VRM, or Mixamo-style bone names). The dance runs inside Resonite, so it goes on without this server |
| Gaussian splats: `.ply`, `.spz` | Implemented | You must host the world and enable ResoniteLink |
| FBX and OBJ import, inventory upload | Not possible yet | ResoniteLink 0.13.1 has no such message; convert FBX and OBJ to GLB first |

---

## 🌐 The Build-and-Inhabit Fleet Ecosystem

This repository is not just a standalone connector, but a vital node in a wider **Multi-Agent Fleet Ecosystem**:

* **Multi-Node Federation**: Supports federated asset caching under the standard directory `~/.avatarmcp/` and uses `MCP_BRIDGE_URLS` for cross-network state synchronization between developer nodes.
* **Build-and-Inhabit Pipeline**: Integrates external design environments (such as **Blender, GIMP, and Inkscape**) directly into VR platforms (such as **Resonite, VRChat, and Vircadia**). Assets are automatically compiled, staged, spawned in-world over WebSockets, and inhabited by the agent via real-time OSC telemetry.
* *For complete details on the architecture, setup stages, and platform behaviors, read the **[Build-and-Inhabit Pipeline Guide](BUILD_AND_INHABIT_PIPELINE.md)** and **[VR Worlds Comparison Guide](VR_WORLDS_COMPARISON.md)**.*

---

## ⛩️ The Miko's Digital Shrine

In the spirit of kami and miko -- this MCP server serves as a bridge between human creators and the digital spirits of virtual worlds. The kawaii and clever miko tends the shrines of code, ensuring the kami of creation flow freely through our digital spaces.

---

## 🚀 Quick Start (Get Running in 3 Steps)

### Step 1: Launch Resonite
Make sure the Resonite game client is running on Steam. Enable the ResoniteLink connection inside the session settings (Dashboard ➔ Session ➔ Settings ➔ Enable ResoniteLink).

### Step 2: Start the Dashboard
Install the app (see [Install](#install)) and start **Resonite MCP** from the Start menu. The first start can take up to a minute.

### Step 3: Connect your AI Assistant
Claude Desktop: install the `.mcpb` bundle from [Releases](https://github.com/sandraschi/resonite-mcp/releases). For any other AI client, [INSTALL.md](INSTALL.md) has the configuration to copy.

---

## Fleet Crossconnects (Companions)

`resonite-mcp` works completely standalone. You can optionally connect it with companion servers in the `sandraschi` fleet to unlock extended features:

| Companion Server | Feature Unlocked | Status | Setup |
|---|---|---|---|
| [`blender-mcp`](https://github.com/sandraschi/blender-mcp) | asset-decimation, gltf-vrm-pipeline | Optional | [Install Guide](https://github.com/sandraschi/blender-mcp#quick-install) |
| [`yahboom-mcp`](https://github.com/sandraschi/yahboom-mcp) | digital-twin-visualization, vbot-teleoperation | Optional | [Install Guide](https://github.com/sandraschi/yahboom-mcp#quick-install) |
| [`teleoperator-mcp`](https://github.com/sandraschi/teleoperator-mcp) | osc-robot-teleop, vr-controller-stream | Optional | [Install Guide](https://github.com/sandraschi/teleoperator-mcp#quick-install) |
| [`mixx-dj-mcp`](https://github.com/sandraschi/mixx-dj-mcp) | live-dj-audio-stream, bpm-reactive-dance-rig | Optional | [Install Guide](https://github.com/sandraschi/mixx-dj-mcp#quick-install) |

> **Self-Contained Companions**: Fleet companions operate independently. Installing companions does not trigger transitive dependency chains.

---

## 📚 Documentation Index

For deep architectural details, setup advice, and API references, check out our dedicated guides:

| Guide | Description |
| :--- | :--- |
| **[ARCHITECTURE.md](ARCHITECTURE.md)** | High-level system architecture, protocols, and port mappings |
| **[INSTALL.md](INSTALL.md)** | Full installation paths and environment configurations |
| **[docs/TOOLS.md](docs/TOOLS.md)** | List of the 88 Python tools and HTTP API endpoints |
| **[docs/RESONITELINK_GUIDE.md](docs/RESONITELINK_GUIDE.md)** | Deep-dive into the ResoniteLink WebSocket protocol |
| **[VR_WORLDS_COMPARISON.md](VR_WORLDS_COMPARISON.md)** | Detailed comparison between Resonite, VRChat, and Vircadia |
| **[BUILD_AND_INHABIT_PIPELINE.md](BUILD_AND_INHABIT_PIPELINE.md)** | Automation stages from Blender/GIMP to live VR injection |
| **[COMMUNITY_RESOURCES.md](COMMUNITY_RESOURCES.md)** | Links to RML modding, video tutorials, subreddits, and Discords |
| **[BEGINNERS_GUIDE.md](BEGINNERS_GUIDE.md)** | Onboarding basics and control references for new users |
| **[docs/ONBOARDING.md](docs/ONBOARDING.md)** | 10-minute setup: prerequisites, env vars, sanity check, pitfalls |

---

## 📈 Status & Roadmap
* **Current Version**: `v1.3.0` (ResoniteLink Protocol 0.13.1).
* **Compliance**: Agent Lab Phases 1–6 complete. Slot CRUD over ResoniteLink is live-verified. OSC commands are send-only and unconfirmed.
* **TODO -- nearby-object search**: overte-mcp has a spatial `find_nearby` query built on Overte's `Entities.findEntities`; ResoniteLink has no equivalent primitive, so this hasn't been ported. Building it would mean walking the scene graph (recursive `get_children`/`get_slot` from a root, filtering by distance client-side) instead of a single server-side spatial query -- a different, slower design, not a straight port. See `CHANGELOG.md` (2026-09-02 entries) for the rest of what *did* port cleanly from overte-mcp (animate, fixture spawner, model/texture depot + backup).
* **License**: MIT Licensed. Made with care for the Resonite community.
