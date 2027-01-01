#!/usr/bin/env python3
"""Resonite MCP Server - FastMCP 3.1+ implementation for Resonite social VR platform.

This server provides natural language control over Resonite through OSC protocol,
enabling avatar control, world management, ProtoFlux scripting, and social interactions.
"""

import asyncio
import logging
import os
import shutil
import subprocess
import sys
import webbrowser
from typing import Annotated, Any

from fastmcp import Context, FastMCP
from fastmcp.server import create_proxy
from pydantic import Field
from starlette.responses import JSONResponse

from . import __version__
from .llm import detect_local_llms, get_best_substrate, synthesize_answer
from .transport import run_server_async

# Windows binary mode setup for stdin/stdout
# Commented out as it interferes with MCP stdio protocol
# if os.name == "nt":  # Windows only
#     try:
#         import msvcrt
#
#         msvcrt.setmode(sys.stdin.fileno(), os.O_BINARY)
#         msvcrt.setmode(sys.stdout.fileno(), os.O_BINARY)
#     except Exception:
#         pass


# DevNullStdout class for stdio mode suppression
class DevNullStdout:
    """Context manager to suppress stdout writes during MCP initialization."""

    def __init__(self):
        self.original_stdout = sys.stdout
        self.buffer = []

    def write(self, data):
        """Capture writes instead of outputting them."""
        self.buffer.append(data)

    def flush(self):
        """No-op flush."""
        pass

    def restore(self):
        """Restore original stdout."""
        sys.stdout = self.original_stdout

    def __enter__(self):
        sys.stdout = self
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.restore()


# Set up logging
logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(name)s - %(levelname)s - %(message)s")
logger = logging.getLogger(__name__)

# Detect if we're running in stdio mode (for MCP)
_is_stdio_mode = (
    len(sys.argv) == 1  # No arguments provided
    or (len(sys.argv) == 2 and sys.argv[1] == "-m")  # Just module flag
    or any(arg in ["--stdio", "stdio"] for arg in sys.argv)  # Explicit stdio flag
)

# FastMCP 2.13.1+ server initialization

server = FastMCP(
    name="Resonite MCP",
    version=__version__,
    instructions="""You are a Resonite social VR platform assistant. You can help users control
avatars, manage worlds, execute ProtoFlux scripts, and handle social interactions through
natural language commands.

Key capabilities:
- Avatar control: Load avatars, set parameters, control animations
- World management: Load/save worlds, manage sessions
- ProtoFlux scripting: Create and execute visual scripts
- Inventory management: Handle user assets and items
- Social features: Real-time interactions and collaboration

Always use OSC protocol for real-time control and provide clear feedback on actions taken.""",
)

# MCP Bridge: ProxyProvider for multi-server federation
_bridge_proxies = []
bridge_urls = os.getenv("MCP_BRIDGE_URLS", "")
if bridge_urls:
    for url in bridge_urls.split(","):
        url = url.strip()
        if url:
            try:
                server.add_provider(create_proxy(url))
                _bridge_proxies.append(url)
            except Exception as exc:
                logger.warning("Failed to add MCP bridge proxy %s: %s", url, exc)

# Import tools after server exists to avoid circular import (tools need server for @server.tool())
# Register FastMCP 3.2+ prompt templates
from . import (
    prompts,  # noqa: F401
    tools,  # noqa: F401
)

# Import plugin system
try:
    from .plugins import PluginManager

    plugin_manager = PluginManager()
except ImportError:
    logger.warning("Plugin system not available")
    plugin_manager = None

# Global client instances
resonite_link_client = None


# -- Skills --
@server.resource("skill://resonite-user")
def get_resonite_user_skill() -> str:
    """Skill content for using resonite-mcp as a Resonite content creator/tester."""
    from pathlib import Path

    skill_path = Path(__file__).parent / "skills" / "resonite-user" / "SKILL.md"
    if skill_path.exists():
        return skill_path.read_text(encoding="utf-8")
    return "# Resonite User\n\nSkill content not available."


