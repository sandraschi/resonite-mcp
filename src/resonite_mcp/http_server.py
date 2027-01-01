#!/usr/bin/env python3
"""HTTP server for Resonite MCP - FastAPI interface for web-based control."""

# --- HEALTH_ENDPOINT_STANDARD (mcp-central-docs/standards/HEALTH_ENDPOINT_STANDARD.md) ---
import asyncio
import datetime
import importlib
import logging

# Functions will be imported inside endpoints to avoid tool wrapping
# Configure logging and telemetry
import os
import shutil
import subprocess
import subprocess as _subprocess
import tempfile
from collections import deque
from pathlib import Path
from typing import Any

import httpx
from fastapi import FastAPI, File, Form, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from resonite_mcp.services.apps_routes import register_apps_routes
from resonite_mcp.services.essentials_routes import register_essentials_routes
from resonite_mcp.services.worlds_routes import register_worlds_routes

from . import __version__
from .activity_log import activity_log
from .utils.structured_logging import configure_file_logging, configure_json_logging_if_enabled
from .utils.telemetry import init_metrics, metrics_enabled, register_metrics_routes, start_metrics_server

_STARTED = datetime.datetime.now(datetime.UTC)


def _git_sha() -> str:
    """Short git SHA, resolved once at import -- never per-request, never
    crashes health on a missing git (per the standard)."""
    try:
        repo_root = Path(__file__).resolve().parents[2]  # src/resonite_mcp/http_server.py -> repo root
        git_path = shutil.which("git") or "git"
        result = _subprocess.run(
            [git_path, "-C", str(repo_root), "rev-parse", "--short", "HEAD"],
            capture_output=True,
            text=True,
            timeout=2,
        )
        return result.stdout.strip() or "unknown"
    except Exception:
        return "unknown"


_GIT_SHA = _git_sha()
_SHUTTING_DOWN = {"value": False}

configure_json_logging_if_enabled()
if os.getenv("RESONITE_MCP_LOG_DIR"):
    configure_file_logging()

init_metrics()
if metrics_enabled():
    start_metrics_server()

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Create FastAPI app
app = FastAPI(
    title="Resonite MCP Server",
    description="HTTP API for Resonite social VR platform control",
    version=__version__,
    docs_url="/docs",
    redoc_url="/redoc",
)

register_metrics_routes(app)

activity_log.info("server", "Server started")

# NOTE: RESONITE_TAURI env is retired; the allow_origin_regex below covers
# tauri://localhost unconditionally (fleet CORS standard: never gate the regex).

# Add CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://127.0.0.1:10978",
        "http://localhost:10978",
        "http://goliath:10978",
        "http://tauri.localhost",
        "https://tauri.localhost",
        "tauri://localhost",
    ],
    allow_origin_regex=r"https?://(tauri\.localhost|127\.0\.0\.1|localhost|goliath)(:\d+)?",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class RequestLog:
    """Counts what reaches the server, so the installer test can prove that the pages do.

    Keeps method, path and time of the last 200 requests in memory; no query strings or bodies.
    """

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        if scope["type"] == "http" and scope["path"] != "/api/v1/request-log":
            _requests["count"] += 1
            _requests["last"].append(
                {
                    "method": scope["method"],
                    "path": scope["path"],
                    "at": datetime.datetime.now(datetime.UTC).isoformat(timespec="seconds"),
                }
            )
        await self.app(scope, receive, send)


_requests: dict[str, Any] = {"count": 0, "last": deque(maxlen=200)}
app.add_middleware(RequestLog)


@app.get("/api/v1/request-log")
async def api_v1_request_log() -> dict[str, Any]:
    """Number of requests since the start and the last 200 of them."""
    return {"count": _requests["count"], "requests": list(_requests["last"])}


# Pydantic models for API requests
class OSCMessageRequest(BaseModel):
    host: str
    port: int
    address: str
    values: list[Any] = []


class OSCServerRequest(BaseModel):
    port: int
    address: str = "0.0.0.0"  # noqa: S104


class OSCServerStopRequest(BaseModel):
    port: int


class ResoniteSessionRequest(BaseModel):
    session_name: str = None
    world_path: str = None
    avatar_slot: int = None


class AvatarLoadRequest(BaseModel):
    avatar_path: str
    slot: int = None
    parameters: dict[str, Any] = None


class ParameterSetRequest(BaseModel):
    parameter: str
    value: Any
    avatar_slot: int | None = None


class AvatarLocomotionRequest(BaseModel):
    type: str


class ProtoFluxExecuteRequest(BaseModel):
    script_name: str
    parameters: dict[str, Any] = None


class InventoryListRequest(BaseModel):
    item_type: str = None
    search_query: str = None
    limit: int = 50
    offset: int = 0


class InventorySpawnRequest(BaseModel):
    item_id: str
    position: list[float] = None
    rotation: list[float] = None
    scale: list[float] = None


class InventoryUploadRequest(BaseModel):
    item_path: str
    item_name: str
    item_type: str
    description: str = None
    is_public: bool = False


class InventoryDeleteRequest(BaseModel):
    item_id: str
    confirm_deletion: bool = True


class InventoryShareRequest(BaseModel):
    item_id: str
    share_with: str
    permission_level: str = "read"


class PluginLoadRequest(BaseModel):
    plugin_name: str


class PluginUnloadRequest(BaseModel):
    plugin_name: str


class PluginReloadRequest(BaseModel):
    plugin_name: str


class WorldLabsImportRequest(BaseModel):
    splat_url: str
    mesh_url: str = ""
    world_name: str = "WorldLabs_World"
    target_slot: str = "root"


class BlenderImportRequest(BaseModel):
    object_name: str
    format: str = "glb"


class UnitySyncRequest(BaseModel):
    avatar_path: str
    unity_package: str | None = None


class ControlMoveRequest(BaseModel):
    x: float
    y: float


class ControlViewRequest(BaseModel):
    view_type: str  # "first-person", "third-person", "toggle"


class FleetLaunchRequest(BaseModel):
    """Request model for launching a fleet application."""

    repo_path: str = Field(..., description="Absolute path to the repository root")


class FleetLaunchResponse(BaseModel):
    """Response model for fleet launch operation."""

    success: bool
    message: str


class MCPToolRequest(BaseModel):
    tool: str
    params: dict[str, Any] = Field(default_factory=dict)


# API Routes
# (vends worker assumed a `router` object from the template repo's layout;
# this module registers directly on `app`, which register_apps_routes accepts.)
register_apps_routes(app)
register_worlds_routes(app)
register_essentials_routes(app)


@app.get("/api/v1/health")
@app.get("/api/health")
@app.get("/health")
async def health_check():
    """Health check endpoint (HEALTH_ENDPOINT_STANDARD-compliant, 2026-07-19).

    Required fields per mcp-central-docs/standards/HEALTH_ENDPOINT_STANDARD.md:
    status, server, version, git_sha, started_at, uptime_seconds,
    shutting_down, transport, port. Extra fields (capabilities,
    metrics_enabled, agent_lab_phase) kept as additions -- the standard
    says "at minimum", not "only these".
    """
    now = datetime.datetime.now(datetime.UTC)
    return {
        "status": "ok",
        "server": "resonite-mcp-sota",
        "version": __version__,
        "git_sha": _GIT_SHA,
        "started_at": _STARTED.isoformat(),
        "uptime_seconds": (now - _STARTED).total_seconds(),
        "shutting_down": _SHUTTING_DOWN["value"],
        "transport": "streamable-http",
        "port": int(os.environ.get("RESONITE_MCP_PORT", "10979")),
        "agent_lab_phase": 6,
        "metrics_enabled": metrics_enabled(),
        "capabilities": [
            "osc_communication",
            "avatar_control",
            "world_management",
            "protoflux_scripting",
            "session_management",
            "integrations",
            "fleet_orchestration",
            "agent_lab_tools",
            "marble_world_import",
            "voice_macros",
            "inventory_adapter",
        ],
    }


@app.on_event("shutdown")
async def _mark_shutting_down():
    """Flip the health endpoint's shutting_down flag (graceful-shutdown
    standard, 2026-07-13 rollout) -- best-effort, FastAPI's shutdown event
    fires before the process actually exits, giving health checks a
    window to see this."""
    _SHUTTING_DOWN["value"] = True


@app.post("/api/shutdown")
async def api_shutdown() -> dict[str, Any]:
    """Orderly self-termination for fleet launcher restarts.

    ## Return Format
    `{"success": True, "message": str}` — always 200 immediately; the process
    exits ~500 ms later so in-flight writes can flush.

    ## Examples
    `POST /api/shutdown` -> `{"success": True, "message": "shutting down"}`
    """
    import threading

    _SHUTTING_DOWN["value"] = True
    logger.info("api/shutdown requested — exiting in ~500 ms")
    threading.Timer(0.5, lambda: os._exit(0)).start()
    return {"success": True, "message": "resonite-mcp shutting down in ~500 ms"}


