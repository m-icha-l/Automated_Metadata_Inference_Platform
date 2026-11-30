# DIWA Metadata Inference Platform

A standalone service that sits between the **DIWA Upload Portal** and data storage. When a
user uploads a file, the service reads it, **infers ISO 19115 / 19139 metadata**, shows the
user what is missing, asks them to **visually confirm** the result, and then hands the user
back to the portal to finish the upload.

**Target delivery:** 11 Dec 2026

> **Work in progress.** The backend (upload, inference, validation, storage, API) is
> implemented. The user interface and the connection to the portal are not in this repo yet.
> This README separates what is implemented from what is planned; see
> [Plan and status](#plan-and-status).

---

## How it works

```
 ┌─────────────────────────┐
 │  DIWA Upload Portal     │
 │  [ Upload ] button      │
 └───────────┬─────────────┘
             │ 1. user clicks Upload -> redirected to our interface
             ▼
 ┌─────────────────────────┐
 │  Our interface          │   not in this repo yet (tasks 3 & 4)
 │  file picker + form     │   to be built against openapi.yaml
 └───────────┬─────────────┘
             │ 2. POST /api/v1/infer/   (multipart file)
             ▼
 ┌──────────────────────────────────────────────────────────┐
 │  Django REST API   (api/views.py -> api/services.py)     │
 │                                                          │
 │   3. Inference engine  (api/metadata_engine/)            │
 │      ├─ rasters: GDAL band statistics                    │
 │      ├─ vector / tabular: GDAL-OGR, CSV/Excel parsing,   │
 │      │   filename mining -> CRS, bbox, dates, keywords   │
 │      ├─ point clouds (LAS/LAZ): header via laspy ->      │
 │      │   CRS, WGS84 bbox, Z range, class keywords       │
 │      └─ every field tagged "inferred" or "missing"       │
 │                                                          │
 │   -> draft record + gap report returned to the interface │
 └───────────┬──────────────────────────────────────────────┘
             │ 4. user corrects wrong guesses, fills the gaps
             │    (interface can call POST /validate/ as often as it likes)
             ▼
 ┌─────────────────────────┐
 │  Confirmation popup     │   not in this repo yet (task 4)
 │  map, dates + timezone, │   user confirms before submitting
 │  value distribution     │
 └───────────┬─────────────┘
             │ 5. POST /api/v1/submit/   { record, qaqc_confirmed }
             ▼
 ┌──────────────────────────────────────────────────────────┐
 │  Validation gate  (services.check_record)                │
 │   a. gap detection        all required fields present?   │
 │   b. record -> ISO 19139 XML                             │
 │   c. XML -> XSD schema validation                        │
 │   fail -> 422, nothing stored                            │
 │                                                          │
 │  assign_identifier()   identifier + access URL           │
 │  re-run the gate       (XML now contains the identifier) │
 │  store_record()        ONE transaction:                  │
 │       record + version + provenance tags + QAQC          │
 └───────────┬──────────────────────────────────────────────┘
             │ 6. 201 { record_id, identifier, access_url }
             ▼
 ┌─────────────────────────┐
 │  Back to DIWA Portal    │   not started
 │  finish upload          │   data file goes to the returned access_url
 └─────────────────────────┘

  Storage: PostgreSQL + PostGIS (Docker)
```

### Step by step

| # | Where | What happens |
|---|-------|--------------|
| 1 | Portal | Upload button redirects the user to this service's interface. |
| 2 | Interface -> API | File is sent to `POST /api/v1/infer/`. Checks: login, max 200 MB, extension allow-list. The file is written to a temp dir and deleted afterwards; **only metadata is kept**. |
| 3 | Engine | `infer_metadata()` extracts what it can with GDAL/OGR (or laspy for point clouds). `detect_gaps()` marks each field `inferred` or `missing`. The adapter converts the result to the API record format. |
| 4 | Interface | User sees the pre-filled form with gaps highlighted. `POST /validate/` returns `is_valid`, `gap_report` and `schema_errors` without storing anything. |
| 5 | Interface | Confirmation popup shows location, dates/timezone and value distribution. The user confirms. |
| 6 | API | `POST /api/v1/submit/` runs the same gate as `/validate/`, so API clients cannot skip gap detection or schema validation. Then it assigns an identifier and stores everything atomically. |
| 7 | Portal | User returns to the portal to finish the upload, using the `access_url` from step 6. |

`/validate/` and `/submit/` call the same `check_record()`. Views contain no business logic;
they call functions in `api/services.py`. If fields are missing, the XML is not generated,
so an empty `schema_errors` then means the schema check was skipped, not that it passed.

---

## Plan and status

**Status as of 30 Nov 2026 (commit `9533b4f`).** The inference engine (including point
clouds) and the XML generation/validation steps were run against sample files, and the
point cloud test script passes. The API and storage layers are covered by the automated
tests in `api/tests.py`, which replace the engine with fakes.

Status values: **Implemented**, **Partial** (works, with limits noted), **Placeholder**,
**Not in this repo yet**, **Not started**.

### General plan

| Stage | Status | Notes |
|-------|--------|-------|
| 1. Portal upload button -> our interface | Not started | No redirect or integration with the portal. |
| 2. File upload to the service | Implemented | `POST /infer/`: authentication, 200 MB limit, extension allow-list, sanitised temp file. |
| 3. Engine infers metadata | Partial | Vector, tabular and point cloud (LAS/LAZ) files give CRS, bbox, keywords and statistics; dates only where the filename or a date column provides them. Rasters give band statistics only. See [Metadata inference](#metadata-inference). |
| 4. User reviews and fills gaps | Partial | API side implemented (gap report, `/validate/`). Form UI not in this repo yet. |
| 5. Visual confirmation popup | Partial | Storage side implemented (`QAQCConfirmation`, `qaqc_confirmed` flag). Popup UI not in this repo yet. The flag is stored but not enforced. |
| 6. Save as ISO 19139 | Partial | XML is generated, passes XSD validation, and is stored with versioning and provenance. Some required fields do not reach the XML yet; see [Current behaviour and limitations](#current-behaviour-and-limitations). |
| 7. Finish upload back on the portal | Not started | No return redirect, no hand-off to the portal, and nothing uploads the data file to the `access_url`. |

### Components and status

Task numbers are the team's. Functions live in `api/services.py` and are wired to their
implementations (`engine_adapters.py`, `identifiers.py`, `storage.py`). Keep the signatures;
the docstrings in `services.py` are the contract.

| Task | Component / function | Status | Notes |
|------|----------------------|--------|-------|
| 1 Inference | `infer(path, ext)`; owns `SUPPORTED_EXTENSIONS` | Partial | Returns a draft record dict; raises `UnreadableFile` for corrupt input. Vector, tabular and LAS/LAZ implemented. Rasters: statistics only. EXIF not implemented. |
| 3 Form | none (UI) | Not in this repo yet | Build against `openapi.yaml`; ask the API for gaps rather than keeping a separate required-field list. |
| 4 QAQC screen | none (UI) | Not in this repo yet | Map, dates + timezone, value chart. Should fill `QAQCConfirmation.checks`. |
| 5 Schema validation | `to_xml(record)`, `validate_xml(xml)` | Partial | ISO 19139 XML (pygeometa) and XSD validation both run. See limitations on which fields reach the XML. |
| 6 Identifier and URL | `assign_identifier(record)` | Placeholder | See [Current behaviour and limitations](#current-behaviour-and-limitations). Only `identifiers.py` needs to change to switch mechanism. |
| 7 API | views, serializers, OpenAPI | Implemented | |
| 8 Storage | `store_record(...)`, models | Implemented | PostgreSQL/PostGIS, one transaction. |

To change the record format, edit `api/serializers.py` and tell the group, because the form,
the QAQC screen and the engine adapter all build on it.

---

## What works today

- Authenticated REST API with Swagger UI and a generated OpenAPI file (`openapi.yaml`)
- File upload with a 200 MB limit, an extension allow-list and sanitised temp-file handling; the uploaded file is not kept
- Inference from vector files (`.geojson`, `.json`, `.kml`, zipped shapefiles) and tabular files with lat/lon columns (`.csv`, `.txt`, `.xls`, `.xlsx`): title (from filename), keywords (from column/attribute names), CRS, bounding box, temporal extent, format, geometry type and numeric statistics. Checked on small CSV and GeoJSON test files.
- Inference from point clouds (`.las`, `.laz`), read from the file header without loading the points: CRS (from the WKT record or the older GeoTIFF keys), bounding box converted to WGS84, Z range, mean elevation, and keywords from the classification codes present (e.g. ground, building). Checked on the synthetic files in `test_pointcloud.py` and on the sample `samples/utm15.las`.
- Raster band statistics (min, max, mean, nodata per band), checked on the two GeoTIFFs in `samples/`
- Every value tagged `inferred` or `user` (provenance)
- Gap detection against a fixed list of required fields
- ISO 19139 XML generation and XSD validation (bundled ISO 19139 / GML / XLink schemas). Checked on the team's `filled_example.json` and on a record built through the API adapter; both validate.
- One validation gate shared by `/validate/` and `/submit/`
- Atomic storage in PostgreSQL/PostGIS: record, immutable version history, provenance tags, QAQC confirmation, spatial footprint
- Paginated record retrieval and a read-only Django admin
- Docker setup (PostGIS + Django)
- Automated API tests (`api/tests.py`) for authentication, inference, validation, the submit gate, storage and retrieval; the engine is replaced by fakes in these tests

---

## Current behaviour and limitations

These are the facts a reader of the code would otherwise have to discover.

**Inference**
- Raster files return band statistics only. CRS, bounding box, dates, title and format are not extracted from rasters and appear as gaps.
- The engine never returns a time zone, so `temporal_extent.timezone` (a required field) is always filled in by the user.
- Point clouds: only `.las` and `.laz` are supported. Other formats (e.g. `.e57`, `.ply`, `.xyz`) are not.
- Point clouds: the temporal extent comes only from the filename. The creation date in the LAS header is read by the engine but is not used for it, so start and end dates are usually entered by the user. A file with no CRS gets no bounding box.
- Point clouds: the engine also extracts format, format version, creation date, point count and point format. The API adapter does not pass these on yet, so they do not reach the record or the XML.
- Point clouds: the mean-elevation pass reads the points in chunks and is skipped above 100 million points (the Z range still comes from the header). Only small files have been tried: synthetic ones and a 472-byte real sample. Large files have not been tested.
- `.nc`, `.hdf` and `.hdf5` are accepted and go through the same GDAL raster path as GeoTIFF. They have not been tried.
- `exif` is listed in `requirements.txt` but no code uses it; image/EXIF inference is not implemented.
- A standalone `.shp` is rejected; shapefiles must be uploaded in a `.zip`.
- The two Datastream samples in `samples/` (an `.xlsx` and a `.zip` of CSV files) are currently rejected as unreadable: the spreadsheet has no recognisable lat/lon columns, and the zip holds no vector dataset.

**Uploads**
- The upload limit is 200 MB (`MAX_UPLOAD_BYTES` in `api/views.py`). Point cloud files are often larger; the limit has not been changed for them.

**ISO 19139 output**
- With the default mapper (`USE_ENGINE_MAPPER = True`), the XML is schema-valid but does **not** contain `topic_category`, `lineage`, `temporal_extent` or the time zone, even though gap detection requires them and the user supplies them. Title, abstract, keywords, bounding box, contact email and distribution info are written.
- The alternative mapper (`USE_ENGINE_MAPPER = False`, `api/mcf.py`) is meant to cover those fields, but currently fails with an error (`'dict object' has no attribute 'dates'`).
- Author and contact organisation/name/role, rights, format version and similar fields are written as blank or default values (`ENGINE_DEFAULTS` in `engine_adapters.py`). The dataset date is a placeholder (today's date).

**Submission and storage**
- `qaqc_confirmed` is stored with the record history but is not required to submit.
- A successful submit becomes `APPROVED` immediately; there is no review step.
- Records can only be read by logged-in users.
- The identifier is `diwa:<uuid>` and the access URL is built from an Allas-style bucket URL (`https://a3s.fi/<bucket>/<uuid>/data.zip`) with a placeholder bucket. The final identifier mechanism (DOI, Handle, URN) has not been chosen. The uploader must store the data file under exactly this object key.
- Bounding boxes that cross the antimeridian are stored without a footprint polygon.

**Deployment**
- Settings are for development (`DEBUG = True`, `ALLOWED_HOSTS = []`, default `SECRET_KEY`). No authentication class beyond Django's defaults is configured in `REST_FRAMEWORK`. Not production-ready.

---

## Setup

### Quick start with Docker

Needs only Docker Desktop (or Docker Engine with the Compose plugin). No need to install
Python, GDAL, GEOS or PostGIS on your computer.

1. Create your environment file and choose a database password:

   ```bash
   cp .env.example .env
   ```

   Open `.env` and set `DB_PASSWORD=...`. Never commit `.env`.

2. Start the database and the API:

   ```bash
   docker compose up --build
   ```

   The first build takes a few minutes. When the log says
   `Starting development server at http://0.0.0.0:8000/`, the API is running. On start,
   the `web` service applies the database migrations automatically.

3. In a second terminal, in the same folder, create a login:

   ```bash
   docker compose exec web python manage.py createsuperuser
   ```

4. Open the API:

   - Swagger UI (API documentation): http://127.0.0.1:8000/api/v1/docs/
   - Admin (read-only view of the stored data): http://127.0.0.1:8000/admin/

   Log in at `/admin/` first. All endpoints require authentication.

GDAL is installed by the `Dockerfile` to match the system `libgdal`, which is why it is
commented out in `requirements.txt`.

#### Commands

| Task | Command |
|---|---|
| Start in the background | `docker compose up -d` |
| Stop | `docker compose down` |
| Follow the logs | `docker compose logs -f web` |
| Run the tests | `docker compose exec web python manage.py test api` |
| Run the point cloud check | `docker compose exec web python -m api.metadata_engine.test_pointcloud` |
| Create migrations after changing `models.py` | `docker compose exec web python manage.py makemigrations api` |
| Apply migrations | `docker compose exec web python manage.py migrate` |
| Export the OpenAPI file | `docker compose exec web python manage.py spectacular --validate --file openapi.yaml` |
| Open a Django shell | `docker compose exec web python manage.py shell` |
| Reset the database (deletes all data) | `docker compose down -v` |

Code changes on your computer appear in the running container straight away, because the
project folder is mounted into it. After changing `requirements.txt` or the `Dockerfile`,
run `docker compose up --build` again (needed once after pulling the point cloud support,
which adds `laspy`).

#### Trouble?

- **`password authentication failed`:** the database keeps the password it was created with.
  Put the original password back in `.env`, or reset with `docker compose down -v`.
- **`service "web" is not running`:** the container stopped. Run `docker compose logs web`
  to see why.
- **`port is already allocated`:** another program uses port 5432 or 8000. Stop it, or
  change the port mapping in `docker-compose.yml`.
- **`DB_PASSWORD` error on start:** `.env` is missing, or it is not in the same folder as
  `docker-compose.yml`.
- **`No module named 'laspy'`:** the image was built before point cloud support was added.
  Run `docker compose up --build`.

### Option B: run Django on your own machine

Use this if you prefer your own Python environment. The database still runs in Docker.

1. Start only the database:

   ```bash
   cp .env.example .env          # set DB_PASSWORD
   docker compose up -d db
   ```

2. Install GDAL, GEOS and PROJ.
   - Ubuntu/Debian: `sudo apt install gdal-bin libgdal-dev libgeos-dev libproj-dev`
   - macOS: `brew install gdal geos proj` compiles for a long time; conda-forge is lighter:
     `brew install micromamba && micromamba create -n geo -c conda-forge gdal geos proj`

3. Create a Python environment and install the packages:

   ```bash
   python3 -m venv env && source env/bin/activate
   python3 -m pip install -r requirements.txt
   python3 -m pip install GDAL=="$(gdal-config --version)"   # must match the system libgdal
   ```

4. Set the environment variables in every new terminal:

   ```bash
   export DB_PASSWORD=...        # same as in .env
   export GDAL_LIBRARY_PATH=/path/to/libgdal.dylib   # only if Django can't find GDAL
   export GEOS_LIBRARY_PATH=/path/to/libgeos_c.dylib # only if Django can't find GEOS
   ```

5. Run:

   ```bash
   python3 manage.py migrate
   python3 manage.py createsuperuser
   python3 manage.py runserver
   ```

- API docs (Swagger UI): http://127.0.0.1:8000/api/v1/docs/
- OpenAPI file: `python3 manage.py spectacular --validate --file openapi.yaml`

### Tests

```bash
python3 manage.py test api
```

The API tests replace the engine functions with fakes, so they run without the engine
working. Django creates and deletes a temporary `test_diwa` database.

Engine checks:
- `api/metadata_engine/test_pointcloud.py` is a standalone script that builds small LAS/LAZ
  files, runs the engine on them and on `samples/utm15.las`, and checks the results.
  Run it with `python -m api.metadata_engine.test_pointcloud`.
- `api/metadata_engine/test_vector.py` is a Django test for vector extraction.
- `api/metadata_engine/tests.py` is empty.

---

## Endpoints

All endpoints require authentication (session login, or HTTP basic auth for scripts).

| Method and path | Purpose | Responses |
|---|---|---|
| `POST /api/v1/infer/` | Upload a file (multipart `file`), get a draft record and gap report. Fields it fills are tagged `inferred`. | 200, 400 (bad, unreadable or unsupported file), 413 (too large) |
| `POST /api/v1/validate/` | Body `{"record": {...}}`. Returns `is_valid`, `gap_report`, `schema_errors`. Always 200 so forms can render the result. | 200 |
| `POST /api/v1/submit/` | Body `{"record": {...}, "qaqc_confirmed": bool}`. Runs the same checks, assigns an identifier, stores the record. | 201 (returns `record_id`, `version`, `identifier`, `access_url`), 422 (gaps or schema errors; nothing stored) |
| `GET /api/v1/records/` | Approved records, newest first, paginated (50 per page, `?page=`, `?page_size=` up to 200). | 200 |
| `GET /api/v1/records/<uuid>/` | One approved record by its UUID (the `record_id` from `/submit/`, not the `diwa:` identifier). | 200, 404 |
| `GET /api/v1/docs/` | Swagger UI. | |
| `GET /api/v1/schema/` | OpenAPI description. | |

---

## Record format

Defined in `api/serializers.py` (`MetadataContentSerializer`); this is the contract between
the API, the form, the QAQC screen and the pipeline. Every field is optional in the
serializer; completeness is enforced by gap detection.

| Field | Notes |
|---|---|
| `title`, `abstract`, `lineage` | text |
| `contact_email` | email |
| `topic_category` | one of the 19 ISO `MD_TopicCategoryCode` values, e.g. `elevation`, `farming` |
| `keywords` | list of `{keyword, thesaurus (default "GEMET"), uri (optional)}` |
| `crs` | e.g. `EPSG:3067` |
| `bounding_box_bbox` | `[west, south, east, north]`, WGS84 degrees |
| `temporal_extent` | `{start, end, timezone}`; datetimes plus an IANA zone such as `Europe/Helsinki` |
| `statistics` | `{min, max, mean, nodata}` (first band / first numeric field / Z for point clouds) |
| `provenance` | `{field_name: "inferred" or "user"}` |
| `distribution` | `{identifier, access_url}`, read-only, set by the server on submit |

**Required fields** (`REQUIRED_FIELDS` in `api/services.py`, dotted paths): title, abstract,
contact_email, topic_category, keywords, lineage, crs, bounding_box_bbox,
temporal_extent.start, temporal_extent.end, temporal_extent.timezone. The form should ask the
API for gaps rather than keep its own list.

---

## Metadata inference

| Input | Extension | What is extracted |
|-------|-----------|-------------------|
| Rasters | `.tif .tiff .asc .hdf .hdf5 .nc` | Per-band min / max / mean / nodata (GDAL) |
| Vector | `.geojson .json .kml` | CRS, bounding box, geometry type, numeric stats, format |
| Tabular | `.csv .txt .xls .xlsx` | Lon/lat columns -> bbox, date columns -> temporal extent, numeric stats |
| Archives | `.zip` | Zipped shapefiles are opened via GDAL `/vsizip/` (shapefiles must be zipped; `.shp` alone is not accepted) |
| Point clouds | `.las .laz` | From the header: CRS, WGS84 bbox, Z range, creation date, LAS version, point format, point count. From one pass over the points: mean Z and classification classes (as keywords) |

Anything the engine cannot find becomes a **gap** the user fills in. Fields that cannot be
machine-mined (abstract, lineage, contact, topic category, time zone) are expected to come
from the user. Titles are derived from the filename and keywords from column, attribute or
classification names, so users will usually want to edit them.

---

## Metadata engine (`api/metadata_engine/`)

The engine processes geospatial datasets in two stages.

**Stage 1: metadata extraction**
1. `inference.py` reads the uploaded file and calls `metadata_extraction.py`.
2. `metadata_extraction.py` extracts the available metadata. It picks the extractor by file type: `pointcloud_extraction.py` for LAS/LAZ, `vector_extraction.py` for vector and tabular files, GDAL band statistics for rasters.
3. The result is a dict of ISO-related fields, each `{"value": ..., "status": "inferred" | "missing"}` (see `json/filled_example.json` for an example).

**Stage 2: ISO 19139 XML generation and validation**
1. `iso_mapping.py` maps the metadata into an ISO structure and generates YAML.
2. `xml_generation.py` converts that into ISO 19139 XML with pygeometa.
3. `xml_validation.py` validates the XML against the bundled XSD schemas.

**Using it directly**
1. `inference.py`: `infer_metadata(file_path)` returns the inferred-fields report (dict, JSON-serialisable).
2. `xml_generation.py`: `generate_iso19139(json_file)` generates ISO 19139 XML from a JSON file; `generate_iso19139_from_dict(dict)` does the same from an in-memory dict. Both return the XML string.
3. `xml_validation.py`: `validate_iso19139(xml_file)` validates an XML file and returns `(is_valid, [(message, line), ...])`.

| File | Purpose | Status |
|---|---|---|
| `inference.py` | Entry point; picks the extractor by extension | Works |
| `metadata_extraction.py` | Raster statistics, dispatches to the other extractors, tags gaps | Works; rasters give statistics only |
| `vector_extraction.py` | Vector and tabular extraction (CRS, bbox, dates, keywords, stats) | Works on test files |
| `pointcloud_extraction.py` | LAS/LAZ extraction via laspy (header, CRS, WGS84 bbox, Z stats, class keywords) | Works on test files; large files untested |
| `iso_mapping.py` | Maps metadata into an ISO structure (YAML) | Works; does not map topic category, lineage, temporal extent |
| `xml_generation.py` | ISO 19139 XML generation | Works |
| `xml_validation.py` | XSD validation | Works |
| `test_pointcloud.py` | Point cloud check script | Passes |
| `test_vector.py` | Vector extraction Django test | Exists |
| `tests.py` | Engine tests | Empty |

| Folder | Purpose |
|---|---|
| `schemas/` | XSD files used for XML validation |
| `yml_samples/` | Sample YAML files for testing |
| `json/` | JSON files for testing |
| `generated_xml/` | Generated XML files for testing |

### How the engine connects to the API

The engine is kept as it is. Everything that connects it to the API is in
`api/engine_adapters.py`:

- **`infer(path, ext)`** runs `infer_metadata()` and converts its output to the API record
  format. Only fields that were actually found are kept; the API then tags them `inferred`.
  Fields forwarded today: title, abstract, CRS, contact email, keywords, temporal extent,
  bounding box and statistics.
- **`to_xml(record)`** converts an API record to the engine's flat format (defaults from
  `ENGINE_DEFAULTS`), calls `iso_mapping.map_iso_metadata()`, and produces ISO 19139 XML
  with pygeometa.
- **`validate_xml(xml)`** runs `validate_iso19139()` and returns its errors as a list of
  `"line N: message"` strings.

`USE_ENGINE_MAPPER = True` selects the engine's mapper for XML. `False` selects `mcf.py`,
which is intended to also write temporal extent, topic category, lineage and keyword
thesauri (currently failing; see limitations).

Two changes were made to the engine for this: `map_iso_metadata()` takes a dict already in
memory (instead of a JSON file) and reads each field with `get_value()`, so a missing field
becomes empty instead of raising `KeyError`; and `xml_generation.py` was split so
`generate_iso19139_from_dict()` can be called with that dict, while `generate_iso19139()`
still reads a JSON file.

---

## Storage (PostgreSQL / PostGIS)

Tables in `api/models.py`:

| Table | Purpose |
|-------|---------|
| `MetadataRecord` | Current state of one dataset's metadata record: JSON content, ISO XML, footprint polygon, identifier, access URL |
| `RecordVersion` | Immutable snapshot of the record at one version number; a new version never overwrites an old one |
| `ProvenanceTag` | For one field in one version: was it inferred from the file or typed by a user? |
| `QAQCConfirmation` | A user's confirmation of one version on the QAQC screen (who, when, what) |

`store_record()` (`api/storage.py`) writes all of these in one transaction: either all rows
exist or none do.

---

## API documentation (OpenAPI and Swagger UI)

The API is documented with OpenAPI. The description is generated automatically from the
serializers and views by `drf-spectacular`, so it matches the code.

- **OpenAPI file:** `GET /api/v1/schema/` returns the description of every endpoint: the
  URLs, the fields each one accepts and returns, and the possible responses. To save it as
  a file, run `python3 manage.py spectacular --validate --file openapi.yaml`. Other teams
  can read this file, or generate client code from it, without running the server. The
  committed `openapi.yaml` is the version to share with the group.
- **Swagger UI:** `http://127.0.0.1:8000/api/v1/docs/` shows the same description as an
  interactive page. Expand an endpoint to see its fields and example responses; click
  **Try it out** and **Execute** to send a real request to the running server. Log in at
  `/admin/` first, or use **Authorize**, because all endpoints require authentication.
  Swagger UI only works while the server is running.

---

## Project layout

```
.
├── djangoapp/                  Django project (settings, urls, wsgi/asgi)
├── api/
│   ├── views.py                thin HTTP layer, no business logic
│   ├── services.py             gap detection + check_record() gate
│   ├── engine_adapters.py      glue: engine <-> API record format
│   ├── serializers.py          record format / API contract
│   ├── identifiers.py          identifier + access URL (placeholder scheme)
│   ├── storage.py              atomic store_record()
│   ├── models.py               PostGIS models
│   ├── admin.py                read-only admin
│   ├── mcf.py                  alternative pygeometa mapping
│   └── metadata_engine/        inference + ISO 19139 generation/validation
│       ├── inference.py
│       ├── metadata_extraction.py
│       ├── vector_extraction.py
│       ├── pointcloud_extraction.py
│       ├── iso_mapping.py
│       ├── xml_generation.py
│       ├── xml_validation.py
│       └── schemas/            ISO 19139 / GML / XLink XSDs
├── samples/                    sample datasets (incl. utm15.las)
├── openapi.yaml                generated API description
├── Dockerfile
├── docker-compose.yml          services: db (PostGIS 16) + web (Django)
├── requirements.txt
└── Automated Metadata Inference Platform.pdf   design document
```

---

## Links

- DIWA Upload Portal: https://fip-86-50-231-86.kaj.poutavm.fi/
- GitHub org: DigitalWaters-fi
- GDAL: https://gdal.org/en/stable/
- laspy: https://laspy.readthedocs.io/
- exif: https://exif.readthedocs.io/en/latest/usage.html