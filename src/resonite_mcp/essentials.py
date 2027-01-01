"""The Resonite Essentials library: search, favorites, and bringing an item into Resonite.

Essentials is the public folder every user has in the in-game inventory. Its
folders are read from Resonite's cloud without a login: one request per folder,
about 250, which takes a few seconds. The result is kept in memory for a day.

Resonite accepts only two things from outside: open a link, open a file. A link
to an object puts that object in front of the user, in the world they are in at
that moment. Nothing reports back and no outside program can equip an avatar.
"""

from __future__ import annotations

import asyncio
import datetime
import json
import logging
import math
import re
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx
import psutil

from . import world_catalog, worlds
from .data_dir import data_dir

logger = logging.getLogger(__name__)

CATALOG_TTL = 24 * 3600
RETRY_TTL = 600  # when some folders could not be read
RETRY_WAITS = (1, 3, 8)  # seconds, when Resonite's cloud says "too many requests"
MAX_PAGE_SIZE = 50
SORTS = ("relevance", "name", "updated")
PICKS_FILE = Path(__file__).parent / "essentials_picks.json"

_ROOT = ("G-Resonite", "Inventory\\Resonite Essentials")
_TOP = "Top level"
_MAX_DEPTH = 8
# Links lead into other people's folders, some of them huge. Only the avatar makers' folders are followed.
_FOLLOW_LINKS_IN = "Avatars"
_NOTE_FOLDER = re.compile(r"(licen[sc]e|readme|links)", re.I)
# Texts, web links and raw model files that sit between the avatars.
_NOT_AN_AVATAR = re.compile(r"(text|url)display|hyperlink", re.I)
_LICENSE_NAME = re.compile(r"CC0|CC[- ]BY(?:-(?:NC|ND|SA))*(?:-\d\.\d)?", re.I)

_lock = threading.Lock()


@dataclass(frozen=True)
class _Item:
    summary: dict[str, Any]
    fields: dict[str, str]


@dataclass(frozen=True)
class _Catalog:
    items: list[_Item]
    by_uri: dict[str, _Item]
    unreadable: int
    loaded: float
    as_of: str


_catalog: _Catalog | None = None
_loading = asyncio.Lock()


def picks() -> dict[str, dict[str, Any]]:
    """The hand-picked avatars by link, in display order."""
    data = json.loads(PICKS_FILE.read_text(encoding="utf-8"))
    return {p["link"]: p for p in data["avatars"]}


# --- reading the folders -----------------------------------------------------


class _Crawl:
    def __init__(self, client: httpx.AsyncClient) -> None:
        self.client = client
        self.gate = asyncio.Semaphore(8)
        self.seen: set[tuple[str, str]] = set()
        self.objects: list[tuple[list[str], dict[str, Any]]] = []
        self.unreadable: list[str] = []

    async def _get(self, owner: str, tail: str, **params: str) -> Any:
        kind = "groups" if owner.startswith("G-") else "users"
        async with self.gate:
            for wait in (*RETRY_WAITS, None):
                resp = await self.client.get(f"{worlds.RESONITE_API}/{kind}/{owner}/records{tail}", params=params)
                if resp.status_code != 429 or wait is None:
                    break
                await asyncio.sleep(wait)
        resp.raise_for_status()
        return resp.json() if resp.content else []

    async def folder(self, owner: str, path: str, label: list[str]) -> None:
        if (owner, path) in self.seen or len(label) > _MAX_DEPTH:
            return
        self.seen.add((owner, path))
        try:
            records = await self._get(owner, "", path=path)
        except httpx.HTTPError as exc:
            if not label:
                raise
            logger.warning("Essentials folder %s not readable: %s", " > ".join(label), exc)
            self.unreadable.append(" > ".join(label))
            return
        deeper = []
        for record in records:
            here = [*label, worlds.plain_name(record.get("name"))]
            kind = record.get("recordType")
            if kind == "object":
                self.objects.append((label, record))
            elif kind == "directory" and not re.match("readme|links", here[-1], re.I):
                deeper.append(self.folder(owner, f"{path}\\{record.get('name')}", here))
            elif kind == "link" and label[:1] == [_FOLLOW_LINKS_IN]:
                deeper.append(self._link(record.get("assetUri") or "", here))
        await asyncio.gather(*deeper)

    async def _link(self, uri: str, label: list[str]) -> None:
        target = worlds.parse_link(uri)
        if not target or target["kind"] != "world":
            return
        try:
            record = await self._get(target["owner_id"], f"/{target['record_id']}")
        except httpx.HTTPError as exc:
            logger.warning("Essentials link %s not readable: %s", " > ".join(label), exc)
            self.unreadable.append(" > ".join(label))
            return
        await self.folder(target["owner_id"], f"{record['path']}\\{record['name']}", label)


