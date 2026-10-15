"""Tests for the pure OData query builders."""

from __future__ import annotations

import pytest

from copernicus_mcp.errors import ValidationError
from copernicus_mcp.odata.query import (
    attribute_filter,
    collection_for,
    escape_odata_string,
    format_odata_datetime,
    geometry_to_wkt,
    intersects_filter,
    join_filters,
    normalize_mission,
    string_clause,
)


class TestDates:
    def test_date_only(self):
        assert format_odata_datetime("2024-06-01") == "2024-06-01T00:00:00.000Z"

    def test_date_only_end_of_day(self):
        assert (
            format_odata_datetime("2024-06-01", end_of_day=True)
            == "2024-06-01T23:59:59.999Z"
        )

    def test_iso_z(self):
        assert (
            format_odata_datetime("2024-06-01T10:56:21Z")
            == "2024-06-01T10:56:21.000Z"
        )

    def test_iso_with_offset_normalizes_to_utc(self):
        assert (
            format_odata_datetime("2024-06-01T12:56:21+02:00")
            == "2024-06-01T10:56:21.000Z"
        )

    def test_milliseconds_preserved(self):
        assert (
            format_odata_datetime("2024-06-01T10:56:21.024Z")
            == "2024-06-01T10:56:21.024Z"
        )

    def test_rejects_garbage(self):
        with pytest.raises(ValidationError):
            format_odata_datetime("not-a-date")


class TestGeometry:
    def test_point(self):
        assert geometry_to_wkt([2.3, 48.8]) == "POINT (2.3 48.8)"

    def test_bbox(self):
        wkt = geometry_to_wkt([2.29, 48.85, 2.3, 48.86])
        assert wkt.startswith("POLYGON")
        assert "2.29 48.85" in wkt

    def test_polygon_ring_closes(self):
        wkt = geometry_to_wkt([[0, 0], [1, 0], [1, 1], [0, 0]])
        assert wkt.startswith("POLYGON")

    def test_polygon_ring_auto_close(self):
        wkt = geometry_to_wkt([[0, 0], [1, 0], [1, 1], [0, 1]])
        assert wkt.startswith("POLYGON")

    def test_nested_ring(self):
        wkt = geometry_to_wkt([[[0, 0], [1, 0], [1, 1], [0, 0]]])
        assert wkt.startswith("POLYGON")

    def test_geojson(self):
        geom = {"type": "Point", "coordinates": [2.3, 48.8]}
        assert geometry_to_wkt(geom) == "POINT (2.3 48.8)"

    def test_geojson_string(self):
        import json

        geom = json.dumps({"type": "Point", "coordinates": [2.3, 48.8]})
        assert geometry_to_wkt(geom) == "POINT (2.3 48.8)"

    def test_wkt_passthrough(self):
        assert geometry_to_wkt("POINT (2.3 48.8)") == "POINT (2.3 48.8)"

    def test_out_of_range(self):
        with pytest.raises(ValidationError):
            geometry_to_wkt([200.0, 48.8])
        with pytest.raises(ValidationError):
            geometry_to_wkt([2.3, 95.0])

    def test_bad_bbox_order(self):
        with pytest.raises(ValidationError):
            geometry_to_wkt([2.3, 48.86, 2.29, 48.85])

    def test_geometry_type_override_point_on_list(self):
        assert geometry_to_wkt([2.3, 48.8], "point") == "POINT (2.3 48.8)"

    def test_polygon_rejects_point_when_polygon_expected(self):
        with pytest.raises(ValidationError):
            geometry_to_wkt([2.3, 48.8], "polygon")

    def test_intersects_filter(self):
        wkt = "POINT (2.3 48.8)"
        assert intersects_filter(wkt) == (
            "OData.CSC.Intersects(area=geography'SRID=4326;POINT (2.3 48.8)')"
        )


class TestFilters:
    def test_escape(self):
        assert escape_odata_string("it's") == "it''s"

    def test_string_clause(self):
        assert string_clause("Collection/Name", "SENTINEL-2") == (
            "Collection/Name eq 'SENTINEL-2'"
        )

    def test_attribute_string(self):
        expr = attribute_filter("SENTINEL-2", "productType", "S2MSI2A")
        assert expr == (
            "Attributes/OData.CSC.StringAttribute/any(att:att/Name eq 'productType'"
            " and att/OData.CSC.StringAttribute/Value eq 'S2MSI2A')"
        )

    def test_attribute_double(self):
        expr = attribute_filter("SENTINEL-2", "cloudCover", 40.0, "le")
        assert "DoubleAttribute" in expr
        assert "Value le 40.0" in expr

    def test_attribute_integer(self):
        expr = attribute_filter("SENTINEL-1", "relativeOrbitNumber", 8, "eq")
        assert "IntegerAttribute" in expr
        assert "Value eq 8" in expr

    def test_unknown_attribute(self):
        with pytest.raises(ValidationError):
            attribute_filter("SENTINEL-2", "swathIdentifier", "IW1")

    def test_cloudcover_not_on_sentinel1(self):
        with pytest.raises(ValidationError):
            attribute_filter("SENTINEL-1", "cloudCover", 10.0, "le")

    def test_bad_operator(self):
        with pytest.raises(ValidationError):
            attribute_filter("SENTINEL-2", "tileId", "31UDQ", "like")

    def test_join_filters(self):
        assert join_filters(["a", None, "b"]) == "a and b"


class TestMissions:
    def test_aliases(self):
        assert normalize_mission("S2") == "sentinel-2"
        assert normalize_mission("Sentinel-5P") == "sentinel-5p"
        assert collection_for("s1") == "SENTINEL-1"

    def test_non_sentinel_rejected(self):
        with pytest.raises(ValidationError):
            normalize_mission("landsat-8")
        with pytest.raises(ValidationError):
            collection_for("CCM")
