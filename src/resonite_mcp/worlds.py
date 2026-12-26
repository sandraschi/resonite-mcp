"""World catalog, opening worlds, joining sessions, favorites and history.

The catalog comes from Resonite's public API and needs no login. Opening and
joining hand a resrec:/// or ressession:/// link to the handler that Resonite
registers in Windows. Nothing reports back whether Resonite followed it, so
the result is always "sent_unconfirmed".

History only knows what was opened through this app, not what the user did
inside Resonite.
"""

from __future__ import annotations

import asyncio
import datetime
import json
import logging
import os
import re
import threading
import time
from pathlib import Path
from typing import Any
from urllib.parse import quote, unquote

import httpx

from .data_dir import data_dir

logger = logging.getLogger(__name__)

RESONITE_API = "https://api.resonite.com"
HISTORY_LIMIT = 200
MAX_PAGE_SIZE = 50
SORTS = {
    "visits": "TotalVisits",
    "newest": "FirstPublishTime",
    "updated": "LastUpdateDate",
    "random": "Random",
}

# Strict on purpose: the link ends up on another program's command line.
_WORLD_LINK = re.compile(
    r"(?:resrec:///|https://go\.resonite\.com/world/)(?P<owner>[UG]-[\w.-]+)/(?P<record>R-[\w-]+)/?"
)
_SESSION_LINK = re.compile(r"(?:ressession:///|https://go\.resonite\.com/session/)?(?P<session>S-[\w:.-]+)/?")
_RICH_TEXT = re.compile(r"<[^>]*>")

_lock = threading.Lock()

CURATED_FILE = Path(__file__).parent / "wonderful_worlds.json"
CURATED_TTL = 3600
_curated_cache: tuple[float, dict[str, Any]] | None = None


def plain_name(name: str | None) -> str:
    """Names carry Resonite rich-text tags such as <color=...>."""
    return _RICH_TEXT.sub("", name or "").strip() or "Unnamed"


def parse_link(link: str) -> dict[str, str] | None:
    """Normalize a world or session link; None when it is not one."""
    link = unquote(link.strip())
    if m := _WORLD_LINK.fullmatch(link):
        path = f"{m['owner']}/{m['record']}"
        return {
            "kind": "world",
            "uri": f"resrec:///{path}",
            "web_url": f"https://go.resonite.com/world/{path}",
            "owner_id": m["owner"],
            "record_id": m["record"],
        }
    if m := _SESSION_LINK.fullmatch(link):
        session = m["session"]
        return {
            "kind": "session",
            "uri": f"ressession:///{session}",
            "web_url": f"https://go.resonite.com/session/{quote(session, safe=':')}",
            "session_id": session,
        }
    return None


def _asset_url(uri: str | None) -> str | None:
    """resdb:///<hash>.webp -> public asset URL."""
    m = re.fullmatch(r"resdb:///(\w+)(?:\.\w+)?", uri or "")
    return f"https://assets.resonite.com/{m[1]}" if m else None


def _summary(record: dict[str, Any]) -> dict[str, Any]:
    path = f"{record['ownerId']}/{record['id']}"
    return {
        "kind": "world",
        "uri": f"resrec:///{path}",
        "web_url": f"https://go.resonite.com/world/{path}",
        "record_id": record["id"],
        "name": plain_name(record.get("name")),
        "description": _RICH_TEXT.sub("", record.get("description") or "").strip(),
        "owner_name": record.get("ownerName") or record["ownerId"],
        "tags": record.get("tags") or [],
        "visits": record.get("visits") or 0,
        "thumbnail_url": _asset_url(record.get("thumbnailUri")),
        "published_at": record.get("firstPublishTime"),
        "updated_at": record.get("lastModificationTime"),
    }


async def search_worlds(
    query: str = "", sort: str = "visits", featured: bool = False, page: int = 1, page_size: int = 24
) -> dict[str, Any]:
    """Search published worlds. Every word must match a whole tag; the API has no free-text search."""
    if sort not in SORTS:
        raise ValueError(f"sort must be one of {', '.join(SORTS)}")
    page = max(1, page)
    page_size = min(max(1, page_size), MAX_PAGE_SIZE)
    body: dict[str, Any] = {
        "recordType": "world",
        "count": page_size,
        "offset": (page - 1) * page_size,
        "private": False,
        "requiredTags": query.lower().split(),
        "sortBy": SORTS[sort],
        "sortDirection": "Descending",
    }
    if featured:
        body |= {"submittedTo": "G-Resonite", "onlyFeatured": True}
    async with httpx.AsyncClient(timeout=20) as client:
        resp = await client.post(f"{RESONITE_API}/records/pagedSearch", json=body)
        resp.raise_for_status()
        data = resp.json()
    return {
        "worlds": [_summary(r) for r in data["records"]],
        "page": page,
        "has_more": bool(data.get("hasMoreResults")),
    }


async def get_world(link: str) -> dict[str, Any]:
    """Details of one published world."""
    parsed = parse_link(link)
    if not parsed or parsed["kind"] != "world":
        raise ValueError("Not a world link. Expected resrec:///<owner>/<R-id> or a go.resonite.com/world link.")
    async with httpx.AsyncClient(timeout=15) as client:
        resp = await client.get(f"{RESONITE_API}/users/{parsed['owner_id']}/records/{parsed['record_id']}")
        resp.raise_for_status()
        return _summary(resp.json())


