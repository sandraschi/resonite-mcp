"""Full-text search, filters, sorting and paging of the world catalog. No network."""

import json

import httpx
import pytest
from fastapi.testclient import TestClient

from resonite_mcp import world_catalog
from resonite_mcp.http_server import app


def _record(rid, name, visits, *, owner="Ann", tags=(), description="", updated="2026-12-01T00:00:00Z", featured=False):
    return {
        "id": f"R-{rid}",
        "ownerId": f"U-{owner}",
        "ownerName": owner,
        "name": name,
        "description": description,
        "tags": list(tags),
        "visits": visits,
        "firstPublishTime": f"2024-01-0{rid}T00:00:00Z",
        "lastModificationTime": updated,
        "submissions": [{"featured": featured}],
    }


RECORDS = [
    _record(1, "<b>Café</b> Lune", 10, tags=["Coffee", "bar"], featured=True),
    _record(2, "Party Hall", 500, owner="Bob", description="Dance next to the cafe", updated="2021-01-01T00:00:00Z"),
    _record(3, "Quiet Art Room", 50, tags=["art"], description="Cherry blossom garden"),
    _record(4, "桜の家", 20, owner="Bob", tags=["Japan"]),
    _record(5, "Cafeteria", 900),
]


@pytest.fixture(autouse=True)
def api(monkeypatch):
    """Fake cloud that serves RECORDS two per request; state['fail'] turns it off."""
    state = {"fail": False, "searches": 0}

    def handler(request):
        if state["fail"]:
            return httpx.Response(500)
        if request.url.path == "/sessions":
            ids = [("R-3", 2), ("R-1", 0)]
            return httpx.Response(
                200,
                json=[{"activeUsers": n, "correspondingWorldId": {"ownerId": "U-Ann", "recordId": r}} for r, n in ids],
            )
        state["searches"] += 1
        offset = json.loads(request.content)["offset"]
        return httpx.Response(200, json={"records": RECORDS[offset : offset + 2], "hasMoreResults": offset + 2 < 5})

    real = httpx.AsyncClient
    monkeypatch.setattr(world_catalog.httpx, "AsyncClient", lambda **_kw: real(transport=httpx.MockTransport(handler)))
    monkeypatch.setattr(world_catalog, "_catalog", None)
    monkeypatch.setattr(world_catalog, "_live", None)
    return state


async def _ids(query="", **kw):
    found = await world_catalog.search_worlds(query, **kw)
    return [int(w["record_id"][2:]) for w in found["worlds"]]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("cafe", [1, 5, 2]),  # whole word in the name, then word start, then description; accent ignored
        ("CAFÉ", [1, 5, 2]),
        ("art", [3]),  # not "Party"
        ("bob dance", [2]),  # words may be in different fields
        ("coffee", [1]),
        ('"cherry blossom"', [3]),
        ('"blossom cherry"', []),
        ("cafe -party", [1, 5]),
        ("の家", [4]),  # Japanese matches anywhere
        ("cafe nothing", []),
        ("-", [5, 2, 3, 4, 1]),  # punctuation alone is no filter; most visited first
        ("(.*", [5, 2, 3, 4, 1]),
    ],
)
async def test_full_text(query, expected):
    assert await _ids(query) == expected


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("filters", "expected"),
    [
        ({"featured": True}, [1]),
        ({"live": True}, [3]),  # a session without people does not count
        ({"tag": "COFFEE"}, [1]),
        ({"tag": "coff"}, []),
        ({"owner": "Bob"}, [2, 4]),
        ({"owner": "Bob", "tag": "japan"}, [4]),
        ({"updated_within_days": 1500}, [5, 3, 4, 1]),
    ],
)
async def test_filters(filters, expected):
    assert await _ids(**filters) == expected


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("sort", "expected"),
    [("visits", [5, 2, 3, 4, 1]), ("newest", [5, 4, 3, 2, 1]), ("updated", [5, 3, 4, 1, 2]), ("name", [1, 5, 2, 3, 4])],
)
async def test_sorting(sort, expected):
    assert await _ids(sort=sort) == expected


@pytest.mark.asyncio
@pytest.mark.parametrize("sort", world_catalog.SORTS)
async def test_pages_cover_everything_once(sort):
    pages = [await _ids(sort=sort, page=n, page_size=2) for n in (1, 2, 3)]
    assert sorted(n for ids in pages for n in ids) == [1, 2, 3, 4, 5]
    last = await world_catalog.search_worlds(sort=sort, page=3, page_size=2)
    assert (last["total"], last["pages"], last["has_more"]) == (5, 3, False)


@pytest.mark.asyncio
async def test_catalog_is_cached_and_survives_a_failed_refresh(api, monkeypatch):
    await _ids()
    await _ids("cafe")
    assert api["searches"] == 3  # one download of three pages
    monkeypatch.setattr(world_catalog, "CATALOG_TTL", 0)
    api["fail"] = True
    assert await _ids("cafe") == [1, 5, 2]


def test_api_failure_is_an_error_not_an_empty_catalog(api):
    api["fail"] = True
    assert TestClient(app).get("/api/worlds").status_code == 502


def test_route_passes_every_filter():
    params = {"q": "桜", "sort": "name", "owner": "bob", "tag": "japan", "updated_within_days": 1500, "page_size": 1}
    found = TestClient(app).get("/api/worlds", params=params).json()
    assert [w["name"] for w in found["worlds"]] == ["桜の家"]
    assert found["total"] == 1
