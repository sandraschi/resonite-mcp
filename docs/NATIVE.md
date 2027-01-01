# Native desktop app (Tauri 2.0)

Windows installer bundling **Agent Lab** (`web_sota`) + HTTP backend (`:11363`) + presence gate.

## Prerequisites

- Rust (rustup) + MSVC build tools
- Node.js 20+
- uv + Python 3.12+ (`uv sync`, which also installs PyInstaller)
- WebView2 (Windows 11 OK; Windows 10 may need [WebView2 runtime](https://developer.microsoft.com/microsoft-edge/webview2/))

## Build

```powershell
just build-all
```

Pipeline (`native/build.ps1`). It stops at the first thing that is wrong:

1. Port check: shell, pages and CSP use the same one, and it is not the dev port
2. `web_sota` type check and production build
3. PyInstaller backend, `dist/resonite-mcp-backend.exe`, then a test of that exe: health, version, tools and curated
   worlds over HTTP on a free port, and the MCP handshake over stdio
4. Tauri app and NSIS installer; the app must not need `VCRUNTIME140.dll`, which a clean PC lacks

Output: `dist/resonite-mcp-<version>-setup.exe`

Then test the installer on a clean Windows with `mcp-central-docs/scripts/sandbox/test-installer.ps1` and note the result in
[BUILD_LOG.md](../BUILD_LOG.md).

## Dev

Terminal A - backend:

```powershell
just start-be
```

Terminal B - Tauri + Vite:

```powershell
just tauri-dev
```

Or build sidecar once, then `just build-native-debug` for a local `.exe` shell.

## Production API URLs

Tauri serves static `web_sota/dist`. All API calls use `http://127.0.0.1:11363` via `web_sota/src/lib/api-base.ts` (`apiUrl()`).
The port is the app's own (`resonite-mcp-native` in the fleet port registry), so the dev server on 10979 can run next to it.
It is set in four places, checked by `tests/unit/test_packaged_app.py`.

## Release artifacts (tag `v*`)

| Asset | Audience |
|-------|----------|
| `resonite-mcp-<version>.mcpb` | Claude Desktop / MCP hosts |
| `resonite-mcp-<version>-setup.exe` | Human operators (Agent Lab UI) |

## Notes

- **Resonite** is not bundled; Steam/standalone install still required.
- PyInstaller excludes `lancedb` / `sentence_transformers`, so the guide search does not work in the installed app.
- The installed app keeps its data in `%LOCALAPPDATA%\com.sandraschi.resonite-mcp\data` and its logs next to it in `logs`.
- Closing the window stops the backend with its whole process tree. The one-file exe is only a launcher; ending it
  alone would leave the server running.

## Reference

- Fleet standard: `mcp-central-docs/standards/rules/tauri_godot_sota.md`
- email-mcp / freecad-mcp / qcad-mcp `native/` layouts
