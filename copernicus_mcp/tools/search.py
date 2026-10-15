"""Search and discovery tools."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from ..app import get_app
from ..errors import ValidationError
from ..odata.models import Product
from ..odata.query import (
    ATTRIBUTE_TYPES,
    attribute_filter,
    collection_for,
    format_odata_datetime,
    geometry_to_wkt,
    intersects_filter,
    join_filters,
    normalize_mission,
    string_clause,
)
from ._common import guard, normalize_satellite, parse_sort

MISSION_INFO: dict[str, dict[str, Any]] = {
    "sentinel-1": {
        "name": "Sentinel-1",
        "description": "Synthetic Aperture Radar (SAR) mission for land and ocean monitoring",
        "launch_date": "2014-04-03",
        "sensors": ["C-band SAR"],
        "applications": [
            "Marine surveillance",
            "Land monitoring",
            "Emergency response",
            "Interferometry (InSAR)",
        ],
        "resolution": "5-40 m",
        "revisit_time": "6-12 days",
        "collection": "SENTINEL-1",
        "notes": "All-weather, day/night imaging. Cloud cover is not applicable.",
    },
    "sentinel-2": {
        "name": "Sentinel-2",
        "description": "Multispectral imaging mission for land monitoring",
        "launch_date": "2015-06-23",
        "sensors": ["MSI (Multispectral Imager)"],
        "applications": [
            "Vegetation monitoring",
            "Land cover mapping",
            "Agriculture",
        ],
        "resolution": "10-60 m",
        "revisit_time": "5 days (two satellites)",
        "collection": "SENTINEL-2",
        "notes": "Products: S2MSI1C (L1C) and S2MSI2A (L2A). Cloud cover available.",
    },
    "sentinel-3": {
        "name": "Sentinel-3",
        "description": "Ocean and land monitoring mission",
        "launch_date": "2016-02-16",
        "sensors": ["OLCI", "SLSTR", "SRAL"],
        "applications": [
            "Ocean colour",
            "Sea surface temperature",
            "Land surface temperature",
            "Fire detection",
        ],
        "resolution": "300-1200 m",
        "revisit_time": "1-2 days",
        "collection": "SENTINEL-3",
        "notes": "Wide-swath radiometry; cloud cover available for many products.",
    },
    "sentinel-5p": {
        "name": "Sentinel-5P",
        "description": "Atmospheric monitoring mission",
        "launch_date": "2017-10-13",
        "sensors": ["TROPOMI"],
        "applications": [
            "Air quality",
            "Ozone monitoring",
            "Greenhouse gases",
            "Climate research",
        ],
        "resolution": "7 x 3.5 km",
        "revisit_time": "1 day",
        "collection": "SENTINEL-5P",
        "notes": "Products are served as NetCDF (.nc) files.",
    },
    "sentinel-6": {
        "name": "Sentinel-6",
        "description": "Ocean topography (altimetry) mission",
        "launch_date": "2020-11-21",
        "sensors": ["Poseidon-4", "AMR-C", "GNSS", "LRA"],
        "applications": [
            "Sea level rise",
            "Ocean circulation",
            "Climate monitoring",
        ],
        "resolution": "N/A (altimeter)",
        "revisit_time": "10 days",
        "collection": "SENTINEL-6",
        "notes": "Reference mission for global sea-level measurements.",
    },
}

# Convenience filters and the attribute they map to per collection.
_CONVENIENCE_ATTRIBUTES = {
    "product_type": ("productType", "eq"),
    "processing_level": ("processingLevel", "eq"),
    "satellite": ("platformSerialIdentifier", "eq"),
    "min_cloud_cover": ("cloudCover", "ge"),
    "max_cloud_cover": ("cloudCover", "le"),
    "orbit_direction": ("orbitDirection", "eq"),
    "relative_orbit_number": ("relativeOrbitNumber", "eq"),
    "tile_id": ("tileId", "eq"),
    "operational_mode": ("operationalMode", "eq"),
    "polarisation": ("polarisationChannels", "eq"),
    "swath": ("swathIdentifier", "eq"),
}


@guard
async def search_products(
    geometry: Any,
    mission: str = "sentinel-2",
    geometry_type: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
    product_type: str | None = None,
    processing_level: str | None = None,
    satellite: str | None = None,
    min_cloud_cover: float | None = None,
    max_cloud_cover: float | None = None,
    orbit_direction: str | None = None,
    relative_orbit_number: int | None = None,
    tile_id: str | None = None,
    operational_mode: str | None = None,
    polarisation: str | None = None,
    swath: str | None = None,
    attributes: dict[str, str | int | float] | None = None,
    sort_order: str = "newest",
    max_results: int = 20,
    offset: int = 0,
    include_total: bool = False,
    include_attributes: bool = False,
) -> dict[str, Any]:
    """Search Copernicus Sentinel products in the CDSE catalogue.

    Args:
        geometry: Area of interest. Accepts [lon, lat] point,
            [min_lon, min_lat, max_lon, max_lat] bbox, a [[lon, lat], ...]
            polygon ring, GeoJSON, or WKT.
        mission: 'sentinel-1', 'sentinel-2', 'sentinel-3', 'sentinel-5p' or
            'sentinel-6' (aliases like 's2' are accepted).
        geometry_type: Optional hint: 'point', 'bbox' or 'polygon'. Inferred
            from the geometry when omitted.
        start_date: Sensing start (YYYY-MM-DD or ISO 8601). Inclusive.
        end_date: Sensing end (YYYY-MM-DD or ISO 8601). Inclusive.
        product_type: Product type attribute, e.g. 'S2MSI2A', 'IW_GRDH_1S',
            'OL_1_EFR____'.
        processing_level: Processing level attribute, e.g. 'S2MSI2A', 'L1'.
        satellite: Platform serial identifier ('A', 'B', 'C', 'D' or
            'Sentinel-2A' style labels).
        min_cloud_cover: Minimum cloud cover percentage (Sentinel-2/3 only).
        max_cloud_cover: Maximum cloud cover percentage (Sentinel-2/3 only).
        orbit_direction: 'ASCENDING' or 'DESCENDING' (Sentinel-1/3 only).
        relative_orbit_number: Relative orbit number filter.
        tile_id: Sentinel-2 tile identifier, e.g. '31UDQ'.
        operational_mode: e.g. 'IW', 'EW', 'WV' (Sentinel-1/3/6).
        polarisation: Sentinel-1 polarisation, e.g. 'VV', 'VH', 'HH', 'HV'.
        swath: Sentinel-1 subswath, e.g. 'IW1', 'IW2', 'IW3'.
        attributes: Extra attribute filters as name -> value equality
            (see get_mission_info and the catalogue Attributes endpoint).
        sort_order: 'newest' (default) or 'oldest'.
        max_results: Number of products to return (1-1000, default 20).
        offset: Number of matching products to skip (for pagination).
        include_total: Also return the exact total count (slower query).
        include_attributes: Include full product attributes in the output.

    Returns:
        Dict with 'products', 'returned_results', optional 'total_results',
        'warnings' and a 'query' summary. Each product includes its
        'download_url' for the full product archive.
    """
    app = get_app()
    catalogue = app.catalogue
    collection = collection_for(mission)
    mission_key = normalize_mission(mission)

    if not 1 <= max_results <= 1000:
        raise ValidationError("max_results must be between 1 and 1000")
    if offset < 0:
        raise ValidationError("offset must be >= 0")

    warnings: list[str] = []
    filter_parts: list[str] = [string_clause("Collection/Name", collection)]

    if start_date:
        filter_parts.append(
            f"ContentDate/Start ge {format_odata_datetime(start_date)}"
        )
    if end_date:
        filter_parts.append(
            f"ContentDate/Start le {format_odata_datetime(end_date, end_of_day=True)}"
        )

    wkt = geometry_to_wkt(geometry, geometry_type)
    filter_parts.append(intersects_filter(wkt))

    values: dict[str, Any] = {
        "product_type": product_type,
        "processing_level": processing_level,
        "satellite": normalize_satellite(satellite),
        "min_cloud_cover": min_cloud_cover,
        "max_cloud_cover": max_cloud_cover,
        "orbit_direction": orbit_direction.upper() if orbit_direction else None,
        "relative_orbit_number": relative_orbit_number,
        "tile_id": tile_id,
        "operational_mode": operational_mode.upper() if operational_mode else None,
        "polarisation": polarisation.upper() if polarisation else None,
        "swath": swath.upper() if swath else None,
    }

    for param, value in values.items():
        if value is None:
            continue
        attr_name, op = _CONVENIENCE_ATTRIBUTES[param]
        if attr_name not in ATTRIBUTE_TYPES[collection]:
            warnings.append(
                f"Filter {param}={value!r} ignored: attribute {attr_name!r} "
                f"does not exist for {collection}."
            )
            continue
        filter_parts.append(attribute_filter(collection, attr_name, value, op))

    for name, value in (attributes or {}).items():
        filter_parts.append(attribute_filter(collection, name, value, "eq"))

    order_by, descending = parse_sort(sort_order)

    page = await catalogue.search(
        "Products",
        filter_expr=join_filters(filter_parts),
        order_by=order_by,
        descending=descending,
        top=max_results,
        skip=offset,
        count=include_total,
        expand=["Attributes"],
    )

    products = [Product.from_odata(raw).to_dict(include_attributes=include_attributes) for raw in page["items"]]
    for item, raw in zip(products, page["items"], strict=True):
        item["download_url"] = catalogue.product_download_url(raw["Id"])
        item["native_archive_url"] = catalogue.product_zip_url(raw["Id"])

    result: dict[str, Any] = {
        "returned_results": len(products),
        "products": products,
        "mission": mission_key,
        "query": {
            "collection": collection,
            "geometry_wkt": wkt,
            "start_date": start_date,
            "end_date": end_date,
            "sort_order": sort_order,
            "offset": offset,
        },
    }
    if include_total:
        result["total_results"] = page["total"]
    if warnings:
        result["warnings"] = warnings
    return result


@guard
async def get_product_details(image_id: str) -> dict[str, Any]:
    """Get full metadata and download URLs for one product.

    Args:
        image_id: Product UUID or the exact product name
            (e.g. 'S2A_MSIL2A_20240601T105621_N0510_R094_T31UDQ_...SAFE').

    Returns:
        Dict with product metadata, attributes, assets and download URLs
        ('download_url' for the full archive, 'native_archive_url' for
        Sentinel-1 native format, 'quicklooks' for preview images).
    """
    app = get_app()
    catalogue = app.catalogue
    raw = await catalogue.get_product(image_id, expand=["Attributes", "Assets"])
    product = Product.from_odata(raw)

    data = product.detail_dict()
    data["download_url"] = catalogue.product_download_url(product.id)
    data["native_archive_url"] = catalogue.product_zip_url(product.id)
    data["native_archive_note"] = (
        "Sentinel-1 RAW/GRD/SLC products are available in native ($zip) "
        "format for one month after publication; other products are served "
        "as zip archives via download_url."
    )
    data["quicklooks"] = [
        {
            **asset.to_dict(),
            "download_url": asset.download_link
            or catalogue.asset_download_url(asset.id),
        }
        for asset in product.quicklook_assets()
    ]
    return data


@guard
async def get_recent_products(
    geometry: Any,
    mission: str = "sentinel-2",
    geometry_type: str | None = None,
    days_back: int = 7,
    max_results: int = 10,
) -> dict[str, Any]:
    """Get the most recent products for an area.

    Args:
        geometry: Area of interest (point, bbox, polygon ring, GeoJSON or WKT).
        mission: Mission key ('sentinel-1' ... 'sentinel-6').
        geometry_type: Optional hint: 'point', 'bbox' or 'polygon'.
        days_back: How many days back from now to look (1-365, default 7).
        max_results: Number of products to return (1-100).

    Returns:
        Dict with recent products, newest first.
    """
    if not 1 <= days_back <= 365:
        raise ValidationError("days_back must be between 1 and 365")
    if not 1 <= max_results <= 100:
        raise ValidationError("max_results must be between 1 and 100")

    now = datetime.now(UTC)
    start = now - timedelta(days=days_back)
    return await search_products(
        geometry=geometry,
        mission=mission,
        geometry_type=geometry_type,
        start_date=start.strftime("%Y-%m-%dT%H:%M:%SZ"),
        end_date=now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        sort_order="newest",
        max_results=max_results,
    )


@guard
async def check_coverage(
    geometry: Any,
    start_date: str,
    end_date: str,
    mission: str = "sentinel-2",
    geometry_type: str | None = None,
    group_by: str = "month",
    max_products: int = 2000,
) -> dict[str, Any]:
    """Analyse temporal coverage (image counts over time) for an area.

    Args:
        geometry: Area of interest (point, bbox, polygon ring, GeoJSON or WKT).
        start_date: Start of the analysis period (YYYY-MM-DD or ISO 8601).
        end_date: End of the analysis period (YYYY-MM-DD or ISO 8601).
        mission: Mission key ('sentinel-1' ... 'sentinel-6').
        geometry_type: Optional hint: 'point', 'bbox' or 'polygon'.
        group_by: Aggregation period: 'day', 'week', 'month' or 'year'.
        max_products: Maximum number of products to aggregate (1-10000).

    Returns:
        Dict with per-period image counts, average cloud cover (where the
        collection provides it), sample product names and a summary.
    """
    app = get_app()
    catalogue = app.catalogue
    collection = collection_for(mission)

    if group_by not in ("day", "week", "month", "year"):
        raise ValidationError("group_by must be 'day', 'week', 'month' or 'year'")
    if not 1 <= max_products <= 10000:
        raise ValidationError("max_products must be between 1 and 10000")

    filter_expr = join_filters(
        [
            string_clause("Collection/Name", collection),
            f"ContentDate/Start ge {format_odata_datetime(start_date)}",
            f"ContentDate/Start le {format_odata_datetime(end_date, end_of_day=True)}",
            intersects_filter(geometry_to_wkt(geometry, geometry_type)),
        ]
    )

    items = await catalogue.fetch_pages(
        "Products",
        filter_expr=filter_expr,
        order_by="ContentDate/Start",
        descending=False,
        max_items=max_products,
        expand=["Attributes"],
    )

    periods: dict[str, dict[str, Any]] = {}
    for raw in items:
        product = Product.from_odata(raw)
        when = product.sensing_start
        if when is None:
            continue
        if group_by == "day":
            key = when.strftime("%Y-%m-%d")
        elif group_by == "week":
            year, week, _ = when.isocalendar()
            key = f"{year}-W{week:02d}"
        elif group_by == "year":
            key = when.strftime("%Y")
        else:
            key = when.strftime("%Y-%m")

        bucket = periods.setdefault(
            key, {"image_count": 0, "cloud_cover_sum": 0.0, "cloud_cover_samples": 0}
        )
        bucket["image_count"] += 1
        cloud = product.cloud_cover
        if cloud is not None:
            bucket["cloud_cover_sum"] += cloud
            bucket["cloud_cover_samples"] += 1

    analysis = []
    for key in sorted(periods):
        bucket = periods[key]
        samples = bucket["cloud_cover_samples"]
        analysis.append(
            {
                "period": key,
                "image_count": bucket["image_count"],
                "average_cloud_cover": round(bucket["cloud_cover_sum"] / samples, 2)
                if samples
                else None,
            }
        )

    return {
        "mission": normalize_mission(mission),
        "group_by": group_by,
        "periods": analysis,
        "summary": {
            "total_images": len(items),
            "periods_covered": len(analysis),
            "truncated": len(items) >= max_products,
            "start_date": start_date,
            "end_date": end_date,
        },
    }


@guard
async def get_mission_info(mission: str | None = None) -> dict[str, Any]:
    """Get information about the supported Sentinel missions.

    Args:
        mission: Optional mission key. When omitted, all missions are listed.

    Returns:
        Dict with mission capabilities, sensors, applications and the
        corresponding catalogue collection name.
    """
    if mission is None:
        return {"missions": MISSION_INFO, "total_missions": len(MISSION_INFO)}
    key = normalize_mission(mission)
    return {"mission": {**MISSION_INFO[key], "key": key}}


TOOLS = [
    search_products,
    get_product_details,
    get_recent_products,
    check_coverage,
    get_mission_info,
]