def _licenses(objects: list[tuple[list[str], dict[str, Any]]]) -> dict[tuple[str, ...], str]:
    """Folder -> what its LICENSE subfolder says. The texts themselves can only be read in Resonite."""
    found: dict[tuple[str, ...], str] = {}
    for folder, record in objects:
        if len(folder) > 1 and re.match("licen[sc]e", folder[-1], re.I):
            stated = _LICENSE_NAME.search(worlds.plain_name(record.get("name")))
            parent = tuple(folder[:-1])
            if stated or parent not in found:
                found[parent] = stated[0].upper() if stated else "See LICENSE in its folder"
    return found


def _license_for(folder: list[str], stated: dict[tuple[str, ...], str]) -> str | None:
    for depth in range(len(folder), 1, -1):
        if text := stated.get(tuple(folder[:depth])):
            return text
    for name in folder:
        if m := re.fullmatch(r"(CC0|CC-BY) Assets", name):
            return m[1]
    return None


def _is_avatar(folder: list[str], name: str) -> bool:
    return not ({"Source", "Templates"} & set(folder) or _NOT_AN_AVATAR.search(name))


def _build(objects: list[tuple[list[str], dict[str, Any]]]) -> list[_Item]:
    stated, chosen = _licenses(objects), picks()
    order = {link: i for i, link in enumerate(chosen)}
    items: dict[str, _Item] = {}
    for folder, record in objects:
        name = worlds.plain_name(record.get("name"))
        section = folder[0] if folder else _TOP
        if any(_NOTE_FOLDER.match(f) for f in folder) or (section == "Avatars" and not _is_avatar(folder, name)):
            continue
        base = worlds._summary(record)
        pick = chosen.get(base["uri"], {})
        summary = {
            "uri": base["uri"],
            "record_id": base["record_id"],
            "name": pick.get("name") or name,
            "record_name": name,
            "description": base["description"],
            "author": pick.get("author"),
            "shared_by": base["owner_name"],
            "section": section,
            "folder": folder[1:],
            "license": _license_for(folder, stated),
            "why": pick.get("why"),
            "pick": bool(pick),
            "thumbnail_url": base["thumbnail_url"],
            "updated_at": base["updated_at"],
        }
        items[base["uri"]] = _Item(
            summary,
            {
                "name": world_catalog._fold(f"{summary['name']}\n{name}"),
                "tags": world_catalog._fold("\n".join([section, *folder[1:], *base["tags"]])),
                "owner": world_catalog._fold(f"{pick.get('author', '')}\n{base['owner_name']}"),
                "description": world_catalog._fold(f"{base['description']}\n{pick.get('why', '')}"),
            },
        )

    def shelf(item: _Item) -> tuple[Any, ...]:
        s = item.summary
        return (order.get(s["uri"], len(order)), s["section"], s["folder"], item.fields["name"], s["uri"])

    return sorted(items.values(), key=shelf)


async def get_catalog() -> _Catalog:
    async with _loading:
        return await _load_catalog()


async def _load_catalog() -> _Catalog:
    global _catalog
    if _catalog and time.monotonic() - _catalog.loaded < (RETRY_TTL if _catalog.unreadable else CATALOG_TTL):
        return _catalog
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            crawl = _Crawl(client)
            await crawl.folder(*_ROOT, [])
    except httpx.HTTPError as exc:
        if not _catalog:
            raise
        # The old copy still answers; its age is in every result as catalog_as_of.
        logger.warning("Essentials refresh failed, using the copy from %s: %s", _catalog.as_of, exc)
        return _catalog
    items = _build(crawl.objects)
    now = datetime.datetime.now(datetime.UTC).isoformat(timespec="seconds")
    _catalog = _Catalog(items, {i.summary["uri"]: i for i in items}, len(crawl.unreadable), time.monotonic(), now)
    return _catalog


