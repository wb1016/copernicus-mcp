"""Async HTTP client for the CDSE OData catalogue."""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Awaitable, Callable
from typing import Any

import httpx

from ..config import Settings
from ..errors import APIError

log = logging.getLogger("copernicus_mcp.odata")

TokenProvider = Callable[[], Awaitable[str | None]]

_UUID_RE = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)

MAX_ATTEMPTS = 3
RETRY_STATUS = {429, 500, 502, 503, 504}
RETRY_BASE_DELAY = 1.0  # seconds; exponential backoff base


def is_uuid(value: str) -> bool:
    """Return True when ``value`` looks like an OData product UUID."""
    return bool(_UUID_RE.match(value.strip()))


class CatalogueClient:
    """Thin OData client with retries and pagination support."""

    def __init__(
        self,
        settings: Settings,
        token_provider: TokenProvider | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.settings = settings
        self._token_provider = token_provider
        self._owns_client = client is None
        self._client = client or httpx.AsyncClient(
            timeout=settings.api_timeout,
            transport=transport,
            follow_redirects=True,
            headers={"User-Agent": settings.user_agent},
        )

    # -- lifecycle ----------------------------------------------------------

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    async def _auth_headers(self) -> dict[str, str]:
        if self._token_provider is None:
            return {}
        token = await self._token_provider()
        return {"Authorization": f"Bearer {token}"} if token else {}

    # -- transport ----------------------------------------------------------

    async def request(
        self,
        method: str,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        auth: bool = True,
        timeout: float | None = None,
    ) -> httpx.Response:
        """Perform a request with retry on transient failures."""
        headers = await self._auth_headers() if auth else {}
        last_error: Exception | None = None
        for attempt in range(1, MAX_ATTEMPTS + 1):
            try:
                response = await self._client.request(
                    method,
                    url,
                    params=params,
                    headers=headers,
                    timeout=timeout,
                )
            except httpx.HTTPError as exc:
                last_error = exc
                if attempt < MAX_ATTEMPTS:
                    await asyncio.sleep(RETRY_BASE_DELAY * 2 ** (attempt - 1))
                    continue
                raise APIError(f"Request to {url} failed: {exc}") from exc

            if response.status_code in RETRY_STATUS and attempt < MAX_ATTEMPTS:
                retry_after = response.headers.get("Retry-After")
                delay = (
                    float(retry_after)
                    if retry_after and retry_after.isdigit()
                    else RETRY_BASE_DELAY * 2 ** (attempt - 1)
                )
                await asyncio.sleep(min(delay, 30.0))
                continue

            if response.status_code >= 400:
                raise APIError(
                    self._error_message(response), status_code=response.status_code
                )
            return response

        raise APIError(f"Request to {url} failed: {last_error}")

    async def get_json(
        self,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        auth: bool = True,
    ) -> Any:
        """GET a JSON document."""
        response = await self.request("GET", url, params=params, auth=auth)
        return response.json()

    @staticmethod
    def _error_message(response: httpx.Response) -> str:
        detail = f"HTTP {response.status_code} from {response.url}"
        try:
            body = response.json()
            message = (
                body.get("detail", {}).get("message")
                if isinstance(body.get("detail"), dict)
                else None
            )
            if not message and isinstance(body.get("error"), dict):
                message = body["error"].get("message")
            if not message:
                message = body.get("detail") or body.get("message")
            if message:
                detail = f"{detail}: {message}"
        except Exception:  # noqa: BLE001 - body may not be JSON
            excerpt = response.text[:200]
            if excerpt:
                detail = f"{detail}: {excerpt}"
        return detail

    # -- catalogue queries --------------------------------------------------

    async def search(
        self,
        entity: str,
        *,
        filter_expr: str = "",
        order_by: str | None = None,
        descending: bool = True,
        top: int = 20,
        skip: int = 0,
        count: bool = False,
        expand: list[str] | None = None,
        select: list[str] | None = None,
    ) -> dict[str, Any]:
        """Run one OData search page.

        Returns:
            ``{"items": [...], "total": int | None, "next_link": str | None}``
        """
        params: dict[str, Any] = {"$top": top, "$skip": skip}
        if filter_expr:
            params["$filter"] = filter_expr
        if order_by:
            params["$orderby"] = f"{order_by} {'desc' if descending else 'asc'}"
        if count:
            params["$count"] = "true"
        if select:
            params["$select"] = ",".join(select)

        # The CDSE catalogue accepts exactly one $expand value per request;
        # fetch each expansion separately and merge the results.
        if expand and len(expand) > 1:
            merged: dict[Any, dict[str, Any]] = {}
            total: int | None = None
            next_link: str | None = None
            for value in expand:
                page = await self.search(
                    entity,
                    filter_expr=filter_expr,
                    order_by=order_by,
                    descending=descending,
                    top=top,
                    skip=skip,
                    count=count,
                    select=select,
                    expand=[value],
                )
                for item in page["items"]:
                    key = item.get("Id") or item.get("Name") or id(item)
                    merged.setdefault(key, {}).update(item)
                total = page["total"] if page["total"] is not None else total
                next_link = page["next_link"] or next_link
            return {"items": list(merged.values()), "total": total, "next_link": next_link}

        if expand:
            params["$expand"] = expand[0]

        url = f"{self.settings.odata_base}/{entity}"
        data = await self.get_json(url, params=params, auth=True)
        return {
            "items": data.get("value", []),
            "total": data.get("@odata.count"),
            "next_link": data.get("@odata.nextLink"),
        }

    async def fetch_pages(
        self,
        entity: str,
        *,
        filter_expr: str = "",
        order_by: str | None = None,
        descending: bool = True,
        max_items: int = 100,
        page_size: int = 100,
        expand: list[str] | None = None,
    ) -> list[dict[str, Any]]:
        """Fetch up to ``max_items`` results, following ``@odata.nextLink``."""
        collected: list[dict[str, Any]] = []
        skip = 0
        while len(collected) < max_items:
            page = await self.search(
                entity,
                filter_expr=filter_expr,
                order_by=order_by,
                descending=descending,
                top=min(page_size, max_items - len(collected)),
                skip=skip,
                expand=expand,
            )
            items = page["items"]
            if not items:
                break
            collected.extend(items)
            if not page["next_link"]:
                break
            skip += len(items)
        return collected

    async def get_product(
        self,
        id_or_name: str,
        *,
        expand: list[str] | None = None,
    ) -> dict[str, Any]:
        """Fetch a single product by UUID or exact product name.

        Raises:
            APIError: when the product does not exist (status 404).
        """
        value = id_or_name.strip()
        if is_uuid(value):
            url = f"{self.settings.odata_base}/Products({value})"
            if expand and len(expand) > 1:
                merged: dict[str, Any] = {}
                for option in expand:
                    merged.update(
                        await self.get_product(id_or_name, expand=[option])
                    )
                return merged
            params = {"$expand": expand[0]} if expand else None
            return await self.get_json(url, params=params)

        name = value.replace("'", "''")
        page = await self.search(
            "Products",
            filter_expr=f"Name eq '{name}'",
            top=1,
            expand=expand,
        )
        if not page["items"]:
            raise APIError(f"No product named {id_or_name!r}", status_code=404)
        return page["items"][0]

    async def get_burst(self, burst_id: str) -> dict[str, Any]:
        """Fetch a single SLC burst by UUID.

        Raises:
            APIError: when the burst does not exist (status 404).
        """
        value = burst_id.strip()
        if not is_uuid(value):
            raise APIError(
                "burst_id must be the UUID from the burst search results"
            )
        url = f"{self.settings.odata_base}/Bursts({value})"
        return await self.get_json(url)

    # -- URLs ---------------------------------------------------------------

    def product_download_url(self, product_id: str) -> str:
        return f"{self.settings.download_base}/Products({product_id})/$value"

    def product_zip_url(self, product_id: str) -> str:
        """Native-format archive (``$zip``), where available."""
        return f"{self.settings.download_base}/Products({product_id})/$zip"

    def asset_download_url(self, asset_id: str) -> str:
        return f"{self.settings.download_base}/Assets({asset_id})/$value"

    def burst_download_url(self, burst_id: str) -> str:
        """On-demand burst extraction endpoint (returns a zip)."""
        return f"{self.settings.odata_base}/Bursts({burst_id})/$value"
