"""End-to-end tool tests against an httpx.MockTransport."""

from __future__ import annotations

import asyncio
import hashlib
from urllib.parse import unquote_plus

import httpx
import pytest
from fastmcp.exceptions import ToolError

from copernicus_mcp.tools.bursts import download_burst, get_burst_details, search_bursts
from copernicus_mcp.tools.download import (
    cancel_download,
    download_quicklook,
    get_download_status,
    list_download_jobs,
    start_download,
)
from copernicus_mcp.tools.files import cleanup_downloads, list_downloaded_files
from copernicus_mcp.tools.search import (
    check_coverage,
    get_product_details,
    get_recent_products,
    search_products,
)
from tests.conftest import burst_payload, payload

UUID = "46577370-83b3-4410-89de-09b4bb23e5dd"
PRODUCT_UUID = "00672f97-ec55-4581-af45-7b4af097c3ab"


FILE_BYTES = b"file-bytes"
FILE_MD5 = hashlib.md5(FILE_BYTES).hexdigest()


def product_payload(**overrides) -> dict:
    """Product metadata consistent with the mocked file content."""
    base = {
        "ContentLength": len(FILE_BYTES),
        "Checksum": [{"Value": FILE_MD5, "Algorithm": "MD5"}],
    }
    base.update(overrides)
    return payload(**base)


def catalogue_routes(captured: dict):
    """Route table covering catalogue + download endpoints.

    File endpoints (``$value``/``$zip``) are matched first so that
    ``Products(uuid)/$value`` is served as file content, not metadata.
    """

    def build_product(request: httpx.Request) -> dict:
        expand = request.url.params.get("$expand", "")
        raw = product_payload()
        if "Assets" in expand:
            raw["Assets"] = [
                {
                    "Id": "f4a87522-dd81-4c40-856e-41d40510e3b6",
                    "Type": "QUICKLOOK",
                    "DownloadLink": (
                        "https://download.dataspace.copernicus.eu/odata/v1/"
                        "Assets(f4a87522-dd81-4c40-856e-41d40510e3b6)/$value"
                    ),
                }
            ]
        return raw

    def search_products_route(request: httpx.Request) -> httpx.Response:
        captured.setdefault("product_searches", []).append(str(request.url))
        return httpx.Response(
            200,
            json={"value": [build_product(request)], "@odata.count": 123},
        )

    def product_entity_route(request: httpx.Request) -> httpx.Response:
        captured.setdefault("product_gets", []).append(str(request.url))
        return httpx.Response(200, json=build_product(request))

    def burst_search_route(request: httpx.Request) -> httpx.Response:
        captured.setdefault("burst_searches", []).append(str(request.url))
        return httpx.Response(200, json={"value": [burst_payload()], "@odata.count": 7})

    def burst_entity_route(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=burst_payload())

    def file_route(request: httpx.Request) -> httpx.Response:
        captured.setdefault("downloads", []).append(str(request.url))
        return httpx.Response(
            200, content=FILE_BYTES, headers={"content-length": str(len(FILE_BYTES))}
        )

    return {
        "/$value": file_route,
        "/$zip": file_route,
        "/odata/v1/Products(": product_entity_route,
        "/odata/v1/Products": search_products_route,
        "/odata/v1/Bursts(": burst_entity_route,
        "/odata/v1/Bursts": burst_search_route,
    }


