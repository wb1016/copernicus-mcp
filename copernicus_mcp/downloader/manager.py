"""Streaming file downloads with resume support and checksum verification."""

from __future__ import annotations

import contextlib
import hashlib
import os
import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import httpx

from ..config import Settings
from ..errors import DownloadError, ValidationError

ProgressCallback = Callable[[int, int], None]

_UNSAFE_FILENAME_CHARS = re.compile(r'[\x00-\x1f<>:"|?*]')
_CONTENT_RANGE_TOTAL = re.compile(r"/\s*(\d+)\s*$")


def sanitize_filename(value: str) -> str:
    """Turn arbitrary metadata into a single safe path component."""
    name = value.strip().replace("/", "_").replace("\\", "_")
    name = _UNSAFE_FILENAME_CHARS.sub("_", name)
    name = name.lstrip("._ ")
    name = name.rstrip(". ")
    return name or "download"


def resolve_output_dir(settings: Settings, directory: str | None) -> Path:
    """Resolve ``directory`` inside the configured download root.

    The root (and the requested sub-directory) are created on demand. Paths
    that escape the root are rejected with :class:`ValidationError`.
    """
    root = settings.download_root.expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)
    if not directory:
        return root

    candidate = Path(directory).expanduser()
    if not candidate.is_absolute():
        candidate = root / candidate
    candidate = candidate.resolve()
    if not candidate.is_relative_to(root):
        raise ValidationError(
            f"destination must stay inside the download root {root} "
            f"(got {directory!r})"
        )
    candidate.mkdir(parents=True, exist_ok=True)
    return candidate


@dataclass(frozen=True, slots=True)
class DownloadResult:
    """Outcome of a completed download."""

    path: Path
    bytes_downloaded: int
    total_bytes: int
    checksum_verified: bool = False
    resumed: bool = False


def _int_header(response: httpx.Response, name: str) -> int:
    value = response.headers.get(name)
    if not value:
        return 0
    try:
        return int(value)
    except ValueError:
        return 0


def _content_range_total(value: str | None) -> int:
    if not value:
        return 0
    match = _CONTENT_RANGE_TOTAL.search(value)
    return int(match.group(1)) if match is not None else 0


class DownloadManager:
    """Streams HTTP responses to disk.

    Data is written to ``<name>.part`` first and atomically renamed when the
    transfer is complete. Existing partial files are resumed with a ``Range``
    request; if the server ignores the range the file is restarted safely.
    """

    CHUNK_SIZE = 1024 * 256

    def __init__(self, settings: Settings, client: httpx.AsyncClient) -> None:
        self.settings = settings
        self._client = client

    async def aclose(self) -> None:
        """Close the underlying HTTP client."""
        await self._client.aclose()

    async def download(
        self,
        url: str,
        destination: Path,
        *,
        headers: dict[str, str] | None = None,
        expected_md5: str | None = None,
        expected_size: int | None = None,
        progress: ProgressCallback | None = None,
    ) -> DownloadResult:
        """Download ``url`` to ``destination``.

        Args:
            url: Source URL.
            destination: Final path; a sibling ``.part`` file is used while
                the transfer is in progress.
            headers: Extra request headers (authorization, accept, ...).
            expected_md5: Optional MD5 digest for verification.
            expected_size: Optional final size in bytes.
            progress: Called with ``(bytes_downloaded, total_bytes)`` as data
                arrives. ``total_bytes`` is 0 when the size is unknown.

        Raises:
            DownloadError: On HTTP, size, checksum, or filesystem failures.
            ValidationError: When the destination directory cannot be created.
        """
        destination = Path(destination)
        try:
            destination.parent.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise ValidationError(
                f"Cannot create destination directory {destination.parent}: {exc}"
            ) from exc

        part_path = destination.with_name(f"{destination.name}.part")
        try:
            existing = part_path.stat().st_size if part_path.exists() else 0
        except OSError as exc:
            raise DownloadError(f"Cannot inspect partial file {part_path}: {exc}") from exc
        resumed = existing > 0

        request_headers = dict(headers or {})
        if resumed:
            request_headers["Range"] = f"bytes={existing}-"

        hasher = hashlib.md5() if expected_md5 else None
        try:
            async with self._client.stream(
                "GET", url, headers=request_headers
            ) as response:
                if response.status_code >= 400:
                    body = await response.aread()
                    detail = body.decode("utf-8", "replace")[:200]
                    suffix = f": {detail}" if detail else ""
                    raise DownloadError(
                        f"HTTP {response.status_code} for {url}{suffix}"
                    )

                if response.status_code == 206 and resumed:
                    append = True
                    total = _content_range_total(
                        response.headers.get("Content-Range")
                    ) or (existing + _int_header(response, "Content-Length"))
                else:
                    append = False
                    existing = 0
                    total = _int_header(response, "Content-Length")

                if expected_size:
                    total = expected_size

                if append and hasher is not None:
                    try:
                        with part_path.open("rb") as file:
                            for block in iter(lambda: file.read(1024 * 1024), b""):
                                hasher.update(block)
                    except OSError as exc:
                        raise DownloadError(
                            f"Cannot read partial file {part_path}: {exc}"
                        ) from exc

                done = existing
                if progress is not None:
                    progress(done, total)

                mode = "ab" if append else "wb"
                with part_path.open(mode) as file:
                    async for chunk in response.aiter_bytes(self.CHUNK_SIZE):
                        if not chunk:
                            continue
                        file.write(chunk)
                        if hasher is not None:
                            hasher.update(chunk)
                        done += len(chunk)
                        if progress is not None:
                            progress(done, total)
        except httpx.HTTPError as exc:
            raise DownloadError(f"Download failed for {url}: {exc}") from exc
        except OSError as exc:
            raise DownloadError(f"Cannot write {part_path}: {exc}") from exc

        try:
            final_size = part_path.stat().st_size
        except OSError as exc:
            raise DownloadError(f"Downloaded file {part_path} is missing: {exc}") from exc

        if expected_size is not None and final_size != expected_size:
            raise DownloadError(
                f"Size mismatch: expected {expected_size} bytes, got {final_size}"
            )

        checksum_verified = False
        if expected_md5 is not None:
            actual_md5 = hasher.hexdigest() if hasher is not None else ""
            if actual_md5.lower() != expected_md5.lower():
                with contextlib.suppress(OSError):
                    part_path.unlink(missing_ok=True)
                raise DownloadError(
                    f"Checksum mismatch: expected {expected_md5}, got {actual_md5}"
                )
            checksum_verified = True

        try:
            os.replace(part_path, destination)
        except OSError as exc:
            raise DownloadError(f"Cannot finalise {destination}: {exc}") from exc

        return DownloadResult(
            path=destination,
            bytes_downloaded=final_size,
            total_bytes=total if total > 0 else final_size,
            checksum_verified=checksum_verified,
            resumed=resumed and append,
        )
