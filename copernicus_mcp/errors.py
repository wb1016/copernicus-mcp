"""Exception hierarchy for the Copernicus MCP server."""

from __future__ import annotations


class CopernicusError(Exception):
    """Base class for all errors raised by this package."""


class ValidationError(CopernicusError):
    """Invalid user input (geometry, dates, parameters)."""


class AuthError(CopernicusError):
    """Authentication is missing, invalid, or expired."""


class APIError(CopernicusError):
    """An upstream CDSE API request failed."""

    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


class DownloadError(CopernicusError):
    """A download or checksum verification failed."""
