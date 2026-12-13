"""In-memory background job manager for downloads."""

from __future__ import annotations

import asyncio
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

JobExecutor = Callable[["DownloadJob"], Awaitable[None]]

TERMINAL_STATUSES = frozenset({"succeeded", "failed", "cancelled"})


def _iso(timestamp: float | None) -> str | None:
    if timestamp is None:
        return None
    return datetime.fromtimestamp(timestamp, UTC).isoformat().replace("+00:00", "Z")


@dataclass(slots=True)
class DownloadJob:
    """State for one queued or running download."""

    kind: str
    target_id: str
    output_dir: str = ""
    verify_checksum: bool = False
    id: str = field(default_factory=lambda: uuid.uuid4().hex)
    status: str = "queued"
    name: str = ""
    bytes_downloaded: int = 0
    total_bytes: int = 0
    output_path: str | None = None
    error: str | None = None
    checksum_verified: bool = False
    created_at: float = field(default_factory=time.time)
    started_at: float | None = None
    finished_at: float | None = None

    @property
    def progress(self) -> float:
        """Completion percentage (0-100)."""
        if self.total_bytes <= 0:
            return 0.0
        return round(min(self.bytes_downloaded * 100.0 / self.total_bytes, 100.0), 1)

    @property
    def elapsed_seconds(self) -> float:
        """Seconds spent running (or total runtime once finished)."""
        if self.started_at is None:
            return 0.0
        end = self.finished_at if self.finished_at is not None else time.time()
        return round(max(end - self.started_at, 0.0), 3)

    @property
    def speed_mbps(self) -> float:
        """Average throughput in MiB/s while running."""
        elapsed = self.elapsed_seconds
        if elapsed <= 0:
            return 0.0
        return round(self.bytes_downloaded / elapsed / (1024 * 1024), 3)

    def to_dict(self) -> dict[str, Any]:
        """Serialisable snapshot for MCP tool responses."""
        return {
            "job_id": self.id,
            "kind": self.kind,
            "target_id": self.target_id,
            "status": self.status,
            "name": self.name,
            "progress": self.progress,
            "bytes_downloaded": self.bytes_downloaded,
            "total_bytes": self.total_bytes,
            "speed_mbps": self.speed_mbps,
            "output_dir": self.output_dir,
            "output_path": self.output_path,
            "verify_checksum": self.verify_checksum,
            "checksum_verified": self.checksum_verified,
            "error": self.error,
            "created_at": _iso(self.created_at),
            "started_at": _iso(self.started_at),
            "finished_at": _iso(self.finished_at),
            "elapsed_seconds": self.elapsed_seconds,
        }


class JobManager:
    """Runs download jobs with bounded concurrency and cancellation."""

    def __init__(self, executor: JobExecutor, max_concurrent: int = 3) -> None:
        self._executor = executor
        self._semaphore = asyncio.Semaphore(max(1, int(max_concurrent)))
        self._jobs: dict[str, DownloadJob] = {}
        self._tasks: dict[str, asyncio.Task[None]] = {}

    def start(
        self,
        *,
        kind: str,
        target_id: str,
        output_dir: str = "",
        verify_checksum: bool = False,
    ) -> DownloadJob:
        """Queue a job and return it immediately."""
        job = DownloadJob(
            kind=kind,
            target_id=target_id,
            output_dir=output_dir,
            verify_checksum=verify_checksum,
        )
        self._jobs[job.id] = job
        self._tasks[job.id] = asyncio.create_task(self._run(job))
        return job

    def get(self, job_id: str) -> DownloadJob | None:
        """Return a job by id, or ``None`` when unknown."""
        return self._jobs.get(job_id)

    def list(self) -> list[DownloadJob]:
        """Return all jobs, newest first."""
        return list(reversed(self._jobs.values()))

    async def wait(self, job_id: str) -> DownloadJob | None:
        """Wait for a job to reach a terminal state."""
        job = self._jobs.get(job_id)
        if job is None:
            return None
        task = self._tasks.get(job_id)
        if task is not None:
            await asyncio.wait([task])
        return job

    async def wait_all(self) -> None:
        """Wait for every queued or running job."""
        while True:
            pending = [task for task in self._tasks.values() if not task.done()]
            if not pending:
                return
            await asyncio.gather(*pending, return_exceptions=True)

    async def cancel(self, job_id: str) -> DownloadJob | None:
        """Cancel a queued or running job.

        Returns:
            The job, or ``None`` when the id is unknown. Completed jobs are
            returned unchanged.
        """
        job = self._jobs.get(job_id)
        if job is None:
            return None
        if job.status in TERMINAL_STATUSES:
            return job

        job.status = "cancelled"
        job.finished_at = time.time()
        task = self._tasks.get(job_id)
        if task is not None and not task.done():
            task.cancel()
            await asyncio.wait([task])
        return job

    async def _run(self, job: DownloadJob) -> None:
        try:
            async with self._semaphore:
                if job.status == "cancelled":
                    return
                job.status = "running"
                job.started_at = time.time()
                try:
                    await self._executor(job)
                except asyncio.CancelledError:
                    job.status = "cancelled"
                    return
                except Exception as exc:  # noqa: BLE001 - recorded on the job
                    job.status = "failed"
                    job.error = str(exc) or exc.__class__.__name__
                    return
                if job.status != "cancelled":
                    job.status = "succeeded"
        except asyncio.CancelledError:
            job.status = "cancelled"
        finally:
            job.finished_at = job.finished_at or time.time()
            self._tasks.pop(job.id, None)