@app.get("/api/v1/diagnostics")
async def api_diagnostics() -> dict[str, Any]:
    """Full diagnostics for CUA-NSIS smoke testing: tool list, system info, errors.

    ## Return Format
    `{"success": True, "message": str, "data": {...}}` with tool_count, tools,
    versions, platform, and recent error tail.

    ## Examples
    `GET /api/v1/diagnostics` -> 200 with `data.tool_count >= 1`
    """
    import platform

    tools: list[str] = []
    try:
        from .server import server as _mcp_server

        tools = sorted(tool.name for tool in await _mcp_server.list_tools())
    except Exception:
        logger.exception("diagnostics: MCP tool listing failed")
    return {
        "success": True,
        "message": f"resonite-mcp diagnostics: {len(tools)} MCP tools",
        "data": {
            "server": "resonite-mcp",
            "version": __version__,
            "git_sha": _GIT_SHA,
            "uptime_seconds": (datetime.datetime.now(datetime.UTC) - _STARTED).total_seconds(),
            "python": platform.python_version(),
            "platform": platform.platform(),
            "tool_count": len(tools),
            "tools": tools,
        },
    }


@app.get("/api/v1/tools")
async def api_v1_tools() -> dict[str, Any]:
    """Every MCP tool with its description and arguments, for the Dev Tools page."""
    from .server import server as _mcp_server

    return {
        "tools": [
            {
                "name": tool.name,
                "description": tool.description or "",
                "parameters": (tool.parameters or {}).get("properties", {}),
            }
            for tool in sorted(await _mcp_server.list_tools(), key=lambda t: t.name)
        ]
    }


@app.post("/api/v1/tool")
async def api_v1_tool(body: MCPToolRequest) -> dict[str, Any]:
    """Bridge endpoint for webapp Agent Lab to invoke MCP tools over HTTP."""
    tool = body.tool
    params = dict(body.params or {})
    try:
        if tool == "resonite_fleet":
            from .tools.fleet_tools import resonite_fleet

            operation = params.pop("operation", None)
            if not operation:
                raise HTTPException(status_code=400, detail="operation required for resonite_fleet")
            result = await resonite_fleet(operation, **params)
            return {
                "success": bool(result.get("success")),
                "data": result,
                "error": result.get("error") or None,
            }
        if tool == "resonite_voice":
            from .tools.voice_tools import resonite_voice

            operation = params.pop("operation", None)
            if not operation:
                raise HTTPException(status_code=400, detail="operation required for resonite_voice")
            result = await resonite_voice(operation, **params)
            return {
                "success": bool(result.get("success")),
                "data": result,
                "error": result.get("error") or None,
            }
        if tool == "health_check":
            from .server import health_check as mcp_health_check

            result = await mcp_health_check()
            ok = result.get("status") == "success"
            return {"success": ok, "data": result, "error": None if ok else result.get("message")}
        raise HTTPException(status_code=404, detail=f"Unknown tool: {tool}")
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Tool %s failed", tool)
        return {"success": False, "error": str(exc), "data": None}


# Activity log endpoints - ported 2026-07-19 from web_sota/backend/server.py
# (which defined this same logic but was never actually launched - see
# docs/WEBAPP_UPDATE_PLAN.md). Logging.tsx's /api/logs* calls now hit real code.
@app.get("/api/logs")
async def get_logs(
    limit: int = 50,
    offset: int = 0,
    level: str | None = None,
    kind: str | None = None,
    search: str | None = None,
    sort: str = "desc",
    after_id: str | None = None,
):
    """Query the activity log."""
    return activity_log.query(
        limit=limit, offset=offset, level=level, kind=kind, search=search, sort=sort, after_id=after_id
    )


@app.get("/api/logs/stats")
async def logs_stats():
    """Get activity log statistics (counts by level/kind)."""
    return activity_log.stats()


@app.get("/api/logs/export")
async def logs_export(
    format: str = "json", level: str | None = None, kind: str | None = None, search: str | None = None
):
    """Export the activity log as JSON or CSV."""
    from fastapi.responses import Response

    content = activity_log.export(format=format, level=level, kind=kind, search=search)
    media = "text/csv" if format == "csv" else "application/json"
    return Response(
        content=content, media_type=media, headers={"Content-Disposition": f'attachment; filename="logs.{format}"'}
    )


@app.delete("/api/logs")
async def clear_logs():
    """Clear the activity log."""
    activity_log.clear()
    return {"success": True, "message": "Logs cleared."}


@app.post("/api/v1/fleet/launch", response_model=FleetLaunchResponse)
async def launch_app(request: FleetLaunchRequest) -> FleetLaunchResponse:
    """Launch another MCP app via its start.ps1 script."""
    path = Path(request.repo_path)
    if not path.exists():
        raise HTTPException(status_code=404, detail=f"Path {request.repo_path} does not exist")

    # Security check: Ensure path is within D:/Dev/repos
    try:
        allowed_base = Path("D:/Dev/repos").resolve()
        target_path = path.resolve()
        target_path.relative_to(allowed_base)
    except ValueError as exc:
        raise HTTPException(status_code=403, detail="Access denied: Path outside allowed directory") from exc

    start_script = path / "web_sota" / "start.ps1"
    if not start_script.exists():
        start_script = path / "web" / "start.ps1"
        if not start_script.exists():
            start_script = path / "start.ps1"
            if not start_script.exists():
                raise HTTPException(status_code=400, detail="No valid SOTA entry point found")

    try:
        powershell_path = shutil.which("powershell.exe") or "powershell.exe"
        subprocess.Popen(
            [powershell_path, "-ExecutionPolicy", "Bypass", "-File", str(start_script)],
            cwd=str(path),
            creationflags=subprocess.CREATE_NEW_CONSOLE,
        )
        return FleetLaunchResponse(success=True, message=f"Launched {path.name} successfully")
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to launch {path.name}: {e}")
        raise HTTPException(status_code=500, detail=str(e)) from e


@app.get("/")
async def root():
    """Root endpoint with server information."""
    return {
        "name": "Resonite MCP Server",
        "version": "2026.2.17",
        "description": "HTTP API for Resonite social VR platform control",
        "endpoints": {
            "docs": "/docs",
            "health": "/api/v1/health",
            "fleet": "/api/v1/fleet/*",
            "osc": "/api/osc/*",
            "resonite": "/api/resonite/*",
        },
    }


# OSC API endpoints
@app.get("/api/osc/status")
async def get_osc_status():
    """Get status of all running OSC servers."""
    try:
        from .tools.osc import get_osc_server_stats, osc_servers

        results = []
        for port in list(osc_servers.keys()):
            stats = await get_osc_server_stats(port)
            results.append(stats)

        return {"status": "success", "servers": results}
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"OSC status failed: {e}")
        raise HTTPException(status_code=500, detail=str(e)) from e


@app.post("/api/osc/send")
async def send_osc_message_route(request: OSCMessageRequest):
    """Send an OSC message."""
    try:
        from .http_functions import send_osc_http

        result = await send_osc_http(request.host, request.port, request.address, request.values)
        if result["status"] == "error":
            raise HTTPException(status_code=400, detail=result["message"])
        return result
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"OSC send failed: {e}")
        raise HTTPException(status_code=500, detail=str(e)) from e


@app.post("/api/osc/server/start")
async def start_osc_server_endpoint(request: OSCServerRequest):
    """Start an OSC server."""
    try:
        from .http_functions import start_osc_server_http

        result = await start_osc_server_http(request.port, request.address)
        if result["status"] == "error":
            raise HTTPException(status_code=400, detail=result["message"])
        return result
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"OSC server start failed: {e}")
        raise HTTPException(status_code=500, detail=str(e)) from e


@app.post("/api/osc/server/stop")
async def stop_osc_server_endpoint(request: OSCServerStopRequest):
    """Stop an OSC server."""
    try:
        from .http_functions import stop_osc_server_http

        result = await stop_osc_server_http(request.port)
        if result["status"] == "error":
            raise HTTPException(status_code=400, detail=result["message"])
        return result
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"OSC server stop failed: {e}")
        raise HTTPException(status_code=500, detail=str(e)) from e


