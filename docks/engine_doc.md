# Metadata engine

How the engine reads an uploaded file and turns it into metadata, file type by file type.
For developers who maintain or extend it. Setup is in [setup_doc.md](setup_doc.md), tests in
[testing_doc.md](testing_doc.md).

## Contents
1. [Where the engine sits](#1-where-the-engine-sits)
2. [Files](#2-files)
3. [Output format](#3-output-format)
4. [Raster files](#4-raster-files)
5. [Vector files](#5-vector-files)
6. [Tables (CSV, TXT, Excel)](#6-tables-csv-txt-excel)
7. [Point clouds (LAS, LAZ)](#7-point-clouds-las-laz)
8. [Shared rules](#8-shared-rules)
9. [From engine output to the API record](#9-from-engine-output-to-the-api-record)
10. [From the record to ISO 19139 XML](#10-from-the-record-to-iso-19139-xml)
11. [Large files and memory](#11-large-files-and-memory)
12. [Errors](#12-errors)
13. [Changing or extending the engine](#13-changing-or-extending-the-engine)
14. [Limitations](#14-limitations)

---

## 1. Where the engine sits

```
POST /api/v1/infer/ (file)
  └─ services.infer  =  engine_adapters.infer(path, ext)
       └─ inference.infer_metadata(path)              checks the file extension
            └─ metadata_extraction.extract_metadata    picks the extractor by extension
                 ├─ pointcloud_extraction   .las .laz
                 ├─ vector_extraction       .zip .geojson .json .kml .csv .txt .xls .xlsx
                 └─ raster_extraction       .tif .tiff .asc .nc .hdf .hdf5
            └─ detect_gaps                             {field: {value, status}}
       └─ engine_to_record(raw)                        API record format, only found fields
  └─ gap report (services.REQUIRED_FIELDS)             returned with the draft record

POST /validate/ and /submit/ (record)
  └─ engine_adapters.to_xml(record)        record -> iso_mapping -> pygeometa -> ISO 19139 XML
  └─ engine_adapters.validate_xml(xml)     xml_validation: XSD check against local schemas
```

The engine itself knows nothing about Django. Everything in `api/metadata_engine/` can be run
as plain Python; `api/engine_adapters.py` is the only place that connects it to the API.

The uploaded file is written to a temporary folder, read once by the engine and then deleted.
Only the metadata is kept.

---

## 2. Files

All in `api/metadata_engine/` unless stated.

| File | What it does |
|---|---|
| `inference.py` | Entry point. `infer_metadata(path)` checks the extension against `SUPPORTED_FILE_EXTENSIONS` and calls `extract_metadata`. |
| `metadata_extraction.py` | `extract_metadata(path)` picks the extractor, puts its fields into one fixed set of ISO fields, and `detect_gaps()` marks each field *inferred* or *missing*. |
| `raster_extraction.py` | GeoTIFF, ASCII grid, NetCDF, HDF4/HDF5 (GDAL). |
| `vector_extraction.py` | GeoJSON, KML, zipped shapefiles (GDAL/OGR) and tables: CSV, TXT, XLS, XLSX (own reader). |
| `pointcloud_extraction.py` | LAS and LAZ (laspy). |
| `histogram.py` | The shared histogram format: 20 bins, `{"bin_edges": [...], "counts": [...]}`. |
| `iso_mapping.py` | Maps the flat field set into pygeometa's MCF structure (YAML). |
| `xml_generation.py` | MCF -> ISO 19139 XML with pygeometa (used as a script; the API calls pygeometa through `engine_adapters.to_xml`). |
| `xml_validation.py` | `validate_iso19139(file)`: XSD validation against the schemas in `schemas/`, offline (no network). |
| `schemas/` | Local copies of the ISO 19139, GML 3.2, XLink and XML schemas. |
| `test_raster.py`, `test_raster_netcdf.py`, `test_vector.py`, `test_pointcloud.py` | Engine tests, run by `manage.py test api` (see the testing doc). |
| `api/engine_adapters.py` | Engine <-> API: `infer`, `engine_to_record`, `to_xml`, `validate_xml`. |

The libraries are GDAL 3.10 (rasters, vectors, coordinate systems), laspy with lazrs (point
clouds), openpyxl (`.xlsx`), xlrd (`.xls`), numpy, pygeometa and lxml. They are installed in
the `web` Docker image; the engine does not run outside it without GDAL.

---

## 3. Output format

`infer_metadata(path)` always returns the same fields. Each one is
`{"value": ..., "status": "inferred" | "missing"}`. An empty value (`""`, `[]`, `{}`,
`None`) is *missing*.

| Field | Content | Filled by |
|---|---|---|
| `title` | File name with `_` and `-` as spaces; for vectors the layer name if it is meaningful | all |
| `datatype` | `raster` or `vector` | all |
| `geomtype` | `point`, `curve` (lines), `surface` (polygons) or empty | vector, tables with coordinates, point clouds |
| `crs` | `EPSG:xxxx`, or the full WKT definition when there is no EPSG code | all, when the file has it |
| `bbox` | `[west, south, east, north]`, **always in WGS84 degrees** | all, when the CRS is known |
| `temporal_extent` | `{"start", "end"}` as ISO 8601, no time zone | vector, tables, point clouds (not rasters) |
| `identification_creation` | Creation date | point clouds (LAS header) |
| `keywords` | List of strings | all |
| `format`, `format_version` | E.g. `GTiff`, `ESRI Shapefile`, `XLSX`, `LAZ` + `1.4` | all |
| `band_statistics` | One entry per band or numeric column: `band`, `field`, `min`, `max`, `mean`, `nodata`, `histogram` | all |

The other ISO fields in `extract_metadata` (abstract, contacts, distribution, …) are always
empty: a file can't tell them. The user fills them in on the form, or they come from the
defaults in `.env`.

The engine never sets a time zone. The user always chooses it on the form.

---

## 4. Raster files

`raster_extraction.extract_raster_fields(path)`. Extensions: `.tif .tiff .asc .nc .hdf .hdf5`.

| Field | How |
|---|---|
| `format` | GDAL driver name: `GTiff`, `AAIGrid`, `netCDF`, `HDF4Image`, `HDF5Image` |
| `crs` | `_source_ref()`: the dataset's projection. If there is none, but the file has `lat`/`lon` axes with units in degrees (older NetCDF, COARDS convention), EPSG:4326. Otherwise nothing is guessed. |
| `bbox` | 21 points along each edge of the grid, transformed to WGS84; min/max of those. Sampling the edges matters for projected grids, whose edges are curves in degrees. |
| `band_statistics` | Every band. Nodata and NaN values are left out. The band's scale factor and offset are applied (NetCDF often stores values as scaled integers). Two passes in 1024 × 1024 blocks: min/max/mean first, then the histogram. |
| `keywords` | `["raster"]` |
| `temporal_extent` | Not read (raster dates were dropped from the scope). |

A NetCDF or HDF file with several variables (subdatasets) is rejected: the engine reads one
grid per file. `.asc` never has a CRS, because the format keeps it in a separate `.prj` file.

---

## 5. Vector files

`vector_extraction._extract_gis_vector(path)`. Extensions: `.geojson .json .kml`, and `.zip`
containing a shapefile (or a GeoJSON / KML).

**Zip files** (`_resolve_gdal_vector_target`): the zip is read in place through GDAL's
`/vsizip/`. `__MACOSX` folders are ignored. The zip must contain exactly one dataset:

- two datasets of the same type -> error naming both ("Upload one dataset per zip file");
- a `.shp` without its `.shx` or `.dbf` -> a plain error saying which file is missing;
- no `.prj` -> accepted, the CRS becomes a gap.

| Field | How |
|---|---|
| `format` | GDAL driver: `ESRI Shapefile`, `GeoJSON`, `KML` |
| `crs` | The layer's CRS as `EPSG:xxxx`, or as WKT when there is no code (e.g. MASIE's polar stereographic). GeoJSON and KML without a CRS are WGS84 by definition, so EPSG:4326. |
| `bbox` | Every feature's envelope, transformed to WGS84, combined. |
| `geomtype` | `point`, `curve` or `surface` from the layer's geometry type (multi-types included) |
| `keywords` | The first 15 attribute names. In KML, GDAL's display fields (`tessellate`, `extrude`, `visibility`, …) are left out. |
| `band_statistics` | One entry per numeric attribute, except ID columns (`id`, `fid`, `*_id`, …) and coordinate columns |
| `temporal_extent` | Earliest and latest value of the date attributes (date type, or a name like `date`, `timestamp`); else a date in the file name |
| `title` | The layer name, unless it is generic (`OGRGeoJSON`, `layer0`, …); else the file name |

Only the first layer is read.

---

## 6. Tables (CSV, TXT, Excel)

`vector_extraction._extract_tabular_points(path)`, with `_tabular_source()` doing the reading.
Extensions: `.csv .txt .xls .xlsx`. GDAL is not used here.

**Reading the table**

- **CSV / TXT:** the separator is detected from the first 4 KB (`,` `;` tab `|`). In files
  separated by `;`, tab or `|`, a number with one comma (`64,8`) is read as a decimal comma.
  Files separated by `,` are left as they are, because there `"1,234"` can be a thousands
  separator.
- **XLSX / XLS:** only the first sheet. Empty rows are skipped. A row whose only cell is
  comma-separated text (`"2020/06/09,11:00:00,0,1.42"`, as some data loggers export) is split
  into columns.
- **Header row** (`_header_row_index`): searched in the top 20 rows, so titles and notes
  above the table are skipped.
  1. The first row that names both a longitude and a latitude column.
  2. If none does: the first row of at least two names, none of them a number, followed by
     a row with as many cells.
  3. Otherwise the first row.

**Coordinate columns** (`_coordinate_column`): matched by name, case-insensitive.

| | Names |
|---|---|
| Longitude | `lon`, `long`, `longitude`, `lng`, `x`, `easting`, `lon_dd`, `decimal_longitude`, `decimallongitude` |
| Latitude | `lat`, `latitude`, `y`, `northing`, `lat_dd`, `decimal_latitude`, `decimallatitude` |

A name followed by units in brackets also counts: `Latitude (decimal degrees N)`,
`lon [deg]`. A name that only starts like one (`lateral`, `x_velocity`) doesn't.

| Field | How |
|---|---|
| `crs`, `bbox` | If all coordinates are within −180…180 / −90…90: EPSG:4326 and their extent. Otherwise (e.g. TM35FIN metres) both are left as gaps: the engine doesn't guess a projection. **No coordinate columns:** both are gaps, and the table is still read. |
| `geomtype` | `point` with coordinates, empty without |
| `format` | `CSV`, `TXT`, `XLS` or `XLSX` |
| `keywords` | The first 15 column names |
| `band_statistics` | One entry per numeric column, except ID, coordinate and date columns |
| `temporal_extent` | Earliest and latest value in the date columns (`date`, `datetime`, `timestamp`, `time`, `obs_time`, …). Separate `Date` and `Time` columns are read together. Else a date in the file name. |

A table is rejected only if it has no coordinates **and** no numeric or date column, e.g. a
list of names, or a text file without a header row.

Column names are matched in English only: a Finnish `pvm` is not recognised as a date.

---

## 7. Point clouds (LAS, LAZ)

`pointcloud_extraction.extract_pointcloud_fields(path)`. Most of it comes from the LAS header,
read without loading the points.

| Field | How |
|---|---|
| `format`, `format_version` | `LAS` / `LAZ` and the LAS version (`1.2`, `1.4`, …) |
| `crs` | `_srs_from_header()`: first a WKT record (LAS 1.4 standard, or any record with id 2112, e.g. written by libLAS); else GeoTIFF keys holding an EPSG code. A user-defined GeoTIFF projection is not read. |
| `bbox` | The header's x/y extent, 21 points per edge transformed to WGS84 |
| `identification_creation`, `temporal_extent` | A date in the file name wins; else the header's creation date as a one-day period |
| `band_statistics` | Height (Z): min and max from the header; mean and a histogram from one pass over the points in chunks of 1 million |
| `keywords` | `point cloud`, `lidar` and the ASPRS classes present (`ground`, `building`, `water`, …) |
| `datatype`, `geomtype` | `vector`, `point` (ISO 19115 has no point cloud type) |

Files with more than 100 million points (`MAX_POINTS_FOR_STATS`) skip the pass over the
points: min and max height still come from the header, but mean, histogram and class
keywords are left out. Reading a billion points would take minutes.

A file can only get a CRS if it contains one. Many processed files (e.g. TerraScan exports)
have none, and the engine does not guess it from the file name.

---

## 8. Shared rules

**Nodata.** Rasters use the band's nodata value. Tables and vector attributes treat empty
cells, NaN and the common sentinels `-9999`, `-999`, `-99999`, `9999` and `99999` as nodata.
For a column, `nodata` is the sentinel found, or else the number of empty cells.

**Histograms** (`histogram.py`). Always 20 equal bins from min to max:
`{"bin_edges": [21 values], "counts": [20 values]}`. A column with a single value gets bins
widened by 0.5 on each side. No valid values -> `{}`.

**Dates in file names** (`_mine_filename_metadata`). `YYYY-MM-DD` (with an optional time),
`YYYYMMDDTHHMMSS` or `YYYYMMDD`, used as a one-moment time period when the file has no
dates of its own. Day-of-year forms (`2025001`) are not recognised.

**Coordinate systems.** `_crs_code()` returns `EPSG:xxxx` when GDAL can identify a code, and
otherwise the full WKT, so a custom projection is never reduced to just its name. The bounding
box is always converted to WGS84, whatever the file's own CRS.

---

## 9. From engine output to the API record

`engine_adapters.engine_to_record(raw)` keeps only the fields the engine found, so everything
else becomes a gap:

| Engine field | Record field |
|---|---|
| `title`, `crs`, `format`, `format_version` | same name |
| `geomtype` | `geometry_type` |
| `identification_creation` | `dataset_date` |
| `datatype` | `data_type`: `raster` -> `grid`, `vector` -> `vector` (ISO code list values) |
| `keywords` | `[{"keyword": ...}]` |
| `temporal_extent` | `temporal_extent` (only if it has both start and end) |
| `bbox` | `bounding_box_bbox` (only with 4 numbers) |
| `band_statistics[0]` | `statistics`: min, max, mean, nodata and the histogram. **Only the first band or column is kept**; a histogram without counts is left out. |

Which fields are *required* is decided by the API, not the engine: `services.REQUIRED_FIELDS`
(title, abstract, contact email, topic category, keywords, lineage, CRS, bounding box, time
period start, end and time zone). The form asks the API for gaps instead of keeping its own
list.

---

## 10. From the record to ISO 19139 XML

`engine_adapters.to_xml(record)`:

1. `_record_to_engine()` turns the record back into the engine's flat field set and adds the
   defaults from `.env` (organisation, contacts, rights, language) for fields the user left
   blank. Times get the user's time zone as an offset (`2025-06-01T03:00:00+03:00`). The
   extent's CRS is always 4326, because the record's bounding box is WGS84.
2. `iso_mapping.map_iso_metadata()` builds pygeometa's MCF.
3. `_add_optional_sections()` adds what the mapper doesn't write: topic category, time period
   and lineage, only when they have a value (empty sections would fail the schema).
4. pygeometa writes ISO 19139 XML. The GML namespace is switched to GML 3.2, which the 2007
   ISO 19139 schemas require (pygeometa writes the older one).

`engine_adapters.validate_xml(xml)` runs `xml_validation.validate_iso19139` against the local
schemas and returns a list of errors (empty = valid). `/validate/` and `/submit/` both use
these two functions, so the API can't publish an invalid record.

---

## 11. Large files and memory

Every extractor streams, so memory doesn't grow with the file:

- **Rasters:** 1024 × 1024 blocks, two passes (statistics, then histogram).
- **Vectors and tables:** row by row, two passes; only running totals are kept. A 532 MB CSV
  needs about 138 MB of memory.
- **Point clouds:** header only, plus one pass in chunks of 1 million points; skipped above
  100 million points.

The upload limit is `MAX_UPLOAD_MB` in `.env` (default 200). Measured times and memory per
file type and size are in the testing doc, section 6.

---

## 12. Errors

The engine raises `ValueError` or `RuntimeError` with a message written for the user, e.g.
"…is missing its .shx file…" or "…contains multiple subdatasets…". `engine_adapters.infer`
turns these, and damaged zip/Excel files (`BadZipFile`, `XLRDError`), into
`services.UnreadableFile`, which the API returns as **400** with the message. Any other
exception would be a 500, so a new extractor must catch its library's own errors (see
`pointcloud_extraction`, which wraps laspy's).

---

## 13. Changing or extending the engine

**Add a file type to an existing extractor** (e.g. GeoPackage `.gpkg` through GDAL):
1. Add the extension to the extractor's set (`GIS_VECTOR_EXTENSIONS`, `RASTER_EXTENSIONS`, …).
2. Add it to `inference.SUPPORTED_FILE_EXTENSIONS` **and** `services.SUPPORTED_EXTENSIONS`
   (the API's upload allow-list).
3. Add a sample or a generated test file, an engine test and, if possible, a case in
   `api/tests_end_to_end.py`.

**Add a new extractor:**
1. Write `extract_<type>_fields(path)` returning the fields in section 3 (same names, same
   `band_statistics` shape; use `histogram.py`).
2. Call it from `metadata_extraction.extract_metadata`.
3. Raise `ValueError` with a readable message for files it can't read.

**Recognise more column names:** `LON_CANDIDATES`, `LAT_CANDIDATES`, `DATE_CANDIDATES`
and `ID_CANDIDATES` at the top of `vector_extraction.py` (lower case). Adding Finnish
date names (`pvm`, `päivämäärä`) would be a one-line change.

**Change the record format:** edit `api/serializers.py` and `engine_to_record`, and tell the
UI developers, because the form and the QAQC screen build on it.

**Run the engine without the API** (inside the container):
```bash
docker compose exec web python -c "
import json
from api.metadata_engine.inference import infer_metadata
print(json.dumps(infer_metadata('samples/LisbonElevation.tif'), indent=2))"
```

After any change run `docker compose exec web python manage.py test api` (about a minute)
and compare the output on the samples before and after.

---

## 14. Limitations

The full list, with the reasons and what was tested, is in
[testing_doc.md, section 8](testing_doc.md#8-known-gaps). In short:

- No time zone is ever inferred; raster dates are not read.
- One grid per NetCDF/HDF file; only the first layer of a vector file and the first sheet
  of an Excel file.
- `.asc` files and many processed point clouds have no CRS in the file.
- Column names are recognised in English only.
- Only the first band or column's statistics reach the record.
- Bounding boxes of areas around a pole stop at the highest polygon corner, not 90° N.
- Photos (EXIF), zipped point clouds and `.h5` / `.he5` files are not supported.