@server.tool()
async def search_guides(
    query: Annotated[
        str,
        Field(
            description="Natural-language search query over the Resonite guides (e.g. 'how do avatar parameters work via OSC')."
        ),
    ],
    limit: Annotated[int, Field(ge=1, le=20, description="Max guide passages to return (1-20).")] = 5,
) -> dict[str, Any]:
    """Semantic vector search over the bundled Resonite technical guides (repo *.md + docs/**/*.md, embedded with sentence-transformers all-MiniLM-L6-v2 in LanceDB).

    Use this when you need raw source passages to quote or to ground a follow-up call. Use
    ask_resonite instead when you want one synthesized natural-language answer rather than passages.

    Args:
        query: Natural-language search query (e.g. "how do avatar parameters work via OSC").
        limit: Max passages to return (1-20). Defaults to 5.

    Returns:
        {"status": "success"|"error", "results": [{"title": str, "filename": str, "text": str}],
        "count": int}. Each result is one guide section chunk; "text" holds the passage.

    Errors / recovery:
        - {"status": "error", ...} means the LanceDB index is missing or uninitialized.
          Recovery: call health_check() to confirm rag_engine_active, then retry once.
          Empty results list is NOT an error - it means no guide covers the topic; try ask_resonite
          or rephrase with Resonite terms (avatar, ProtoFlux, OSC, inventory).
    """
    try:
        from .rag import rag_engine

        results = await rag_engine.search(query, limit)
        return {"status": "success", "results": results, "count": len(results)}
    except Exception as e:
        logger.error(f"Search failed: {e}")
        return {"status": "error", "message": str(e), "results": [], "count": 0}


@server.tool()
async def ask_resonite(
    question: Annotated[
        str,
        Field(
            description="The Resonite question in plain language (e.g. 'How do I spawn an inventory item via OSC?')."
        ),
    ],
) -> str:
    """Ask a question about Resonite and get one synthesized answer grounded in the bundled technical guides.

    Retrieval pipeline: LanceDB vector search (top 3 guide chunks) then synthesis via the best
    available local LLM substrate (Ollama/LM Studio/OpenAI-compatible). Falls back to returning
    raw quoted passages when no LLM substrate is reachable. Prefer search_guides when you need
    quotable passages; prefer this tool for a direct answer to a user question.

    Args:
        question: The user's Resonite question in plain language
            (e.g. "How do I spawn an inventory item via OSC?").

    Returns:
        A markdown string: either "Synthesized via <provider> (<model>):\\n\\n<answer>" or,
        with no LLM available, "Based on Resonite documentation (Note: No local LLM found ...):\\n\\n"
        followed by quoted guide passages. The literal string "No relevant documentation found ..."
        means the corpus has nothing on the topic.

    Errors / recovery:
        - "Error querying documentation: ..." means the RAG index failed. Recovery: run
          health_check(), verify rag_engine_active is true, then retry once with a simpler question.
    """
    try:
        from .rag import rag_engine

        results = await rag_engine.search(question, limit=3)
        if not results:
            return "No relevant documentation found for that question."

        substrate = await get_best_substrate()
        if not substrate:
            # Fallback to simple snippet return if no LLM found
            context = "\n\n".join([f"From {r['title']}:\n{r['text']}" for r in results])
            return f"Based on Resonite documentation (Note: No local LLM found for synthesis):\n\n{context}"

        answer = await synthesize_answer(question, "\n\n".join([r["text"] for r in results]), substrate)
        return f"Synthesized via {substrate.provider} ({substrate.name}):\n\n{answer}"
    except Exception as e:
        return f"Error querying documentation: {e!s}"


def is_resonite_installed() -> bool:
    """Check if Resonite is installed on the system."""
    if os.name != "nt":
        return False

    try:
        import winreg

        # Check Steam Installation registry
        steam_reg_paths = [
            r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\Steam App 2519830",
            r"SOFTWARE\Wow6432Node\Microsoft\Windows\CurrentVersion\Uninstall\Steam App 2519830",
        ]
        for path in steam_reg_paths:
            try:
                key = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path)
                winreg.CloseKey(key)
                return True
            except OSError:
                continue

        # Check common paths
        common_paths = [
            os.path.expandvars(r"%LOCALAPPDATA%\Yellow Dog Man Studios\Resonite"),
            os.path.expandvars(r"%PROGRAMFILES%\Resonite"),
            os.path.expandvars(r"%PROGRAMFILES(X86)%\Resonite"),
        ]
        for p in common_paths:
            if os.path.exists(p):
                return True

        # Check Steam library paths
        steam_base = os.path.expandvars(r"%PROGRAMFILES(X86)%\Steam\steamapps\common\Resonite")
        if os.path.isdir(steam_base):
            return True

        # Scan Steam libraryfolders.vdf for additional libraries
        library_vdf = os.path.expandvars(r"%PROGRAMFILES(X86)%\Steam\steamapps\libraryfolders.vdf")
        if os.path.isfile(library_vdf):
            for line in open(library_vdf, encoding="utf-8"):
                line = line.strip()
                if line.startswith('"path"'):
                    lib_path = line.split('"')[3].replace("\\\\", "\\")
                    if os.path.isdir(os.path.join(lib_path, "steamapps", "common", "Resonite")):
                        return True
    except Exception as e:
        logger.error(f"Error checking Resonite installation: {e}")

    return False


