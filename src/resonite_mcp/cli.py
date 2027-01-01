#!/usr/bin/env python3
"""CLI interface for Resonite MCP server."""

import argparse
import asyncio
import logging
import os
import sys

from . import __version__
from .server import initialize_server, server


def _enable_agentic_mode():
    """Enable CodeMode BM25 agentic discovery (FastMCP 3.2+ experimental)."""
    try:
        from fastmcp.experimental.transforms import CodeMode

        server.add_transforms(CodeMode())
        logging.getLogger(__name__).info("CodeMode agentic discovery enabled")
    except ImportError:
        logging.getLogger(__name__).warning("CodeMode not available (FastMCP >=3.2.0 required)")


def default_port(environ) -> int:
    """HTTP port when --port is not given: fleet-wide MCP_PORT, else 10979."""
    return int(environ.get("MCP_PORT") or "10979")


def main():
    """Main CLI entry point."""
    parser = argparse.ArgumentParser(
        description="Resonite MCP Server - Natural language control for Resonite social VR platform"
    )

    parser.add_argument(
        "--host",
        default="127.0.0.1",
        help="Host to bind the HTTP server to (default: 127.0.0.1)",
    )

    parser.add_argument(
        "--port",
        type=int,
        default=default_port(os.environ),
        help="Port to bind the HTTP server to (default: MCP_PORT or 10979)",
    )

    parser.add_argument(
        "--log-level",
        choices=["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"],
        default="INFO",
        help="Set the logging level (default: INFO)",
    )

    parser.add_argument(
        "--stdio",
        action="store_true",
        help="Run in stdio mode for MCP protocol (default: HTTP server mode)",
    )

    parser.add_argument(
        "--agentic",
        action="store_true",
        help="Enable CodeMode BM25 agentic skill discovery (FastMCP 3.2+)",
    )

    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")

    args = parser.parse_args()

    from .utils.structured_logging import configure_file_logging, configure_json_logging_if_enabled

    configure_json_logging_if_enabled()
    if os.getenv("RESONITE_MCP_LOG_DIR"):
        configure_file_logging()

    # Configure logging
    logging.basicConfig(
        level=getattr(logging, args.log_level),
        format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    )

    logger = logging.getLogger(__name__)

    if args.agentic:
        _enable_agentic_mode()

    if args.stdio:
        logger.info("Starting Resonite MCP server in stdio mode (deferred init)")
        server.run(transport="stdio")
        return

    # HTTP mode: full init before starting server
    asyncio.run(initialize_server())
    logger.info(f"Starting Resonite MCP server on {args.host}:{args.port}")
    import uvicorn

    # uvicorn imports the app by string path ("module:app"), so http_server.py
    # can't receive these as direct arguments -- thread them through env vars
    # instead, read by the /health endpoint (HEALTH_ENDPOINT_STANDARD).
    os.environ["RESONITE_MCP_HOST"] = args.host
    os.environ["RESONITE_MCP_PORT"] = str(args.port)

    uvicorn.run(
        "resonite_mcp.http_server:app",
        host=args.host,
        port=args.port,
        # The reloader starts this program again with other arguments; a packaged exe cannot do that.
        reload=not getattr(sys, "frozen", False),
        log_level=args.log_level.lower(),
    )


if __name__ == "__main__":
    main()