@app.get("/api/osc/received")
async def get_received_messages_endpoint(
    port: int,
    address_pattern: str | None = None,
    max_age_seconds: float | None = None,
    limit: int = 100,
):
    """Get received OSC messages."""
    try:
        from .http_functions import get_received_messages_http

        result = await get_received_messages_http(port, address_pattern, max_age_seconds, limit)
        return result
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Get received messages failed: {e}")
        raise HTTPException(status_code=500, detail=str(e)) from e


@app.post("/api/osc/clear")
async def clear_osc_buffer_endpoint(port: int):
    """Clear the OSC message buffer for a specific port."""
    try:
        from .http_functions import clear_osc_message_buffer_http

        result = await clear_osc_message_buffer_http(port)
        return result
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Clear OSC buffer failed: {e}")
        raise HTTPException(status_code=500, detail=str(e)) from e


# Resonite-specific API endpoints
@app.post("/api/resonite/session/start")
async def start_resonite_session(request: ResoniteSessionRequest):
    """Start a new Resonite session."""
    try:
        from .http_functions import resonite_session_start_http

        result = await resonite_session_start_http(request.session_name, request.world_path, request.avatar_slot)
        if result["status"] == "error":
            raise HTTPException(status_code=400, detail=result["message"])
        return result
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Session start failed: {e}")
        raise HTTPException(status_code=500, detail=str(e)) from e


@app.get("/api/resonite/session/status")
async def get_session_status():
    """Get current session status."""
    try:
        from .http_functions import resonite_session_status_http

        result = await resonite_session_status_http()
        if result.get("status") == "error":
            raise HTTPException(status_code=400, detail=result.get("message", "Unknown error"))
        return result
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Session status failed: {e}")
        raise HTTPException(status_code=500, detail=str(e)) from e


@app.post("/api/resonite/avatar/load")
async def load_avatar(request: AvatarLoadRequest):
    """Load an avatar."""
    try:
        from .http_functions import resonite_avatar_load_http

        result = await resonite_avatar_load_http(request.avatar_path, request.slot, request.parameters)
        if result["status"] == "error":
            raise HTTPException(status_code=400, detail=result["message"])
        return result
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Avatar load failed: {e}")
        raise HTTPException(status_code=500, detail=str(e)) from e


@app.get("/api/resonite/avatar/info")
async def get_avatar_info():
    """Get current avatar info."""
    try:
        from .http_functions import resonite_avatar_info_http

        result = await resonite_avatar_info_http()
        return result
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Avatar info failed: {e}")
        raise HTTPException(status_code=500, detail=str(e)) from e


@app.post("/api/resonite/avatar/set_parameter")
async def set_parameter(request: ParameterSetRequest):
    """Set an avatar parameter."""
    try:
        from .http_functions import resonite_parameter_set_http

        result = await resonite_parameter_set_http(request.parameter, request.value, request.avatar_slot)
        if result["status"] == "error":
            raise HTTPException(status_code=400, detail=result["message"])
        return result
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Parameter set failed: {e}")
        raise HTTPException(status_code=500, detail=str(e)) from e


@app.post("/api/resonite/avatar/reset_pose")
async def reset_avatar_pose():
    """Reset avatar pose."""
    try:
        from .http_functions import resonite_avatar_reset_pose_http

        result = await resonite_avatar_reset_pose_http()
        return result
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Reset pose failed: {e}")
        raise HTTPException(status_code=500, detail=str(e)) from e


@app.post("/api/resonite/avatar/locomotion")
async def set_avatar_locomotion(request: AvatarLocomotionRequest):
    """Set avatar locomotion mode."""
    try:
        from .http_functions import resonite_avatar_locomotion_http

        result = await resonite_avatar_locomotion_http(request.type)
        return result
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Locomotion set failed: {e}")
        raise HTTPException(status_code=500, detail=str(e)) from e


@app.post("/api/resonite/avatar/kill_sequences")
async def kill_avatar_sequences():
    """Kill all avatar sequences."""
    try:
        from .http_functions import resonite_avatar_kill_sequences_http

        result = await resonite_avatar_kill_sequences_http()
        return result
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Kill sequences failed: {e}")
        raise HTTPException(status_code=500, detail=str(e)) from e


@app.post("/api/resonite/protoflux/execute")
async def execute_protoflux(request: ProtoFluxExecuteRequest):
    """Execute a ProtoFlux script."""
    try:
        from .http_functions import resonite_protoflux_execute_http

        result = await resonite_protoflux_execute_http(request.script_name, request.parameters)
        if result["status"] == "error":
            raise HTTPException(status_code=400, detail=result["message"])
        return result
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"ProtoFlux execution failed: {e}")
        raise HTTPException(status_code=500, detail=str(e)) from e


@app.post("/api/resonite/world/load")
async def load_world(world_path: str):
    """Load a world."""
    try:
        from .http_functions import resonite_world_load_http

        result = await resonite_world_load_http(world_path)
        if result["status"] == "error":
            raise HTTPException(status_code=400, detail=result["message"])
        return result
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"World load failed: {e}")
        raise HTTPException(status_code=500, detail=str(e)) from e


@app.post("/api/resonite/session/end")
async def end_session():
    """End the current session."""
    try:
        from .http_functions import resonite_session_end_http

        result = await resonite_session_end_http()
        if result["status"] == "error":
            raise HTTPException(status_code=400, detail=result["message"])
        return result
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Session end failed: {e}")
        raise HTTPException(status_code=500, detail=str(e)) from e


# Platform & Status Endpoints
@app.get("/api/platform")
async def get_platform_info():
    """Get Resonite platform information."""
    from .http_functions import resonite_platform_info_http

    return await resonite_platform_info_http()


@app.get("/api/sessions")
async def list_sessions(
    name: str | None = None,
    host_name: str | None = None,
    host_id: str | None = None,
    min_active_users: int = 0,
    include_empty_headless: bool = True,
):
    """List public Resonite sessions."""
    from .http_functions import resonite_sessions_list_http

    return await resonite_sessions_list_http(
        name=name,
        host_name=host_name,
        host_id=host_id,
        min_active_users=min_active_users,
        include_empty_headless=include_empty_headless,
    )


@app.get("/api/contacts")
async def get_contacts():
    """Get Resonite contacts list."""
    try:
        from .http_functions import resonite_contacts_list_http

        result = await resonite_contacts_list_http()
        if isinstance(result, dict) and result.get("status") == "error":
            # If not authenticated, return a 401 Unauthorized
            status_code = 401 if "Not authenticated" in result.get("detail", "") else 400
            raise HTTPException(status_code=status_code, detail=result.get("detail", "Error fetching contacts"))
        return result
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Contacts list failed: {e}")
        raise HTTPException(status_code=500, detail=str(e)) from e


@app.post("/api/resonite/start")
async def start_resonite():
    """Launch Resonite application."""
    from .http_functions import resonite_start_app_http

    return await resonite_start_app_http()


@app.get("/api/status")
async def get_system_status_api():
    """Get full system status."""
    from .http_functions import resonite_system_status_http

    return await resonite_system_status_http()


@app.get("/api/stats")
async def get_stats_api():
    """Dashboard KPIs, computed from real sources (see resonite_stats_http)."""
    from .http_functions import resonite_stats_http

    return await resonite_stats_http()


@app.get("/api/system")
async def get_system_api():
    """Live MCP tool manifest for the webapp Tools page and dashboard badge.

    Enumerates the tools actually registered on the FastMCP server object
    (same surface Claude Desktop sees over stdio) -- no static copy to rot.
    Shape matches what web_sota/src/pages/tools.tsx expects:
    {"tools": [{"name", "description", "parameters": {prop: {type, description}}}]}.
    """
    from .server import server as mcp_server

    tools = await mcp_server.list_tools()
    out = []
    for tool in sorted(tools, key=lambda t: t.name):
        schema = getattr(tool, "parameters", None) or {}
        props = schema.get("properties", {}) if isinstance(schema, dict) else {}
        out.append(
            {
                "name": tool.name,
                "description": tool.description or "",
                "parameters": props,
            }
        )
    return {"tools": out, "count": len(out)}


@app.get("/api/search")
async def search_guides_api(q: str = Query(..., min_length=1), limit: int = Query(5, ge=1, le=20)):
    """Semantic search over the bundled guides, for the webapp search page."""
    from . import http_functions

    try:
        results = await http_functions.guide_search(q, limit)
    except Exception as exc:
        logger.error(f"Guide search failed: {exc}")
        raise HTTPException(status_code=503, detail=f"Guide search unavailable: {exc}") from exc
    return {"results": results, "count": len(results)}


@app.get("/api/llm/providers")
async def llm_providers_api():
    """Installed local models per provider, for the settings and chat pages."""
    from . import llm

    return await llm.list_local_models()


