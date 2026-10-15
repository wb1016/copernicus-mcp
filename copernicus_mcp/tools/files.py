"""Local file management tools (confined to the download root)."""

from __future__ import annotations

import time
from collections import defaultdict
from pathlib import Path
from typing import Any, Literal

from ..app import get_app
from ..errors import ValidationError
from ._common import guard, read_dir

FileKind = Literal["full", "quicklook", "compressed", "other"]


def _classify(path: Path) -> str:
    name = path.name.lower()
    if "quicklook" in name or name.endswith((".jpg", ".jpeg", ".png")):
        return "quicklook"
    if "compressed" in name or "native" in name:
        return "compressed"
    if name.endswith(".zip") or name.endswith(".part"):
        return "full"
    return "other"


@guard
async def list_downloaded_files(
    directory: str | None = None,
    file_type: FileKind | None = None,
    limit: int = 50,
) -> dict[str, Any]:
    """List downloaded files inside the download root.

    Args:
        directory: Sub-directory of the download root to scan (default: the
            download root itself).
        file_type: Optional filter: 'full', 'quicklook', 'compressed' or
            'other'.
        limit: Maximum number of files to return (1-1000, default 50).

    Returns:
        Dict with matching files (path, size, modification time) and totals.
    """
    app = get_app()
    if not 1 <= limit <= 1000:
        raise ValidationError("limit must be between 1 and 1000")
    if file_type is not None and file_type not in (
        "full",
        "quicklook",
        "compressed",
        "other",
    ):
        raise ValidationError(
            "file_type must be 'full', 'quicklook', 'compressed' or 'other'"
        )

    base = read_dir(app.settings, directory)
    if not base.exists():
        return {
            "directory": str(base),
            "files": [],
            "total_files": 0,
            "message": "Directory does not exist yet. Download something first.",
        }

    files: list[dict[str, Any]] = []
    total_size = 0
    for path in sorted(base.rglob("*")):
        if not path.is_file():
            continue
        kind = _classify(path)
        if file_type and kind != file_type:
            continue
        stat = path.stat()
        total_size += stat.st_size
        if len(files) < limit:
            files.append(
                {
                    "filename": path.name,
                    "path": str(path),
                    "size_bytes": stat.st_size,
                    "size_mb": round(stat.st_size / (1024 * 1024), 3),
                    "file_type": kind,
                    "modified": time.strftime(
                        "%Y-%m-%dT%H:%M:%SZ", time.gmtime(stat.st_mtime)
                    ),
                }
            )

    return {
        "directory": str(base),
        "files": files,
        "returned_files": len(files),
        "total_size_mb": round(total_size / (1024 * 1024), 3),
        "file_type_filter": file_type,
    }


@guard
async def get_download_statistics(directory: str | None = None) -> dict[str, Any]:
    """Get statistics about downloaded files.

    Args:
        directory: Sub-directory of the download root to analyse (default:
            the download root).

    Returns:
        Dict with totals and breakdowns by file type, mission and month.
    """
    app = get_app()
    base = read_dir(app.settings, directory)
    if not base.exists():
        return {
            "directory": str(base),
            "message": "Directory does not exist yet.",
            "total_files": 0,
        }

    by_type: dict[str, dict[str, Any]] = defaultdict(lambda: {"count": 0, "size_bytes": 0})
    by_mission: dict[str, dict[str, Any]] = defaultdict(lambda: {"count": 0, "size_bytes": 0})
    by_month: dict[str, dict[str, Any]] = defaultdict(lambda: {"count": 0, "size_bytes": 0})

    total_files = 0
    total_size = 0
    newest: dict[str, Any] | None = None
    oldest: dict[str, Any] | None = None

    for path in base.rglob("*"):
        if not path.is_file():
            continue
        stat = path.stat()
        total_files += 1
        total_size += stat.st_size

        kind = _classify(path)
        by_type[kind]["count"] += 1
        by_type[kind]["size_bytes"] += stat.st_size

        mission = "unknown"
        lower = path.name.lower()
        for key in ("sentinel-1", "sentinel-2", "sentinel-3", "sentinel-5p", "sentinel-6"):
            if key.replace("-", "_") in lower or key in lower:
                mission = key
                break
        by_mission[mission]["count"] += 1
        by_mission[mission]["size_bytes"] += stat.st_size

        month = time.strftime("%Y-%m", time.gmtime(stat.st_mtime))
        by_month[month]["count"] += 1
        by_month[month]["size_bytes"] += stat.st_size

        entry = {
            "filename": path.name,
            "size_bytes": stat.st_size,
            "modified": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(stat.st_mtime)),
            "mtime": stat.st_mtime,
        }
        if newest is None or stat.st_mtime > newest["mtime"]:
            newest = entry
        if oldest is None or stat.st_mtime < oldest["mtime"]:
            oldest = entry

    for bucket in (by_type, by_mission, by_month):
        for value in bucket.values():
            value["size_mb"] = round(value["size_bytes"] / (1024 * 1024), 3)

    if newest:
        newest = {k: v for k, v in newest.items() if k != "mtime"}
    if oldest:
        oldest = {k: v for k, v in oldest.items() if k != "mtime"}

    return {
        "directory": str(base),
        "total_files": total_files,
        "total_size_mb": round(total_size / (1024 * 1024), 3),
        "average_file_size_mb": round(total_size / max(total_files, 1) / (1024 * 1024), 3),
        "by_file_type": dict(by_type),
        "by_mission": dict(by_mission),
        "by_month": dict(by_month),
        "newest_file": newest,
        "oldest_file": oldest,
    }


