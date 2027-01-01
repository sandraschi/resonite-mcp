"""Entry point of the packaged backend (PyInstaller). From source use `uv run resonite-mcp`."""

# Loaded on first use otherwise, which fails inside a one-file exe.
import _datetime  # noqa: F401
import _strptime  # noqa: F401
import sys
from pathlib import Path

if not getattr(sys, "frozen", False):
    sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

import mcp.types  # noqa: F401  (must be complete before fastmcp uses it)

from resonite_mcp.cli import main

if __name__ == "__main__":
    raise SystemExit(main() or 0)
