"""Pure builders for CDSE OData queries.

Everything in this module is side-effect free and unit-testable. The filter
syntax follows the official CDSE OData documentation:

* spatial: ``OData.CSC.Intersects(area=geography'SRID=4326;WKT')``
* attributes:
  ``Attributes/OData.CSC.StringAttribute/any(att:att/Name eq 'x' and
  att/OData.CSC.StringAttribute/Value eq 'y')``
* datetimes: ``2022-05-03T00:00:00.000Z``
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping
from datetime import UTC, date, datetime
from typing import Any

import shapely
from shapely.geometry import shape as shapely_shape

from ..errors import ValidationError

# --------------------------------------------------------------------------
# Missions and collections (Sentinel only)
# --------------------------------------------------------------------------

MISSIONS: dict[str, str] = {
    "sentinel-1": "SENTINEL-1",
    "sentinel-2": "SENTINEL-2",
    "sentinel-3": "SENTINEL-3",
    "sentinel-5p": "SENTINEL-5P",
    "sentinel-6": "SENTINEL-6",
}

MISSION_ALIASES: dict[str, str] = {
    "s1": "sentinel-1",
    "s2": "sentinel-2",
    "s3": "sentinel-3",
    "s5p": "sentinel-5p",
    "s5": "sentinel-5p",
    "s6": "sentinel-6",
    "sentinel1": "sentinel-1",
    "sentinel2": "sentinel-2",
    "sentinel3": "sentinel-3",
    "sentinel5p": "sentinel-5p",
    "sentinel6": "sentinel-6",
}


def normalize_mission(mission: str) -> str:
    """Return the canonical mission key for ``mission``.

    Raises:
        ValidationError: when the mission is unknown (non-Sentinel missions
            such as CCM or CLMS are intentionally unsupported).
    """
    key = mission.strip().lower()
    key = MISSION_ALIASES.get(key, key)
    if key not in MISSIONS:
        raise ValidationError(
            f"Unknown mission {mission!r}. Supported missions: "
            + ", ".join(sorted(MISSIONS))
        )
    return key


def collection_for(mission: str) -> str:
    """Return the OData collection name for a mission key or label."""
    return MISSIONS[normalize_mission(mission)]


# --------------------------------------------------------------------------
# Attribute registry (types verified against /odata/v1/Attributes(<collection>))
# --------------------------------------------------------------------------

ATTRIBUTE_TYPES: dict[str, dict[str, str]] = {
    "SENTINEL-1": {
        "productType": "String",
        "productClass": "String",
        "processingLevel": "String",
        "operationalMode": "String",
        "swathIdentifier": "String",
        "polarisationChannels": "String",
        "orbitDirection": "String",
        "timeliness": "String",
        "platformSerialIdentifier": "String",
        "platformShortName": "String",
        "instrumentShortName": "String",
        "processingBaseline": "String",
        "processingCenter": "String",
        "processorVersion": "String",
        "relativeOrbitNumber": "Integer",
        "orbitNumber": "Integer",
        "datatakeID": "Integer",
        "cycleNumber": "Integer",
        "sliceNumber": "Integer",
        "totalSlices": "Integer",
        "processingDate": "DateTimeOffset",
    },
    "SENTINEL-2": {
        "productType": "String",
        "processingLevel": "String",
        "operationalMode": "String",
        "tileId": "String",
        "qualityStatus": "String",
        "platformSerialIdentifier": "String",
        "platformShortName": "String",
        "instrumentShortName": "String",
        "processingBaseline": "String",
        "processingCenter": "String",
        "processorVersion": "String",
        "granuleIdentifier": "String",
        "datastripId": "String",
        "productGroupId": "String",
        "cloudCover": "Double",
        "relativeOrbitNumber": "Integer",
        "orbitNumber": "Integer",
        "lastOrbitNumber": "Integer",
        "processingDate": "DateTimeOffset",
    },
    "SENTINEL-3": {
        "productType": "String",
        "processingLevel": "String",
        "operationalMode": "String",
        "orbitDirection": "String",
        "lastOrbitDirection": "String",
        "timeliness": "String",
        "baselineCollection": "String",
        "platformSerialIdentifier": "String",
        "platformShortName": "String",
        "instrumentShortName": "String",
        "processingBaseline": "String",
        "processingCenter": "String",
        "processorVersion": "String",
        "cloudCover": "Double",
        "relativeOrbitNumber": "Integer",
        "orbitNumber": "Integer",
        "cycleNumber": "Integer",
        "processingDate": "DateTimeOffset",
    },
    "SENTINEL-5P": {
        "productType": "String",
        "processingLevel": "String",
        "productClass": "String",
        "processingMode": "String",
        "acquisitionType": "String",
        "qualityStatus": "String",
        "platformSerialIdentifier": "String",
        "platformShortName": "String",
        "instrumentShortName": "String",
        "processingBaseline": "String",
        "processingCenter": "String",
        "processorVersion": "String",
        "orbitNumber": "Integer",
        "processingDate": "DateTimeOffset",
    },
    "SENTINEL-6": {
        "productType": "String",
        "processingLevel": "String",
        "operationalMode": "String",
        "timeliness": "String",
        "source": "String",
        "authority": "String",
        "platformSerialIdentifier": "String",
        "platformShortName": "String",
        "instrumentShortName": "String",
        "processingBaseline": "String",
        "processingCenter": "String",
        "processorVersion": "String",
        "spatialResolution": "Integer",
        "orbitNumber": "Integer",
        "relativeOrbitNumber": "Integer",
        "processingDate": "DateTimeOffset",
    },
}

_ATTRIBUTE_ODATA_TYPE = {
    "String": "StringAttribute",
    "Integer": "IntegerAttribute",
    "Double": "DoubleAttribute",
    "DateTimeOffset": "DateTimeOffsetAttribute",
}

_SUPPORTED_OPS = {"eq", "ne", "lt", "le", "gt", "ge"}


# --------------------------------------------------------------------------
# Literals
# --------------------------------------------------------------------------


def escape_odata_string(value: str) -> str:
    """Escape a string for use inside single-quoted OData literals."""
    return value.replace("'", "''")


def format_odata_datetime(value: str | datetime | date, *, end_of_day: bool = False) -> str:
    """Format a date/datetime as an OData UTC literal.

    Accepts ``YYYY-MM-DD``, ISO 8601 timestamps (with or without ``Z`` or a
    UTC offset), :class:`~datetime.date` and :class:`~datetime.datetime`.
    Naive datetimes are interpreted as UTC. Date-only ``end_of_day`` values
    become ``23:59:59.999Z`` so ranges are inclusive.

    Raises:
        ValidationError: when the value cannot be parsed.
    """
    if isinstance(value, datetime):
        dt = value
    elif isinstance(value, date):
        dt = datetime(
            value.year, value.month, value.day, tzinfo=UTC
        )
        if end_of_day:
            dt = dt.replace(hour=23, minute=59, second=59, microsecond=999000)
    elif isinstance(value, str):
        text = value.strip()
        if not text:
            raise ValidationError("Empty date string")
        # datetime.fromisoformat also accepts date-only strings in 3.11+;
        # detect them so end_of_day works predictably.
        date_only = len(text) == 10 and text[4] == "-" and text[7] == "-"
        try:
            dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            try:
                parsed_date = date.fromisoformat(text)
            except ValueError as exc:
                raise ValidationError(
                    f"Invalid date {value!r}; use YYYY-MM-DD or ISO 8601"
                ) from exc
            dt = datetime(
                parsed_date.year,
                parsed_date.month,
                parsed_date.day,
                tzinfo=UTC,
            )
            date_only = True
        if date_only and end_of_day:
            dt = dt.replace(hour=23, minute=59, second=59, microsecond=999000)
    else:
        raise ValidationError(f"Unsupported date value: {value!r}")

    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    dt = dt.astimezone(UTC)
    return f"{dt.strftime('%Y-%m-%dT%H:%M:%S')}.{dt.microsecond // 1000:03d}Z"


# --------------------------------------------------------------------------
# Geometry
# --------------------------------------------------------------------------

_WKT_ROUNDING = 7


def _check_lon_lat(lon: float, lat: float, position: str) -> None:
    if not -180.0 <= lon <= 180.0:
        raise ValidationError(f"Longitude {lon} at {position} is outside [-180, 180]")
    if not -90.0 <= lat <= 90.0:
        raise ValidationError(f"Latitude {lat} at {position} is outside [-90, 90]")


def _ring_to_polygon(coords: list[Any]) -> Any:
    ring = []
    for i, pair in enumerate(coords):
        if (
            not isinstance(pair, (list, tuple))
            or len(pair) != 2
            or not all(isinstance(c, (int, float)) for c in pair)
        ):
            raise ValidationError(f"Invalid coordinate pair at position {i}: {pair!r}")
        lon, lat = float(pair[0]), float(pair[1])
        _check_lon_lat(lon, lat, f"position {i}")
        ring.append((lon, lat))
    if len(ring) < 3:
        raise ValidationError("A polygon needs at least 3 coordinate pairs")
    if ring[0] != ring[-1]:
        ring.append(ring[0])
    return shapely.Polygon(ring)


def geometry_to_wkt(geometry: Any, geometry_type: str | None = None) -> str:
    """Normalize any supported geometry input to a WKT string.

    Accepted inputs:

    * ``[lon, lat]`` point
    * ``[min_lon, min_lat, max_lon, max_lat]`` bounding box
    * ``[[lon, lat], ...]`` polygon ring (auto-closed)
    * ``[[[lon, lat], ...]]`` GeoJSON-style polygon coordinates
    * GeoJSON geometry mapping or JSON string
    * WKT string (e.g. ``POLYGON((...))`` or ``POINT(2.3 48.8)``)

    Args:
        geometry: The geometry in any supported form.
        geometry_type: Optional override (``point``, ``bbox``, ``polygon``)
            to disambiguate inputs; by default the shape is inferred.

    Returns:
        A WKT string (``POINT``/``POLYGON``/``MULTIPOLYGON``).

    Raises:
        ValidationError: for malformed or out-of-range geometries.
    """
    if isinstance(geometry, str):
        text = geometry.strip()
        if not text:
            raise ValidationError("Empty geometry string")
        try:
            geometry = json.loads(text)
        except json.JSONDecodeError:
            try:
                geom = shapely.from_wkt(text)
            except Exception as exc:
                raise ValidationError(
                    "Geometry string must be valid JSON or WKT"
                ) from exc
            return shapely.to_wkt(geom, rounding_precision=_WKT_ROUNDING)

    if isinstance(geometry, Mapping):
        try:
            geom = shapely_shape(geometry)
        except Exception as exc:
            raise ValidationError(f"Invalid GeoJSON geometry: {exc}") from exc
        return shapely.to_wkt(geom, rounding_precision=_WKT_ROUNDING)

    if not isinstance(geometry, (list, tuple)) or not geometry:
        raise ValidationError(
            "Geometry must be [lon, lat], [min_lon, min_lat, max_lon, max_lat], "
            "a polygon ring, GeoJSON, or WKT"
        )

    scalars = all(isinstance(c, (int, float)) for c in geometry)

    if scalars and len(geometry) == 2 and geometry_type in (None, "point"):
        lon, lat = float(geometry[0]), float(geometry[1])
        _check_lon_lat(lon, lat, "point")
        return shapely.to_wkt(shapely.Point(lon, lat), rounding_precision=_WKT_ROUNDING)

    if scalars and len(geometry) == 4 and geometry_type in (None, "bbox"):
        min_lon, min_lat, max_lon, max_lat = (float(v) for v in geometry)
        _check_lon_lat(min_lon, min_lat, "bbox min")
        _check_lon_lat(max_lon, max_lat, "bbox max")
        if min_lon >= max_lon or min_lat >= max_lat:
            raise ValidationError(
                "Bounding box must be [min_lon, min_lat, max_lon, max_lat] "
                "with min < max"
            )
        ring = [
            (min_lon, min_lat),
            (max_lon, min_lat),
            (max_lon, max_lat),
            (min_lon, max_lat),
            (min_lon, min_lat),
        ]
        return shapely.to_wkt(shapely.Polygon(ring), rounding_precision=_WKT_ROUNDING)

    if geometry_type == "point":
        raise ValidationError("Point geometry must be [lon, lat]")
    if geometry_type == "bbox":
        raise ValidationError(
            "Bounding box must be [min_lon, min_lat, max_lon, max_lat]"
        )

    # Polygon: ring of pairs or nested rings.
    coords = geometry
    if coords and isinstance(coords[0], (list, tuple)) and coords[0] and isinstance(coords[0][0], (list, tuple)):
        coords = coords[0]  # outer ring of a GeoJSON-style polygon
    if not isinstance(coords, (list, tuple)):
        raise ValidationError("Polygon must be a list of coordinate pairs")

    geom = _ring_to_polygon(list(coords))
    if not geom.is_valid:
        geom = geom.buffer(0)
        if geom.is_empty:
            raise ValidationError("Polygon geometry is invalid")
    return shapely.to_wkt(geom, rounding_precision=_WKT_ROUNDING)


def intersects_filter(wkt: str) -> str:
    """Build the documented spatial intersection filter for a WKT geometry."""
    return f"OData.CSC.Intersects(area=geography'SRID=4326;{wkt}')"


# --------------------------------------------------------------------------
# Attribute filters
# --------------------------------------------------------------------------


def attribute_filter(
    collection: str,
    name: str,
    value: str | int | float,
    op: str = "eq",
) -> str:
    """Build a typed product-attribute filter.

    Args:
        collection: OData collection name (e.g. ``SENTINEL-2``).
        name: Attribute name (see :data:`ATTRIBUTE_TYPES`).
        value: Value to compare against.
        op: Comparison operator (``eq``, ``ne``, ``lt``, ``le``, ``gt``, ``ge``).

    Raises:
        ValidationError: for unknown attributes, types or operators.
    """
    if op not in _SUPPORTED_OPS:
        raise ValidationError(f"Unsupported operator {op!r}; use one of {sorted(_SUPPORTED_OPS)}")

    types = ATTRIBUTE_TYPES.get(collection.upper())
    if types is None:
        raise ValidationError(f"Unknown collection {collection!r}")
    attr_type = types.get(name)
    if attr_type is None:
        raise ValidationError(
            f"Attribute {name!r} does not exist for {collection}. "
            f"Available: {', '.join(sorted(types))}"
        )

    odata_type = _ATTRIBUTE_ODATA_TYPE[attr_type]
    if attr_type == "String":
        literal = f"'{escape_odata_string(str(value))}'"
    elif attr_type == "Integer":
        literal = str(int(value))
    elif attr_type == "Double":
        literal = repr(float(value))
    else:  # DateTimeOffset
        literal = format_odata_datetime(str(value))

    return (
        f"Attributes/OData.CSC.{odata_type}/any(att:att/Name eq '{escape_odata_string(name)}'"
        f" and att/OData.CSC.{odata_type}/Value {op} {literal})"
    )


# --------------------------------------------------------------------------
# Filter assembly
# --------------------------------------------------------------------------


def join_filters(parts: Iterable[str | None]) -> str:
    """Join non-empty filter expressions with ``and``."""
    return " and ".join(p for p in parts if p)


def string_clause(field: str, value: str, op: str = "eq") -> str:
    """Build a simple field comparison such as ``Collection/Name eq 'SENTINEL-2'``."""
    if op not in _SUPPORTED_OPS:
        raise ValidationError(f"Unsupported operator {op!r}")
    return f"{field} {op} '{escape_odata_string(value)}'"
