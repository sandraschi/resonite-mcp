# Installation

## 🚀 Quick Start (recommended)

```powershell
# Install just if you don't have it
winget install Casey.Just    # Windows
# scoop install just          # Windows (alternative)
# brew install just           # macOS
# sudo apt install just       # Debian/Ubuntu
# cargo install just          # Linux (Rust)

git clone https://github.com/sandraschi/resonite-mcp
cd resonite-mcp
just
```

The interactive recipe dashboard opens in your browser. From there:

```powershell
just bootstrap   # install all dependencies
just start       # start backend and dashboard
just serve       # or: backend only (port 10979)
```

> **Why not `pip install`?** MCP servers bundle webapps, configs, project scaffolding, and tooling that a flat Python package can't deliver. PyPI offers no safety advantage — it doesn't audit packages either. `just` gives you the complete, ready-to-run stack.

---

## 🐌 Traditional Setup

If you prefer not to use `just`:

1. Install [Python 3.12+](https://python.org) and [uv](https://docs.astral.sh/uv/)
2. Clone and enter the repo:
   ```powershell
   git clone https://github.com/sandraschi/resonite-mcp
   cd resonite-mcp
   ```
3. Install dependencies:
   ```powershell
   uv sync --all-extras
   ```
   (`--all-extras` includes the `rag` extra — LanceDB + sentence-transformers, needed for
   `search_guides`/`ask_resonite`. Skip it, or use plain `uv sync`, for a much lighter install
   that omits semantic doc search.)
4. Start the server:
   ```powershell
   # stdio mode (for MCP clients like Claude Desktop)
   uv run python -m resonite_mcp --stdio

   # HTTP mode (for web dashboard)
   uv run python -m resonite_mcp --port 10979
   # and in a second terminal, the dashboard
   just start-fe
   ```
5. Open the dashboard at `http://localhost:10978` (API docs: `http://localhost:10979/docs`).

---

## ❓ Troubleshooting

| Issue | Fix |
|---|---|
| `just` not found | Install via `winget install Casey.Just`, `scoop install just`, or `brew install just` |
| Port conflict | Run `just kill-ports` to free ports 10978 and 10979 |
| Dependencies out of sync | `uv sync --all-extras` |
| Something else | [Open a GitHub issue](https://github.com/sandraschi/resonite-mcp/issues) |

---

*See the main [README](README.md) for feature overview and documentation.*
