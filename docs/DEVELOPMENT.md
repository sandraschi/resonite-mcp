# resonite-mcp — Development

Moved out of README.md 2026-07-18 per fleet README_STRUCTURE standard.

## Project Structure

```
resonite-mcp/
  src/resonite_mcp/
    server.py            # Main MCP server
    resonite_link.py     # ResoniteLink protocol client (0.13.1)
    http_server.py       # FastAPI HTTP server
    tools/               # Tool modules (session, avatar, inventory, fleet, ...)
    plugins/             # Plugin system (OSC extensions, ProtoFlux helpers)
  tests/
    unit/                # incl. test_resonite_link_protocol.py (22 wire-format tests)
    integration/
  web_sota/              # Dashboard webapp (port 10978)
  docs/                  # This folder
  assets/prompts/
```

Note: `mcp-server/` at repo root is a legacy duplicate tree — treat
`src/resonite_mcp/` as canonical (cleanup candidate).

## Run from source

```powershell
# Install just if you don't have it
winget install Casey.Just    # Windows
# scoop install just          # Windows (alternative)
# brew install just           # macOS
# sudo apt install just       # Debian/Ubuntu
# cargo install just          # Linux (Rust)

git clone https://github.com/sandraschi/resonite-mcp
cd resonite-mcp
just             # interactive recipe dashboard, opens in your browser
just bootstrap   # install all dependencies
just start       # start backend and dashboard
just serve       # or: backend only (port 10979)
```

The dashboard is then at `http://localhost:10978`, the API docs at `http://localhost:10979/docs`. The installed
app uses port 11363, so both can run at the same time.

> **Why not `pip install`?** MCP servers bundle webapps, configs, project scaffolding, and tooling that a flat Python
> package can't deliver. PyPI offers no safety advantage - it doesn't audit packages either. `just` gives you the
> complete, ready-to-run stack.

### Without `just`

1. Install [Python 3.12+](https://python.org) and [uv](https://docs.astral.sh/uv/)
2. Clone and enter the repo (as above)
3. Install dependencies: `uv sync --all-extras`. That includes the `rag` extra (LanceDB + sentence-transformers, needed
   for `search_guides`/`ask_resonite`). Plain `uv sync` is a much lighter install that omits semantic doc search.
4. Start the server:
   ```powershell
   # stdio mode (for MCP clients like Claude Desktop)
   uv run python -m resonite_mcp --stdio

   # HTTP mode (for web dashboard)
   uv run python -m resonite_mcp --port 10979
   # and in a second terminal, the dashboard
   just start-fe
   ```

### AI client on the source checkout

In `claude_desktop_config.json` (or the configuration of another client):

```json
"mcpServers": {
  "resonite-mcp": {
    "command": "uv",
    "args": ["--directory", "D:/Dev/repos/resonite-mcp", "run", "resonite-mcp", "--stdio"]
  }
}
```

Clients that start Python directly: `python -m resonite_mcp --stdio` with `PYTHONPATH=src`.

### Troubleshooting

| Issue | Fix |
|---|---|
| `just` not found | Install via `winget install Casey.Just`, `scoop install just`, or `brew install just` |
| Port conflict | Run `just kill-ports` to free ports 10978 and 10979 |
| Dependencies out of sync | `uv sync --all-extras` |

## Workflow

```powershell
just              # interactive recipe dashboard
just bootstrap    # install deps
just dev          # dev server
just lint / fix   # ruff
just mcpb-pack    # Claude Desktop bundle -> dist/*.mcpb
just build-all    # Tauri NSIS installer
```

## Tests

```bash
pytest                        # all
pytest tests/unit/            # wire-format regression suite lives here
pytest --cov=resonite_mcp --cov-report=html
python scripts/fleet_e2e_smoke.py --live      # live HTTP chain
# strict fleet E2E: fleet_e2e_strict.py / CI --strict-fleet
```

Live ResoniteLink E2E is an operator-in-the-loop test (needs a hosted session
with Link enabled) — first successful run 2026-07-18, see RESONITELINK_GUIDE.

## Quality stack

Ruff (T201: no prints in handlers), Biome for the webapp, hardened
stdout/stderr isolation for JSON-RPC, bandit + safety audits, justfile-driven.

## Contributing

Branch → tests → `pytest` green → docs updated → PR. Type hints and docstrings
on all public functions. Per fleet standard: no GitHub Actions on private
repos — quality gates run locally (`just check`).