class LLMChatMessage(BaseModel):
    role: str
    content: str


class LLMChatRequest(BaseModel):
    model: str = Field(min_length=1)
    messages: list[LLMChatMessage] = Field(min_length=1)


@app.post("/api/llm/chat")
async def llm_chat_api(request: LLMChatRequest):
    """Relay one chat turn of the Chat page to the local Ollama."""
    from . import llm

    try:
        return await llm.ollama_chat(request.model, [m.model_dump() for m in request.messages])
    except httpx.HTTPStatusError as exc:
        raise HTTPException(status_code=502, detail=f"Ollama answered HTTP {exc.response.status_code}") from exc
    except httpx.TimeoutException as exc:
        raise HTTPException(status_code=504, detail="Ollama took too long to answer") from exc
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=503, detail="Ollama is not reachable") from exc


@app.get("/api/llm-discovery")
async def discover_llms_api():
    """Detect local LLM providers (Ollama / LM Studio / LiteLLM)."""
    try:
        from .llm import detect_local_llms

        llms = await detect_local_llms()
        return {
            "llms": [
                {
                    "name": llm_info.name,
                    "provider": llm_info.provider,
                    "url": llm_info.url,
                    "model_id": llm_info.model_id,
                }
                for llm_info in llms
            ]
        }
    except Exception as exc:
        logger.warning(f"LLM discovery failed: {exc}")
        return {"llms": []}


# Integration API endpoints
@app.post("/api/resonite/integrations/worldlabs")
async def import_worldlabs(request: WorldLabsImportRequest):
    """Import a WorldLabs splat from URL into Resonite.

    Downloads the SPZ/GLB from the bridge proxy, then imports via
    ResoniteLink (if connected) or falls back to inventory upload.
    """
    from .tools.integrations import resonite_import_worldlabs_url

    if not request.splat_url:
        raise HTTPException(status_code=400, detail="splat_url is required")

    return await resonite_import_worldlabs_url(
        splat_url=request.splat_url,
        mesh_url=request.mesh_url,
        world_name=request.world_name,
        target_slot=request.target_slot,
    )


@app.post("/api/resonite/integrations/blender")
async def import_blender(request: BlenderImportRequest):
    """Import Blender object."""
    from .tools.integrations import resonite_import_blender

    return await resonite_import_blender(request.object_name, request.format)


@app.post("/api/resonite/integrations/unity")
async def sync_unity_avatar(request: UnitySyncRequest):
    """Sync Unity avatar."""
    from .tools.integrations import resonite_avatar_unity

    return await resonite_avatar_unity(request.avatar_path, request.unity_package)


# Inventory API endpoints
@app.get("/api/resonite/inventory/list")
async def list_inventory(
    item_type: str | None = None, search_query: str | None = None, limit: int = 50, offset: int = 0
):
    """List inventory items."""
    try:
        from .http_functions import resonite_inventory_list_http

        result = await resonite_inventory_list_http(item_type, search_query, limit, offset)
        if result["status"] == "error":
            raise HTTPException(status_code=400, detail=result["message"])
        return result
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Inventory list failed: {e}")
        raise HTTPException(status_code=500, detail=str(e)) from e


@app.get("/api/resonite/inventory/search")
async def search_inventory(query: str, item_type: str | None = None):
    """Search inventory items."""
    try:
        from .http_functions import resonite_inventory_search_http

        result = await resonite_inventory_search_http(query, item_type)
        if result["status"] == "error":
            raise HTTPException(status_code=400, detail=result["message"])
        return result
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Inventory search failed: {e}")
        raise HTTPException(status_code=500, detail=str(e)) from e


@app.post("/api/resonite/inventory/spawn")
async def spawn_inventory_item(request: InventorySpawnRequest):
    """Spawn an inventory item."""
    try:
        from .http_functions import resonite_inventory_spawn_http

        result = await resonite_inventory_spawn_http(request.item_id, request.position, request.rotation, request.scale)
        if result["status"] == "error":
            raise HTTPException(status_code=400, detail=result["message"])
        return result
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Inventory spawn failed: {e}")
        raise HTTPException(status_code=500, detail=str(e)) from e


@app.post("/api/resonite/inventory/upload")
async def upload_inventory_item(request: InventoryUploadRequest):
    """Upload an item to inventory."""
    try:
        from .http_functions import resonite_inventory_upload_http

        result = await resonite_inventory_upload_http(
            request.item_path,
            request.item_name,
            request.item_type,
            request.description,
            request.is_public,
        )
        if result["status"] == "error":
            raise HTTPException(status_code=400, detail=result["message"])
        return result
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Inventory upload failed: {e}")
        raise HTTPException(status_code=500, detail=str(e)) from e


@app.post("/api/resonite/inventory/upload-file")
async def upload_inventory_file(file: UploadFile = File(...)):
    """Refuse honestly: there is no working path from a browser upload to the Resonite inventory.

    The old version sent a temp path over OSC and deleted the file straight away, so not even a
    custom in-world receiver could have read it.
    """
    raise HTTPException(
        status_code=501,
        detail=(
            f"Upload of {file.filename or 'file'} is not implemented: Resonite has no inventory upload over OSC "
            "or ResoniteLink. Drag the file into the Resonite window, then save it to your inventory there."
        ),
    )


class WorldBuildRequest(BaseModel):
    name: str = "BuilderRoom"
    style: str = "loft"
    size: str = "hall"
    furniture: list[str] = []
    origin: dict[str, float] = {"x": 0.0, "y": 0.0, "z": 0.0}


@app.get("/api/world-builder/presets")
async def world_builder_presets():
    """Form metadata for the World Builder page (styles, sizes, furniture)."""
    from .world_builder import presets_payload

    return presets_payload()


@app.post("/api/world-builder/build")
async def world_builder_build(req: WorldBuildRequest):
    """Assemble a furnished room in the connected Resonite session.

    Every piece is a real slot + BoxMesh + MeshRenderer + PBS material
    (live-verified primitives); the response reports each piece's slot ID
    so a partial build is still inspectable and deletable.
    """
    from . import world_builder

    client = _get_rl_client()
    if not client.connected:
        raise HTTPException(
            status_code=503,
            detail="Not connected to ResoniteLink. Open Resonite, then connect from the ResoniteLink page.",
        )
    name = (req.name or "").strip()[:60] or "BuilderRoom"
    try:
        report = await world_builder.build_room(client, name, req.style, req.size, req.furniture, req.origin)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        logger.error(f"World build failed: {exc}")
        raise HTTPException(status_code=502, detail=f"Build failed: {exc}") from exc
    from .spawn_registry import record as record_spawn

    record_spawn(
        "room",
        name,
        slot_id=report.get("room_slot_id"),
        detail=f"{report.get('pieces_ok')}/{report.get('pieces_total')} pieces, {report.get('style')}",
    )
    return report


@app.get("/api/spawns")
async def list_spawns():
    """Slots this backend spawned via the webapp path (see spawn_registry).

    Newest first. Entries without a slot_id (none currently recorded that
    way) cannot be deleted through here.
    """
    from .spawn_registry import list_entries

    return {"spawns": list_entries()}


@app.delete("/api/spawns/{entry_id}")
async def delete_spawn(entry_id: str):
    """Destroy a spawned slot in-world and drop its registry entry."""
    from . import spawn_registry

    match = next(
        (e for e in spawn_registry.list_entries() if e.get("id") == entry_id),
        None,
    )
    if match is None:
        raise HTTPException(status_code=404, detail=f"Unknown spawn {entry_id!r}")
    if not match.get("slot_id"):
        raise HTTPException(
            status_code=400,
            detail="No world slot recorded for this entry — nothing to destroy.",
        )
    client = _get_rl_client()
    if not client.connected:
        raise HTTPException(
            status_code=503,
            detail="Not connected to ResoniteLink — the slot may still exist in-world.",
        )
    try:
        await client.destroy_slot(match["slot_id"])
    except Exception as exc:
        logger.error(f"Spawn delete failed: {exc}")
        raise HTTPException(status_code=502, detail=f"Destroy failed: {exc}") from exc
    spawn_registry.remove(entry_id)
    return {"status": "deleted", "id": entry_id, "slot_id": match["slot_id"]}


@app.delete("/api/resonite/inventory/delete")
async def delete_inventory_item(request: InventoryDeleteRequest):
    """Delete an inventory item."""
    try:
        from .http_functions import resonite_inventory_delete_http

        result = await resonite_inventory_delete_http(request.item_id, request.confirm_deletion)
        if result["status"] == "error":
            raise HTTPException(status_code=400, detail=result["message"])
        return result
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Inventory delete failed: {e}")
        raise HTTPException(status_code=500, detail=str(e)) from e


