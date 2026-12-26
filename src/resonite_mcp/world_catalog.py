"""Full-text search over Resonite's public world catalog.

The API can only match whole tags. The catalog is small (under 8,000 worlds in
December 2026, about a second to download), so it is kept in memory, refreshed
hourly, and searched, filtered and sorted here.
"""

from __future__ import annotations

import datetime
import logging
import math
import random
import re
import time
import unicodedata
from dataclasses import dataclass
from typing import Any

import httpx

from . import worlds

logger = logging.getLogger(__name__)

CATALOG_TTL = 3600
SESSIONS_TTL = 30
FETCH_SIZE = 1000
MAX_PAGE_SIZE = 50
SORTS = ("relevance", "visits", "newest", "updated", "name", "random")

# What a hit in each field is worth for "relevance". A whole word beats a word that only starts like the term.
_WEIGHTS = {"name": 8, "tags": 5, "owner": 3, "description": 1}
_TERM = re.compile(r'(-?)(?:"([^"]+)"|(\S+))')


@dataclass(frozen=True)
class _World:
    summary: dict[str, Any]
    fields: dict[str, str]
    tags: frozenset[str]
    featured: bool
    shuffle: float


@dataclass(frozen=True)
class _Catalog:
    worlds: list[_World]
    loaded: float
    as_of: str


_catalog: _Catalog | None = None
_live: tuple[float, set[str]] | None = None


def _fold(text: str) -> str:
    """Case, width and Latin accents do not matter: "Café" matches "cafe"."""
    decomposed = unicodedata.normalize("NFKD", text)
    return re.sub("[\u0300-\u036f]", "", decomposed).casefold()


def _index(record: dict[str, Any]) -> _World:
    summary = worlds._summary(record)
    tags = [_fold(t) for t in summary["tags"]]
    return _World(
        summary=summary,
        fields={
            "name": _fold(summary["name"]),
            "tags": "\n".join(tags),
            "owner": _fold(summary["owner_name"]),
            "description": _fold(summary["description"]),
        },
        tags=frozenset(tags),
        featured=any(s.get("featured") for s in record.get("submissions") or []),
        shuffle=random.random(),  # noqa: S311 -- fixed per load, so random order can be paged
    )


async def _download() -> list[_World]:
    # Oldest first: a world published meanwhile lands at the end instead of shifting the pages.
    found: dict[str, _World] = {}
    offset, more = 0, True
    async with httpx.AsyncClient(timeout=30) as client:
        while more:
            body = {
                "recordType": "world",
                "count": FETCH_SIZE,
                "offset": offset,
                "private": False,
                "requiredTags": [],
                "sortBy": "FirstPublishTime",
                "sortDirection": "Ascending",
            }
            resp = await client.post(f"{worlds.RESONITE_API}/records/pagedSearch", json=body)
            resp.raise_for_status()
            data = resp.json()
            for record in data["records"]:
                world = _index(record)
                found[world.summary["uri"]] = world
            offset += len(data["records"])
            more = bool(data.get("hasMoreResults")) and bool(data["records"])
    return list(found.values())


async def _get_catalog() -> _Catalog:
    global _catalog
    if _catalog and time.monotonic() - _catalog.loaded < CATALOG_TTL:
        return _catalog
    try:
        found = await _download()
    except httpx.HTTPError as exc:
        if not _catalog:
            raise
        # The old copy still answers; its age is in every result as catalog_as_of.
        logger.warning("Catalog refresh failed, using the copy from %s: %s", _catalog.as_of, exc)
        return _catalog
    _catalog = _Catalog(found, time.monotonic(), datetime.datetime.now(datetime.UTC).isoformat(timespec="seconds"))
    return _catalog


async def _live_worlds() -> set[str]:
    """Links of worlds that have a public session with people in it."""
    global _live
    if _live and time.monotonic() - _live[0] < SESSIONS_TTL:
        return _live[1]
    async with httpx.AsyncClient(timeout=15) as client:
        resp = await client.get(f"{worlds.RESONITE_API}/sessions")
        resp.raise_for_status()
    uris = {
        f"resrec:///{w['ownerId']}/{w['recordId']}"
        for s in resp.json()
        if s.get("activeUsers") and (w := s.get("correspondingWorldId")) and w.get("ownerId") and w.get("recordId")
    }
    _live = (time.monotonic(), uris)
    return uris


