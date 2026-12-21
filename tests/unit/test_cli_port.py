"""HTTP port default: fleet-wide MCP_PORT, else 10979."""

from resonite_mcp.cli import default_port


def test_default():
    assert default_port({}) == 10979


def test_mcp_port():
    assert default_port({"MCP_PORT": "39812"}) == 39812
