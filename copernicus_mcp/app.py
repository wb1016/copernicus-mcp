"""Application wiring: builds and owns the service objects."""

from __future__ import annotations

from dataclasses import dataclass

import httpx

from .auth import TokenManager
from .config import Settings
from .downloader import DownloadManager, DownloadService, JobManager
from .odata import CatalogueClient


@dataclass
class App:
    """Container for the long-lived service objects."""

    settings: Settings
    tokens: TokenManager
    catalogue: CatalogueClient
    downloads: DownloadManager
    service: DownloadService
    jobs: JobManager

    async def aclose(self) -> None:
        """Release network resources."""
        await self.jobs.wait_all()
        await self.downloads.aclose()
        await self.catalogue.aclose()
        await self.tokens.aclose()

    @classmethod
    def build(
        cls,
        settings: Settings | None = None,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> App:
        """Build an application instance (used by the server and tests)."""
        settings = settings or Settings.from_env()
        tokens = TokenManager(settings.identity_url)
        catalogue = CatalogueClient(settings, tokens.get_access_token, transport=transport)
        http_client = httpx.AsyncClient(
            timeout=settings.download_timeout,
            transport=transport,
            follow_redirects=True,
            headers={"User-Agent": settings.user_agent},
        )
        downloads = DownloadManager(settings, http_client)
        service = DownloadService(settings, catalogue, tokens, downloads)
        jobs = JobManager(service.run_job, max_concurrent=settings.max_concurrent_downloads)
        return cls(
            settings=settings,
            tokens=tokens,
            catalogue=catalogue,
            downloads=downloads,
            service=service,
            jobs=jobs,
        )


_app: App | None = None


def get_app() -> App:
    """Return the process-wide application, creating it on first use."""
    global _app
    if _app is None:
        _app = App.build()
    return _app


def set_app(app: App | None) -> None:
    """Replace the process-wide application (tests)."""
    global _app
    _app = app
