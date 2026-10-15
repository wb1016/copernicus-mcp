"""Copernicus MCP Server.

A Model Context Protocol server for Copernicus Sentinel data from the
Copernicus Data Space Ecosystem (CDSE).

Authentication (token first) via environment variables:

* ``COPERNICUS_REFRESH_TOKEN``  -- recommended; access tokens are minted and
  renewed automatically.
* ``COPERNICUS_ACCESS_TOKEN``   -- a static bearer token.
* ``COPERNICUS_USERNAME`` / ``COPERNICUS_PASSWORD`` -- password grant
  (legacy fallback).

Register a free account at https://dataspace.copernicus.eu/
"""

from __future__ import annotations

import argparse
import logging
import sys

from fastmcp import FastMCP

from . import __version__
from .tools import ALL_TOOLS

log = logging.getLogger("copernicus_mcp")

mcp = FastMCP(
    name="copernicus-eo",
    instructions=(
        "Search, inspect and download Copernicus Sentinel products "
        "(Sentinel-1/2/3/5P/6) and Sentinel-1 SLC bursts from the Copernicus "
        "Data Space Ecosystem. Prefer quicklook downloads for previews; full "
        "products are large and run as background jobs."
    ),
)

for _tool in ALL_TOOLS:
    mcp.tool()(_tool)


def main() -> None:
    """Command line entry point."""
    parser = argparse.ArgumentParser(
        prog="copernicus-mcp",
        description="Copernicus Sentinel Earth Observation MCP server",
    )
    parser.add_argument(
        "--transport",
        choices=["stdio", "http", "sse", "streamable-http"],
        default="stdio",
        help="MCP transport (default: stdio)",
    )
    parser.add_argument("--host", default="127.0.0.1", help="Host for HTTP transports")
    parser.add_argument("--port", type=int, default=8000, help="Port for HTTP transports")
    parser.add_argument(
        "--log-level",
        default="WARNING",
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
        help="Logging verbosity (logged to stderr)",
    )
    parser.add_argument("--version", action="store_true", help="Show version and exit")
    args = parser.parse_args()

    if args.version:
        print(f"copernicus-mcp {__version__}")
        return

    logging.basicConfig(
        stream=sys.stderr,
        level=getattr(logging, args.log_level),
        format="%(asctime)s %(name)s %(levelname)s %(message)s",
    )

    log.info("Starting copernicus-mcp %s (%s)", __version__, args.transport)
    if args.transport in ("http", "sse", "streamable-http"):
        mcp.run(transport=args.transport, host=args.host, port=args.port)
    else:
        mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
