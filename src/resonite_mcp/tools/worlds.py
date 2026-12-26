"""World catalog tool: search, open, join, favorites, history."""

from typing import Any, Literal

import httpx

from .. import worlds
from ..server import server


@server.tool()
async def resonite_worlds(
    operation: Literal[
        "search", "wonderful", "get", "open", "favorites", "add_favorite", "remove_favorite", "history", "clear_history"
    ],
    link: str = "",
    query: str = "",
    sort: Literal["visits", "newest", "updated", "random"] = "visits",
    featured: bool = False,
    page: int = 1,
    page_size: int = 20,
) -> dict[str, Any]:
    """Find Resonite worlds, open them, join sessions, and keep favorites and a history.

    To find running sessions to join, use resonite_rest_get_sessions and pass its sessionId as link.

    Args:
        operation:
            search - published worlds (no login). Every word in query must match a whole tag.
            wonderful - hand-picked beautiful worlds: houses, architecture, art, nature, cafes
            get - details of the world in link
            open - open the world, or join the session, in link. STARTS RESONITE on this PC if needed,
                so only call it when the user asked for it. Resonite never confirms the result.
            favorites / add_favorite / remove_favorite - worlds only, stored on this PC
            history / clear_history - worlds and sessions opened through this app only
        link: resrec:///owner/R-id, ressession:///S-id, a bare S-id, or a go.resonite.com link
        query, sort, featured, page, page_size: for search (page_size is capped at 50)

    ## Return Format
    {"success": bool, "status": str, "message": str, ...}; search adds worlds, page, has_more;
    wonderful adds worlds (with category and why), checked_on, unavailable;
    get adds world; favorites and history add entries; open adds uri and open_url, and its best
    status is "sent_unconfirmed".

    ## Examples
    resonite_worlds("search", query="game maze")
    resonite_worlds("open", link="ressession:///S-U-example:Cafe")
    """
    try:
        if operation == "search":
            found = await worlds.search_worlds(query, sort, featured, page, page_size)
            return _ok(f"{len(found['worlds'])} world(s) on page {found['page']}", **found)
        if operation == "wonderful":
            picks = await worlds.curated_worlds()
            return _ok(f"{len(picks['worlds'])} hand-picked world(s)", **picks)
        if operation == "get":
            world = await worlds.get_world(link)
            return _ok(world["name"], world=world)
        if operation == "open":
            result = await worlds.open_link(link)
            return {"success": result["status"] != "error", **result}
        if operation == "favorites":
            entries = worlds.list_favorites()
            return _ok(f"{len(entries)} favorite(s)", entries=entries)
        if operation == "add_favorite":
            entry = await worlds.add_favorite(link)
            return _ok(f"Added {entry['name']}", entries=[entry])
        if operation == "remove_favorite":
            if worlds.remove_favorite(link):
                return _ok("Removed")
            return _error("That world is not a favorite")
        if operation == "history":
            entries = worlds.list_history()
            return _ok(f"{len(entries)} entry(ies)", entries=entries)
        return _ok(f"Removed {worlds.clear_history()} entry(ies)")
    except httpx.HTTPError as exc:
        return _error(f"Resonite's cloud API failed: {exc}")
    except (ValueError, KeyError, OSError) as exc:
        return _error(str(exc))


def _ok(message: str, **data: Any) -> dict[str, Any]:
    return {"success": True, "status": "success", "message": message, **data}


def _error(message: str) -> dict[str, Any]:
    return {"success": False, "status": "error", "message": message}