def _pattern(term: str) -> str:
    # Words match from their start, so "art" does not find "party". Japanese has no spaces: match anywhere.
    boundary = r"(?<![a-z0-9])" if re.match("[a-z0-9]", term) else ""
    return boundary + re.escape(term)


def _parse_query(query: str) -> tuple[list[re.Pattern[str]], list[re.Pattern[str]]]:
    """Split into wanted and excluded terms. "in quotes" is a phrase, -word excludes."""
    wanted: list[re.Pattern[str]] = []
    excluded: list[re.Pattern[str]] = []
    for minus, phrase, word in _TERM.findall(query):
        term = _fold(phrase or word).strip()
        if not any(ch.isalnum() for ch in term):
            continue
        (excluded if minus else wanted).append(re.compile(_pattern(term)))
    return wanted, excluded


def _score(world: _World, wanted: list[re.Pattern[str]], excluded: list[re.Pattern[str]]) -> int | None:
    """Relevance, or None when a wanted term is missing or an excluded one is there."""
    if any(p.search(text) for p in excluded for text in world.fields.values()):
        return None
    total = 0
    for pattern in wanted:
        best = 0
        for field, text in world.fields.items():
            if hits := list(pattern.finditer(text)):
                whole = any(not text[m.end() : m.end() + 1].isalnum() for m in hits)
                best = max(best, _WEIGHTS[field] * 2 + whole)
        if not best:
            return None
        total += best
    return total


async def search_worlds(
    query: str = "",
    sort: str = "relevance",
    featured: bool = False,
    live: bool = False,
    tag: str = "",
    owner: str = "",
    updated_within_days: int = 0,
    page: int = 1,
    page_size: int = 24,
) -> dict[str, Any]:
    """Search names, descriptions, tags and authors of all published worlds. All filters must match."""
    if sort not in SORTS:
        raise ValueError(f"sort must be one of {', '.join(SORTS)}")
    page = max(1, page)
    page_size = min(max(1, page_size), MAX_PAGE_SIZE)
    catalog = await _get_catalog()
    live_uris = await _live_worlds() if live else set()
    wanted, excluded = _parse_query(query)
    tag, owner = _fold(tag).strip(), _fold(owner).strip()
    since = ""
    if updated_within_days > 0:
        since = (datetime.datetime.now(datetime.UTC) - datetime.timedelta(days=updated_within_days)).isoformat()

    hits: list[tuple[int, _World]] = []
    for world in catalog.worlds:
        if (
            (featured and not world.featured)
            or (live and world.summary["uri"] not in live_uris)
            or (tag and tag not in world.tags)
            or (owner and owner != world.fields["owner"])
            or (since and (world.summary["updated_at"] or "") < since)
        ):
            continue
        score = _score(world, wanted, excluded)
        if score is not None:
            hits.append((score, world))

    # Ties always fall back to visits, then the link, so pages never overlap.
    hits.sort(key=lambda h: (-h[1].summary["visits"], h[1].summary["uri"]))
    if sort == "relevance":
        hits.sort(key=lambda h: h[0], reverse=True)
    elif sort == "newest":
        hits.sort(key=lambda h: h[1].summary["published_at"] or "", reverse=True)
    elif sort == "updated":
        hits.sort(key=lambda h: h[1].summary["updated_at"] or "", reverse=True)
    elif sort == "name":
        hits.sort(key=lambda h: h[1].fields["name"])
    elif sort == "random":
        hits.sort(key=lambda h: h[1].shuffle)

    start = (page - 1) * page_size
    return {
        "worlds": [w.summary for _, w in hits[start : start + page_size]],
        "total": len(hits),
        "page": page,
        "pages": math.ceil(len(hits) / page_size),
        "has_more": start + page_size < len(hits),
        "catalog_size": len(catalog.worlds),
        "catalog_as_of": catalog.as_of,
    }
