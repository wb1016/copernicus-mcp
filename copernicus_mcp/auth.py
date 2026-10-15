"""Authentication against the Copernicus Data Space identity service.

Token priority (checked at call time):

1. ``COPERNICUS_ACCESS_TOKEN``  -- used as-is, never refreshed.
2. ``COPERNICUS_REFRESH_TOKEN`` -- exchanged for short-lived access tokens and
   renewed automatically before expiry (recommended).
3. ``COPERNICUS_USERNAME`` / ``COPERNICUS_PASSWORD`` -- password grant
   (legacy fallback).
"""

from __future__ import annotations

import asyncio
import logging
import os
import time
from typing import Any, Protocol

import httpx

from .errors import AuthError

log = logging.getLogger("copernicus_mcp.auth")

TOKEN_CLIENT_ID = "cdse-public"
EXPIRY_BUFFER_SECONDS = 60.0
DEFAULT_TOKEN_LIFETIME = 600.0


class SupportsAsyncPost(Protocol):
    """Minimal async HTTP client interface (allows test doubles)."""

    async def post(self, url: str, **kwargs: Any) -> httpx.Response: ...

    async def aclose(self) -> None: ...


class TokenManager:
    """Obtains and caches OAuth2 access tokens."""

    def __init__(
        self,
        identity_url: str,
        client: SupportsAsyncPost | None = None,
    ) -> None:
        self._identity_url = identity_url
        self._client = client
        self._owns_client = client is None
        self._access_token: str | None = None
        self._expires_at: float = 0.0
        self._refresh_token: str | None = None
        self._lock = asyncio.Lock()

    # -- public API ---------------------------------------------------------

    async def get_access_token(self, *, required: bool = False) -> str | None:
        """Return a valid access token, or ``None`` when no credentials exist.

        Args:
            required: Raise :class:`AuthError` instead of returning ``None``
                when no credentials are configured.
        """
        static_token = os.environ.get("COPERNICUS_ACCESS_TOKEN", "").strip()
        if static_token:
            return static_token

        async with self._lock:
            if self._access_token and time.time() < self._expires_at:
                return self._access_token

            refresh_token = os.environ.get("COPERNICUS_REFRESH_TOKEN", "").strip()
            username = os.environ.get("COPERNICUS_USERNAME", "").strip()
            password = os.environ.get("COPERNICUS_PASSWORD", "").strip()

            if refresh_token or self._refresh_token:
                await self._grant(
                    {
                        "grant_type": "refresh_token",
                        "refresh_token": refresh_token or self._refresh_token,
                        "client_id": TOKEN_CLIENT_ID,
                    }
                )
                return self._access_token

            if username and password:
                await self._grant(
                    {
                        "grant_type": "password",
                        "username": username,
                        "password": password,
                        "client_id": TOKEN_CLIENT_ID,
                    }
                )
                return self._access_token

        if required:
            raise AuthError(
                "Authentication required. Set COPERNICUS_REFRESH_TOKEN "
                "(recommended), or COPERNICUS_ACCESS_TOKEN, or "
                "COPERNICUS_USERNAME and COPERNICUS_PASSWORD."
            )
        return None

    async def aclose(self) -> None:
        """Close the underlying HTTP client when owned by this manager."""
        if self._owns_client and self._client is not None:
            await self._client.aclose()
            self._client = None

    # -- internals ----------------------------------------------------------

    def _get_client(self) -> SupportsAsyncPost:
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=30.0)
            self._owns_client = True
        return self._client

    async def _grant(self, data: dict[str, str]) -> None:
        client = self._get_client()
        try:
            response = await client.post(self._identity_url, data=data)
        except httpx.HTTPError as exc:
            raise AuthError(f"Token request failed: {exc}") from exc

        if response.status_code != 200:
            detail = response.text[:200]
            raise AuthError(
                f"Authentication failed (HTTP {response.status_code}): {detail}"
            )

        payload = response.json()
        token = payload.get("access_token")
        if not token:
            raise AuthError("Token response did not contain an access_token")

        self._access_token = token
        expires_in = float(payload.get("expires_in") or DEFAULT_TOKEN_LIFETIME)
        # Tokens shorter-lived than the safety buffer are not cached.
        self._expires_at = time.time() + max(expires_in - EXPIRY_BUFFER_SECONDS, 0.0)
        if payload.get("refresh_token"):
            self._refresh_token = payload["refresh_token"]
        log.debug("Access token acquired, valid for %.0fs", expires_in)
