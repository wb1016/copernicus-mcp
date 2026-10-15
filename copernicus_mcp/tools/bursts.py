"""Sentinel-1 SLC burst tools (on-demand burst extraction)."""

from __future__ import annotations

from typing import Any

from ..app import get_app
from ..errors import ValidationError
from ..odata.models import Burst
from ..odata.query import (
    format_odata_datetime,
    geometry_to_wkt,
    intersects_filter,
    join_filters,
    string_clause,
)
from ._common import guard, normalize_satellite, parse_sort

_BURST_PRODUCT_TYPES = ("IW_SLC__1S", "EW_SLC__1S")


def _burst_filter(
    *,
    geometry: Any = None,
    geometry_type: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
    parent_product_name: str | None = None,
    parent_product_type: str | None = None,
    parent_product_id: str | None = None,
    burst_id: int | None = None,
    absolute_burst_id: int | None = None,
    polarisation: str | None = None,
    mode: str | None = None,
    swath: str | None = None,
    orbit_direction: str | None = None,
    platform: str | None = None,
    relative_orbit_number: int | None = None,
    datatake_id: int | None = None,
) -> str:
    parts: list[str] = []
    if parent_product_name:
        parts.append(string_clause("ParentProductName", parent_product_name))
    if parent_product_type:
        parts.append(string_clause("ParentProductType", parent_product_type.upper()))
    if parent_product_id:
        parts.append(string_clause("ParentProductId", parent_product_id))
    if burst_id is not None:
        parts.append(f"BurstId eq {int(burst_id)}")
    if absolute_burst_id is not None:
        parts.append(f"AbsoluteBurstId eq {int(absolute_burst_id)}")
    if polarisation:
        parts.append(string_clause("PolarisationChannels", polarisation.upper()))
    if mode:
        parts.append(string_clause("OperationalMode", mode.upper()))
    if swath:
        parts.append(string_clause("SwathIdentifier", swath.upper()))
    if orbit_direction:
        parts.append(string_clause("OrbitDirection", orbit_direction.upper()))
    if platform:
        parts.append(
            string_clause("PlatformSerialIdentifier", normalize_satellite(platform))
        )
    if relative_orbit_number is not None:
        parts.append(f"RelativeOrbitNumber eq {int(relative_orbit_number)}")
    if datatake_id is not None:
        parts.append(f"DatatakeID eq {int(datatake_id)}")
    if start_date:
        parts.append(f"ContentDate/Start ge {format_odata_datetime(start_date)}")
    if end_date:
        parts.append(
            f"ContentDate/Start le {format_odata_datetime(end_date, end_of_day=True)}"
        )
    if geometry is not None:
        parts.append(intersects_filter(geometry_to_wkt(geometry, geometry_type)))
    return join_filters(parts)


