"""The files shipped with a release must match the code."""

import json
import tomllib
from pathlib import Path

import pytest

from resonite_mcp import __version__
from resonite_mcp.server import server

ROOT = Path(__file__).parents[2]


@pytest.mark.parametrize(
    "path",
    ["mcpb/manifest.json", "mcp-server/manifest.json", "native/tauri.conf.json", "native/package.json"],
)
def test_json_files_carry_the_package_version(path):
    assert json.loads((ROOT / path).read_text(encoding="utf-8"))["version"] == __version__


@pytest.mark.parametrize("path", ["pyproject.toml", "mcpb/pyproject.toml", "native/Cargo.toml"])
def test_toml_files_carry_the_package_version(path):
    data = tomllib.loads((ROOT / path).read_text(encoding="utf-8"))
    assert (data.get("project") or data["package"])["version"] == __version__


@pytest.mark.parametrize("path", ["mcpb/manifest.json", "mcp-server/manifest.json"])
async def test_manifest_lists_exactly_the_servers_tools(path):
    listed = [t["name"] for t in json.loads((ROOT / path).read_text(encoding="utf-8"))["tools"]]
    assert sorted(listed) == sorted(t.name for t in await server.list_tools())


async def test_llms_full_names_every_tool():
    text = (ROOT / "llms-full.txt").read_text(encoding="utf-8")
    assert [t.name for t in await server.list_tools() if t.name not in text] == []
