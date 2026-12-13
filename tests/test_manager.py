"""Tests for the streaming download manager."""

from __future__ import annotations

import hashlib

import httpx
import pytest

from copernicus_mcp.downloader.manager import (
    DownloadManager,
    resolve_output_dir,
    sanitize_filename,
)
from copernicus_mcp.errors import DownloadError, ValidationError


def make_manager(handler, settings) -> DownloadManager:
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return DownloadManager(settings, client)


class TestHelpers:
    def test_sanitize_filename(self):
        assert sanitize_filename("S2A_MSIL2A_x.SAFE") == "S2A_MSIL2A_x.SAFE"
        assert sanitize_filename("../../etc/passwd") == "etc_passwd"
        assert sanitize_filename("") == "download"

    def test_resolve_output_dir_confinement(self, settings):
        root = resolve_output_dir(settings, None)
        assert root.exists()
        sub = resolve_output_dir(settings, "s1")
        assert sub.is_relative_to(root)
        with pytest.raises(ValidationError):
            resolve_output_dir(settings, "../../escape")


class TestDownload:
    async def test_simple_download(self, settings, tmp_path):
        content = b"sentinel-data" * 100

        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, content=content)

        manager = make_manager(handler, settings)
        dest = tmp_path / "out.zip"
        progress = []

        result = await manager.download(
            "https://download.example/x",
            dest,
            headers={},
            progress=lambda done, total: progress.append((done, total)),
        )

        assert dest.read_bytes() == content
        assert result.bytes_downloaded == len(content)
        assert progress  # progress was reported
        assert not (tmp_path / "out.zip.part").exists()

    async def test_md5_verification_pass(self, settings, tmp_path):
        content = b"abc"
        md5 = hashlib.md5(content).hexdigest()

        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, content=content)

        manager = make_manager(handler, settings)
        result = await manager.download(
            "https://download.example/x",
            tmp_path / "out.zip",
            headers={},
            expected_md5=md5,
        )
        assert result.checksum_verified is True

    async def test_md5_verification_fail(self, settings, tmp_path):
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, content=b"abc")

        manager = make_manager(handler, settings)
        with pytest.raises(DownloadError, match="Checksum mismatch"):
            await manager.download(
                "https://download.example/x",
                tmp_path / "out.zip",
                headers={},
                expected_md5="0" * 32,
            )
        assert not (tmp_path / "out.zip").exists()

    async def test_resume_with_range(self, settings, tmp_path):
        content = b"0123456789"
        part = tmp_path / "out.zip.part"
        part.write_bytes(content[:4])
        seen_ranges = []

        def handler(request: httpx.Request) -> httpx.Response:
            range_header = request.headers.get("Range")
            seen_ranges.append(range_header)
            if range_header == "bytes=4-":
                return httpx.Response(
                    206,
                    content=content[4:],
                    headers={"Content-Range": f"bytes 4-9/{len(content)}"},
                )
            return httpx.Response(200, content=content)

        manager = make_manager(handler, settings)
        result = await manager.download(
            "https://download.example/x",
            tmp_path / "out.zip",
            headers={},
        )
        assert seen_ranges == ["bytes=4-"]
        assert (tmp_path / "out.zip").read_bytes() == content
        assert result.bytes_downloaded == len(content)

    async def test_http_error(self, settings, tmp_path):
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(404, json={"detail": "not found"})

        manager = make_manager(handler, settings)
        with pytest.raises(DownloadError, match="404"):
            await manager.download(
                "https://download.example/x",
                tmp_path / "out.zip",
                headers={},
            )

    async def test_size_mismatch_keeps_partial(self, settings, tmp_path):
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, content=b"short")

        manager = make_manager(handler, settings)
        with pytest.raises(DownloadError, match="Size mismatch"):
            await manager.download(
                "https://download.example/x",
                tmp_path / "out.zip",
                headers={},
                expected_size=1000,
            )
        assert (tmp_path / "out.zip.part").exists()
