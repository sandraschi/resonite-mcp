# Resonite MCP — Build Log

## 2027-01-01 - 1.3.0, first Windows installer that passed the clean-PC test

Built with `native/build.ps1`, tested with `mcp-central-docs/scripts/sandbox/test-installer.ps1` (Windows Sandbox).
Published on 2027-01-01 as v1.3.0.

### Found before the first build (audit against TAURI_PRODUCTION_PITFALLS)
- The packaged server started with uvicorn's reloader, which cannot run inside an exe.
- The app used the dev port 10979. It has its own now, 11363.
- Chat and App Hub called the page's own address, which has no API in the installed app.
- Depots were kept in PyInstaller's temp folder, which is emptied on exit.
- Closing the window stopped only the launcher of the one-file exe (BUG-136).
- `/openapi.json` answered 500: the type `Response` was imported inside a function in a file with
  `from __future__ import annotations`.

### Found by the sandbox test
| Run | Result | Cause and fix |
|---|---|---|
| 1 | page walk refused | no `/api/v1/request-log`; added |
| 2 | server never started | the shell waited without limit for PowerShell; free port now checked directly, helper limited to 30 s |
| 3 | Windows Firewall covered every page | the dashboard listened for ResoniteLink sessions even without Resonite; now only while it runs |
| 3 | "Resonite connected" without Resonite | any process with "resonite" in its name counted, also our own exe; now the exact name |
| 4 | only 8 pages found | the web view's context menu was open and swallowed the scrolling; menu is off in the app now |
| 5 | passed, 13 of 13 | 32 pages opened; first start 19 s; installer SHA-256 `11fff2fdb87ca2f6a86a04c5f26bcf6340b630ea890a4e37e67267d4a8fd2e0d`, built from 1753f14 |
| 6 | passed, 13 of 13 | after the cloud login and App Hub fixes; 31 pages opened (App Hub is hidden without a fleet registry); first start 13 s; installer SHA-256 `ec153e512b9943b6f4fd37dfa84d4ea278758797a9cd6679809c9e0086a66a55`, built from 94282a1. **This is the 1.3.0 installer.** |

One build stopped at the stdio test because the PC was busy (the probe gives up after 90 s); it gets a second try now.

### Not covered
- The cloud login with a real account.
- Known and kept in 1.3.0: the Help page links to a private repo and says the cloud login is stored for 30 days.
- The update from an older installer: there is none, 1.2.0 had only the Claude Desktop bundle.
- Guide search (LanceDB, sentence-transformers) is not in the installer.
- Anything that needs Resonite: the sandbox has none.
- The installer is not signed.

## 2026-06-25 — Fleet Compliance Sprint

### Changes
- **native/build.ps1**: Fixed dangling `} -ForegroundColor Green` syntax error.
  Added API_BASE port gate, >=5 MB PyInstaller size gate, frozen binary smoke
  test. Bundles `.env.example` instead of `.env` (API key leak prevention).
- **native/tauri.conf.json**: `targets` changed from `"all"` to `["nsis"]`.
  Resources changed from `resources/.env` to `resources/.env.example`.
- **native/windows/hooks.nsh**: Fixed process names (`resonite-backend.exe` →
  `resonite-mcp-backend.exe`, `resonite-native.exe` → `resonite-mcp-native.exe`).
  Added `UninstallPrevious` macro. Increased `Sleep 2000` → `3000`.
- **pyproject.toml**: Added `prefab-ui>=0.14.0` to core dependencies.
- **.env.example**: Created at repo root with all documented env vars.
- **llms.txt / llms-full.txt**: Created LLM documentation files.
- **src/resonite_mcp/tools/resonite_link.py**: Surfaced 8 low-level client
  methods as MCP tools (read_field, write_field, get_node, get_children,
  add_slot, add_component, destroy_slot, reflect, batch).
- **src/resonite_mcp/tools/rest_api.py**: Added cloud variables CRUD tools
  and friends/contacts tools (`resonite_friends_list`, `resonite_friend_requests`,
  `resonite_friend_presence`).
- **src/resonite_mcp/tools/vbot.py**: New VBOT tools module wrapping existing
  OSC receiver spec (spawn, move, head, stop, list_types).
- **src/resonite_mcp/tools/prefab_cards.py**: Prefab App tools for dashboard
  status card and inventory list card.

### Build Result
- (pending first build after changes)
- 2027-01-01: no build followed this entry. `UninstallPrevious` and `Sleep 3000` were not in hooks.nsh when it was audited.
