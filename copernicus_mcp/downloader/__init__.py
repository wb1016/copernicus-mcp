"""Download engine: streaming manager, background jobs, and job executor."""

from __future__ import annotations

from .jobs import DownloadJob, JobManager
from .manager import (
    DownloadManager,
    DownloadResult,
    ProgressCallback,
    resolve_output_dir,
    sanitize_filename,
)
from .service import DownloadService

__all__ = [
    "DownloadJob",
    "DownloadManager",
    "DownloadResult",
    "DownloadService",
    "JobManager",
    "ProgressCallback",
    "resolve_output_dir",
    "sanitize_filename",
]