@guard
async def cleanup_downloads(
    directory: str | None = None,
    older_than_days: int | None = None,
    max_size_mb: float | None = None,
    file_type: FileKind | None = None,
    dry_run: bool = True,
) -> dict[str, Any]:
    """Delete old or excess downloaded files (dry-run by default).

    Args:
        directory: Sub-directory of the download root to clean (default: the
            download root).
        older_than_days: Delete files not modified for this many days.
        max_size_mb: Keep the total size under this many MB by deleting the
            oldest files first.
        file_type: Restrict deletion to one type: 'full', 'quicklook',
            'compressed' or 'other'.
        dry_run: When True (default) only report what would be deleted.

    Returns:
        Dict with the files selected for deletion and space to be freed.
    """
    app = get_app()
    if older_than_days is None and max_size_mb is None:
        raise ValidationError("Provide older_than_days or max_size_mb")
    if older_than_days is not None and older_than_days < 0:
        raise ValidationError("older_than_days must be >= 0")

    base = read_dir(app.settings, directory)
    if not base.exists():
        return {
            "directory": str(base),
            "dry_run": dry_run,
            "message": "Directory does not exist yet.",
            "deleted_files": [],
        }

    candidates: list[dict[str, Any]] = []
    for path in base.rglob("*"):
        if not path.is_file():
            continue
        kind = _classify(path)
        if file_type and kind != file_type:
            continue
        stat = path.stat()
        age_days = (time.time() - stat.st_mtime) / 86400
        candidates.append(
            {
                "path": path,
                "filename": path.name,
                "size_bytes": stat.st_size,
                "age_days": round(age_days, 2),
                "_age_days_raw": age_days,
                "mtime": stat.st_mtime,
            }
        )

    selected: list[dict[str, Any]] = []
    if older_than_days is not None:
        selected = [c for c in candidates if c["_age_days_raw"] > older_than_days]
    else:
        total_mb = sum(c["size_bytes"] for c in candidates) / (1024 * 1024)
        if total_mb > (max_size_mb or 0):
            for candidate in sorted(candidates, key=lambda c: c["mtime"]):
                if total_mb <= (max_size_mb or 0):
                    break
                selected.append(candidate)
                total_mb -= candidate["size_bytes"] / (1024 * 1024)

    deleted: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []
    for candidate in selected:
        record = {
            "filename": candidate["filename"],
            "size_bytes": candidate["size_bytes"],
            "age_days": candidate["age_days"],
        }
        if dry_run:
            record["would_delete"] = True
        else:
            try:
                candidate["path"].unlink()
            except OSError as exc:
                errors.append({"filename": candidate["filename"], "error": str(exc)})
                continue
        deleted.append(record)

    freed = sum(c["size_bytes"] for c in selected)
    return {
        "directory": str(base),
        "dry_run": dry_run,
        "criteria": {
            "older_than_days": older_than_days,
            "max_size_mb": max_size_mb,
            "file_type": file_type,
        },
        "files": deleted,
        "summary": {
            "files_scanned": len(candidates),
            "files_affected": len(deleted),
            "size_to_free_mb": round(freed / (1024 * 1024), 3),
            "errors": errors,
        },
    }


TOOLS = [list_downloaded_files, get_download_statistics, cleanup_downloads]
