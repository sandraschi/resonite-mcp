"""World catalog, open/join, favorites and history. No network, nothing is launched."""

from unittest.mock import AsyncMock, patch

import httpx
import pytest
from fastapi.testclient import TestClient

from resonite_mcp import worlds
from resonite_mcp.http_server import app
from resonite_mcp.tools.worlds import resonite_worlds

WORLD = "resrec:///U-Owner/R-123-abc"
SESSION = "ressession:///S-U-Host:Cafe"
RECORD = {
    "id": "R-123-abc",
    "ownerId": "U-Owner",
    "ownerName": "Owner",
    "name": "<color=#f00>Red</color> Room",
    "tags": ["red"],
    "visits": 7,
    "thumbnailUri": "resdb:///abc123.webp",
}


@pytest.fixture(autouse=True)
def store(tmp_path, monkeypatch):
    monkeypatch.setenv("RESONITE_MCP_DATA_DIR", str(tmp_path))
    return tmp_path / "worlds.json"


@pytest.fixture
def launched(monkeypatch):
    calls: list[str] = []
    monkeypatch.setattr(worlds, "_launch", calls.append)
    monkeypatch.setattr(worlds, "_handler_registered", lambda _scheme: True)
    return calls


@pytest.fixture
def client():
    return TestClient(app)


def _api(monkeypatch, handler):
    real = httpx.AsyncClient
    monkeypatch.setattr(worlds.httpx, "AsyncClient", lambda **_kw: real(transport=httpx.MockTransport(handler)))


class TestParseLink:
    @pytest.mark.parametrize(
        ("link", "uri"),
        [
            (WORLD, WORLD),
            ("https://go.resonite.com/world/U-Owner/R-123-abc", WORLD),
            (f"  {SESSION} ", SESSION),
            ("S-U-Host:Cafe", SESSION),
            ("https://go.resonite.com/session/S-U-Host%3ACafe", SESSION),
        ],
    )
    def test_accepts(self, link, uri):
        assert worlds.parse_link(link)["uri"] == uri

    @pytest.mark.parametrize(
        "link",
        [
            "",
            "resonite://X",
            "https://evil.example/world/U-Owner/R-1",
            'resrec:///U-Owner/R-1" -Command x',
            "resrec:///U-Owner/R-1/../../x",
            "ressession:///S-a b",
            "ressession:///S-a%22%20-x",
            "file:///C:/Windows/notepad.exe",
        ],
    )
    def test_rejects(self, link):
        assert worlds.parse_link(link) is None


class TestSearch:
    @pytest.mark.asyncio
    async def test_request_and_summary(self, monkeypatch):
        import json

        sent = {}

        def handler(request):
            sent.update(json.loads(request.content))
            return httpx.Response(200, json={"records": [RECORD], "hasMoreResults": True})

        _api(monkeypatch, handler)
        result = await worlds.search_worlds("Red Room", sort="newest", featured=True, page=3, page_size=10)
        assert sent["requiredTags"] == ["red", "room"]
        assert (sent["offset"], sent["count"]) == (20, 10)
        assert sent["sortBy"] == "FirstPublishTime"
        assert sent["onlyFeatured"] is True
        assert result["has_more"] is True
        world = result["worlds"][0]
        assert world["name"] == "Red Room"
        assert world["uri"] == WORLD
        assert world["thumbnail_url"] == "https://assets.resonite.com/abc123"

    def test_api_failure_is_an_error_not_an_empty_catalog(self, monkeypatch, client):
        _api(monkeypatch, lambda _r: httpx.Response(500))
        assert client.get("/api/worlds").status_code == 502


class TestCurated:
    def test_shipped_list_is_valid(self):
        import json

        data = json.loads(worlds.CURATED_FILE.read_text(encoding="utf-8"))
        links = [w["link"] for w in data["worlds"]]
        assert links
        assert len(set(links)) == len(links)
        for pick in data["worlds"]:
            assert worlds.parse_link(pick["link"])["uri"] == pick["link"]
            assert pick["category"] in {"house", "architecture", "art", "nature", "cafe"}
            assert pick["why"]

    @pytest.mark.asyncio
    async def test_gone_worlds_are_dropped_and_counted(self, monkeypatch, tmp_path):
        import json

        picks = [{"link": f"resrec:///U-Owner/R-{n}", "category": "art", "why": "x"} for n in range(3)]
        path = tmp_path / "picks.json"
        path.write_text(json.dumps({"checked_on": "2026-12-26", "worlds": picks}), encoding="utf-8")
        monkeypatch.setattr(worlds, "CURATED_FILE", path)
        monkeypatch.setattr(worlds, "_curated_cache", None)

        def handler(request):
            if request.url.path.endswith("R-0"):
                return httpx.Response(404)
            return httpx.Response(200, json=RECORD | {"isPublic": not request.url.path.endswith("R-1")})

        _api(monkeypatch, handler)
        result = await worlds.curated_worlds()
        assert (len(result["worlds"]), result["unavailable"]) == (1, 2)
        assert result["worlds"][0]["category"] == "art"


