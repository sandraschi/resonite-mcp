"""Essentials tool: search the library, bring items into Resonite, line up avatars, favorites."""

from typing import Any, Literal

import httpx

from .. import avatar_lineup, essentials
from ..server import server


@server.tool()
async def resonite_essentials(
    operation: Literal["search", "bring_in", "line_up", "favorites", "add_favorite", "remove_favorite"],
    link: str = "",
    links: list[str] | None = None,
    query: str = "",
    section: str = "",
    folder: str = "",
    sort: Literal["relevance", "name", "updated"] = "relevance",
    picks_only: bool = False,
    port: int | None = None,
    page: int = 1,
    page_size: int = 20,
) -> dict[str, Any]:
    """Search Resonite Essentials (avatars, furniture, tools, gadgets, materials) and put items into the world.

    Args:
        operation:
            search - names, folders, authors and descriptions (no login). Hand-picked avatars come first
            bring_in - put the item in link in front of the user, in whichever world they are in, which
                may be someone else's. Only call it when the user asked. Resonite must be running and
                never confirms the result. Nothing outside Resonite can equip an avatar
            line_up - bring in the avatars in links (up to 12) and stand them around the user. The world
                needs ResoniteLink on (Dashboard, Session, Settings), which only its host can do. Takes
                up to a few minutes
            favorites / add_favorite / remove_favorite - stored on this PC
        link: uri of an item from search
        links: for line_up, uris of avatars from search
        query: every word must appear; "in quotes" is a phrase, -word excludes
        section: search filter, for example "Avatars", "Assets", "Tools", "Gadgets"; see sections in the result
        folder: search filter, a folder directly below the section; see folders in the result
        picks_only: search filter, only the hand-picked avatars
        port: for line_up, the ResoniteLink port; only needed when several worlds have it on
        page, page_size: for search (page_size is capped at 50)

    ## Return Format
    {"success": bool, "status": str, "message": str, ...}; search adds items, total, page, pages, has_more,
    sections, folders, catalog_size, catalog_as_of, unreadable_folders; line_up adds placed and missing;
    favorites adds items. The best status of bring_in is "sent_unconfirmed".

    ## Examples
    resonite_essentials("search", query="beanbag")
    resonite_essentials("search", section="Avatars", picks_only=True)
    """
    try:
        if operation == "search":
            found = await essentials.search(query, section, folder, sort, picks_only, page, page_size)
            return _ok(f"{found['total']} item(s), page {found['page']} of {found['pages']}", **found)
        if operation == "bring_in":
            result = await essentials.bring_in(link)
            return {"success": result["status"] != "error", **result}
        if operation == "line_up":
            result = await avatar_lineup.line_up(links or [], port)
            return {"success": True, **result}
        if operation == "favorites":
            items = essentials.list_favorites()
            return _ok(f"{len(items)} favorite(s)", items=items)
        if operation == "add_favorite":
            item = await essentials.add_favorite(link)
            return _ok(f"Added {item['name']}", items=[item])
        if essentials.remove_favorite(link):
            return _ok("Removed")
        return _error("That item is not a favorite")
    except httpx.HTTPError as exc:
        return _error(f"Resonite's cloud API failed: {exc}")
    except (ValueError, KeyError, OSError, RuntimeError) as exc:
        return _error(str(exc))


def _ok(message: str, **data: Any) -> dict[str, Any]:
    return {"success": True, "status": "success", "message": message, **data}


def _error(message: str) -> dict[str, Any]:
    return {"success": False, "status": "error", "message": message}