@app.post("/api/resonite/inventory/share")
async def share_inventory_item(request: InventoryShareRequest):
    """Share an inventory item."""
    try:
        from .http_functions import resonite_inventory_share_http

        result = await resonite_inventory_share_http(request.item_id, request.share_with, request.permission_level)
        if result["status"] == "error":
            raise HTTPException(status_code=400, detail=result["message"])
        return result
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Inventory share failed: {e}")
        raise HTTPException(status_code=500, detail=str(e)) from e


@app.get("/api/resonite/inventory/info/{item_id}")
async def get_inventory_item_info(item_id: str):
    """Get detailed information about an inventory item."""
    try:
        from .http_functions import resonite_inventory_info_http

        result = await resonite_inventory_info_http(item_id)
        if result["status"] == "error":
            raise HTTPException(status_code=400, detail=result["message"])
        return result
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Inventory info failed: {e}")
        raise HTTPException(status_code=500, detail=str(e)) from e


@app.get("/api/resonite/gallery")
async def get_resonite_gallery():
    """Retrieve gallery items (screenshots)."""
    try:
        from .http_functions import resonite_gallery_list_http

        result = await resonite_gallery_list_http()
        if result["status"] == "error":
            raise HTTPException(status_code=400, detail=result["message"])
        return result
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Gallery retrieval failed: {e}")
        raise HTTPException(status_code=500, detail=str(e)) from e


# Plugin management API endpoints
@app.get("/api/plugins/list")
async def list_plugins():
    """List all loaded plugins."""
    try:
        from .http_functions import plugin_list_http

        result = await plugin_list_http()
        if result["status"] == "error":
            raise HTTPException(status_code=400, detail=result["message"])
        return result
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Plugin list failed: {e}")
        raise HTTPException(status_code=500, detail=str(e)) from e


@app.get("/api/plugins/discover")
async def discover_plugins():
    """Discover available plugins."""
    try:
        from .http_functions import plugin_discover_http

        result = await plugin_discover_http()
        if result["status"] == "error":
            raise HTTPException(status_code=400, detail=result["message"])
        return result
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Plugin discover failed: {e}")
        raise HTTPException(status_code=500, detail=str(e)) from e


@app.post("/api/plugins/load")
async def load_plugin_endpoint(request: PluginLoadRequest):
    """Load a plugin."""
    try:
        from .http_functions import plugin_load_http

        result = await plugin_load_http(request.plugin_name)
        if result["status"] == "error":
            raise HTTPException(status_code=400, detail=result["message"])
        return result
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Plugin load failed: {e}")
        raise HTTPException(status_code=500, detail=str(e)) from e


@app.post("/plugins/unload")
async def unload_plugin_endpoint(request: PluginUnloadRequest):
    """Unload a plugin."""
    try:
        from .http_functions import plugin_unload_http

        result = await plugin_unload_http(request.plugin_name)
        if result["status"] == "error":
            raise HTTPException(status_code=400, detail=result["message"])
        return result
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Plugin unload failed: {e}")
        raise HTTPException(status_code=500, detail=str(e)) from e


@app.post("/plugins/reload")
async def reload_plugin_endpoint(request: PluginReloadRequest):
    """Reload a plugin."""
    try:
        from .http_functions import plugin_reload_http

        result = await plugin_reload_http(request.plugin_name)
        if result["status"] == "error":
            raise HTTPException(status_code=400, detail=result["message"])
        return result
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Plugin reload failed: {e}")
        raise HTTPException(status_code=500, detail=str(e)) from e


@app.get("/plugins/info")
async def get_plugin_info(plugin_name: str | None = None):
    """Get plugin information."""
    try:
        from .http_functions import plugin_info_http

        result = await plugin_info_http(plugin_name)
        if result["status"] == "error":
            raise HTTPException(status_code=400, detail=result["message"])
        return result
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Plugin info failed: {e}")
        raise HTTPException(status_code=500, detail=str(e)) from e


# ---------------------------------------------------------------------------
# ResoniteLink API  (WebSocket bridge - protocol 0.13.1, confirmed live
# 2026-07-18/19 against a real session; "v0.8.x" was the pre-rewrite
# fictional API version, no longer accurate - see docs/RESONITELINK_GUIDE.md)
#
# All endpoints share a single persistent ResoniteLinkClient instance.
# The client connects lazily on first use and reconnects on demand.
#
# TODO: When Resonite publishes an official local REST/HTTP API, add a
#       parallel implementation in resonite_link.py and toggle USE_REST_API=True.
# ---------------------------------------------------------------------------

# Pydantic models for ResoniteLink endpoints


class RLConnectRequest(BaseModel):
    host: str = "localhost"
    port: int = 4242


class RLWriteRequest(BaseModel):
    ref_id: str  # component ID
    member: str | None = None  # member name (Resonite inspector name) - required
    value: Any
    value_type: str | None = None  # optional protocol type ("float3", "colorX", ...)


class RLAddSlotRequest(BaseModel):
    parent_id: str
    name: str = "Slot"


class RLAddComponentRequest(BaseModel):
    slot_id: str
    component_type: str


class RLDestroyRequest(BaseModel):
    slot_id: str
    preserve_assets: bool = False


class RLBatchRequest(BaseModel):
    operations: list[dict[str, Any]]


class RLReflectRequest(BaseModel):
    component_type: str | None = None


# Module-level state for the ResoniteLink client singleton
class _SharedLinkState:
    """The one ResoniteLink client of this process, shared with the MCP tools (server.py owns it)."""

    @staticmethod
    def _owner() -> Any:
        # `from . import server` would yield the FastMCP instance, not the module.
        return importlib.import_module("resonite_mcp.server")

    def get(self, _key: str = "client") -> Any:
        return self._owner().resonite_link_client

    def __getitem__(self, _key: str) -> Any:
        return self.get()

    def __setitem__(self, _key: str, client: Any) -> None:
        self._owner().resonite_link_client = client


_rl_state = _SharedLinkState()


# Singleton client accessor
def _get_rl_client():
    """Return (or lazily create) the module-level ResoniteLink client."""
    from .resonite_link import ResoniteLinkClient

    if _rl_state["client"] is None:
        _rl_state["client"] = ResoniteLinkClient()
    return _rl_state["client"]


# --- Connection ---


@app.post("/rl/connect")
async def rl_connect(req: RLConnectRequest):
    """Connect to ResoniteLink WebSocket in Resonite. Prefer calling
    /rl/discover first and passing its result - port 4242 is only a
    fallback default, not a guarantee (sessions announce their real
    port via UDP broadcast, discovered dynamically)."""
    from .resonite_link import ResoniteLinkClient

    previous = _rl_state.get("client")
    if previous is not None:
        try:
            await previous.disconnect()
        except Exception:
            logger.debug("previous ResoniteLink disconnect failed", exc_info=True)
    client = ResoniteLinkClient(host=req.host, port=req.port)
    _rl_state["client"] = client
    ok = await client.connect()
    if not ok:
        raise HTTPException(status_code=503, detail=f"Could not connect to ResoniteLink at {req.host}:{req.port}")
    return {
        "status": "connected",
        "uri": client.uri,
        "session_info": client.session_info,
    }


@app.post("/rl/disconnect")
async def rl_disconnect():
    """Disconnect from ResoniteLink."""
    client = _get_rl_client()
    await client.disconnect()
    return {"status": "disconnected"}


@app.get("/rl/status")
async def rl_status(autoconnect: bool = False, discovery_timeout: float = 12.0):
    """Get ResoniteLink connection status and session info.

    With autoconnect=true (used by the dashboard on load), a disconnected
    client first retries its last-known endpoint (fast TCP refusal on a stale
    port) and then falls back to UDP discovery (protocol 0.12.0+, broadcast
    every ~10s) + connect to the first announced session. This makes the
    random per-session link port a non-issue: the dashboard finds Resonite
    by itself instead of anyone typing a port. Callers that manage the
    connection manually (ResoniteLink page, which polls every 5s) must NOT
    pass autoconnect -- a 12s discovery on every poll would self-DDoS.
    """
    client = _get_rl_client()
    autoconnected = False
    if autoconnect and not client.connected:
        if await client.connect():
            autoconnected = True
        else:
            try:
                from .resonite_link import ResoniteLinkClient, discover_sessions

                sessions = await discover_sessions(timeout=discovery_timeout)
                if sessions:
                    first = sessions[0]
                    host = first.get("host") or "localhost"
                    if host == "0.0.0.0":  # noqa: S104 -- string compare, not a bind
                        host = "localhost"
                    port = int(first["linkPort"])
                    # Try the announced endpoint, then localhost with the same
                    # port: a loopback-bound link server is announced with the
                    # sender's LAN/virtual-adapter address but only answers on
                    # localhost (observed: 172.23.160.1:51447 announced,
                    # rejected; localhost:51447 live).
                    candidates = [host]
                    if host not in ("localhost", "127.0.0.1", "::1"):
                        candidates.append("localhost")
                    for candidate_host in candidates:
                        candidate = ResoniteLinkClient(host=candidate_host, port=port)
                        if await candidate.connect():
                            _rl_state["client"] = candidate
                            client = candidate
                            autoconnected = True
                            break
            except Exception as exc:
                logger.warning("rl autoconnect failed: %s", exc)
    return {
        "connected": client.connected,
        "uri": client.uri,
        "host": getattr(client, "host", None),
        "port": getattr(client, "port", None),
        "session_info": client.session_info,
        "autoconnected": autoconnected,
    }