class TestOpen:
    @pytest.mark.asyncio
    async def test_join_is_unconfirmed_and_recorded(self, launched):
        result = await worlds.open_link("S-U-Host:Cafe", name="<b>Cafe</b>")
        assert launched == [SESSION]
        assert result["status"] == "sent_unconfirmed"
        assert [(h["name"], h["kind"]) for h in worlds.list_history()] == [("Cafe", "session")]

    @pytest.mark.asyncio
    async def test_bad_link_launches_nothing(self, launched):
        assert (await worlds.open_link("file:///C:/x.exe"))["status"] == "error"
        assert launched == []
        assert worlds.list_history() == []

    @pytest.mark.asyncio
    async def test_missing_handler_gives_a_browser_link(self, launched, monkeypatch):
        monkeypatch.setattr(worlds, "_handler_registered", lambda _scheme: False)
        result = await worlds.open_link(WORLD, name="x")
        assert result["status"] == "error"
        assert result["open_url"] == "https://go.resonite.com/world/U-Owner/R-123-abc"
        assert launched == []
        assert worlds.list_history() == []

    @pytest.mark.asyncio
    async def test_history_is_capped(self, launched, monkeypatch):
        monkeypatch.setattr(worlds, "HISTORY_LIMIT", 2)
        for n in range(3):
            await worlds.open_link(f"S-{n}", name=str(n))
        assert [h["name"] for h in worlds.list_history()] == ["2", "1"]


class TestFavorites:
    @pytest.mark.asyncio
    async def test_add_twice_keeps_one_and_remove(self):
        await worlds.add_favorite(WORLD, name="Red")
        await worlds.add_favorite(WORLD, name="Red")
        assert len(worlds.list_favorites()) == 1
        assert worlds.remove_favorite(WORLD) is True
        assert worlds.remove_favorite(WORLD) is False

    @pytest.mark.asyncio
    async def test_name_is_looked_up_when_missing(self, monkeypatch):
        _api(monkeypatch, lambda _r: httpx.Response(200, json=RECORD))
        assert (await worlds.add_favorite(WORLD))["name"] == "Red Room"

    @pytest.mark.asyncio
    async def test_damaged_file_is_never_overwritten(self, store):
        store.write_text("{broken", encoding="utf-8")
        with pytest.raises(ValueError, match="Expecting"):
            await worlds.add_favorite(WORLD, name="Red")
        assert store.read_text(encoding="utf-8") == "{broken"


class TestRoutes:
    def test_favorites_and_history_round_trip(self, client, launched):
        assert client.post("/api/worlds/favorites", json={"link": WORLD, "name": "Red"}).status_code == 200
        assert client.get("/api/worlds/favorites").json()["entries"][0]["name"] == "Red"
        assert client.delete("/api/worlds/favorites", params={"link": WORLD}).status_code == 200
        assert client.delete("/api/worlds/favorites", params={"link": WORLD}).status_code == 404
        assert client.post("/api/worlds/open", json={"link": SESSION, "name": "Cafe"}).json()["status"] == (
            "sent_unconfirmed"
        )
        assert len(client.get("/api/worlds/history").json()["entries"]) == 1
        assert client.delete("/api/worlds/history").json()["removed"] == 1

    def test_bad_input_is_400(self, client, launched):
        assert client.post("/api/worlds/open", json={"link": "file:///x"}).status_code == 400
        assert client.post("/api/worlds/favorites", json={"link": SESSION}).status_code == 400
        assert client.get("/api/worlds", params={"sort": "bogus"}).status_code == 400


class TestTool:
    @pytest.mark.asyncio
    async def test_operations(self, launched):
        page = {"worlds": [], "page": 1, "has_more": False}
        with patch.object(worlds, "search_worlds", new=AsyncMock(return_value=page)):
            assert (await resonite_worlds("search"))["success"] is True
        assert (await resonite_worlds("open", link="nope"))["success"] is False
        assert (await resonite_worlds("open", link=SESSION))["status"] == "sent_unconfirmed"
        assert len((await resonite_worlds("history"))["entries"]) == 1
        assert (await resonite_worlds("remove_favorite", link=WORLD))["success"] is False
        assert (await resonite_worlds("add_favorite", link=SESSION))["success"] is False

    @pytest.mark.asyncio
    async def test_world_load_opens_real_links(self, launched):
        from resonite_mcp.tools.session import resonite_world_load

        assert (await resonite_world_load(SESSION))["status"] == "sent_unconfirmed"
        assert launched == [SESSION]
