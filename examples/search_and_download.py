#!/usr/bin/env python3
"""Example: search Sentinel-2 products and download a quicklook + product.

Runs against the live CDSE catalogue (search works without authentication;
downloads need COPERNICUS_* credentials in the environment).

Usage:
    python examples/search_and_download.py
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from copernicus_mcp.tools.bursts import search_bursts  # noqa: E402
from copernicus_mcp.tools.download import (  # noqa: E402
    download_quicklook,
    get_download_status,
    start_download,
)
from copernicus_mcp.tools.search import search_products  # noqa: E402


async def main() -> None:
    # 1. Search for low-cloud Sentinel-2 products over Paris in June 2024
    results = await search_products(
        geometry=[2.29, 48.85, 2.30, 48.86],
        geometry_type="bbox",
        mission="sentinel-2",
        start_date="2024-06-01",
        end_date="2024-06-30",
        max_cloud_cover=20,
        max_results=5,
        include_total=True,
    )
    print(f"Found {results['total_results']} matching products")
    for product in results["products"]:
        print(f"  cloud={product['cloud_cover']:.1f}%  {product['name']}")

    if not results["products"]:
        return
    image_id = results["products"][0]["id"]

    # 2. Download a quicklook (small, synchronous)
    try:
        quicklook = await download_quicklook(image_id, output_dir="example")
        print(f"Quicklook saved: {quicklook['file']} ({quicklook['size_bytes']} bytes)")
    except Exception as exc:  # noqa: BLE001 - demo script
        print(f"Quicklook download skipped: {exc}")

    # 3. Start a background download of the full product (requires auth)
    try:
        started = await start_download(image_id, kind="product", output_dir="example")
        job_id = started["job"]["job_id"]
        print(f"Download job {job_id} started")
        status = await get_download_status(job_id)
        print(f"Job status: {status['status']} (poll get_download_status for progress)")
    except Exception as exc:  # noqa: BLE001 - demo script
        print(f"Product download skipped: {exc}")

    # 4. Bonus: search Sentinel-1 SLC bursts over the same area
    bursts = await search_bursts(
        geometry=[2.29, 48.85, 2.30, 48.86],
        start_date="2024-08-01",
        end_date="2024-08-03",
        mode="IW",
        max_results=3,
        include_total=True,
    )
    print(f"Found {bursts['total_results']} bursts")
    for burst in bursts["bursts"]:
        print(f"  burst={burst['burst_id']} {burst['swath_identifier']} "
              f"{burst['polarisation_channels']} {burst['name']}")


if __name__ == "__main__":
    asyncio.run(main())