def is_resonite_running() -> bool:
    """Check if Resonite is currently running."""
    if os.name != "nt":
        return False

    # Try psutil first for high reliability and avoidance of command encoding issues
    try:
        import psutil

        for proc in psutil.process_iter(["name"]):
            # Exact name: the installed app's own programs have "resonite" in their names too.
            if (proc.info.get("name") or "").lower() == "resonite.exe":
                return True
    except Exception:
        logger.debug("psutil process scan failed; falling back to tasklist", exc_info=True)

    # Fallback to tasklist with safe decoding and case insensitivity
    try:
        tasklist_path = shutil.which("tasklist") or "tasklist"
        output = subprocess.check_output([tasklist_path, "/FI", "IMAGENAME eq Resonite.exe"], shell=False).decode(
            errors="ignore"
        )
        return "resonite.exe" in output.lower()
    except Exception:
        return False


@server.tool()
async def health_check() -> dict[str, Any]:
    """Check the health status of the Resonite MCP server and its components.

    Lightweight readiness probe: reports plugin/OSC/RAG/LLM state plus whether the Resonite
    desktop client is installed and running. Call this first when search_guides or OSC tools
    fail, or before starting any OSC/session workflow.

    Returns:
        {"status": "success", "message": str, "version": str, "agent_lab_phase": int,
        "plugins_loaded": list[str], "osc_connected": bool, "resonite_link_connected": bool,
        "rag_engine_active": bool, "llm_substrate": str ("none" when no local LLM),
        osc_connected means at least one local OSC listener is open, not that Resonite answers.
        rag_engine_active is false until the guide index has been opened (first search opens it).
        "resonite_installed": bool, "resonite_running": bool}.
        resonite_installed/resonite_running are false on non-Windows hosts by design.

    Errors / recovery:
        - This tool itself never raises; a missing key means that subsystem failed to import.
          Recovery: resonite_running=false -> launch Resonite via POST /api/resonite/launch
          (steam://rungameid/2519830); llm_substrate="none" -> ask_resonite still works but
          returns raw passages instead of synthesized answers.
    """
    from . import __version__
    from .tools.osc import osc_servers

    installed = is_resonite_installed()
    running = await asyncio.to_thread(is_resonite_running)
    substrate = await get_best_substrate()
    # Look the module up instead of importing it: importing loads the embedding model.
    rag_engine = getattr(sys.modules.get("resonite_mcp.rag"), "rag_engine", None)

    return {
        "status": "success",
        "message": "Resonite MCP server is healthy",
        "version": __version__,
        "agent_lab_phase": 6,
        "plugins_loaded": list(plugin_manager.loaded_plugins.keys()) if plugin_manager else [],
        "osc_connected": bool(osc_servers),
        "resonite_link_connected": resonite_link_client.running if resonite_link_client else False,
        "rag_engine_active": rag_engine is not None and rag_engine.table is not None,
        "llm_substrate": substrate.name if substrate else "none",
        "resonite_installed": installed,
        "resonite_running": running,
    }


