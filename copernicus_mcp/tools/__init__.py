"""MCP tool implementations (thin wrappers over the service layer)."""

from . import bursts, download, files, search

ALL_TOOLS = [
    *search.TOOLS,
    *bursts.TOOLS,
    *download.TOOLS,
    *files.TOOLS,
]

__all__ = ["ALL_TOOLS", "bursts", "download", "files", "search"]
