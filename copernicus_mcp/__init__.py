"""Copernicus MCP Server.

A Model Context Protocol (MCP) server for accessing Copernicus Sentinel
Earth observation data from the Copernicus Data Space Ecosystem.
"""

from __future__ import annotations

__version__ = "0.2.0"
__author__ = "Copernicus MCP contributors"
__description__ = "MCP server for accessing Copernicus Earth Observation data"

from .server import mcp

__all__ = ["__version__", "mcp"]
