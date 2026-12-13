"""Executes download jobs against the CDSE catalogue and download service."""

from __future__ import annotations

import logging

from ..auth import TokenManager
from ..config import Settings
from ..errors import DownloadError
from ..odata.client import CatalogueClient
from ..odata.models import Burst, Product
from .jobs import DownloadJob
from .manager import (
    DownloadManager,
    ProgressCallback,
    resolve_output_dir,
    sanitize_filename,
)

log = logging.getLogger("copernicus_mcp.downloader")


def _archive_name(name: str) -> str:
    base = sanitize_filename(name)
    return base if base.lower().endswith(".zip") else f"{base}.zip"


def _md5(product: Product) -> str | None:
    for checksum in product.checksums:
        if checksum.algorithm.upper() == "MD5" and checksum.value:
            return checksum.value
    return None


def _is_sentinel1(product: Product) -> bool:
    name = product.name.upper()
    product_type = (product.product_type or "").upper()
    short_name = str(product.attributes.get("platformShortName") or "").upper()
    return (
        name.startswith("S1")
        or product_type.startswith("S1")
        or "SENTINEL-1" in short_name
        or "SENTINEL-1" in name
    )


class DownloadService:
    """Turns a :class:`DownloadJob` into an actual file transfer."""

    def __init__(
        self,
        settings: Settings,
        catalogue: CatalogueClient,
        tokens: TokenManager,
        manager: DownloadManager,
    ) -> None:
        self._settings = settings
        self._catalogue = catalogue
        self._tokens = tokens
        self._manager = manager

    async def run_job(self, job: DownloadJob) -> None:
        """Execute ``job`` according to its kind."""
        handlers = {
            "product": self._download_product,
            "compressed": self._download_compressed,
            "quicklook": self._download_quicklook,
            "burst": self._download_burst,
        }
        handler = handlers.get(job.kind)
        if handler is None:
            raise DownloadError(f"Unknown download kind {job.kind!r}")
        log.info(
            "Starting %s download job %s for %s",
            job.kind,
            job.id,
            job.target_id,
        )
        await handler(job)

    async def _download_product(self, job: DownloadJob) -> None:
        raw = await self._catalogue.get_product(job.target_id)
        product = Product.from_odata(raw)
        if not product.id:
            raise DownloadError(f"Product {job.target_id!r} has no catalogue id")
        await self._save(
            job,
            self._catalogue.product_download_url(product.id),
            _archive_name(product.name or product.id),
            expected_md5=_md5(product) if job.verify_checksum else None,
            expected_size=product.content_length or None,
        )

    async def _download_compressed(self, job: DownloadJob) -> None:
        raw = await self._catalogue.get_product(job.target_id)
        product = Product.from_odata(raw)
        if not _is_sentinel1(product):
            raise DownloadError(
                "Compressed (native archive) downloads are only available for "
                "Sentinel-1 products"
            )
        if not product.id:
            raise DownloadError(f"Product {job.target_id!r} has no catalogue id")
        # Native archives are generated on demand, so the standard product
        # checksum and size do not apply.
        await self._save(
            job,
            self._catalogue.product_zip_url(product.id),
            _archive_name(product.name or product.id),
        )

    async def _download_quicklook(self, job: DownloadJob) -> None:
        raw = await self._catalogue.get_product(job.target_id, expand=["Assets"])
        product = Product.from_odata(raw)
        asset = next(
            (
                item
                for item in product.assets
                if item.is_quicklook and (item.download_link or item.id)
            ),
            None,
        )
        if asset is None:
            raise DownloadError(
                f"No quicklook asset available for {product.name or job.target_id}"
            )
        url = asset.download_link or self._catalogue.asset_download_url(asset.id)
        await self._save(
            job,
            url,
            f"{sanitize_filename(product.name or product.id)}_quicklook.jpg",
            expected_size=asset.content_length or None,
        )

    async def _download_burst(self, job: DownloadJob) -> None:
        raw = await self._catalogue.get_burst(job.target_id)
        burst = Burst.from_odata(raw)
        burst_id = burst.id or job.target_id
        await self._save(
            job,
            self._catalogue.burst_download_url(burst_id),
            _archive_name(burst.name or f"burst_{burst_id}"),
        )

    async def _save(
        self,
        job: DownloadJob,
        url: str,
        filename: str,
        *,
        expected_md5: str | None = None,
        expected_size: int | None = None,
    ) -> None:
        destination = (
            resolve_output_dir(self._settings, job.output_dir or None) / filename
        )
        job.name = filename
        result = await self._manager.download(
            url,
            destination,
            headers=await self._headers(),
            expected_md5=expected_md5,
            expected_size=expected_size,
            progress=self._progress_callback(job),
        )
        job.output_path = str(result.path)
        job.bytes_downloaded = result.bytes_downloaded
        job.total_bytes = result.total_bytes
        job.checksum_verified = result.checksum_verified

    @staticmethod
    def _progress_callback(job: DownloadJob) -> ProgressCallback:
        def report(done: int, total: int) -> None:
            job.bytes_downloaded = done
            if total:
                job.total_bytes = total

        return report

    async def _headers(self) -> dict[str, str]:
        token = await self._tokens.get_access_token(required=True)
        headers = {"Accept": "*/*"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        return headers
