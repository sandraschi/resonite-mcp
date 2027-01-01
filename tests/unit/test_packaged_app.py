"""What the installed app needs: chat through the backend, and matching addresses."""

import json
import re
import sys
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from fastapi.testclient import TestClient

from resonite_mcp import cli, llm
from resonite_mcp.http_server import app
from resonite_mcp.tools import depot

REPO = Path(__file__).resolve().parents[2]
CHAT = {"model": "m", "messages": [{"role": "user", "content": "hi", "ts": "ignored"}]}


def _ollama(handler):
    """Answer the backend's Ollama requests from `handler`; nothing leaves the test."""
    real = httpx.AsyncClient
    return patch.object(llm.httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handler), **kw))


def test_chat_is_relayed_without_page_fields():
    seen = {}

    def handler(request):
        seen.update(json.loads(request.content), path=request.url.path)
        return httpx.Response(200, json={"message": {"content": "hello"}})

    with _ollama(handler):
        r = TestClient(app).post("/api/llm/chat", json=CHAT)
    assert r.json()["message"]["content"] == "hello"
    assert seen == {
        "path": "/api/chat",
        "model": "m",
        "stream": False,
        "messages": [{"role": "user", "content": "hi"}],
    }


@pytest.mark.parametrize(
    ("answer", "status"),
    [(httpx.Response(404), 502), (httpx.ConnectError("refused"), 503), (httpx.ReadTimeout("slow"), 504)],
)
def test_chat_reports_ollama_faults(answer, status):
    def handler(request):
        if isinstance(answer, Exception):
            raise answer
        return answer

    with _ollama(handler):
        r = TestClient(app).post("/api/llm/chat", json=CHAT)
    assert r.status_code == status
    assert "Ollama" in r.json()["detail"]


def test_packaged_server_does_not_use_the_reloader(monkeypatch):
    called = {}

    async def no_init():
        return None

    monkeypatch.setattr(cli, "initialize_server", no_init)
    monkeypatch.setattr("uvicorn.run", lambda *a, **kw: called.update(kw))
    monkeypatch.setattr(sys, "argv", ["resonite-mcp"])
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    cli.main()
    assert called["reload"] is False


def test_packaged_depots_survive_a_restart(monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.delenv("RESONITE_MCP_DATA_DIR", raising=False)
    root, models = depot.depot_roots()
    assert root == tmp_path / "com.sandraschi.resonite-mcp" / "data"
    assert models == root / "models"


def test_installed_app_uses_one_port_everywhere():
    port = re.search(r"BACKEND_PORT: u16 = (\d+);", (REPO / "native/src/backend.rs").read_text("utf-8"))[1]
    assert port != "10979", "the dev server must be able to run next to the installed app"
    page = (REPO / "web_sota/src/lib/api-base.ts").read_text("utf-8")
    assert set(re.findall(r"127\.0\.0\.1:(\d+)", page)) == {port}
    conf = json.loads((REPO / "native/tauri.conf.json").read_text("utf-8"))
    assert f"http://127.0.0.1:{port}" in conf["app"]["security"]["csp"]
    assert json.loads((REPO / "scripts/cua-nsis-config.json").read_text("utf-8"))["backend_port"] == int(port)


def test_pages_never_call_their_own_origin():
    """Inside the installed app a bare /api address is answered with the page itself."""
    bare = re.compile(r"""fetch\(\s*[`'"]/""")
    hits = [
        p.name
        for p in (REPO / "web_sota/src").rglob("*.ts*")
        if p.suffix in {".ts", ".tsx"} and bare.search(p.read_text("utf-8"))
    ]
    assert hits == []


def test_dev_tools_page_gets_every_tool_with_arguments():
    tools = TestClient(app).get("/api/system").json()["tools"]
    assert len(tools) > 80
    assert all(t["description"] for t in tools)
    assert "kind" in next(t for t in tools if t["name"] == "resonite_link_depot_list")["parameters"]


def test_api_description_loads():
    """The API Docs page shows nothing without it."""
    r = TestClient(app).get("/openapi.json")
    assert r.status_code == 200
    assert "/api/worlds" in r.json()["paths"]


def test_request_log_counts_pages_but_not_itself():
    client = TestClient(app)
    before = client.get("/api/v1/request-log").json()["count"]
    client.get("/health", params={"secret": "x"})
    after = client.get("/api/v1/request-log").json()
    assert after["count"] == before + 1
    assert after["requests"][-1]["path"] == "/health"
    assert "secret" not in str(after)


def test_no_network_listener_without_resonite(monkeypatch):
    """Listening for session announcements makes Windows Firewall ask on a clean PC."""
    client = MagicMock(connected=False, connect=AsyncMock(return_value=False), session_info={})
    monkeypatch.setattr("resonite_mcp.http_server._get_rl_client", lambda: client)
    discover = AsyncMock(return_value=[])
    monkeypatch.setattr("resonite_mcp.resonite_link.discover_sessions", discover)

    monkeypatch.setattr(sys.modules["resonite_mcp.server"], "is_resonite_running", lambda: False)
    client.uri = client.host = "x"
    client.port = 1
    assert TestClient(app).get("/rl/status", params={"autoconnect": True}).json()["connected"] is False
    discover.assert_not_awaited()

    monkeypatch.setattr(sys.modules["resonite_mcp.server"], "is_resonite_running", lambda: True)
    TestClient(app).get("/rl/status", params={"autoconnect": True})
    discover.assert_awaited_once()