# --- Data Model ---


@app.get("/rl/discover")
async def rl_discover(timeout_seconds: float = 12.0):
    """Discover ResoniteLink sessions on the LAN (UDP 12512, protocol 0.12.0+)."""
    from .resonite_link import discover_sessions

    try:
        sessions = await discover_sessions(timeout=timeout_seconds)
        return {"sessions": sessions, "count": len(sessions)}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.get("/rl/field/{ref_id}")
async def rl_read_field(ref_id: str):
    """Read a component's data (type + members) by component ID."""
    client = _get_rl_client()
    try:
        value = await client.get_component(ref_id)
        return {"ref_id": ref_id, "value": value}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/rl/field")
async def rl_write_field(req: RLWriteRequest):
    """Write one member on a component (updateComponent). Requires 'member'."""
    if not req.member:
        raise HTTPException(
            status_code=422,
            detail="'member' is required: ResoniteLink writes component members, not bare field refs.",
        )
    client = _get_rl_client()
    try:
        resp = await client.set_component_value(req.ref_id, req.member, req.value, req.value_type)
        return {"status": "ok", "response": resp}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/rl/node/{ref_id}")
async def rl_get_node(ref_id: str):
    """Get slot or component info by ref ID."""
    client = _get_rl_client()
    try:
        return await client.get_node(ref_id)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/rl/children/{slot_id}")
async def rl_get_children(slot_id: str):
    """List direct children of a slot."""
    client = _get_rl_client()
    try:
        children = await client.get_children(slot_id)
        return {"slot_id": slot_id, "children": children}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/rl/slot")
async def rl_add_slot(req: RLAddSlotRequest):
    """Add a named child slot under a parent slot."""
    client = _get_rl_client()
    try:
        new_id = await client.add_slot(req.parent_id, req.name)
        return {"status": "ok", "ref_id": new_id, "name": req.name}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/rl/component")
async def rl_add_component(req: RLAddComponentRequest):
    """Add a component to a slot. component_type is the fully-qualified C# type name."""
    client = _get_rl_client()
    try:
        new_id = await client.add_component(req.slot_id, req.component_type)
        return {"status": "ok", "ref_id": new_id, "component_type": req.component_type}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


class RLUpdateSlotRequest(BaseModel):
    """Partial slot update - include only the fields you want to change.
    Real, working (client.update_slot()) - unlike /rl/world/write-field,
    which the protocol has no equivalent for."""

    name: str | None = None
    position: dict[str, float] | None = None
    rotation: dict[str, float] | None = None
    scale: dict[str, float] | None = None


@app.patch("/rl/slot/{slot_id}")
async def rl_update_slot(slot_id: str, req: RLUpdateSlotRequest):
    """Update a slot's name/position/rotation/scale. Only send fields you want changed."""
    from .resonite_link import rl_value

    client = _get_rl_client()
    data: dict[str, Any] = {"id": slot_id}
    if req.name is not None:
        data["name"] = rl_value("string", req.name)
    if req.position is not None:
        data["position"] = rl_value("float3", req.position)
    if req.rotation is not None:
        data["rotation"] = rl_value("floatQ", req.rotation)
    if req.scale is not None:
        data["scale"] = rl_value("float3", req.scale)
    try:
        resp = await client.update_slot(data)
        return {"status": "ok", "response": resp}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.delete("/rl/slot/{slot_id}")
async def rl_destroy_slot(slot_id: str, preserve_assets: bool = False):
    """Destroy a slot and all its children."""
    client = _get_rl_client()
    try:
        resp = await client.destroy_slot(slot_id, preserve_assets)
        return {"status": "ok", "response": resp}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/rl/batch")
async def rl_batch(req: RLBatchRequest):
    """Execute multiple ResoniteLink operations atomically (dataModelOperationBatch, protocol 0.13.1)."""
    client = _get_rl_client()
    try:
        results = await client.batch(req.operations)
        return {"status": "ok", "results": results}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/rl/reflect")
async def rl_reflect(req: RLReflectRequest):
    """
    Reflection API (protocol 0.13.1).
    Without component_type: list all supported component types.
    With component_type: list all fields/members for that type.
    """
    client = _get_rl_client()
    try:
        return await client.reflect(req.component_type)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


# ---------------------------------------------------------------------------
# Resonite Cloud API proxy  (unauthenticated public endpoints)
# ---------------------------------------------------------------------------

RESONITE_API_BASE = "https://api.resonite.com"


@app.get("/api/resonite/cloud-sessions")
async def list_cloud_sessions(
    name: str = Query("", description="Filter by session name"),
    host: str = Query("", description="Filter by host username"),
    min_active_users: int = Query(0, alias="minActiveUsers"),
    include_empty_headless: bool = Query(True, alias="includeEmptyHeadless"),
):
    """
    Proxy to api.resonite.com/sessions - returns public world sessions.
    No authentication required.
    """
    params: dict[str, Any] = {"minActiveUsers": min_active_users}
    if name:
        params["name"] = name
    if host:
        params["hostName"] = host
    if not include_empty_headless:
        params["includeEmptyHeadless"] = False
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.get(f"{RESONITE_API_BASE}/sessions", params=params)
            resp.raise_for_status()
            return resp.json()
    except httpx.HTTPStatusError as exc:
        raise HTTPException(status_code=exc.response.status_code, detail=f"Resonite API error: {exc}") from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Could not reach Resonite API: {exc}") from exc


@app.get("/api/resonite/cloud-sessions/{session_id}")
async def get_cloud_session(session_id: str):
    """Get full metadata for a specific public session."""
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.get(f"{RESONITE_API_BASE}/sessions/{session_id}")
            resp.raise_for_status()
            return resp.json()
    except httpx.HTTPStatusError as exc:
        raise HTTPException(status_code=exc.response.status_code, detail=f"Resonite API error: {exc}") from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Could not reach Resonite API: {exc}") from exc


# ---------------------------------------------------------------------------
# World Inspector shortcuts  (thin wrappers around existing /rl/* routes)
# ---------------------------------------------------------------------------


@app.get("/rl/world/root")
async def world_root():
    """Get the Root slot of the currently connected Resonite world."""
    client = _get_rl_client()
    if not client.connected:
        raise HTTPException(status_code=503, detail="Not connected to ResoniteLink")
    try:
        return await client.get_node("Root")
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/rl/world/children/{slot_id}")
async def world_children(slot_id: str):
    """List direct children of any slot (use 'Root' for top level).

    Children are flattened to {refId, name, active, position, rotation,
    scale} -- the shape the World tree expects. Raw protocol envelopes
    (name: {"value": ...}) are unwrapped here, not in the frontend.
    """
    from .resonite_link import summarize_slot

    client = _get_rl_client()
    if not client.connected:
        raise HTTPException(status_code=503, detail="Not connected to ResoniteLink")
    try:
        children = await client.get_children(slot_id)
        return {
            "slot_id": slot_id,
            "children": [summarize_slot(c) for c in children],
        }
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/rl/world/node/{ref_id}")
async def world_node(ref_id: str):
    """Get one slot for the World inspector.

    Flattened to {refId, name, active, position, rotation, scale,
    components: [{refId, componentType}]} -- the SlotNode shape the
    inspector edits against.
    """
    from .resonite_link import summarize_node

    client = _get_rl_client()
    if not client.connected:
        raise HTTPException(status_code=503, detail="Not connected to ResoniteLink")
    try:
        return summarize_node(await client.get_node(ref_id))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


# ---------------------------------------------------------------------------
# VRM Avatar Injection
#
# Canonical VRM directory: ~/.avatarmcp/models/
# This is the same directory used by avatar-mcp's VRMManager.
# Other tools (vrchat-mcp, blender-mcp) should also use this location.
# ---------------------------------------------------------------------------

