"""Shared helpers for MCP tool implementations."""

from __future__ import annotations

import functools
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from fastmcp.exceptions import ToolError

from ..config import Settings
from ..errors import CopernicusError, ValidationError


def guard[F: Callable[..., Awaitable[Any]]](fn: F) -> F:
    """Convert package errors into MCP tool errors."""

    @functools.wraps(fn)
    async def wrapper(*args: Any, **kwargs: Any) -> Any:
        try:
            return await fn(*args, **kwargs)
        except CopernicusError as exc:
            raise ToolError(str(exc)) from exc

    return wrapper  # type: ignore[return-value]


def parse_sort(sort_order: str) -> tuple[str, bool]:
    """Map a friendly sort label to (order_by, descending)."""
    normalized = (sort_order or "newest").strip().lower()
    if normalized in ("newest", "desc", "descending"):
        return "ContentDate/Start", True
    if normalized in ("oldest", "asc", "ascending"):
        return "ContentDate/Start", False
    raise ValidationError("sort_order must be 'newest' or 'oldest'")


def normalize_satellite(value: str | None) -> str | None:
    """Normalize satellite labels to platform serial identifiers.

    ``'sentinel-2a'``, ``'S2A'``, ``'2a'`` and ``'A'`` all become ``'A'``.
    """
    if value is None:
        return None
    text = value.strip().upper()
    if len(text) == 1 and text.isalpha():
        return text
    if "SENTINEL-" in text:
        text = text.split("SENTINEL-", 1)[1]
    if text[:2] in ("S1", "S2", "S3", "S5", "S6") and len(text) >= 3:
        text = text[2:]
    if text[:1].isdigit() and len(text) >= 2 and text[1].isalpha():
        text = text[1:]
    if len(text) == 1 and text.isalpha():
        return text
    raise ValidationError(
        f"Cannot interpret satellite {value!r}; use 'A', 'B', 'C', 'D' or "
        "'Sentinel-2A' style labels"
    )


def read_dir(settings: Settings, directory: str | None) -> Path:
    """Resolve an existing directory inside the download root (read-only)."""
    root = settings.download_root.expanduser().resolve()
    if not directory:
        return root
    candidate = (
        Path(directory).resolve()
        if Path(directory).is_absolute()
        else (root / directory).resolve()
    )
    if not candidate.is_relative_to(root):
        raise ValidationError(
            f"directory must stay inside the download root {root} "
            f"(got {directory!r})"
        )
    return candidate