class TestSearchTools:
    async def test_search_products_filter_building(self, app_factory):
        captured: dict = {}
        app_factory(catalogue_routes(captured))

        result = await search_products(
            geometry=[2.29, 48.85, 2.30, 48.86],
            geometry_type="bbox",
            mission="sentinel-2",
            start_date="2024-06-01",
            end_date="2024-06-02",
            max_cloud_cover=40,
            tile_id="31UDQ",
            include_total=True,
        )

        url = unquote_plus(captured["product_searches"][0])
        assert "Collection/Name eq 'SENTINEL-2'" in url
        assert "OData.CSC.Intersects" in url
        assert "cloudCover" in url
        assert "ContentDate/Start ge 2024-06-01T00:00:00.000Z" in url
        assert "ContentDate/Start le 2024-06-02T23:59:59.999Z" in url
        assert result["total_results"] == 123
        assert result["returned_results"] == 1
        assert result["products"][0]["cloud_cover"] == 42.5
        assert result["products"][0]["download_url"].endswith(f"/Products({PRODUCT_UUID})/$value")

    async def test_unsupported_filter_becomes_warning(self, app_factory):
        captured: dict = {}
        app_factory(catalogue_routes(captured))

        result = await search_products(
            geometry=[2.3, 48.8],
            mission="sentinel-1",
            max_cloud_cover=40,  # cloudCover does not exist for SENTINEL-1
        )
        assert any("max_cloud_cover" in w for w in result["warnings"])
        assert "cloudCover" not in captured["product_searches"][0]

    async def test_invalid_geometry_is_tool_error(self, app_factory):
        captured: dict = {}
        app_factory(catalogue_routes(captured))
        with pytest.raises(ToolError):
            await search_products(geometry=[999.0, 999.0], mission="sentinel-2")

    async def test_get_product_details_by_name(self, app_factory):
        captured: dict = {}
        app_factory(catalogue_routes(captured))

        result = await get_product_details("S2A_MSIL2A_20240601T105621_N0510_R094_T31UDQ_20240601T170310.SAFE")
        assert result["id"] == PRODUCT_UUID
        assert result["attributes"]["productType"] == "S2MSI2A"
        assert result["download_url"].endswith("/$value")
        assert result["native_archive_url"].endswith("/$zip")
        assert result["quicklooks"][0]["download_url"].endswith("/$value")

    async def test_recent_products(self, app_factory):
        captured: dict = {}
        app_factory(catalogue_routes(captured))
        result = await get_recent_products([2.3, 48.8], mission="s2", days_back=3)
        assert result["returned_results"] == 1
        assert "days_back" not in result  # plain search response shape

    async def test_check_coverage(self, app_factory):
        captured: dict = {}

        def route(request: httpx.Request) -> httpx.Response:
            captured.setdefault("searches", []).append(str(request.url))
            return httpx.Response(200, json={"value": [payload()]})

        app_factory(
            {
                "/odata/v1/Products": route,
            }
        )
        result = await check_coverage(
            [2.29, 48.85, 2.30, 48.86],
            start_date="2024-06-01",
            end_date="2024-06-30",
            mission="sentinel-2",
            group_by="month",
        )
        assert result["periods"][0]["period"] == "2024-06"
        assert result["periods"][0]["image_count"] == 1
        assert result["periods"][0]["average_cloud_cover"] == 42.5
        assert result["summary"]["total_images"] == 1


class TestBurstTools:
    async def test_search_bursts(self, app_factory):
        captured: dict = {}
        app_factory(catalogue_routes(captured))
        result = await search_bursts(
            swath="IW1",
            polarisation="vh",
            orbit_direction="descending",
            burst_id=15805,
            include_total=True,
        )
        url = unquote_plus(captured["burst_searches"][0])
        assert "SwathIdentifier eq 'IW1'" in url
        assert "PolarisationChannels eq 'VH'" in url
        assert "BurstId eq 15805" in url
        assert result["total_results"] == 7
        assert result["bursts"][0]["swath_identifier"] == "IW1"

    async def test_get_burst_details(self, app_factory):
        captured: dict = {}
        app_factory(catalogue_routes(captured))
        result = await get_burst_details(UUID)
        assert result["burst_id"] == 15805
        assert "download" in result

    async def test_download_burst_starts_job(self, app_factory):
        captured: dict = {}
        app = app_factory(catalogue_routes(captured))
        result = await download_burst(UUID)
        assert result["job"]["kind"] == "burst"
        await app.jobs.wait_all()
        job = app.jobs.get(result["job"]["job_id"])
        assert job.status == "succeeded"
        assert job.output_path.endswith(".zip")
        assert any("Bursts(" in u for u in captured["downloads"])


