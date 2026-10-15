"""Tests for the token manager."""

from __future__ import annotations

from urllib.parse import parse_qsl

import httpx
import pytest

from copernicus_mcp.auth import TokenManager
from copernicus_mcp.errors import AuthError

IDENTITY = "https://identity.example/token"


def form_body(request: httpx.Request) -> dict[str, str]:
    return dict(parse_qsl(request.content.decode()))


def make_manager(handler) -> tuple[TokenManager, list[httpx.Request]]:
    requests: list[httpx.Request] = []

    def wrapping(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return handler(request)

    client = httpx.AsyncClient(transport=httpx.MockTransport(wrapping))
    return TokenManager(IDENTITY, client=client), requests


def token_response(access="tok-1", expires=600, refresh=None):
    body = {"access_token": access, "expires_in": expires, "token_type": "Bearer"}
    if refresh:
        body["refresh_token"] = refresh
    return httpx.Response(200, json=body)


class TestStaticToken:
    async def test_static_access_token_wins(self, monkeypatch):
        monkeypatch.setenv("COPERNICUS_ACCESS_TOKEN", "static-token")
        manager, requests = make_manager(lambda r: pytest.fail("should not call identity"))
        assert await manager.get_access_token() == "static-token"
        assert requests == []


class TestRefreshGrant:
    async def test_refresh_flow_and_cache(self, monkeypatch):
        monkeypatch.delenv("COPERNICUS_ACCESS_TOKEN", raising=False)
        monkeypatch.delenv("COPERNICUS_USERNAME", raising=False)
        monkeypatch.delenv("COPERNICUS_PASSWORD", raising=False)
        monkeypatch.setenv("COPERNICUS_REFRESH_TOKEN", "refresh-1")

        calls = []

        def handler(request: httpx.Request) -> httpx.Response:
            body = form_body(request)
            calls.append(body)
            return token_response(access=f"tok-{len(calls)}", refresh="refresh-2")

        manager, _ = make_manager(handler)

        assert await manager.get_access_token() == "tok-1"
        assert await manager.get_access_token() == "tok-1"  # cached
        assert len(calls) == 1
        assert calls[0]["grant_type"] == "refresh_token"
        assert calls[0]["refresh_token"] == "refresh-1"

    async def test_rotated_refresh_token_is_reused(self, monkeypatch):
        monkeypatch.delenv("COPERNICUS_ACCESS_TOKEN", raising=False)
        monkeypatch.delenv("COPERNICUS_USERNAME", raising=False)
        monkeypatch.delenv("COPERNICUS_PASSWORD", raising=False)
        monkeypatch.setenv("COPERNICUS_REFRESH_TOKEN", "refresh-1")

        seen = []

        def handler(request: httpx.Request) -> httpx.Response:
            body = form_body(request)
            seen.append(body["refresh_token"])
            return token_response(access="tok", expires=1, refresh="refresh-NEW")

        manager, _ = make_manager(handler)
        await manager.get_access_token()
        monkeypatch.delenv("COPERNICUS_REFRESH_TOKEN", raising=False)
        await manager.get_access_token()  # forces refresh with stored token
        assert seen == ["refresh-1", "refresh-NEW"]


class TestPasswordGrant:
    async def test_password_flow(self, monkeypatch):
        monkeypatch.delenv("COPERNICUS_ACCESS_TOKEN", raising=False)
        monkeypatch.delenv("COPERNICUS_REFRESH_TOKEN", raising=False)
        monkeypatch.setenv("COPERNICUS_USERNAME", "user@example.com")
        monkeypatch.setenv("COPERNICUS_PASSWORD", "secret")

        def handler(request: httpx.Request) -> httpx.Response:
            body = form_body(request)
            assert body["grant_type"] == "password"
            assert body["username"] == "user@example.com"
            return token_response()

        manager, _ = make_manager(handler)
        assert await manager.get_access_token() == "tok-1"


class TestNoCredentials:
    async def test_returns_none(self, monkeypatch):
        for var in (
            "COPERNICUS_ACCESS_TOKEN",
            "COPERNICUS_REFRESH_TOKEN",
            "COPERNICUS_USERNAME",
            "COPERNICUS_PASSWORD",
        ):
            monkeypatch.delenv(var, raising=False)
        manager, _ = make_manager(lambda r: pytest.fail("no request expected"))
        assert await manager.get_access_token() is None

    async def test_required_raises(self, monkeypatch):
        for var in (
            "COPERNICUS_ACCESS_TOKEN",
            "COPERNICUS_REFRESH_TOKEN",
            "COPERNICUS_USERNAME",
            "COPERNICUS_PASSWORD",
        ):
            monkeypatch.delenv(var, raising=False)
        manager, _ = make_manager(lambda r: pytest.fail("no request expected"))
        with pytest.raises(AuthError):
            await manager.get_access_token(required=True)


class TestFailure:
    async def test_http_error_maps_to_auth_error(self, monkeypatch):
        monkeypatch.delenv("COPERNICUS_ACCESS_TOKEN", raising=False)
        monkeypatch.delenv("COPERNICUS_REFRESH_TOKEN", raising=False)
        monkeypatch.setenv("COPERNICUS_USERNAME", "u")
        monkeypatch.setenv("COPERNICUS_PASSWORD", "p")

        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(401, text="invalid_grant")

        manager, _ = make_manager(handler)
        with pytest.raises(AuthError):
            await manager.get_access_token()
