"""Typed models for CDSE OData payloads."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


def _parse_dt(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return value
    if isinstance(value, str) and value:
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
    return None


def _iso(value: datetime | None) -> str | None:
    return value.isoformat().replace("+00:00", "Z") if value else None


class Checksum(BaseModel):
    """A product checksum entry (typically MD5 and BLAKE3)."""

    algorithm: str = "MD5"
    value: str = ""

    @classmethod
    def from_odata(cls, raw: Any) -> list[Checksum]:
        """Parse the ``Checksum`` field which is a list of checksum objects."""
        result: list[Checksum] = []
        if isinstance(raw, list):
            for item in raw:
                if isinstance(item, dict) and item.get("Value"):
                    result.append(
                        cls(
                            algorithm=str(item.get("Algorithm", "MD5")),
                            value=str(item["Value"]),
                        )
                    )
        elif isinstance(raw, dict) and raw.get("Value"):
            result.append(
                cls(
                    algorithm=str(raw.get("Algorithm", "MD5")),
                    value=str(raw["Value"]),
                )
            )
        elif isinstance(raw, str) and raw:
            result.append(cls(value=raw))
        return result

    def to_dict(self) -> dict[str, str]:
        return {"algorithm": self.algorithm, "value": self.value}


class Asset(BaseModel):
    """A product asset (quicklook, thumbnail, ...)."""

    id: str = ""
    type: str = ""
    name: str = ""
    content_type: str = ""
    content_length: int = 0
    download_link: str = ""

    @classmethod
    def from_odata(cls, raw: dict[str, Any]) -> Asset:
        return cls(
            id=str(raw.get("Id", "")),
            type=str(raw.get("Type", "")),
            name=str(raw.get("Name") or ""),
            content_type=str(raw.get("ContentType") or ""),
            content_length=int(raw.get("ContentLength") or 0),
            download_link=str(raw.get("DownloadLink") or ""),
        )

    @property
    def is_quicklook(self) -> bool:
        if self.type.upper() == "QUICKLOOK":
            return True
        name = self.name.lower()
        return (
            "quicklook" in name
            or "preview" in name
            or self.content_type.startswith("image/")
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "type": self.type,
            "name": self.name,
            "content_type": self.content_type,
            "content_length": self.content_length,
            "download_link": self.download_link,
        }


class Product(BaseModel):
    """A catalogue product (Sentinel data product)."""

    id: str
    name: str
    collection: str = ""
    content_type: str = ""
    content_length: int = 0
    s3_path: str = ""
    sensing_start: datetime | None = None
    sensing_end: datetime | None = None
    publication_date: datetime | None = None
    modification_date: datetime | None = None
    online: bool = True
    checksums: list[Checksum] = Field(default_factory=list)
    attributes: dict[str, Any] = Field(default_factory=dict)
    assets: list[Asset] = Field(default_factory=list)
    geo_footprint: dict[str, Any] | None = None

    @classmethod
    def from_odata(cls, raw: dict[str, Any]) -> Product:
        """Build a product from an OData ``Products`` payload."""
        content_date = raw.get("ContentDate") or {}
        attributes: dict[str, Any] = {}
        for attr in raw.get("Attributes") or []:
            if isinstance(attr, dict) and attr.get("Name") is not None:
                attributes[str(attr["Name"])] = attr.get("Value")
        assets = [
            Asset.from_odata(a) for a in (raw.get("Assets") or []) if isinstance(a, dict)
        ]
        s3_path = str(raw.get("S3Path", ""))
        return cls(
            id=str(raw.get("Id", "")),
            name=str(raw.get("Name", "")),
            content_type=str(raw.get("ContentType", "")),
            content_length=int(raw.get("ContentLength") or 0),
            s3_path=s3_path,
            sensing_start=_parse_dt(content_date.get("Start")),
            sensing_end=_parse_dt(content_date.get("End")),
            publication_date=_parse_dt(raw.get("PublicationDate")),
            modification_date=_parse_dt(raw.get("ModificationDate")),
            online=bool(raw.get("Online", True)),
            checksums=Checksum.from_odata(raw.get("Checksum")),
            attributes=attributes,
            assets=assets,
            geo_footprint=raw.get("GeoFootprint"),
        )

    # -- convenience accessors ---------------------------------------------

    @property
    def product_type(self) -> str | None:
        value = self.attributes.get("productType")
        return str(value) if value is not None else None

    @property
    def processing_level(self) -> str | None:
        value = self.attributes.get("processingLevel")
        return str(value) if value is not None else None

    @property
    def cloud_cover(self) -> float | None:
        value = self.attributes.get("cloudCover")
        try:
            return float(value) if value is not None else None
        except (TypeError, ValueError):
            return None

    @property
    def satellite(self) -> str | None:
        value = self.attributes.get("platformSerialIdentifier")
        return str(value) if value is not None else None

    def quicklook_assets(self) -> list[Asset]:
        return [a for a in self.assets if a.is_quicklook and a.id]

    # -- serialization ------------------------------------------------------

    def to_dict(self, *, include_attributes: bool = False) -> dict[str, Any]:
        """Compact dict for tool responses."""
        data: dict[str, Any] = {
            "id": self.id,
            "name": self.name,
            "product_type": self.product_type,
            "processing_level": self.processing_level,
            "satellite": self.satellite,
            "sensing_start": _iso(self.sensing_start),
            "sensing_end": _iso(self.sensing_end),
            "publication_date": _iso(self.publication_date),
            "size_mb": round(self.content_length / (1024 * 1024), 2)
            if self.content_length
            else None,
            "online": self.online,
            "cloud_cover": self.cloud_cover,
            "s3_path": self.s3_path,
            "checksums": [c.to_dict() for c in self.checksums],
        }
        if self.assets:
            data["quicklooks"] = [a.to_dict() for a in self.quicklook_assets()]
        if include_attributes:
            data["attributes"] = self.attributes
        return data

    def detail_dict(self) -> dict[str, Any]:
        """Full dict for ``get_product_details``."""
        data = self.to_dict(include_attributes=True)
        data["collection"] = self.attributes.get("platformShortName")
        data["content_type"] = self.content_type
        data["modification_date"] = _iso(self.modification_date)
        data["geo_footprint"] = self.geo_footprint
        data["assets"] = [a.to_dict() for a in self.assets]
        return data


class Burst(BaseModel):
    """A Sentinel-1 SLC burst product."""

    id: str
    name: str = ""
    s3_path: str = ""
    sensing_start: datetime | None = None
    sensing_end: datetime | None = None
    parent_product_id: str = ""
    parent_product_name: str = ""
    parent_product_type: str = ""
    burst_id: int | None = None
    absolute_burst_id: int | None = None
    azimuth_time: datetime | None = None
    azimuth_anx_time: float | None = None
    swath_identifier: str = ""
    relative_orbit_number: int | None = None
    orbit_direction: str = ""
    platform_serial_identifier: str = ""
    polarisation_channels: str = ""
    operational_mode: str = ""
    datatake_id: int | None = None
    byte_offset: int | None = None
    lines: int | None = None
    lines_per_burst: int | None = None
    samples_per_burst: int | None = None
    geo_footprint: dict[str, Any] | None = None

    @classmethod
    def from_odata(cls, raw: dict[str, Any]) -> Burst:
        """Build a burst from an OData ``Bursts`` payload."""
        content_date = raw.get("ContentDate") or {}
        return cls(
            id=str(raw.get("Id", "")),
            name=str(raw.get("Name", "")),
            s3_path=str(raw.get("S3Path", "")),
            sensing_start=_parse_dt(content_date.get("Start")),
            sensing_end=_parse_dt(content_date.get("End")),
            parent_product_id=str(raw.get("ParentProductId", "")),
            parent_product_name=str(raw.get("ParentProductName", "")),
            parent_product_type=str(raw.get("ParentProductType", "")),
            burst_id=raw.get("BurstId"),
            absolute_burst_id=raw.get("AbsoluteBurstId"),
            azimuth_time=_parse_dt(raw.get("AzimuthTime")),
            azimuth_anx_time=raw.get("AzimuthAnxTime"),
            swath_identifier=str(raw.get("SwathIdentifier", "")),
            relative_orbit_number=raw.get("RelativeOrbitNumber"),
            orbit_direction=str(raw.get("OrbitDirection", "")),
            platform_serial_identifier=str(raw.get("PlatformSerialIdentifier", "")),
            polarisation_channels=str(raw.get("PolarisationChannels", "")),
            operational_mode=str(raw.get("OperationalMode", "")),
            datatake_id=raw.get("DatatakeID"),
            byte_offset=raw.get("ByteOffset"),
            lines=raw.get("Lines"),
            lines_per_burst=raw.get("LinesPerBurst"),
            samples_per_burst=raw.get("SamplesPerBurst"),
            geo_footprint=raw.get("GeoFootprint"),
        )

    def to_dict(self) -> dict[str, Any]:
        """Compact dict for tool responses."""
        return {
            "id": self.id,
            "name": self.name,
            "burst_id": self.burst_id,
            "absolute_burst_id": self.absolute_burst_id,
            "parent_product_id": self.parent_product_id,
            "parent_product_name": self.parent_product_name,
            "parent_product_type": self.parent_product_type,
            "sensing_start": _iso(self.sensing_start),
            "sensing_end": _iso(self.sensing_end),
            "azimuth_time": _iso(self.azimuth_time),
            "swath_identifier": self.swath_identifier,
            "polarisation_channels": self.polarisation_channels,
            "operational_mode": self.operational_mode,
            "orbit_direction": self.orbit_direction,
            "relative_orbit_number": self.relative_orbit_number,
            "platform_serial_identifier": self.platform_serial_identifier,
            "datatake_id": self.datatake_id,
            "byte_offset": self.byte_offset,
            "lines": self.lines,
            "lines_per_burst": self.lines_per_burst,
            "samples_per_burst": self.samples_per_burst,
            "s3_path": self.s3_path,
        }

    def detail_dict(self) -> dict[str, Any]:
        data = self.to_dict()
        data["azimuth_anx_time"] = self.azimuth_anx_time
        data["geo_footprint"] = self.geo_footprint
        data["download"] = {
            "method": "on-demand extraction (zip)",
            "endpoint": f"Bursts({self.id})/$value",
            "note": (
                "Use the download_burst tool; the service extracts the burst "
                "from the parent product on demand and returns a zip archive."
            ),
        }
        return data
