"""Shared test fixtures."""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest

from copernicus_mcp.app import App, set_app
from copernicus_mcp.config import Settings


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(download_root=tmp_path / "downloads")


def make_handler(routes: dict[str, callable]) -> callable:
    """Build a MockTransport handler dispatching on (method, path+query).

    Responders may return an :class:`httpx.Response`, an ``(status, body)``
    tuple, or a coroutine returning either (MockTransport awaits it).
    """
    import inspect

    def handler(request: httpx.Request):
        key = f"{request.method} {request.url.path}"
        for pattern, responder in routes.items():
            if pattern in key:
                result = responder(request)
                if inspect.isawaitable(result) or isinstance(result, httpx.Response):
                    return result
                status, body = result
                return httpx.Response(status, json=body)
        return httpx.Response(404, json={"detail": {"message": f"no route {key}"}})

    return handler


def json_response(body: dict | list, status: int = 200) -> httpx.Response:
    return httpx.Response(status, json=body)


def payload(**overrides) -> dict:
    """A minimal OData product payload."""
    base = {
        "Id": "00672f97-ec55-4581-af45-7b4af097c3ab",
        "Name": "S2A_MSIL2A_20240601T105621_N0510_R094_T31UDQ_20240601T170310.SAFE",
        "ContentType": "application/octet-stream",
        "ContentLength": 589075095,
        "S3Path": "/eodata/Sentinel-2/MSI/L2A_N0500/2024/06/01/...",
        "ContentDate": {
            "Start": "2024-06-01T10:56:21.024000Z",
            "End": "2024-06-01T10:56:21.024000Z",
        },
        "PublicationDate": "2024-06-01T17:03:10.000000Z",
        "Online": True,
        "Checksum": [{"Value": "2eb6bfd14db9a23d4671e6bb3423cb5a", "Algorithm": "MD5"}],
        "Attributes": [
            {"Name": "cloudCover", "Value": 42.5},
            {"Name": "productType", "Value": "S2MSI2A"},
            {"Name": "processingLevel", "Value": "S2MSI2A"},
            {"Name": "platformSerialIdentifier", "Value": "A"},
        ],
    }
    base.update(overrides)
    return base


def burst_payload(**overrides) -> dict:
    base = {
        "Id": "46577370-83b3-4410-89de-09b4bb23e5dd",
        "Name": "S1A-SLC-20240802T060723-15805-IW1-VH-040352",
        "S3Path": "/eodata/Sentinel-1/.../s1a-iw1-slc-vh-....tiff",
        "ContentDate": {
            "Start": "2024-08-02T06:07:23.426535Z",
            "End": "2024-08-02T06:07:26.616535Z",
        },
        "ParentProductId": "e463365f-728b-4890-b123-97c76941c878",
        "ParentProductName": "S1A_IW_SLC__1SDV_20240802T060719_....SAFE",
        "ParentProductType": "IW_SLC__1S",
        "ByteOffset": 138832827,
        "BurstId": 15805,
        "AbsoluteBurstId": 118199091,
        "AzimuthTime": "2024-08-02T06:07:22.288930Z",
        "SwathIdentifier": "IW1",
        "RelativeOrbitNumber": 8,
        "OrbitDirection": "DESCENDING",
        "PlatformSerialIdentifier": "A",
        "PolarisationChannels": "VH",
        "OperationalMode": "IW",
        "DatatakeID": 40352,
        "Lines": 1508,
        "LinesPerBurst": 1508,
        "SamplesPerBurst": 22998,
    }
    base.update(overrides)
    return base


@pytest.fixture
def app_factory(settings: Settings, monkeypatch):
    """Build an App wired to an httpx.MockTransport.

    Accepts either a request handler or a dict of
    ``url-substring -> responder`` routes. A static test token is set in the
    environment so download jobs can authenticate.
    """
    monkeypatch.setenv("COPERNICUS_ACCESS_TOKEN", "test-token")
    built: list[App] = []

    def factory(routes_or_handler) -> App:
        handler = (
            make_handler(routes_or_handler)
            if isinstance(routes_or_handler, dict)
            else routes_or_handler
        )
        transport = httpx.MockTransport(handler)
        app = App.build(settings, transport=transport)
        set_app(app)
        built.append(app)
        return app

    yield factory
    set_app(None)
