"""Tests for OData payload models."""

from __future__ import annotations

from copernicus_mcp.odata.models import Burst, Product
from tests.conftest import burst_payload, payload


class TestProduct:
    def test_basic_parsing(self):
        product = Product.from_odata(payload())
        assert product.id == "00672f97-ec55-4581-af45-7b4af097c3ab"
        assert product.product_type == "S2MSI2A"
        assert product.processing_level == "S2MSI2A"
        assert product.cloud_cover == 42.5
        assert product.satellite == "A"
        assert product.sensing_start is not None
        assert product.content_length == 589075095

    def test_missing_attributes(self):
        product = Product.from_odata(payload(Attributes=None))
        assert product.cloud_cover is None
        assert product.product_type is None

    def test_checksum_parsing(self):
        product = Product.from_odata(payload())
        assert product.checksums[0].algorithm == "MD5"
        assert product.checksums[0].value == "2eb6bfd14db9a23d4671e6bb3423cb5a"

    def test_to_dict_shape(self):
        data = Product.from_odata(payload()).to_dict()
        assert data["name"].startswith("S2A_MSIL2A")
        assert data["size_mb"] == round(589075095 / (1024 * 1024), 2)
        assert "attributes" not in data
        rich = Product.from_odata(payload()).to_dict(include_attributes=True)
        assert rich["attributes"]["productType"] == "S2MSI2A"

    def test_quicklook_assets(self):
        raw = payload(
            Assets=[
                {
                    "Id": "f4a87522-dd81-4c40-856e-41d40510e3b6",
                    "Type": "QUICKLOOK",
                    "DownloadLink": "https://download.example/ql.jpg",
                },
                {
                    "Id": "x",
                    "Name": "map-overlay.kml",
                    "ContentType": "application/vnd.google-earth.kml+xml",
                },
            ]
        )
        product = Product.from_odata(raw)
        assert len(product.quicklook_assets()) == 1
        assert product.quicklook_assets()[0].is_quicklook
        assert product.quicklook_assets()[0].type == "QUICKLOOK"


class TestBurst:
    def test_basic_parsing(self):
        burst = Burst.from_odata(burst_payload())
        assert burst.burst_id == 15805
        assert burst.absolute_burst_id == 118199091
        assert burst.swath_identifier == "IW1"
        assert burst.polarisation_channels == "VH"
        assert burst.parent_product_type == "IW_SLC__1S"
        assert burst.samples_per_burst == 22998

    def test_to_dict_and_detail(self):
        burst = Burst.from_odata(burst_payload())
        data = burst.to_dict()
        assert data["burst_id"] == 15805
        assert "download" not in data
        detail = burst.detail_dict()
        assert detail["download"]["method"].startswith("on-demand")