VRM_DIR = Path.home() / ".avatarmcp" / "models"

# Canonical asset root - shared across all MCP servers that deal with 3D content.
# Subdirectories map to categories: props/, furniture/, architecture/, avatars/
# avatars/ symlinks/mirrors ~/.avatarmcp/models/ for convenience.
ASSET_ROOT = Path.home() / "Documents" / "ResoniteAssets"


ASSET_CATEGORIES = {
    "avatars": VRM_DIR,  # ~/.avatarmcp/models/
    "props": ASSET_ROOT / "props",
    "furniture": ASSET_ROOT / "furniture",
    "architecture": ASSET_ROOT / "architecture",
    "misc": ASSET_ROOT / "misc",
    "splats": Path(os.environ.get("RESONITE_SPLATS_DIR") or ASSET_ROOT / "splats"),
}


class RLWorldWriteFieldRequest(BaseModel):
    ref_id: str
    value: Any
    value_type: str | None = None


@app.post("/rl/world/write-field")
async def world_write_field(req: RLWorldWriteFieldRequest):
    """Update a specific field/property in Resonite."""
    client = _get_rl_client()
    try:
        resp = await client.write_field(req.ref_id, req.value, req.value_type)
        return {"status": "ok", "response": resp}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


async def _spawn_and_record(path: Path, name: str, target_slot: str, position: dict[str, float], **options: Any):
    """Spawn a model or splat file and note it for the Spawned page. Errors become HTTP answers."""
    from .model_import import ImportFileError, spawn_file
    from .spawn_registry import record as record_spawn

    client = _get_rl_client()
    if not client.connected:
        raise HTTPException(
            status_code=503,
            detail="Not connected to ResoniteLink. Call GET /rl/status?autoconnect=true first.",
        )
    parent = None if target_slot == "Root" else target_slot
    try:
        result = await spawn_file(client, path, position, name, parent_id=parent, **options)
    except ImportFileError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Spawn failed: {exc}") from exc
    record_spawn(result["kind"], name, slot_id=result["slot_id"], detail=path.name)
    return {"status": "spawned", "slot": name, **result}


@app.post("/rl/world/inject-file")
async def inject_file(
    file: UploadFile = File(...),
    target_slot: str = Form("Root"),
    pos_x: float = Form(0.0),
    pos_y: float = Form(0.0),
    pos_z: float = Form(0.0),
    scale: float = Form(1.0),
    dance: bool = Form(False),
):
    """Spawn a model or splat file sent by the browser. See spawn-model for what comes in.

    A .gltf arrives without the files beside it: use .glb, or spawn it from the library.
    """
    filename = Path(file.filename or "file").name  # the browser's name must not lead out of the folder
    with tempfile.TemporaryDirectory(prefix="resonite-mcp-") as folder:
        path = Path(folder) / filename
        with path.open("wb") as buffer:
            await asyncio.to_thread(shutil.copyfileobj, file.file, buffer)
        position = {"x": pos_x, "y": pos_y, "z": pos_z}
        return await _spawn_and_record(path, path.stem, target_slot, position, scale=scale, dance=dance)


class SpawnModelRequest(BaseModel):
    file_path: str  # absolute path to .glb/.vrm/.gltf/.ply/.spz on this host (same machine as Resonite)
    slot_name: str = ""
    target_slot: str = "Root"
    pos_x: float = 0.0
    pos_y: float = 0.0
    pos_z: float = 0.0
    scale: float = 1.0
    dance: bool = False


@app.post("/rl/world/spawn-model")
async def spawn_model_route(req: SpawnModelRequest):
    """Spawn a model or Gaussian splat file in the connected world.

    Models bring their own materials, pictures and skeleton; `dance` makes a
    human figure loop a dance. Same path as the depot spawner
    (model_import.spawn_file). Requires a connected client: call
    GET /rl/status?autoconnect=true first.
    """
    path = Path(req.file_path)
    if not path.is_file():
        raise HTTPException(status_code=404, detail=f"File not found: {req.file_path}")
    position = {"x": req.pos_x, "y": req.pos_y, "z": req.pos_z}
    return await _spawn_and_record(
        path, req.slot_name or path.stem, req.target_slot, position, scale=req.scale, dance=req.dance
    )


@app.get("/rl/world/asset-files")
async def list_asset_files(category: str = "avatars"):
    """
    Scan the canonical asset directory for a given category.

    Categories:
      avatars      → ~/.avatarmcp/models/           (VRM only)
      props        → ~/Documents/ResoniteAssets/props/
      furniture    → ~/Documents/ResoniteAssets/furniture/
      architecture → ~/Documents/ResoniteAssets/architecture/
      misc         → ~/Documents/ResoniteAssets/misc/
      splats       → ~/Documents/ResoniteAssets/splats/, or RESONITE_SPLATS_DIR

    Returns only files that spawn-model can spawn: .glb .gltf .vrm .ply .spz
    """
    if category not in ASSET_CATEGORIES:
        raise HTTPException(
            status_code=400,
            detail=f"Unknown category '{category}'. Valid: {list(ASSET_CATEGORIES)}",
        )
    from .model_import import MODEL_EXTENSIONS, SPLAT_EXTENSIONS

    scan_dir = ASSET_CATEGORIES[category]
    scan_dir.mkdir(parents=True, exist_ok=True)

    files = []
    for f in sorted(scan_dir.rglob("*")):
        if f.suffix.lower() in MODEL_EXTENSIONS | SPLAT_EXTENSIONS and f.is_file():
            try:
                rel = str(f.relative_to(scan_dir))
            except ValueError:
                rel = f.name
            files.append(
                {
                    "name": f.stem,
                    "filename": f.name,
                    "path": str(f),
                    "extension": f.suffix.lower().lstrip("."),
                    "size_bytes": f.stat().st_size,
                    "relative": rel,
                    "category": category,
                }
            )

    return {
        "category": category,
        "scan_dir": str(scan_dir),
        "files": files,
        "all_categories": list(ASSET_CATEGORIES.keys()),
    }


@app.get("/rl/world/vrm-files")
async def list_vrm_files():
    """
    Scan ~/.avatarmcp/models/ for .vrm files.
    Returns list of {name, path, size_bytes} objects.
    Canonical VRM dir shared across avatar-mcp, resonite-mcp, vrchat-mcp.
    """
    VRM_DIR.mkdir(parents=True, exist_ok=True)
    vrm_files = []
    for f in sorted(VRM_DIR.rglob("*.vrm")):
        vrm_files.append(
            {
                "name": f.stem,
                "filename": f.name,
                "path": str(f),
                "size_bytes": f.stat().st_size,
                "relative": str(f.relative_to(VRM_DIR)),
            }
        )
    return {"vrm_dir": str(VRM_DIR), "files": vrm_files}


# ---------------------------------------------------------------------------
# Control & Mapping (Phase 8)
# ---------------------------------------------------------------------------


@app.post("/api/control/move")
async def control_move(req: ControlMoveRequest):
    """
    Control avatar movement.
    Sends OSC messages to Resonite (typically localhost:9000).
    Requires 'MoveX' and 'MoveY' parameters to be set up in the avatar via ProtoFlux or Avatar Rig.
    """
    try:
        from .tools.avatar import resonite_parameter_set

        # Set MoveX (X-axis joystick)
        await resonite_parameter_set("MoveX", req.x)
        # Set MoveY (Y-axis joystick)
        result = await resonite_parameter_set("MoveY", req.y)

        return {**result, "x": req.x, "y": req.y}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/control/view")
async def control_view(req: ControlViewRequest):
    """
    Toggle first/third person view.
    Requires 'ThirdPerson' parameter in the avatar.
    """
    try:
        from .tools.avatar import resonite_parameter_set

        # Toggle or set specific view
        # If 'toggle', we might need to read the current state first,
        # but for now we'll assume the frontend tracks it or we just set specific values.
        val = 1.0 if req.view_type == "third-person" else 0.0
        result = await resonite_parameter_set("ThirdPerson", val)

        return {**result, "view_type": req.view_type}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/world/map-data")
async def world_map_data():
    """
    Get spatial data for 2D map visualization.
    Scans the world for active users and important slots.
    """
    client = _get_rl_client()
    if not client.connected:
        return {"status": "ok", "nodes": [], "connected": False}

    try:
        # Root children flattened to map nodes (envelopes unwrapped, the
        # Users container replaced by its per-user avatar slots).
        from .resonite_link import build_map_nodes

        children = await client.get_children("Root")
        nodes = build_map_nodes(children)
        return {"status": "ok", "nodes": nodes, "connected": True}
    except Exception as exc:
        logger.error(f"Map data fetch failed: {exc}")
        return {
            "status": "error",
            "nodes": [],
            "connected": client.connected,
            "message": f"Could not fetch map data: {exc}",
        }


