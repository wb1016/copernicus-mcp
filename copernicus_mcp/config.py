"""Runtime configuration.

Settings are read from the environment at call time so that MCP clients can
change credentials without restarting the server.

Environment variables
---------------------
COPERNICUS_ACCESS_TOKEN   Static bearer token (highest priority).
COPERNICUS_REFRESH_TOKEN  Refresh token; access tokens are minted from it.
COPERNICUS_USERNAME       Account e-mail (password grant, fallback).
COPERNICUS_PASSWORD       Account password (password grant, fallback).
COPERNICUS_DOWNLOAD_DIR   Download root (default: ``downloads``).
COPERNICUS_MAX_CONCURRENT_DOWNLOADS  Max parallel downloads (default: 3).
COPERNICUS_API_TIMEOUT    Catalogue request timeout in seconds (default: 60).
COPERNICUS_DOWNLOAD_TIMEOUT          Download timeout in seconds (default: 7200).
COPERNICUS_API_BASE       Override the catalogue base URL (testing).
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_API_BASE = "https://catalogue.dataspace.copernicus.eu"
DEFAULT_IDENTITY_URL = (
    "https://identity.dataspace.copernicus.eu"
    "/auth/realms/CDSE/protocol/openid-connect/token"
)
DOWNLOAD_HOST = "https://download.dataspace.copernicus.eu/odata/v1"


def _env_float(name: str, default: float) -> float:
    raw = os.environ.get(name)
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError:
        return default


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


@dataclass(frozen=True)
class Settings:
    """Immutable snapshot of runtime settings."""

    api_base: str = DEFAULT_API_BASE
    identity_url: str = DEFAULT_IDENTITY_URL
    download_root: Path = field(default_factory=lambda: Path("downloads"))
    max_concurrent_downloads: int = 3
    api_timeout: float = 60.0
    download_timeout: float = 7200.0
    user_agent: str = "copernicus-mcp/0.2.0"

    @classmethod
    def from_env(cls) -> Settings:
        """Build settings from the current environment."""
        api_base = os.environ.get("COPERNICUS_API_BASE", DEFAULT_API_BASE).rstrip("/")
        return cls(
            api_base=api_base,
            identity_url=os.environ.get("COPERNICUS_IDENTITY_URL", DEFAULT_IDENTITY_URL),
            download_root=Path(
                os.environ.get("COPERNICUS_DOWNLOAD_DIR", "downloads")
            ).expanduser(),
            max_concurrent_downloads=max(
                1, _env_int("COPERNICUS_MAX_CONCURRENT_DOWNLOADS", 3)
            ),
            api_timeout=_env_float("COPERNICUS_API_TIMEOUT", 60.0),
            download_timeout=_env_float("COPERNICUS_DOWNLOAD_TIMEOUT", 7200.0),
        )

    @property
    def odata_base(self) -> str:
        """Base URL of the catalogue OData service."""
        return f"{self.api_base}/odata/v1"

    @property
    def download_base(self) -> str:
        """Base URL of the download OData service."""
        api_override = os.environ.get("COPERNICUS_API_BASE")
        if api_override:
            # Test servers serve both roles from one base.
            return f"{api_override.rstrip('/')}/odata/v1"
        return DOWNLOAD_HOST
