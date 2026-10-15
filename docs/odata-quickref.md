# CDSE OData quick reference

Distilled from the official documentation snapshots in
[`docs/reference/`](reference/) (Copernicus Data Space Ecosystem, OData API and
Sentinel-1 SLC Bursts). This is the contract `copernicus_mcp/odata/query.py`
implements.

## Endpoints

| Purpose | URL |
|---|---|
| Product search | `https://catalogue.dataspace.copernicus.eu/odata/v1/Products` |
| Single product | `.../odata/v1/Products(<uuid>)` or `$filter=Name eq '<name>'` |
| SLC bursts | `.../odata/v1/Bursts` (`Bursts(<uuid>)` for one) |
| Product download | `https://download.dataspace.copernicus.eu/odata/v1/Products(<uuid>)/$value` |
| Native archive (S1 only) | `.../Products(<uuid>)/$zip` |
| Assets (quicklooks) | `.../Assets(<asset-id>)/$value` |
| Burst extraction (on-demand) | `.../Bursts(<uuid>)/$value` → redirects to `https://bursts.dataspace.copernicus.eu/v1/product/<uuid>` |
| Identity / tokens | `https://identity.dataspace.copernicus.eu/auth/realms/CDSE/protocol/openid-connect/token` |

## Query options

`$filter`, `$orderby`, `$top` (1..1000), `$skip` (0..10000), `$count`,
`$expand`, `$select`. Pagination via `@odata.nextLink`.

Notes:

* `$count=true` is slow — request it only when the total is needed.
* **`$expand` accepts exactly one value per request** (`Attributes`, `Assets`
  or `Locations`). The client fans out and merges when several are requested.
* `Attributes` are **not** returned unless expanded. Filter them server-side
  instead of post-filtering.
* Filtering by `ContentDate/Start` is the fast path; split wide ranges by year.

## Filter syntax

```
Collection/Name eq 'SENTINEL-2'
ContentDate/Start ge 2024-06-01T00:00:00.000Z and ContentDate/Start le 2024-06-02T23:59:59.999Z
OData.CSC.Intersects(area=geography'SRID=4326;POLYGON((2.29 48.85,2.30 48.85,2.30 48.86,2.29 48.86,2.29 48.85))')
Name eq '...SAFE'   / contains(Name, '...') / startswith / endswith
```

Datetime literals are UTC: `YYYY-MM-DDTHH:MM:SS.mmmZ` (a `+00:00Z` suffix is a
parse error). String literals escape `'` as `''`.

Attribute filters (typed — the attribute must exist for the collection):

```
Attributes/OData.CSC.DoubleAttribute/any(att:att/Name eq 'cloudCover' and att/OData.CSC.DoubleAttribute/Value le 40.00)
Attributes/OData.CSC.StringAttribute/any(att:att/Name eq 'productType' and att/OData.CSC.StringAttribute/Value eq 'S2MSI2A')
```

Types: `StringAttribute`, `IntegerAttribute`, `DoubleAttribute`,
`DateTimeOffsetAttribute`. Discover names via
`/odata/v1/Attributes(<COLLECTION>)`; the subset this server knows is in
`copernicus_mcp/odata/query.py::ATTRIBUTE_TYPES`.

## Sentinel collections

`SENTINEL-1`, `SENTINEL-2`, `SENTINEL-3`, `SENTINEL-5P`, `SENTINEL-6`.
(Also on the API but out of scope here: `SENTINEL-1-RTC`, `CCM`, `CLMS`,
`COP-DEM`, `LANDSAT-*`, `TERRA`/`AQUA`, `GLOBAL-MOSAICS`, `SMOS`, `ENVISAT`,
`S2GLC`.)

## Burst filter fields (entity properties, not Attributes)

`ParentProductName`, `ParentProductType` (`IW_SLC__1S`, `EW_SLC__1S`),
`ParentProductId`, `BurstId`, `AbsoluteBurstId`, `PolarisationChannels`,
`OperationalMode`, `SwathIdentifier`, `OrbitDirection`,
`PlatformSerialIdentifier`, `RelativeOrbitNumber`, `DatatakeID`,
`ContentDate/Start|End`, `OData.CSC.Intersects(...)`.
`$orderby` accepts `ContentDate/Start` and `ContentDate/End`.

## Product payload highlights

* `Checksum` is a **list** of `{Value, Algorithm, ChecksumDate}` (MD5, BLAKE3).
* `Assets` entries carry `Type` (e.g. `QUICKLOOK`), `Id`, `DownloadLink`,
  `S3Path` — `Name`/`ContentType` are usually null.
* `ContentLength` is bytes; `S3Path` is the eodata object path.
* Native (`$zip`) archives exist for Sentinel-1 RAW/GRD/SLC within one month of
  publication.

## Auth

Password and refresh-token grants against the identity endpoint
(`client_id=cdse-public`). Both return `access_token`, `expires_in`,
`refresh_token`. Catalogue search works anonymously; downloads need a token.
