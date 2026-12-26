"""REST routes for the Worlds page. Logic lives in resonite_mcp.worlds."""

from typing import Any

import httpx
from fastapi import FastAPI, HTTPException, Query
from pydantic import BaseModel

from .. import world_catalog, worlds


class LinkRequest(BaseModel):
    link: str
    # What the caller already knows, so the entry gets a name without another cloud lookup.
    name: str | None = None
    owner_name: str | None = None
    thumbnail_url: str | None = None


def _info(req: LinkRequest) -> dict[str, Any]:
    return req.model_dump(exclude={"link"})


def register_worlds_routes(app: FastAPI) -> None:
    @app.get("/api/worlds")
    async def search(
        q: str = "",
        sort: str = "relevance",
        featured: bool = False,
        live: bool = False,
        tag: str = "",
        owner: str = "",
        updated_within_days: int = Query(0, ge=0, le=36500),
        page: int = Query(1, ge=1),
        page_size: int = Query(24, ge=1, le=world_catalog.MAX_PAGE_SIZE),
    ) -> dict[str, Any]:
        """Full-text search over all published worlds. No login needed."""
        try:
            return await world_catalog.search_worlds(
                q, sort, featured, live, tag, owner, updated_within_days, page, page_size
            )
        except httpx.HTTPError as exc:
            raise HTTPException(status_code=502, detail=f"Resonite's cloud API failed: {exc}") from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/worlds/wonderful")
    async def wonderful() -> dict[str, Any]:
        """Hand-picked beautiful worlds with live details."""
        try:
            return await worlds.curated_worlds()
        except httpx.HTTPError as exc:
            raise HTTPException(status_code=502, detail=f"Resonite's cloud API failed: {exc}") from exc

    @app.post("/api/worlds/open")
    async def open_link(req: LinkRequest) -> dict[str, Any]:
        """Open a world or join a session in Resonite on this PC (starts Resonite if needed)."""
        result = await worlds.open_link(req.link, **_info(req))
        if result["status"] == "error":
            raise HTTPException(status_code=400, detail=result["message"])
        return result

    @app.get("/api/worlds/favorites")
    async def favorites() -> dict[str, Any]:
        return {"entries": worlds.list_favorites()}

    @app.post("/api/worlds/favorites")
    async def add_favorite(req: LinkRequest) -> dict[str, Any]:
        try:
            return await worlds.add_favorite(req.link, **_info(req))
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.delete("/api/worlds/favorites")
    async def remove_favorite(link: str) -> dict[str, Any]:
        if not worlds.remove_favorite(link):
            raise HTTPException(status_code=404, detail="That world is not a favorite")
        return {"removed": 1}

    @app.get("/api/worlds/history")
    async def history() -> dict[str, Any]:
        """Worlds and sessions opened through this app, newest first."""
        return {"entries": worlds.list_history()}

    @app.delete("/api/worlds/history")
    async def clear_history() -> dict[str, Any]:
        return {"removed": worlds.clear_history()}