@server.tool()
async def agentic_plan_execute(
    goal: str,
    ctx: Context = None,
) -> dict[str, Any]:
    """Draft a plan and a suggested first tool call for a multi-step Resonite task.

    PLANNING ONLY: despite the name, this calls no Resonite tools. It uses ctx.sample() to write
    the plan; the caller must run the steps.

    ## Return Format
    {"success": bool, "message": str, "data": {"plan": str, "reasoning": str, "executed": false}}

    ## Examples
    agentic_plan_execute("Load the TutorialWorld and set up my avatar")
    """
    try:
        from .agentic import agentic_execute, agentic_plan

        tool_names = [
            "resonite_session_start",
            "resonite_world_load",
            "resonite_avatar_load",
            "resonite_parameter_set",
            "resonite_inventory_list",
            "resonite_inventory_spawn",
            "resonite_rest_get_sessions",
            "send_osc",
        ]

        plan = await agentic_plan(ctx, goal, tool_names)
        result = await agentic_execute(ctx, plan, {"available_tools": tool_names})

        return {
            "success": True,
            "message": f"Plan drafted, nothing was run: {goal[:80]}",
            "data": {
                "executed": False,
                "goal": goal,
                "plan": plan,
                "reasoning": result.get("reasoning", ""),
            },
        }
    except Exception as e:
        logger.error(f"Agentic workflow failed: {e}")
        return {"success": False, "message": str(e), "data": {}}


@server.custom_route("/api/resonite/launch", methods=["POST"])
async def launch_resonite(request):
    """Launch Resonite via Steam protocol."""
    try:
        # Launch using the Steam shortcut URL
        webbrowser.open("steam://rungameid/2519830")
        return JSONResponse({"status": "success", "message": "Resonite launch command sent"})
    except Exception as e:
        return JSONResponse({"status": "error", "message": str(e)}, status_code=500)


@server.custom_route("/api/status", methods=["GET"])
async def get_status(request):
    """SOTA Status endpoint."""
    from .tools.rest_api import has_cloud_login

    installed = is_resonite_installed()
    running = await asyncio.to_thread(is_resonite_running)

    return JSONResponse(
        {
            "status": "success",
            "authenticated": has_cloud_login(),
            "workspace": "Resonite MCP",
            "server_running": True,
            "resonite_installed": installed,
            "resonite_running": running,
            "launch_url": "steam://rungameid/2519830",
        }
    )


@server.custom_route("/api/stats", methods=["GET"])
async def get_stats(request):
    """SOTA Stats endpoint (real counts, shared with the HTTP backend)."""
    from .http_functions import resonite_stats_http

    return JSONResponse(await resonite_stats_http())


@server.custom_route("/api/llm-discovery", methods=["GET"])
async def discover_llms(request):
    llms = await detect_local_llms()
    return JSONResponse(
        {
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
    )


async def initialize_server():
    """Initialize the server, load plugins, and set up RAG."""
    logger.info("Initializing Resonite MCP server...")

    # Initialize RAG Engine
    try:
        from .rag import rag_engine

        await rag_engine.initialize()
    except ModuleNotFoundError as e:
        logger.info(f"Guide search is not part of this installation ({e.name} is missing)")
    except Exception as e:
        logger.error(f"Failed to initialize RAG engine: {e}")

    global resonite_link_client
    try:
        from .resonite_link import ResoniteLinkClient

        resonite_link_client = ResoniteLinkClient()
        logger.info("ResoniteLink client instantiated")
    except ImportError:
        logger.warning("ResoniteLink client not available (websockets missing?)")

    # Load and initialize plugins
    if plugin_manager:
        logger.info("Loading plugins...")
        plugin_results = await plugin_manager.load_all_plugins(server)
        logger.info(
            f"Plugin loading complete: {sum(1 for success in plugin_results.values() if success)} plugins loaded"
        )
    else:
        logger.warning("Plugin system not available - running without plugins")

    logger.info("Resonite MCP server initialization complete")

    try:
        from .utils.telemetry import (
            init_metrics,
            install_tool_call_wrapper,
            metrics_enabled,
            register_metrics_routes,
            start_metrics_server,
            update_runtime_gauges,
        )

        init_metrics()
        install_tool_call_wrapper(server)
        register_metrics_routes(server)
        if metrics_enabled():
            start_metrics_server()
        update_runtime_gauges()
    except Exception as exc:
        logger.warning("Telemetry setup failed: %s", exc)


if __name__ == "__main__":

    async def _main():
        await initialize_server()
        # FastMCP 3.1 run_server automatically handles the starlette/fastapi instance if configured
        await run_server_async(server, server_name="resonite-mcp")

    asyncio.run(_main())
