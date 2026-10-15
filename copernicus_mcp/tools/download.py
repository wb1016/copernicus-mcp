"""Download tools (background jobs + quicklook convenience)."""

from __future__ import annotations

from typing import Any, Literal

from ..app import get_app
from ..errors import ValidationError
from ._common import guard

JobKindLiteral = Literal["product", "compressed", "quicklook"]


@guard
async def start_download(
    image_id: str,
    kind: JobKindLiteral = "product",
    output_dir: str | None = None,
    verify_checksum: bool = True,
) -> dict[str, Any]:
    """Start a background download job for a product.

    Downloads run in the background so this returns immediately; track the
    job with get_download_status. Requires authentication (token or
    credentials in the environment).

    Args:
        image_id: Product UUID or exact product name from search results.
        kind: 'product' for the standard zip archive, 'compressed' for the
            Sentinel-1 native-format archive ($zip, available for one month
            after publication), 'quicklook' for the preview image.
        output_dir: Optional directory relative to the download root
            (default: the download root).
        verify_checksum: Verify the MD5 checksum after download (product
            downloads only).

    Returns:
        Dict with the job status including 'job_id'.
    """
    app = get_app()
    if kind not in ("product", "compressed", "quicklook"):
        raise ValidationError("kind must be 'product', 'compressed' or 'quicklook'")

    # Validate the target early so the user gets an immediate error.
    await app.catalogue.get_product(image_id)

    job = app.jobs.start(
        kind=kind,
        target_id=image_id,
        output_dir=output_dir or "",
        verify_checksum=verify_checksum,
    )
    return {
        "job": job.to_dict(),
        "note": (
            "Use get_download_status(job_id) to poll progress and "
            "cancel_download(job_id) to abort."
        ),
    }


@guard
async def download_quicklook(
    image_id: str,
    output_dir: str | None = None,
) -> dict[str, Any]:
    """Download a product quicklook (preview image) synchronously.

    Quicklooks are small (typically 100 KB-1 MB) and complete within the tool
    call, which makes this the safe way to preview data.

    Args:
        image_id: Product UUID or exact product name.
        output_dir: Optional directory relative to the download root.

    Returns:
        Dict with the saved file path and size.
    """
    app = get_app()
    await app.catalogue.get_product(image_id)  # early validation

    job = app.jobs.start(
        kind="quicklook",
        target_id=image_id,
        output_dir=output_dir or "",
        verify_checksum=False,
    )
    await app.jobs.wait(job.id)

    if job.status != "succeeded":
        raise ValidationError(job.error or "Quicklook download failed")
    return {
        "success": True,
        "file": job.output_path,
        "size_bytes": job.bytes_downloaded,
        "name": job.name,
        "download_type": "quicklook",
        "job_id": job.id,
        "elapsed_seconds": job.elapsed_seconds,
    }


@guard
async def get_download_status(job_id: str) -> dict[str, Any]:
    """Get the status of a background download job.

    Args:
        job_id: Job identifier returned by start_download or download_burst.

    Returns:
        Dict with status ('queued', 'running', 'succeeded', 'failed',
        'cancelled'), progress percent, byte counts, speed, output path and
        error details if any.
    """
    app = get_app()
    job = app.jobs.get(job_id)
    if job is None:
        raise ValidationError(f"Unknown job id {job_id!r}")
    return job.to_dict()


@guard
async def list_download_jobs() -> dict[str, Any]:
    """List all background download jobs, newest first.

    Returns:
        Dict with a 'jobs' list (same fields as get_download_status).
    """
    app = get_app()
    return {"jobs": [job.to_dict() for job in app.jobs.list()]}


@guard
async def cancel_download(job_id: str) -> dict[str, Any]:
    """Cancel a queued or running background download.

    Partially downloaded data is kept as a .part file and can be resumed by
    starting the download again.

    Args:
        job_id: Job identifier returned by start_download or download_burst.

    Returns:
        Dict with the final job status.
    """
    app = get_app()
    job = await app.jobs.cancel(job_id)
    if job is None:
        raise ValidationError(f"Unknown job id {job_id!r}")
    return {
        "job": job.to_dict(),
        "note": "Partial data (if any) is kept as a .part file for resuming.",
    }


TOOLS = [
    start_download,
    download_quicklook,
    get_download_status,
    list_download_jobs,
    cancel_download,
]
