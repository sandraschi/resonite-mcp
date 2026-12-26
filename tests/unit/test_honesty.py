"""Regression tests: no tool or route may claim an effect it cannot observe.

OSC is one-way UDP. Resonite has no built-in OSC endpoints for worlds,
inventory, avatars or ProtoFlux, so "sent" is the most any of these can say.
"""

import importlib
import sys
import types
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from fastapi.testclient import TestClient

from resonite_mcp import __version__
from resonite_mcp.http_server import app
from resonite_mcp.models import (
    AvatarControlInput,
    InventoryDeleteInput,
    InventoryShareInput,
    InventorySpawnInput,
    ProtoFluxScriptInput,
)

server_module = importlib.import_module("resonite_mcp.server")
SENT = {"status": "success", "message": "sent"}


@pytest.fixture
def client():
    return TestClient(app)


@pytest.fixture
def osc():
    """Intercept every high-level OSC send; nothing leaves the test process."""
    fake = AsyncMock(return_value=SENT)
    with (
        patch("resonite_mcp.tools.inventory.send_osc", new=fake),
        patch("resonite_mcp.tools.avatar.send_osc", new=fake),
        patch("resonite_mcp.tools.session.send_osc", new=fake),
        patch.object(server_module, "is_resonite_running", return_value=True),
    ):
        yield fake


class TestUnconfirmedSends:
    @pytest.mark.asyncio
    async def test_inventory_mutations(self, osc):
        from resonite_mcp.tools import inventory

        results = [
            await inventory.resonite_inventory_spawn(InventorySpawnInput(item_id="nope")),
            await inventory.resonite_inventory_delete(InventoryDeleteInput(item_id="nope", confirm_deletion=True)),
            await inventory.resonite_inventory_share(InventoryShareInput(item_id="nope", share_with="someone")),
        ]
        for result in results:
            assert result["status"] == "sent_unconfirmed"
            assert "successfully" not in result["message"].lower()

    @pytest.mark.asyncio
    async def test_avatar_and_protoflux(self, osc):
        from resonite_mcp.tools import avatar

        results = [
            await avatar.resonite_avatar_load(AvatarControlInput(avatar_id="x")),
            await avatar.resonite_parameter_set("Happy", 0.5),
            await avatar.resonite_protoflux_execute(ProtoFluxScriptInput(script_name="no_such_script")),
        ]
        assert [r["status"] for r in results] == ["sent_unconfirmed"] * 3

    @pytest.mark.asyncio
    async def test_send_failure_is_still_an_error(self, osc):
        from resonite_mcp.tools import inventory

        osc.return_value = {"status": "error", "message": "boom"}
        result = await inventory.resonite_inventory_spawn(InventorySpawnInput(item_id="x"))
        assert result["status"] == "error"


class TestWorldLoad:
    @pytest.mark.asyncio
    async def test_unknown_world_is_not_success(self, osc):
        from resonite_mcp.tools.session import resonite_world_load

        result = await resonite_world_load("resonite://NoSuchWorld")
        assert result["status"] == "sent_unconfirmed"

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("url", "web_link"),
        [
            ("resrec:///U-x/R-y", "https://go.resonite.com/world/U-x/R-y"),
            ("ressession:///S-U-x:Cafe", "https://go.resonite.com/session/S-U-x:Cafe"),
        ],
    )
    async def test_real_resonite_links_get_a_usable_link(self, osc, url, web_link):
        from resonite_mcp.tools.session import resonite_world_load

        result = await resonite_world_load(url)
        assert result["status"] == "not_implemented"
        assert result["open_url"] == web_link
        osc.assert_not_called()

    def test_http_route_uses_the_same_logic(self, osc, client):
        bad = client.post("/api/resonite/world/load", params={"world_path": "invalid://x"})
        assert bad.status_code == 400
        ok = client.post("/api/resonite/world/load", params={"world_path": "resonite://X"})
        assert ok.json()["status"] == "sent_unconfirmed"