# ---------------------------------------------------------------------------
# WorldLabs import OSC receiver
# ---------------------------------------------------------------------------

_worldlabs_osc_server: Any = None


@app.post("/api/resonite/worldlabs/listen")
async def start_worldlabs_listener() -> dict:
    """Start an OSC server that listens for /worldlabs/import messages.

    An incoming message downloads the splat and announces it over OSC. It cannot import the file
    into the world: ResoniteLink has no file import.
    """
    global _worldlabs_osc_server
    if _worldlabs_osc_server:
        return {"status": "ok", "port": 9001, "address": "/worldlabs/import"}
    try:
        from pythonosc import dispatcher as osc_dispatcher
        from pythonosc import osc_server

        from .tools.integrations import resonite_import_worldlabs_url

        dispatcher = osc_dispatcher.Dispatcher()

        # Runs on the OSC server's own thread, so it drives its own event loop.
        def handle_import(address: str, *values: Any):
            splat_url = str(values[0]) if len(values) > 0 else ""
            mesh_url = str(values[1]) if len(values) > 1 else ""
            world_name = str(values[2]) if len(values) > 2 else "Imported"
            logger.info(f"OSC /worldlabs/import: {world_name}")
            try:
                asyncio.run(resonite_import_worldlabs_url(splat_url, mesh_url, world_name))
            except Exception as e:
                logger.error(f"Auto-import failed: {e}")

        dispatcher.map("/worldlabs/import", handle_import)

        server = osc_server.ThreadingOSCUDPServer(("127.0.0.1", 9001), dispatcher)
        import threading

        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        _worldlabs_osc_server = server
        return {"status": "ok", "port": 9001, "address": "/worldlabs/import"}
    except ImportError:
        return {"status": "error", "detail": "python-osc not installed. Run: pip install python-osc"}
    except Exception as e:
        return {"status": "error", "detail": str(e)}


@app.post("/api/resonite/worldlabs/stop")
async def stop_worldlabs_listener() -> dict:
    """Stop the WorldLabs import OSC receiver."""
    global _worldlabs_osc_server
    if _worldlabs_osc_server:
        _worldlabs_osc_server.shutdown()
        _worldlabs_osc_server.server_close()
        _worldlabs_osc_server = None
    return {"status": "ok"}


# ---------------------------------------------------------------------------
# Resonite platform detection (Steam vs Standalone)
# ---------------------------------------------------------------------------


@app.get("/api/resonite/platform")
async def detect_resonite_platform() -> dict:
    """Detect Resonite installation and running status.

    Checks for both Steam and standalone (store) versions.
    """
    import os
    import platform as pf

    result = {
        "running": False,
        "installations": [],
    }

    steam_paths = []
    standalone_paths = []

    if pf.system() == "Windows":
        # Steam
        steam_base = os.path.expandvars(r"%PROGRAMFILES(X86)%\Steam\steamapps\common")
        steam_paths = [
            os.path.join(steam_base, "Resonite", "Resonite.exe"),
            os.path.join(steam_base, "Resonite", "Resonite_x86.exe"),
        ]
        # Standalone (Store)
        appdata = os.path.expandvars(r"%LOCALAPPDATA%\Programs\Resonite")
        standalone_paths = [
            os.path.join(appdata, "Resonite.exe"),
        ]

    for path in steam_paths + standalone_paths:
        exists = os.path.isfile(path)
        source = "steam" if path in steam_paths else "standalone"
        result["installations"].append(
            {
                "path": path,
                "exists": exists,
                "source": source,
                "running": False,
            }
        )

    # Check if Resonite is currently running
    try:
        import psutil

        for proc in psutil.process_iter(["name", "exe"]):
            name = (proc.info.get("name") or "").lower()
            if "resonite" in name:
                result["running"] = True
                for inst in result["installations"]:
                    exe = (proc.info.get("exe") or "").lower()
                    if inst["path"].lower() == exe:
                        inst["running"] = True
                        inst["pid"] = proc.info.get("pid")
    except ImportError:
        pass

    return result


# ---------------------------------------------------------------------------
# ProtoFlux graph template for Resonite-side OSC receiver
# ---------------------------------------------------------------------------


@app.get("/api/resonite/worldlabs/protoflux")
async def get_protoflux_graph() -> dict:
    """Return a JSON representation of a ProtoFlux graph that listens for
    /worldlabs/import OSC messages and imports splats into Resonite.

    This can be loaded into Resonite via the ProtoFlux editor to set up
    the automated import pipeline.
    """
    return {
        "graph": {
            "name": "WorldLabs Import Receiver",
            "description": (
                "Listens for OSC messages at /worldlabs/import and imports "
                "Gaussian splats into the Resonite world. Compatible with "
                "worldlabs-mcp's Resonite export feature."
            ),
            "nodes": [
                {
                    "id": "osc-input",
                    "type": "OSCDataInput",
                    "params": {
                        "address": "/worldlabs/import",
                        "port": 9000,
                        "type_hint": "string",
                    },
                },
                {
                    "id": "string-split",
                    "type": "StringSplit",
                    "params": {"delimiter": ","},
                    "inputs": {"input": {"node": "osc-input", "output": "value"}},
                },
                {
                    "id": "http-get",
                    "type": "HttpGet",
                    "inputs": {
                        "url": {"node": "string-split", "output": "output[0]"},
                    },
                },
                {
                    "id": "import-splat",
                    "type": "ImportSplat",
                    "inputs": {
                        "data": {"node": "http-get", "output": "response"},
                        "slot": {"value": "root"},
                    },
                },
            ],
        },
        "notes": (
            "This ProtoFlux graph listens on port 9000 for OSC messages at "
            "/worldlabs/import. The message should contain 3 strings: "
            "splat_url, mesh_url, world_name. The graph fetches the splat "
            "via HTTP GET and imports it into the root slot.\n\n"
            "To set up:\n"
            "1. Open Resonite\n"
            "2. Open the ProtoFlux editor\n"
            "3. Create a new graph\n"
            "4. Add an OSCDataInput node (address: /worldlabs/import, port: 9000)\n"
            "5. Connect it to a StringSplit node (delimiter: comma)\n"
            "6. Connect output[0] to an HttpGet node\n"
            "7. Connect the response to an ImportSplat node\n"
            "8. Save the graph as a reusable asset"
        ),
    }


# ---------------------------------------------------------------------------
# vBot OSC receiver (teleoperator vBoomy / vMechazilla loop)
# ---------------------------------------------------------------------------


@app.get("/api/resonite/vbot/types")
async def list_vbot_types_route() -> dict:
    """Catalog of creative virtual robot types sharing the fleet OSC contract."""
    from .utils.vbot_osc_receiver import list_vbot_types

    return list_vbot_types()


@app.get("/api/resonite/vbot/receiver")
async def get_vbot_receiver_spec(
    robot_id: str = Query(default="vbot_yahboom_01"),
    robot_type: str = Query(default="yahboom"),
    osc_port: int = Query(default=9000, ge=1, le=65535),
) -> dict:
    """ProtoFlux receiver build spec for in-world vBot OSC (robotics-mcp → Resonite)."""
    from .utils.vbot_osc_receiver import get_vbot_receiver_spec

    return get_vbot_receiver_spec(robot_id=robot_id, robot_type=robot_type, osc_port=osc_port)


@app.post("/api/resonite/vbot/test")
async def test_vbot_receiver(
    robot_id: str = Query(default="vbot_yahboom_01"),
    robot_type: str = Query(default="yahboom"),
    host: str = Query(default="127.0.0.1"),
    osc_port: int = Query(default=9000, ge=1, le=65535),
) -> dict:
    """Fire spawn + move + head + stop OSC sequence (Resonite must be listening)."""
    from .http_functions import send_osc_http
    from .utils.vbot_osc_receiver import get_vbot_receiver_spec

    spec = get_vbot_receiver_spec(robot_id=robot_id, robot_type=robot_type, osc_port=osc_port)
    results: list[dict] = []
    for step in spec["test_sequence"]:
        osc_result = await send_osc_http(host, osc_port, step["address"], step["values"])
        results.append({"address": step["address"], "values": step["values"], **osc_result})

    return {
        "status": "success",
        "robot_id": robot_id,
        "robot_type": robot_type,
        "host": host,
        "osc_port": osc_port,
        "steps": results,
        "message": "OSC test sequence sent - verify motion in Resonite if receiver graph is wired.",
    }
