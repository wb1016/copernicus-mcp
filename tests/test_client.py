"""Tests for the OData catalogue client (httpx.MockTransport)."""

from __future__ import annotations

import httpx
import pytest

import copernicus_mcp.odata.client as client_module
from copernicus_mcp.errors import APIError
from copernicus_mcp.odata.client import CatalogueClient, is_uuid


@pytest.fixture(autouse=True)
def fast_retries(monkeypatch):
    monkeypatch.setattr(client_module, "RETRY_BASE_DELAY", 0.01)


def make_client(handler, settings):
    transport = httpx.MockTransport(handler)
    return CatalogueClient(settings, token_provider=lambda: _none(), transport=transport)


async def _none():
    return None


class TestHelpers:
    def test_is_uuid(self):
        assert is_uuid("46577370-83b3-4410-89de-09b4bb23e5dd")
        assert not is_uuid("S2A_MSIL2A_20240601.SAFE")


class TestSearch:
    async def test_search_builds_params(self, settings):
        captured = {}

        def handler(request: httpx.Request) -> httpx.Response:
            captured["url"] = str(request.url)
            captured["params"] = dict(request.url.params)
            return httpx.Response(200, json={"value": [], "@odata.count": 0})

        client = make_client(handler, settings)
        page = await client.search(
            "Products",
            filter_expr="Collection/Name eq 'SENTINEL-2'",
            order_by="ContentDate/Start",
            descending=True,
            top=5,
            skip=10,
            count=True,
            expand=["Attributes"],
        )
        params = captured["params"]
        assert params["$top"] == "5"
        assert params["$skip"] == "10"
        assert params["$count"] == "true"
        assert params["$orderby"] == "ContentDate/Start desc"
        assert params["$expand"] == "Attributes"
        assert "SENTINEL-2" in params["$filter"]
        assert page["items"] == []
        assert page["total"] == 0

    async def test_fetch_pages_follows_next_link(self, settings):
        calls = []

        def handler(request: httpx.Request) -> httpx.Response:
            calls.append(str(request.url))
            if len(calls) == 1:
                return httpx.Response(
                    200,
                    json={
                        "value": [{"Id": "1"}, {"Id": "2"}],
                        "@odata.nextLink": "https://catalogue.example/next",
                    },
                )
            return httpx.Response(200, json={"value": [{"Id": "3"}]})

        client = make_client(handler, settings)
        items = await client.fetch_pages("Products", max_items=3, page_size=2)
        assert [i["Id"] for i in items] == ["1", "2", "3"]

    async def test_multi_expand_is_fetched_separately_and_merged(self, settings):
        """CDSE rejects combined $expand values; the client fans out instead."""
        expands = []

        def handler(request: httpx.Request) -> httpx.Response:
            expands.append(request.url.params.get("$expand"))
            body = {"Id": "abc", "Name": "x"}
            if request.url.params.get("$expand") == "Attributes":
                body["Attributes"] = [{"Name": "cloudCover", "Value": 1.0}]
            if request.url.params.get("$expand") == "Assets":
                body["Assets"] = [{"Id": "ql", "Name": "quicklook"}]
            return httpx.Response(200, json=body)

        client = make_client(handler, settings)
        result = await client.get_product(
            "46577370-83b3-4410-89de-09b4bb23e5dd",
            expand=["Attributes", "Assets"],
        )
        assert sorted(expands) == ["Assets", "Attributes"]
        assert result["Attributes"][0]["Name"] == "cloudCover"
        assert result["Assets"][0]["Id"] == "ql"

    async def test_error_body_is_surfaced(self, settings):
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                400, json={"detail": {"message": "Error during parsing at index 40"}}
            )

        client = make_client(handler, settings)
        with pytest.raises(APIError, match="parsing at index 40"):
            await client.search("Products", filter_expr="bad")


class TestRetry:
    async def test_retries_on_429(self, settings):
        attempts = []

        def handler(request: httpx.Request) -> httpx.Response:
            attempts.append(1)
            if len(attempts) < 3:
                return httpx.Response(429, headers={"Retry-After": "0"}, json={})
            return httpx.Response(200, json={"value": []})

        client = make_client(handler, settings)
        page = await client.search("Products")
        assert len(attempts) == 3
        assert page["items"] == []

    async def test_gives_up_after_max_attempts(self, settings):
        attempts = []

        def handler(request: httpx.Request) -> httpx.Response:
            attempts.append(1)
            return httpx.Response(503, json={})

        client = make_client(handler, settings)
        with pytest.raises(APIError):
            await client.search("Products")
        assert len(attempts) == client_module.MAX_ATTEMPTS


class TestGetProduct:
    async def test_by_uuid(self, settings):
        def handler(request: httpx.Request) -> httpx.Response:
            assert "/Products(" in request.url.path
            return httpx.Response(200, json={"Id": "abc", "Name": "x"})

        client = make_client(handler, settings)
        result = await client.get_product("46577370-83b3-4410-89de-09b4bb23e5dd")
        assert result["Id"] == "abc"

    async def test_by_name_uses_filter(self, settings):
        captured = {}

        def handler(request: httpx.Request) -> httpx.Response:
            captured["filter"] = request.url.params.get("$filter")
            return httpx.Response(200, json={"value": [{"Id": "abc", "Name": "x"}]})

        client = make_client(handler, settings)
        result = await client.get_product("S2A_MSIL2A_TEST.SAFE")
        assert result["Id"] == "abc"
        assert captured["filter"] == "Name eq 'S2A_MSIL2A_TEST.SAFE'"

    async def test_by_name_missing_raises_404(self, settings):
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json={"value": []})

        client = make_client(handler, settings)
        with pytest.raises(APIError, match="No product named"):
            await client.get_product("nope.SAFE")


class TestUrls:
    def test_download_urls(self, settings):
        client = make_client(lambda r: httpx.Response(200, json={}), settings)
        pid = "46577370-83b3-4410-89de-09b4bb23e5dd"
        assert client.product_download_url(pid).endswith(f"/Products({pid})/$value")
        assert client.product_zip_url(pid).endswith(f"/Products({pid})/$zip")
        assert client.asset_download_url("aid").endswith("/Assets(aid)/$value")
        assert client.burst_download_url(pid).endswith(f"/Bursts({pid})/$value")
