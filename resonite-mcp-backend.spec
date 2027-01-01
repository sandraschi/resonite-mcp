# -*- mode: python ; coding: utf-8 -*-
# Backend of the installed app, one exe: HTTP for the window, `--stdio` for MCP clients.
# Build it with native/build.ps1, which also tests the result.
import os

from PyInstaller.utils.hooks import collect_all, collect_submodules, copy_metadata

# The package as data (json, guides, plugins), minus bytecode and backups.
datas = [
    (os.path.join(root, f), os.path.join("resonite_mcp", os.path.relpath(root, "src/resonite_mcp")))
    for root, _, files in os.walk("src/resonite_mcp")
    if "__pycache__" not in root
    for f in files
    if not f.endswith((".pyc", ".bak"))
]
for pkg in ("fastmcp", "fastapi", "mcp", "prefab_ui", "uvicorn", "pydantic", "starlette", "httpx", "websockets"):
    datas += copy_metadata(pkg)
ca_datas, ca_bins, ca_hidden = collect_all("cachetools")

a = Analysis(
    ["run_server.py"],
    pathex=["src"],
    binaries=ca_bins,
    datas=datas + ca_datas,
    hiddenimports=[
        "charset_normalizer",
        "uvicorn.logging",
        "uvicorn.loops.asyncio",
        "uvicorn.protocols.http.httptools_impl",
        "uvicorn.protocols.http.h11_impl",
        "uvicorn.lifespan.on",
        # TAURI_PRODUCTION_PITFALLS.md section E
        "_strptime",
        "_datetime",
        "joserfc",
        "joserfc.jwk",
        "joserfc.jwt",
    ]
    + ca_hidden
    + collect_submodules("resonite_mcp")
    + collect_submodules("key_value"),
    excludes=[
        # The guide search needs these; they are too large for an installer.
        "lancedb",
        "sentence_transformers",
        "torch",
        "transformers",
        "pyarrow",
        "scipy",
        # Development only
        "pytest",
        "tkinter",
        "setuptools",
        "pip",
        "PyInstaller",
    ],
    noarchive=True,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    name="resonite-mcp-backend",
    debug=False,
    strip=False,
    upx=False,
    runtime_tmpdir=None,
    # Console exe: MCP clients need its pipes. The app starts it with CREATE_NO_WINDOW.
    console=True,
    icon="native/icons/icon.ico",
)
