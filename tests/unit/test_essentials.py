"""Essentials library: reading the folders, search, favorites, bring in. No network, nothing is launched."""

import json
import time

import httpx
import pytest
from fastapi.testclient import TestClient

from resonite_mcp import essentials, worlds
from resonite_mcp.http_server import app
from resonite_mcp.services import essentials_routes
from resonite_mcp.tools.essentials import resonite_essentials

ROOT = "Inventory\\Resonite Essentials"
PICK = "resrec:///G-Resonite/R-01a258c9-e4a6-76a8-9b66-8644fcdff775"
CHAIR = "resrec:///G-Resonite/R-chair"
ROBOT = "resrec:///U-Maker/R-robot"


def _rec(kind, rid, name, owner="G-Resonite", **more):
    return {"recordType": kind, "id": rid, "ownerId": owner, "ownerName": owner[2:], "name": name, **more}


FOLDERS = {
    ("G-Resonite", ROOT): [
        _rec("directory", "R-d1", "Avatars"),
        _rec("directory", "R-d2", "Assets"),
        _rec("link", "R-l0", "Community", assetUri="resrec:///U-Huge/R-x"),
        _rec("object", "R-nameless", None),
    ],
    ("G-Resonite", f"{ROOT}\\Avatars"): [
        _rec("object", "R-plain", "<b>Aardvark</b>"),
        _rec("object", "R-note", "TextDisplay"),
        _rec("directory", "R-d3", "Kittyfart"),
        _rec("directory", "R-d4", "Source"),
        _rec("link", "R-l1", "Robots", assetUri="resrec:///U-Maker/R-folder"),
    ],
    ("G-Resonite", f"{ROOT}\\Avatars\\Source"): [_rec("object", "R-raw", "Raw mesh")],
    ("G-Resonite", f"{ROOT}\\Avatars\\Kittyfart"): [
        _rec("object", PICK.rsplit("/", 1)[1], "Kittyfart v2"),
        _rec("directory", "R-d5", "LICENSE"),
    ],
    ("G-Resonite", f"{ROOT}\\Avatars\\Kittyfart\\LICENSE"): [_rec("object", "R-lic", "CC-BY-4.0 License")],
    ("G-Resonite", f"{ROOT}\\Assets"): [_rec("directory", "R-d6", "CC0 Assets")],
    ("G-Resonite", f"{ROOT}\\Assets\\CC0 Assets"): [
        _rec("object", "R-chair", "Beanbag Chair", lastModificationTime="2026-05-01"),
        _rec("object", "R-lamp", "Lamp", lastModificationTime="2026-06-01"),
    ],
    ("U-Maker", "Inventory\\Shared\\Robots"): [_rec("object", "R-robot", "Robot", "U-Maker")],
}


def _cloud(request):
    path = request.url.path
    if path.endswith("/records/R-folder"):
        return httpx.Response(200, json=_rec("directory", "R-folder", "Robots", "U-Maker", path="Inventory\\Shared"))
    records = FOLDERS.get((path.split("/")[2], request.url.params.get("path")))
    return httpx.Response(200, json=records) if records is not None else httpx.Response(404)


