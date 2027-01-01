"""The cloud login shown in the dashboard must be the one the cloud tools use."""

import httpx
import pytest
from fastapi.testclient import TestClient

from resonite_mcp.http_server import app
from resonite_mcp.tools import rest_api


@pytest.fixture(autouse=True)
def logged_out(monkeypatch):
    monkeypatch.setattr(rest_api, "_token_store", {})
    monkeypatch.delenv("RESONITE_USER_ID", raising=False)
    monkeypatch.delenv("RESONITE_TOKEN", raising=False)


def _status() -> dict:
    return TestClient(app).get("/api/status").json()


def test_status_without_login():
    assert _status()["authenticated"] is False


def test_status_after_login(monkeypatch):
    monkeypatch.setattr(rest_api, "_token_store", {"user_id": "U-a", "token": "t"})
    status = _status()
    assert status["authenticated"] is True
    assert "t" not in status.values()


def test_status_with_token_but_no_user(monkeypatch):
    monkeypatch.setenv("RESONITE_TOKEN", "t")
    assert _status()["authenticated"] is False


@pytest.mark.asyncio
async def test_login_from_environment_reaches_contacts(monkeypatch):
    """RESONITE_USER_ID was read for the header but not for the address."""
    monkeypatch.setenv("RESONITE_USER_ID", "U-env")
    monkeypatch.setenv("RESONITE_TOKEN", "t")
    seen = []

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append((request.url.path, request.headers["Authorization"]))
        return httpx.Response(200, json=[])

    real_client = httpx.AsyncClient
    monkeypatch.setattr(rest_api.httpx, "AsyncClient", lambda **_: real_client(transport=httpx.MockTransport(answer)))
    assert _status()["authenticated"] is True
    result = await rest_api.resonite_friends_list()
    assert result["status"] == "ok"
    assert seen == [("/users/U-env/contacts", "res U-env:t")]


def test_app_hub_without_a_registry_reports_zero(monkeypatch, tmp_path):
    """The page tells this apart from "still loading" and from a filter without matches."""
    from resonite_mcp.services import fleet_catalog

    monkeypatch.setattr(fleet_catalog, "DEFAULT_REGISTRY_PATH", tmp_path / "missing.json")
    assert TestClient(app).get("/api/apps").json() == {"apps": [], "fleet_total": 0}