async def search(
    query: str = "",
    section: str = "",
    folder: str = "",
    sort: str = "relevance",
    picks_only: bool = False,
    page: int = 1,
    page_size: int = 24,
) -> dict[str, Any]:
    """Search names, folders, authors and descriptions. Without a query, hand-picked items come first."""
    if sort not in SORTS:
        raise ValueError(f"sort must be one of {', '.join(SORTS)}")
    page = max(1, page)
    page_size = min(max(1, page_size), MAX_PAGE_SIZE)
    catalog = await get_catalog()
    wanted, excluded = world_catalog._parse_query(query)
    hits: list[tuple[int, _Item]] = []
    sections: dict[str, int] = {}
    folders: dict[str, int] = {}
    for item in catalog.items:
        if picks_only and not item.summary["pick"]:
            continue
        score = world_catalog._score(item, wanted, excluded)
        if score is None:
            continue
        sections[item.summary["section"]] = sections.get(item.summary["section"], 0) + 1
        if section and item.summary["section"] != section:
            continue
        first = item.summary["folder"][:1]
        if first:
            folders[first[0]] = folders.get(first[0], 0) + 1
        if folder and first != [folder]:
            continue
        hits.append((score, item))

    # The catalog order breaks all ties, so pages never overlap.
    if sort == "relevance":
        hits.sort(key=lambda h: h[0], reverse=True)
    elif sort == "name":
        hits.sort(key=lambda h: h[1].fields["name"])
    else:
        hits.sort(key=lambda h: h[1].summary["updated_at"] or "", reverse=True)
    start = (page - 1) * page_size
    return {
        "items": [i.summary for _, i in hits[start : start + page_size]],
        "total": len(hits),
        "page": page,
        "pages": math.ceil(len(hits) / page_size),
        "has_more": start + page_size < len(hits),
        "sections": sections,
        "folders": dict(sorted(folders.items())) if section else {},
        "catalog_size": len(catalog.items),
        "catalog_as_of": catalog.as_of,
        "unreadable_folders": catalog.unreadable,
    }


async def find(link: str) -> dict[str, Any]:
    """The item behind a link. Anything that is not in Essentials is refused."""
    parsed = worlds.parse_link(link)
    item = (await get_catalog()).by_uri.get(parsed["uri"]) if parsed else None
    if not item:
        raise ValueError("That link is not an item in Resonite Essentials.")
    return item.summary


# --- favorites ---------------------------------------------------------------


def _store_path() -> Path:
    return data_dir() / "essentials.json"


def _load() -> list[dict[str, Any]]:
    path = _store_path()
    # A damaged file must raise: an empty list would overwrite the user's favorites on the next save.
    return json.loads(path.read_text(encoding="utf-8"))["favorites"] if path.exists() else []


def _save(favorites: list[dict[str, Any]]) -> None:
    path = _store_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps({"favorites": favorites}, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def list_favorites() -> list[dict[str, Any]]:
    """Newest first."""
    with _lock:
        return _load()


async def add_favorite(link: str) -> dict[str, Any]:
    item = await find(link)
    with _lock:
        _save([item, *(f for f in _load() if f["uri"] != item["uri"])])
    return item


def remove_favorite(link: str) -> bool:
    parsed = worlds.parse_link(link)
    with _lock:
        favorites = _load()
        kept = [f for f in favorites if not parsed or f["uri"] != parsed["uri"]]
        if len(kept) == len(favorites):
            return False
        _save(kept)
    return True


# --- bring into Resonite -----------------------------------------------------


def resonite_running() -> bool:
    # Exact name: this server's own program has "resonite" in its name too.
    return any((p.info["name"] or "").lower() == "resonite.exe" for p in psutil.process_iter(["name"]))


async def launch(uri: str) -> None:
    """Hand one item link to Resonite. Raises RuntimeError with a message for the user."""
    if not worlds._handler_registered("resrec"):
        raise RuntimeError("Resonite has not registered resrec: links on this PC.")
    if not await asyncio.to_thread(resonite_running):
        raise RuntimeError("Resonite is not running. Start it, go to the world you want the item in, then try again.")
    try:
        await asyncio.to_thread(worlds._launch, uri)
    except OSError as exc:
        raise RuntimeError(f"Windows could not open the link: {exc}") from exc


async def bring_in(link: str) -> dict[str, Any]:
    """Put an item in front of the user, in whichever world they are in."""
    item = await find(link)
    try:
        await launch(item["uri"])
    except RuntimeError as exc:
        return {"status": "error", "message": str(exc), "uri": item["uri"]}
    message = f"{item['name']} sent to Resonite. It appears in front of you, in the world you are in now."
    if item["section"] == "Avatars":
        message += " To wear it, open the context menu on it and choose Equip Avatar."
    return {"status": "sent_unconfirmed", "message": message, "uri": item["uri"]}