@pytest.fixture(autouse=True)
def cloud(tmp_path, monkeypatch):
    monkeypatch.setenv("RESONITE_MCP_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(essentials, "_catalog", None)
    state = {"handler": _cloud, "asked": []}

    def handle(request):
        state["asked"].append(request.url.params.get("path") or request.url.path)
        return state["handler"](request)

    real = httpx.AsyncClient
    monkeypatch.setattr(essentials.httpx, "AsyncClient", lambda **_kw: real(transport=httpx.MockTransport(handle)))
    return state


@pytest.fixture
def launched(monkeypatch):
    calls: list[str] = []
    monkeypatch.setattr(worlds, "_launch", calls.append)
    monkeypatch.setattr(worlds, "_handler_registered", lambda _scheme: True)
    monkeypatch.setattr(essentials, "resonite_running", lambda: True)
    return calls


async def _uris(**kw):
    return [i["uri"].rsplit("/", 1)[1] for i in (await essentials.search(**kw))["items"]]


class TestPicks:
    def test_shipped_list_is_valid(self):
        data = json.loads(essentials.PICKS_FILE.read_text(encoding="utf-8"))
        links = [p["link"] for p in data["avatars"]]
        assert len(set(links)) == len(links) == 12
        for pick in data["avatars"]:
            assert worlds.parse_link(pick["link"])["uri"] == pick["link"]
            assert pick["name"]
            assert pick["why"]
            assert pick.get("forward", "x") == "x"


@pytest.mark.asyncio
class TestCatalog:
    async def test_follows_links_only_inside_avatars(self, cloud):
        uris = await _uris()
        assert "R-robot" in uris
        assert not any("U-Huge" in asked for asked in cloud["asked"])

    async def test_leaves_out_notes_and_raw_models_but_keeps_nameless(self):
        uris = await _uris()
        assert not {"R-note", "R-raw", "R-lic"} & set(uris)
        assert "R-nameless" in uris

    async def test_licences_come_from_the_folders(self):
        by_uri = {i["uri"]: i for i in (await essentials.search())["items"]}
        assert by_uri[PICK]["license"] == "CC-BY-4.0"
        assert by_uri[CHAIR]["license"] == "CC0"
        assert by_uri[ROBOT]["license"] is None

    async def test_unreadable_folder_is_counted(self, cloud):
        cloud["handler"] = lambda r: (
            httpx.Response(500) if (r.url.params.get("path") or "").endswith("CC0 Assets") else _cloud(r)
        )
        result = await essentials.search()
        assert result["unreadable_folders"] == 1
        assert result["total"] > 0

    async def test_waits_when_the_cloud_is_busy(self, cloud, monkeypatch):
        monkeypatch.setattr(essentials, "RETRY_WAITS", (0, 0))
        refused = []

        def busy_twice(request):
            if (request.url.params.get("path") or "").endswith("CC0 Assets") and len(refused) < 2:
                refused.append(1)
                return httpx.Response(429)
            return _cloud(request)

        cloud["handler"] = busy_twice
        result = await essentials.search(section="Assets")
        assert len(refused) == 2
        assert (result["total"], result["unreadable_folders"]) == (2, 0)

    async def test_kept_in_memory_and_old_copy_survives_an_outage(self, cloud, monkeypatch):
        first = await essentials.search()
        asked = len(cloud["asked"])
        await essentials.search()
        assert len(cloud["asked"]) == asked
        cloud["handler"] = lambda _r: httpx.Response(503)
        now = time.monotonic()
        monkeypatch.setattr(essentials.time, "monotonic", lambda: now + essentials.CATALOG_TTL + 1)
        assert (await essentials.search())["catalog_as_of"] == first["catalog_as_of"]
        assert len(cloud["asked"]) > asked


@pytest.mark.asyncio
class TestSearch:
    async def test_picks_come_first(self):
        assert (await _uris(section="Avatars"))[0] == PICK.rsplit("/", 1)[1]
        assert await _uris(picks_only=True) == [PICK.rsplit("/", 1)[1]]

    async def test_finds_by_name_folder_and_author(self):
        assert await _uris(query="beanb") == ["R-chair"]
        assert set(await _uris(query="cc0")) == {"R-chair", "R-lamp"}
        assert await _uris(query="gayfellas") == [PICK.rsplit("/", 1)[1]]
        assert await _uris(query="cc0 -lamp") == ["R-chair"]

    async def test_section_counts_cover_all_sections(self):
        result = await essentials.search(section="Assets", folder="CC0 Assets")
        assert result["total"] == 2
        assert result["sections"] == {"Avatars": 3, "Assets": 2, "Top level": 1}
        assert result["folders"] == {"CC0 Assets": 2}

    async def test_sorts_and_pages(self):
        assert await _uris(section="Assets", sort="updated") == ["R-lamp", "R-chair"]
        assert await _uris(section="Assets", sort="name") == ["R-chair", "R-lamp"]
        pages = [await _uris(page=n, page_size=2) for n in (1, 2, 3, 4)]
        assert [len(p) for p in pages] == [2, 2, 2, 0]
        assert len({u for p in pages for u in p}) == 6
        with pytest.raises(ValueError, match="sort"):
            await essentials.search(sort="magic")


@pytest.mark.asyncio
class TestBringIn:
    async def test_sends_only_essentials_items(self, launched):
        result = await essentials.bring_in(CHAIR)
        assert result["status"] == "sent_unconfirmed"
        assert launched == [CHAIR]
        for bad in ("resrec:///U-Other/R-world", "file:///C:/x.exe", ""):
            with pytest.raises(ValueError, match="not an item"):
                await essentials.bring_in(bad)
        assert launched == [CHAIR]

    async def test_says_so_when_resonite_is_not_running(self, launched, monkeypatch):
        monkeypatch.setattr(essentials, "resonite_running", lambda: False)
        result = await essentials.bring_in(CHAIR)
        assert result["status"] == "error"
        assert "not running" in result["message"]
        assert launched == []

    async def test_does_not_touch_the_worlds_history(self, launched):
        await essentials.bring_in(CHAIR)
        assert worlds.list_history() == []


@pytest.mark.asyncio
class TestFavorites:
    async def test_round_trip(self):
        await essentials.add_favorite(CHAIR)
        await essentials.add_favorite(PICK)
        await essentials.add_favorite(CHAIR)
        assert [f["uri"] for f in essentials.list_favorites()] == [CHAIR, PICK]
        assert essentials.remove_favorite(CHAIR)
        assert not essentials.remove_favorite(CHAIR)

    async def test_damaged_file_is_not_overwritten(self, tmp_path):
        path = tmp_path / "essentials.json"
        path.write_text("{broken", encoding="utf-8")
        with pytest.raises(ValueError, match="Expecting"):
            await essentials.add_favorite(CHAIR)
        assert path.read_text(encoding="utf-8") == "{broken"


class TestRoutes:
    @pytest.fixture
    def client(self):
        with TestClient(app) as client:
            yield client

    def test_search_favorites_and_bring_in(self, client, launched, monkeypatch):
        assert client.get("/api/essentials", params={"q": "beanbag"}).json()["total"] == 1
        assert client.get("/api/essentials", params={"sort": "magic"}).status_code == 400
        assert client.post("/api/essentials/favorites", json={"link": CHAIR}).status_code == 200
        assert len(client.get("/api/essentials/favorites").json()["items"]) == 1
        assert client.delete("/api/essentials/favorites", params={"link": CHAIR}).status_code == 200
        assert client.delete("/api/essentials/favorites", params={"link": CHAIR}).status_code == 404
        assert client.post("/api/essentials/bring-in", json={"link": CHAIR}).json()["status"] == "sent_unconfirmed"
        assert client.post("/api/essentials/bring-in", json={"link": "nope"}).status_code == 400
        monkeypatch.setattr(essentials, "resonite_running", lambda: False)
        assert client.post("/api/essentials/bring-in", json={"link": CHAIR}).status_code == 409

    def test_cloud_outage_is_a_502(self, client, cloud):
        cloud["handler"] = lambda _r: httpx.Response(503)
        assert client.get("/api/essentials").status_code == 502

    def test_line_up_reports_its_failure(self, client, monkeypatch):
        async def fail(_links, _port, progress):
            progress("Looking")
            raise RuntimeError("No ResoniteLink session found.")

        monkeypatch.setattr(essentials_routes.avatar_lineup, "line_up", fail)
        assert client.post("/api/essentials/line-up", json={"links": [PICK]}).status_code == 202
        deadline = time.monotonic() + 5
        while (job := client.get("/api/essentials/line-up").json())["status"] == "running":
            assert time.monotonic() < deadline
            time.sleep(0.01)
        assert job == {"status": "error", "message": "No ResoniteLink session found."}


@pytest.mark.asyncio
async def test_tool(launched, cloud):
    found = await resonite_essentials("search", query="beanbag")
    assert found["success"]
    assert found["items"][0]["uri"] == CHAIR
    assert (await resonite_essentials("bring_in", link=CHAIR))["status"] == "sent_unconfirmed"
    assert not (await resonite_essentials("line_up", links=[]))["success"]
    assert not (await resonite_essentials("line_up", links=[CHAIR]))["success"]
    essentials._catalog = None
    cloud["handler"] = lambda _r: httpx.Response(503)
    assert not (await resonite_essentials("search"))["success"]
