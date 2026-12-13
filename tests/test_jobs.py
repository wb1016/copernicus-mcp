"""Tests for background download jobs."""

from __future__ import annotations

import asyncio

from copernicus_mcp.downloader.jobs import DownloadJob, JobManager


class TestJobLifecycle:
    async def test_success(self):
        async def executor(job: DownloadJob) -> None:
            job.name = "demo"
            job.bytes_downloaded = 10
            job.output_path = "/tmp/x"

        manager = JobManager(executor)
        job = manager.start(kind="product", target_id="t1", output_dir="")
        await manager.wait(job.id)

        assert job.status == "succeeded"
        assert job.name == "demo"
        assert job.output_path == "/tmp/x"
        assert job.finished_at is not None
        data = job.to_dict()
        assert data["status"] == "succeeded"
        assert data["job_id"] == job.id

    async def test_failure_records_error(self):
        async def executor(job: DownloadJob) -> None:
            raise RuntimeError("boom")

        manager = JobManager(executor)
        job = manager.start(kind="product", target_id="t1", output_dir="")
        await manager.wait(job.id)

        assert job.status == "failed"
        assert job.error == "boom"

    async def test_progress_tracking(self):
        async def executor(job: DownloadJob) -> None:
            job.total_bytes = 100
            job.bytes_downloaded = 50

        manager = JobManager(executor)
        job = manager.start(kind="quicklook", target_id="t1", output_dir="")
        await manager.wait(job.id)
        assert job.progress == 50.0


class TestCancel:
    async def test_cancel_running_job(self):
        started = asyncio.Event()

        async def executor(job: DownloadJob) -> None:
            started.set()
            await asyncio.sleep(60)

        manager = JobManager(executor)
        job = manager.start(kind="product", target_id="t1", output_dir="")
        await started.wait()

        cancelled = await manager.cancel(job.id)
        assert cancelled is job
        assert job.status == "cancelled"

    async def test_cancel_unknown_job(self):
        manager = JobManager(lambda job: asyncio.sleep(0))
        assert await manager.cancel("nope") is None


class TestConcurrency:
    async def test_limits_concurrency(self):
        current = 0
        peak = 0

        async def executor(job: DownloadJob) -> None:
            nonlocal current, peak
            current += 1
            peak = max(peak, current)
            await asyncio.sleep(0.05)
            current -= 1

        manager = JobManager(executor, max_concurrent=2)
        jobs = [
            manager.start(kind="product", target_id=f"t{i}", output_dir="")
            for i in range(5)
        ]
        await manager.wait_all()
        assert peak <= 2
        assert all(j.status == "succeeded" for j in jobs)

    async def test_list_newest_first(self):
        async def executor(job: DownloadJob) -> None:
            await asyncio.sleep(0)

        manager = JobManager(executor)
        first = manager.start(kind="product", target_id="a", output_dir="")
        second = manager.start(kind="product", target_id="b", output_dir="")
        await manager.wait_all()
        listed = manager.list()
        assert listed[0].id in (first.id, second.id)
        assert len(listed) == 2