class TestRoutes:
    def test_session_start_really_sends(self, osc, client):
        body = client.post("/api/resonite/session/start", json={"session_name": "t"}).json()
        assert body["status"] == "sent_unconfirmed"
        osc.assert_called()

    def test_avatar_load_route(self, osc, client):
        r = client.post("/api/resonite/avatar/load", json={"avatar_path": "x", "slot": 1})
        assert r.status_code == 200
        assert r.json()["status"] == "sent_unconfirmed"

    def test_protoflux_route(self, osc, client):
        r = client.post("/api/resonite/protoflux/execute", json={"script_name": "x", "parameters": {"a": 1}})
        assert r.status_code == 200

    def test_browser_upload_refuses_instead_of_sending_a_deleted_path(self, osc, client):
        r = client.post("/api/resonite/inventory/upload-file", files={"file": ("a.glb", b"x")})
        assert r.status_code == 501
        osc.assert_not_called()

    def test_client_errors_are_not_rewritten_to_500(self, osc, client):
        r = client.request("DELETE", "/api/resonite/inventory/delete", json={"item_id": "x", "confirm_deletion": False})
        assert r.status_code == 400

    def test_gallery_has_no_invented_items(self, client, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        assert client.get("/api/resonite/gallery").json()["items"] == []

    def test_worldlabs_listener_starts(self, client):
        try:
            assert client.post("/api/resonite/worldlabs/listen").json()["status"] == "ok"
        finally:
            client.post("/api/resonite/worldlabs/stop")

    def test_search_route(self, client):
        rows = [{"text": "t", "title": "T", "filename": "f.md", "score": 0.4}]
        with patch("resonite_mcp.http_functions.guide_search", new=AsyncMock(return_value=rows)):
            assert client.get("/api/search", params={"q": "avatar"}).json() == {"results": rows, "count": 1}

    def test_search_failure_is_an_error_not_an_empty_result(self, client):
        with patch("resonite_mcp.http_functions.guide_search", new=AsyncMock(side_effect=ImportError("lancedb"))):
            assert client.get("/api/search", params={"q": "avatar"}).status_code == 503

    def test_llm_providers_route(self, client):
        models = {"ollama": [{"name": "a"}, {"name": "b"}], "lm_studio": []}
        with patch("resonite_mcp.llm.list_local_models", new=AsyncMock(return_value=models)):
            assert client.get("/api/llm/providers").json() == models

    def test_diagnostics_lists_tools(self, client):
        assert client.get("/api/v1/diagnostics").json()["data"]["tool_count"] > 50


class TestHealth:
    @pytest.mark.asyncio
    async def test_reports_measured_state(self):
        with patch.object(server_module, "get_best_substrate", new=AsyncMock(return_value=None)):
            health = await server_module.health_check()
        assert health["version"] == __version__
        assert health["osc_connected"] is False  # conftest clears all OSC servers

    @pytest.mark.asyncio
    async def test_llm_probe_survives_a_dropped_connection(self):
        from resonite_mcp.llm import detect_local_llms

        dropped = httpx.RemoteProtocolError("Server disconnected without sending a response.")
        with patch("httpx.AsyncClient.get", new=AsyncMock(side_effect=dropped)):
            assert await detect_local_llms() == []


@pytest.mark.asyncio
async def test_unreadable_guide_index_is_rebuilt(tmp_path, monkeypatch):
    # Stub LanceDB: importing the real one loads the embedding model (about a minute).
    schema = types.SimpleNamespace(LanceModel=object, Vector=lambda _dims: list)
    for name, stub in {"lancedb": MagicMock(), "lancedb.embeddings": MagicMock(), "lancedb.pydantic": schema}.items():
        monkeypatch.setitem(sys.modules, name, stub)
    monkeypatch.delitem(sys.modules, "resonite_mcp.rag", raising=False)
    rag = importlib.import_module("resonite_mcp.rag")
    monkeypatch.delitem(sys.modules, "resonite_mcp.rag")
    engine = rag.ResoniteRAG(str(tmp_path))
    built = MagicMock()
    engine.db = MagicMock()
    engine.db.table_names.return_value = [engine.table_name]
    engine.db.open_table.side_effect = OSError("failed to decode manifest")
    engine.db.create_table.return_value = built
    await engine.initialize()
    assert engine.table is built
    built.add.assert_called_once()


class TestSharedLinkClient:
    @pytest.mark.asyncio
    async def test_mcp_and_http_share_one_client(self, monkeypatch):
        from resonite_mcp.http_server import _get_rl_client
        from resonite_mcp.tools.resonite_link import get_client

        monkeypatch.setattr(server_module, "resonite_link_client", None)
        from_http = _get_rl_client()
        assert await get_client() is from_http
        assert server_module.resonite_link_client is from_http


class TestImports:
    @pytest.mark.asyncio
    async def test_local_file_import_is_not_success_when_only_sent(self, tmp_path):
        from resonite_mcp.tools.fleet_tools import _import_local_file

        model = tmp_path / "m.glb"
        model.write_bytes(b"x")
        with patch("resonite_mcp.tools.osc.send_osc", new=AsyncMock(return_value=SENT)):
            result = await _import_local_file(str(model))
        assert result["success"] is False
        assert result["delivery"] == "sent_unconfirmed"

    @pytest.mark.asyncio
    async def test_worldlabs_download_is_not_an_import(self, tmp_path):
        from resonite_mcp.tools.integrations import resonite_import_worldlabs_url

        splat = tmp_path / "s.spz"
        splat.write_bytes(b"x")
        with patch("resonite_mcp.tools.osc.send_osc", new=AsyncMock(return_value=SENT)):
            result = await resonite_import_worldlabs_url(splat.as_uri())
        assert result["status"] == "sent_unconfirmed"
        assert result["files"]["splat"] == str(splat)

    @pytest.mark.asyncio
    async def test_inventory_never_falls_back_to_mock_silently(self, monkeypatch):
        from resonite_mcp.utils import inventory_adapter

        monkeypatch.delenv("RESONITE_INVENTORY_MODE", raising=False)
        monkeypatch.setattr(inventory_adapter, "_list_live_inventory", AsyncMock(return_value=None))
        result = await inventory_adapter.list_inventory_items()
        assert result["success"] is False
        assert result["items"] == []


@pytest.mark.asyncio
async def test_agentic_tool_does_not_claim_execution():
    with (
        patch("resonite_mcp.agentic.agentic_plan", new=AsyncMock(return_value="1. x")),
        patch("resonite_mcp.agentic.agentic_execute", new=AsyncMock(return_value={"reasoning": "r"})),
    ):
        result = await server_module.agentic_plan_execute("do a thing")
    assert result["data"]["executed"] is False
    assert "executed for" not in result["message"]
