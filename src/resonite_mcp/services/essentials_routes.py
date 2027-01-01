"""REST routes for the Essentials page. Logic lives in resonite_mcp.essentials and avatar_lineup."""

import asyncio
import logging
from typing import Any

import httpx
from fastapi import FastAPI, HTTPException, Query
from pydantic import BaseModel

from .. import avatar_lineup, essentials

logger = logging.getLogger(__name__)


class ItemRequest(BaseModel):
    link: str


class LineUpRequest(BaseModel):
    links: list[str]
    port: int | None = None


# A line-up takes up to a few minutes, so it runs in the background and the page polls this.
_job: dict[str, Any] = {"status": "idle", "message": ""}
_task: asyncio.Task[None] | None = None


async def _run(req: LineUpRequest) -> None:
    try:
        result = await avatar_lineup.line_up(req.links, req.port, lambda text: _job.update(message=text))
    except (ValueError, RuntimeError, httpx.HTTPError) as exc:
        result = {"status": "error", "message": str(exc)}
    except Exception as exc:
        logger.exception("Line-up failed")
        result = {"status": "error", "message": f"Line-up failed: {exc}"}
    _job.clear()
    _job.update(result)


def _cloud_error(exc: httpx.HTTPError) -> HTTPException:
    return HTTPException(status_code=502, detail=f"Resonite's cloud API failed: {exc}")


def register_essentials_routes(app: FastAPI) -> None:
    @app.get("/api/essentials")
    async def search(
        q: str = "",
        section: str = "",
        folder: str = "",
        sort: str = "relevance",
        picks_only: bool = False,
        page: int = Query(1, ge=1),
        page_size: int = Query(24, ge=1, le=essentials.MAX_PAGE_SIZE),
    ) -> dict[str, Any]:
        """Search the Resonite Essentials library. No login needed."""
        try:
            return await essentials.search(q, section, folder, sort, picks_only, page, page_size)
        except httpx.HTTPError as exc:
            raise _cloud_error(exc) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/essentials/bring-in")
    async def bring_in(req: ItemRequest) -> dict[str, Any]:
        """Put an item in front of the user, in the world they are in."""
        try:
            result = await essentials.bring_in(req.link)
        except httpx.HTTPError as exc:
            raise _cloud_error(exc) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if result["status"] == "error":
            raise HTTPException(status_code=409, detail=result["message"])
        return result

    @app.post("/api/essentials/line-up", status_code=202)
    async def start_line_up(req: LineUpRequest) -> dict[str, Any]:
        """Bring in several avatars and stand them around the user. Needs ResoniteLink."""
        global _task
        if _task and not _task.done():
            raise HTTPException(status_code=409, detail="A line-up is already running.")
        _job.clear()
        _job.update(status="running", message="Starting")
        _task = asyncio.create_task(_run(req))
        return dict(_job)

    @app.get("/api/essentials/line-up")
    async def line_up_status() -> dict[str, Any]:
        """status: idle, running, done, partial or error."""
        return dict(_job)

    @app.get("/api/essentials/favorites")
    async def favorites() -> dict[str, Any]:
        return {"items": essentials.list_favorites()}

    @app.post("/api/essentials/favorites")
    async def add_favorite(req: ItemRequest) -> dict[str, Any]:
        try:
            return await essentials.add_favorite(req.link)
        except httpx.HTTPError as exc:
            raise _cloud_error(exc) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.delete("/api/essentials/favorites")
    async def remove_favorite(link: str) -> dict[str, Any]:
        if not essentials.remove_favorite(link):
            raise HTTPException(status_code=404, detail="That item is not a favorite")
        return {"removed": 1}