class TestDownloadTools:
    async def test_start_download_and_status(self, app_factory, settings):
        captured: dict = {}
        app = app_factory(catalogue_routes(captured))

        result = await start_download(PRODUCT_UUID, kind="product")
        job_id = result["job"]["job_id"]
        await app.jobs.wait(job_id)

        status = await get_download_status(job_id)
        assert status["status"] == "succeeded"
        assert status["checksum_verified"] is True
        assert status["output_path"].endswith("S2A_MSIL2A_20240601T105621_N0510_R094_T31UDQ_20240601T170310.SAFE.zip")

        listing = await list_download_jobs()
        assert any(j["job_id"] == job_id for j in listing["jobs"])

    async def test_download_quicklook_sync(self, app_factory):
        captured: dict = {}
        app_factory(catalogue_routes(captured))
        result = await download_quicklook(PRODUCT_UUID)
        assert result["success"] is True
        assert result["file"].endswith("_quicklook.jpg")
        assert any("Assets(" in u for u in captured["downloads"])

    async def test_compressed_rejects_non_sentinel1(self, app_factory):
        captured: dict = {}
        app = app_factory(catalogue_routes(captured))
        result = await start_download(PRODUCT_UUID, kind="compressed")
        await app.jobs.wait(result["job"]["job_id"])
        status = await get_download_status(result["job"]["job_id"])
        assert status["status"] == "failed"
        assert "Sentinel-1" in status["error"]

    async def test_unknown_job(self, app_factory):
        captured: dict = {}
        app_factory(catalogue_routes(captured))
        with pytest.raises(ToolError):
            await get_download_status("nope")

    async def test_cancel_download(self, app_factory):
        captured: dict = {}
        download_started = asyncio.Event()

        async def slow_route(request: httpx.Request) -> httpx.Response:
            download_started.set()
            await asyncio.sleep(30)
            return httpx.Response(200, content=FILE_BYTES)

        routes = catalogue_routes(captured)
        routes["/$value"] = slow_route
        app_factory(routes)

        result = await start_download(PRODUCT_UUID)
        job_id = result["job"]["job_id"]
        await asyncio.wait_for(download_started.wait(), timeout=5)

        cancelled = await cancel_download(job_id)
        assert cancelled["job"]["status"] == "cancelled"

    async def test_cancel_before_start(self, app_factory):
        captured: dict = {}
        app_factory(catalogue_routes(captured))
        job_id = "unknown-job"
        with pytest.raises(ToolError):
            await cancel_download(job_id)


class TestFileTools:
    async def test_list_and_cleanup(self, app_factory, settings):
        captured: dict = {}
        app_factory(catalogue_routes(captured))

        root = settings.download_root
        root.mkdir(parents=True, exist_ok=True)
        (root / "sentinel_2_old.zip").write_bytes(b"0" * 1000)
        (root / "quicklook_1.jpg").write_bytes(b"1" * 10)

        listing = await list_downloaded_files()
        assert listing["returned_files"] == 2

        quicklooks = await list_downloaded_files(file_type="quicklook")
        assert quicklooks["returned_files"] == 1

        dry = await cleanup_downloads(older_than_days=0, dry_run=True)
        assert dry["summary"]["files_affected"] == 2
        assert (root / "sentinel_2_old.zip").exists()

        real = await cleanup_downloads(older_than_days=0, dry_run=False)
        assert real["summary"]["files_affected"] == 2
        assert not (root / "sentinel_2_old.zip").exists()

    async def test_cleanup_requires_criteria(self, app_factory):
        captured: dict = {}
        app_factory(catalogue_routes(captured))
        with pytest.raises(ToolError):
            await cleanup_downloads()