@guard
async def search_bursts(
    geometry: Any = None,
    geometry_type: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
    parent_product_name: str | None = None,
    parent_product_type: str | None = None,
    parent_product_id: str | None = None,
    burst_id: int | None = None,
    absolute_burst_id: int | None = None,
    polarisation: str | None = None,
    mode: str | None = None,
    swath: str | None = None,
    orbit_direction: str | None = None,
    platform: str | None = None,
    relative_orbit_number: int | None = None,
    datatake_id: int | None = None,
    sort_order: str = "newest",
    max_results: int = 20,
    offset: int = 0,
    include_total: bool = False,
) -> dict[str, Any]:
    """Search Sentinel-1 SLC bursts (sub-swath slices of TOPSAR products).

    Bursts are extracted on demand from IW_SLC__1S / EW_SLC__1S products and
    downloaded as zip archives with download_burst.

    Args:
        geometry: Area of interest (point, bbox, polygon ring, GeoJSON or WKT).
        geometry_type: Optional hint: 'point', 'bbox' or 'polygon'.
        start_date: Sensing start (YYYY-MM-DD or ISO 8601). Inclusive.
        end_date: Sensing end (YYYY-MM-DD or ISO 8601). Inclusive.
        parent_product_name: Exact name of the originating SLC product.
        parent_product_type: 'IW_SLC__1S' or 'EW_SLC__1S'.
        parent_product_id: UUID of the originating SLC product.
        burst_id: Relative burst number within the subswath.
        absolute_burst_id: Globally unique burst number.
        polarisation: 'VV', 'VH', 'HH' or 'HV'.
        mode: TOPSAR mode: 'IW' or 'EW'.
        swath: Subswath identifier, e.g. 'IW1', 'IW2', 'IW3', 'EW1'-'EW5'.
        orbit_direction: 'ASCENDING' or 'DESCENDING'.
        platform: Satellite serial ('A', 'B' or 'Sentinel-1A' style).
        relative_orbit_number: Relative orbit number.
        datatake_id: Datatake identifier.
        sort_order: 'newest' (default) or 'oldest' by sensing start.
        max_results: Number of bursts to return (1-1000, default 20).
        offset: Number of matching bursts to skip (for pagination).
        include_total: Also return the exact total count (slower query).

    Returns:
        Dict with 'bursts' (id, name, burst ids, swath, polarisation, parent
        product, footprint metadata) and query summary.
    """
    app = get_app()
    catalogue = app.catalogue

    if not 1 <= max_results <= 1000:
        raise ValidationError("max_results must be between 1 and 1000")
    if offset < 0:
        raise ValidationError("offset must be >= 0")
    if parent_product_type and parent_product_type.upper() not in _BURST_PRODUCT_TYPES:
        raise ValidationError(
            f"parent_product_type must be one of {', '.join(_BURST_PRODUCT_TYPES)}"
        )

    filter_expr = _burst_filter(
        geometry=geometry,
        geometry_type=geometry_type,
        start_date=start_date,
        end_date=end_date,
        parent_product_name=parent_product_name,
        parent_product_type=parent_product_type,
        parent_product_id=parent_product_id,
        burst_id=burst_id,
        absolute_burst_id=absolute_burst_id,
        polarisation=polarisation,
        mode=mode,
        swath=swath,
        orbit_direction=orbit_direction,
        platform=platform,
        relative_orbit_number=relative_orbit_number,
        datatake_id=datatake_id,
    )

    order_by, descending = parse_sort(sort_order)
    page = await catalogue.search(
        "Bursts",
        filter_expr=filter_expr,
        order_by=order_by,
        descending=descending,
        top=max_results,
        skip=offset,
        count=include_total,
    )

    bursts = [Burst.from_odata(raw).to_dict() for raw in page["items"]]
    result: dict[str, Any] = {
        "returned_results": len(bursts),
        "bursts": bursts,
    }
    if include_total:
        result["total_results"] = page["total"]
    return result


@guard
async def get_burst_details(burst_id: str) -> dict[str, Any]:
    """Get full metadata for one Sentinel-1 SLC burst.

    Args:
        burst_id: Burst UUID from search_bursts results.

    Returns:
        Dict with burst geometry, parent product information, raster size
        (Lines, SamplesPerBurst, ByteOffset) and download instructions.
    """
    app = get_app()
    raw = await app.catalogue.get_burst(burst_id)
    return Burst.from_odata(raw).detail_dict()


@guard
async def download_burst(
    burst_id: str,
    output_dir: str | None = None,
) -> dict[str, Any]:
    """Start a background download of one Sentinel-1 SLC burst.

    The burst is extracted on demand from the parent product and delivered as
    a zip archive. Extraction can take a while; monitor the returned job with
    get_download_status.

    Args:
        burst_id: Burst UUID from search_bursts results.
        output_dir: Optional directory relative to the download root.

    Returns:
        Dict with the background job status ('job_id'); poll with
        get_download_status.
    """
    app = get_app()
    job = app.jobs.start(
        kind="burst",
        target_id=burst_id,
        output_dir=output_dir or "",
        verify_checksum=False,
    )
    return {
        "job": job.to_dict(),
        "note": (
            "Burst extraction runs in the background. Use "
            "get_download_status(job_id) to track progress."
        ),
    }


TOOLS = [search_bursts, get_burst_details, download_burst]