async def curated_worlds() -> dict[str, Any]:
    """The hand-picked list with live details. Worlds that are gone or private are left out and counted."""
    global _curated_cache
    if _curated_cache and time.monotonic() - _curated_cache[0] < CURATED_TTL:
        return _curated_cache[1]
    curated = json.loads(CURATED_FILE.read_text(encoding="utf-8"))
    gate = asyncio.Semaphore(8)

    async def live(client: httpx.AsyncClient, pick: dict[str, Any]) -> dict[str, Any] | None:
        parsed = parse_link(pick["link"])
        assert parsed, pick["link"]
        async with gate:
            resp = await client.get(f"{RESONITE_API}/users/{parsed['owner_id']}/records/{parsed['record_id']}")
        if resp.status_code in (403, 404):
            return None
        resp.raise_for_status()
        record = resp.json()
        if record.get("isDeleted") or not record.get("isPublic"):
            return None
        return _summary(record) | {"category": pick["category"], "why": pick["why"], "source": pick.get("source")}

    async with httpx.AsyncClient(timeout=20) as client:
        found = await asyncio.gather(*(live(client, pick) for pick in curated["worlds"]))
    result = {
        "checked_on": curated["checked_on"],
        "worlds": [w for w in found if w],
        "unavailable": found.count(None),
    }
    _curated_cache = (time.monotonic(), result)
    return result


# --- favorites and history ---------------------------------------------------


def _store_path() -> Path:
    return data_dir() / "worlds.json"


def _load() -> dict[str, list[dict[str, Any]]]:
    path = _store_path()
    if not path.exists():
        return {"favorites": [], "history": []}
    # A damaged file must raise: returning empty lists would overwrite the user's favorites on the next save.
    raw = json.loads(path.read_text(encoding="utf-8"))
    return {"favorites": raw["favorites"], "history": raw["history"]}


def _save(store: dict[str, list[dict[str, Any]]]) -> None:
    path = _store_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(store, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def _entry(parsed: dict[str, str], info: dict[str, Any]) -> dict[str, Any]:
    return {
        "kind": parsed["kind"],
        "uri": parsed["uri"],
        "web_url": parsed["web_url"],
        "name": plain_name(info.get("name")) if info.get("name") else parsed["uri"],
        "owner_name": info.get("owner_name"),
        "thumbnail_url": info.get("thumbnail_url"),
        "at": datetime.datetime.now(datetime.UTC).isoformat(timespec="seconds"),
    }


async def _describe(parsed: dict[str, str], info: dict[str, Any]) -> dict[str, Any]:
    """Look up a world's name when the caller gave none. Best effort."""
    if info.get("name") or parsed["kind"] != "world":
        return info
    try:
        return await get_world(parsed["uri"])
    except Exception as exc:
        logger.info("World lookup failed for %s: %s", parsed["uri"], exc)
        return info


def list_favorites() -> list[dict[str, Any]]:
    """Newest first."""
    with _lock:
        return _load()["favorites"]


async def add_favorite(link: str, **info: Any) -> dict[str, Any]:
    parsed = parse_link(link)
    if not parsed or parsed["kind"] != "world":
        raise ValueError("Only worlds can be favorites; sessions end. Expected a resrec:/// or go.resonite.com link.")
    entry = _entry(parsed, await _describe(parsed, info))
    with _lock:
        store = _load()
        store["favorites"] = [entry, *(f for f in store["favorites"] if f["uri"] != entry["uri"])]
        _save(store)
    return entry


def remove_favorite(link: str) -> bool:
    parsed = parse_link(link)
    with _lock:
        store = _load()
        kept = [f for f in store["favorites"] if not parsed or f["uri"] != parsed["uri"]]
        removed = len(kept) < len(store["favorites"])
        if removed:
            store["favorites"] = kept
            _save(store)
    return removed


def list_history() -> list[dict[str, Any]]:
    """Newest first."""
    with _lock:
        return _load()["history"]


def clear_history() -> int:
    with _lock:
        store = _load()
        count = len(store["history"])
        store["history"] = []
        _save(store)
    return count


# --- open / join -------------------------------------------------------------


def _handler_registered(scheme: str) -> bool:
    if os.name != "nt":
        return False
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, rf"{scheme}\shell\open\command"):
            return True
    except OSError:
        return False


def _launch(uri: str) -> None:
    """Hand the link to Windows. This starts Resonite if it is not running."""
    os.startfile(uri)  # noqa: S606 -- uri was rebuilt from strictly matched parts in parse_link


async def open_link(link: str, **info: Any) -> dict[str, Any]:
    """Open a world or join a session in Resonite on this PC, and remember it in the history."""
    parsed = parse_link(link)
    if not parsed:
        return {
            "status": "error",
            "message": (
                "Not a Resonite world or session link. Expected resrec:///<owner>/<R-id>, "
                "ressession:///<S-id> or a go.resonite.com link."
            ),
        }
    verb = "Open" if parsed["kind"] == "world" else "Join"
    links = {"uri": parsed["uri"], "open_url": parsed["web_url"]}
    scheme = parsed["uri"].split(":")[0]
    if not _handler_registered(scheme):
        return {
            "status": "error",
            "message": f"Resonite has not registered {scheme}: links on this PC. Open open_url in a browser instead.",
            **links,
        }
    try:
        await asyncio.to_thread(_launch, parsed["uri"])
    except OSError as exc:
        return {"status": "error", "message": f"Windows could not open the link: {exc}", **links}

    result = {
        "status": "sent_unconfirmed",
        "message": f"{verb} request handed to Resonite. It does not report back, so check in Resonite.",
        **links,
    }
    entry = _entry(parsed, await _describe(parsed, info))
    try:
        with _lock:
            store = _load()
            store["history"] = [entry, *store["history"]][:HISTORY_LIMIT]
            _save(store)
    except (OSError, ValueError, KeyError) as exc:
        logger.warning("History not saved: %s", exc)
        result["message"] += f" It could not be added to the history: {exc}"
    return result
