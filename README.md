# DIWA Metadata Inference Platform

A standalone service that sits between the **DIWA Upload Portal** and data storage. When a
user uploads a file, the service reads it, **infers ISO 19115 / 19139 metadata**, shows the
user what is missing, asks them to **visually confirm** the result, and then hands the user
back to the portal to finish the upload.

**Target delivery:** 11 Dec 2026

> **Status.** The backend (upload, inference, validation, storage, API), the user interface
> (`frontend/`) and the public catalogue are implemented. The portal side (the Upload button
> that opens this service, and sending the data file onward) is DIWA's part. See
> [Plan and status](#plan-and-status).

---

## How it works

```
 ┌─────────────────────────┐
 │  DIWA Upload Portal     │
 │  [ Upload ] button      │
 └───────────┬─────────────┘
             │ 1. user clicks Upload -> opens our interface
             ▼
 ┌─────────────────────────┐
 │  Upload interface       │   frontend/ (React), http://localhost:5173
 │  login + file picker    │
 └───────────┬─────────────┘
             │ 2. POST /api/v1/infer/   (multipart file)
             ▼
 ┌──────────────────────────────────────────────────────────┐
 │  Django REST API   (api/views.py -> api/services.py)     │
 │                                                          │
 │   3. Inference engine  (api/metadata_engine/)            │
 │      ├─ rasters: GDAL -> CRS, bbox, statistics,          │
 │      │   histogram                                       │
 │      ├─ vector / tabular: GDAL-OGR, CSV/Excel parsing,   │
 │      │   filename mining -> CRS, bbox, dates, keywords,  │
 │      │   statistics                                      │
 │      ├─ point clouds (LAS/LAZ): laspy -> CRS, WGS84      │
 │      │   bbox, date, height statistics + histogram,      │
 │      │   class keywords                                  │
 │      └─ every field tagged "inferred" or "missing"       │
 │                                                          │
 │   -> draft record + gap report returned to the interface │
 └───────────┬──────────────────────────────────────────────┘
             │ 4. metadata form: user corrects wrong guesses, fills the gaps
             │    (the form calls POST /validate/ to check the record)
             ▼
 ┌─────────────────────────┐
 │  QAQC screen            │   user ticks three boxes before submitting:
 │  map + bbox, dates +    │   location, time period, value distribution
 │  timezone, histogram    │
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
             ├──────────────────────────────┐
             ▼                              ▼
 ┌─────────────────────────┐   ┌──────────────────────────────┐
 │  Back to DIWA Portal    │   │  Catalogue (pygeoapi)        │
 │  return link with the   │   │  OGC API - Records, public,  │
 │  identifier + access URL│   │  http://localhost:5050       │
 │  (set in the UI's .env) │   │  each record + its ISO XML   │
 └─────────────────────────┘   └──────────────────────────────┘

  Storage: PostgreSQL + PostGIS (Docker)
```

### Step by step

| # | Where | What happens |
|---|-------|--------------|
| 1 | Portal | Upload button opens this service's interface. |
| 2 | Interface -> API | The user logs in and picks a file, which is sent to `POST /api/v1/infer/`. Checks: login, size limit (`MAX_UPLOAD_MB`, default 200), extension allow-list. The file is written to a temp dir and deleted afterwards; **only metadata is kept**. |
| 3 | Engine | `infer_metadata()` extracts what it can with GDAL/OGR (or laspy for point clouds). `detect_gaps()` marks each field `inferred` or `missing`. The adapter converts the result to the API record format. A file that can't be read gives a 400 with the reason. |
| 4 | Interface | The metadata form shows the pre-filled fields with gaps highlighted. `POST /validate/` returns `is_valid`, `gap_report` and `schema_errors` without storing anything. |
| 5 | Interface | The QAQC screen shows the location (bounding box and map), the time period and time zone, and the value statistics with a histogram. Nothing is edited here; the user ticks three confirmation boxes, and `/submit/` refuses records without `qaqc_confirmed: true`. |
| 6 | API | `POST /api/v1/submit/` runs the same gate as `/validate/`, so API clients cannot skip gap detection or schema validation. Then it assigns an identifier and stores everything atomically. |
| 7 | Catalogue | The published record appears in the public catalogue (OGC API - Records) with its ISO 19139 XML. |
| 8 | Portal | If `VITE_PORTAL_RETURN_URL` is set, the result page links back to the portal with the identifier and `access_url`. Sending the data file onward is DIWA's part. |

`/validate/` and `/submit/` call the same `check_record()`. Views contain no business logic;
they call functions in `api/services.py`. If fields are missing, the XML is not generated,
so an empty `schema_errors` then means the schema check was skipped, not that it passed.

---

## Plan and status

**Status as of 9 Dec 2026.** The whole backend pipeline runs without fakes on every file in
`samples/` (GeoTIFF, ASCII grid, NetCDF, LAS/LAZ, CSV, Excel, GeoJSON, zipped shapefiles) and
on generated HDF4/HDF5, KML, JSON and TXT files: upload, inference, gap report, submission,
ISO 19139 XML and XSD validation (`api/tests_end_to_end.py`). The catalogue (OGC API -
Records) serves submitted records. The UI (`frontend/`) covers upload, the metadata form, the
QAQC screen and the result page with an optional portal return link.

Status values: **Implemented**, **Partial** (works, with limits noted), **Not started**.

### General plan

| Stage | Status | Notes |
|-------|--------|-------|
| 1. Portal upload button -> our interface | Not started | No redirect or integration with the portal. |
| 2. File upload to the service | Implemented | `POST /infer/`: authentication, size limit (`MAX_UPLOAD_MB`), extension allow-list, sanitised temp file. |
| 3. Engine infers metadata | Implemented | Rasters, vector, tabular and point cloud files: CRS, bbox, dates where the file has them, format, data/geometry type, keywords, statistics and a value histogram. See [Metadata inference](#metadata-inference). |
| 4. User reviews and fills gaps | Implemented | Metadata form in the UI (`MetadataEditor.tsx`) with gaps highlighted; the API side is the gap report and `/validate/`. |
| 5. Visual confirmation | Implemented | QAQC screen in the UI (`QaqcReview.tsx`): map, time period, histogram and three confirmation boxes. `/submit/` requires `qaqc_confirmed: true` and stores the confirmation. |
| 6. Save as ISO 19139 | Implemented | Every record field reaches the XML, which passes XSD validation, and is stored with versioning and provenance. |
| 7. Finish upload back on the portal | Partial | The result page links back to the portal with the identifier and `access_url` when `VITE_PORTAL_RETURN_URL` is set. Nothing in this service uploads the data file to the `access_url`; that is DIWA's part. |
| 8. Catalogue (OGC API - Records) | Implemented | pygeoapi at port 5050 with `bbox`, `datetime` and `q` search. See [Catalogue](#catalogue-ogc-api---records). |

### Components and status

Task numbers are the team's. Functions live in `api/services.py` and are wired to their
implementations (`engine_adapters.py`, `identifiers.py`, `storage.py`). Keep the signatures;
the docstrings in `services.py` are the contract.

| Task | Component / function | Status | Notes |
|------|----------------------|--------|-------|
| 1 Inference | `infer(path, ext)`; owns `SUPPORTED_EXTENSIONS` | Implemented | Returns a draft record dict; raises `UnreadableFile` with a readable message for unsupported or unreadable input. EXIF (photos) not implemented. |
| 3 Form | `frontend/src/components/MetadataEditor.tsx` | Implemented | Built against `openapi.yaml`; asks the API for gaps rather than keeping a separate required-field list. |
| 4 QAQC screen | `frontend/src/components/QaqcReview.tsx` | Implemented | Map, dates + timezone, value histogram (`statistics.histogram`). Sends `qaqc_confirmed: true` on submit. |
| 5 Schema validation | `to_xml(record)`, `validate_xml(xml)` | Implemented | ISO 19139 XML (pygeometa) and XSD validation. Schematron / INSPIRE checks not added. |
| 6 Identifier and URL | `assign_identifier(record)` | Implemented | `<prefix><uuid>` and an Allas URL, both set in `.env`. A different scheme (e.g. DOI) would only change `identifiers.py`. |
| 7 API | views, serializers, OpenAPI | Implemented | |
| 8 Storage | `store_record(...)`, models | Implemented | PostgreSQL/PostGIS, one transaction. Editing a published record (version 2+) is not implemented. |
| 9 Catalogue | pygeoapi + `catalogue/diwa_records.py` | Implemented | Reads the `catalogue_record` database view. |

To change the record format, edit `api/serializers.py` and tell the group, because the form,
the QAQC screen and the engine adapter all build on it.

---

## What works today

- Authenticated REST API with Swagger UI and a generated OpenAPI file (`openapi.yaml`)
- File upload with a configurable size limit (`MAX_UPLOAD_MB`, default 200), an extension allow-list and sanitised temp-file handling; the uploaded file is deleted after inference
- Inference from rasters (`.tif`, `.tiff`, `.asc`, `.nc`, `.hdf`, `.hdf5`): CRS, bounding box (WGS84), format and per-band statistics without nodata
- Inference from vector files (`.geojson`, `.json`, `.kml`, zipped shapefiles) and tabular files (`.csv`, `.txt`, `.xls`, `.xlsx`): title, keywords, CRS, bounding box, temporal extent, format, geometry type and numeric statistics. Tables without lat/lon or x/y columns are accepted with the CRS and bounding box left for the user
- Inference from point clouds (`.las`, `.laz`) from the header without loading the points: CRS, WGS84 bounding box, Z range, mean elevation, creation date (also used as the time period when the file name has no date), LAS version and keywords from the classification codes
- A 20-bin value histogram for the QAQC screen, for every file type
- Every value tagged `inferred` or `user` (provenance)
- Gap detection against a fixed list of required fields
- ISO 19139 XML with every record field (including topic category, lineage, time period in the user's time zone, dataset date, format, contacts and rights) and XSD validation against the bundled schemas
- One validation gate shared by `/validate/` and `/submit/`; `/submit/` also requires the QAQC confirmation
- Atomic storage in PostgreSQL/PostGIS: record, immutable version history, provenance tags, QAQC confirmation, spatial footprint
- Public OGC API - Records catalogue (pygeoapi) with `bbox`, `datetime` and `q` search, linking each record's ISO XML
- Paginated record retrieval and a read-only Django admin
- Settings from `.env` (see `.env.example`); CORS for a browser frontend
- Docker setup (PostGIS + Django + pygeoapi)
- Automated tests: API tests with fakes (`api/tests.py`), real end-to-end tests on all samples (`api/tests_end_to_end.py`), engine tests

---

## Current behaviour and limitations

These are the facts a reader of the code would otherwise have to discover.

**Inference**
- The engine never returns a time zone, so `temporal_extent.timezone` (a required field) is always filled in by the user. Dates read from files keep their UTC offset when the file states one.
- Rasters without a CRS (e.g. an `.asc` without its `.prj`) get no CRS or bounding box; the user enters them.
- NetCDF and HDF files with several variables/datasets are rejected with a message asking for a single dataset. Files with one dataset work.
- A raster whose cells are all nodata gets statistics without a histogram.
- Point clouds: only `.las` and `.laz`. The mean-elevation pass is skipped above 100 million points (the Z range still comes from the header).
- Not supported, with a clear error from `/infer/`: photos (`.jpg` etc.; `exif` is in `requirements.txt` but unused), the Datastream `.zip` of CSV time series, a standalone `.shp` (upload shapefiles as `.zip`).

**ISO 19139 output**
- Blank optional fields (organisation, contact/author name and role, rights, language) are filled from `METADATA_DEFAULTS` (`.env`); blank is allowed.
- The dataset date is the inferred or user-entered `dataset_date`, else the start of the time period.
- pygeometa writes the old GML namespace; `to_xml()` in `engine_adapters.py` switches it to GML 3.2 so the time period validates against the ISO 19139 (2007) schemas.

**Submission and storage**
- `/submit/` rejects `qaqc_confirmed: false` (400).
- A successful submit becomes `APPROVED` immediately and appears in the public catalogue; there is no review step.
- The ISO XML endpoint and the catalogue are public; the record list and detail endpoints need login.
- The identifier is `<DIWA_IDENTIFIER_PREFIX><uuid>` and the access URL `<DIWA_DATA_BASE_URL>/<uuid>/<DIWA_DATA_OBJECT_NAME>`, all three set in `.env`. Nothing stores the data file there; the portal has to.
- A published record cannot be edited yet (no version 2).
- Bounding boxes that cross the antimeridian are stored without a footprint polygon.

**Deployment**
- `docker-compose.yml` runs Django's development server with `DJANGO_DEBUG=true`. For a server set `DJANGO_DEBUG=false`, `SECRET_KEY` and `ALLOWED_HOSTS`, and run behind a production web server.
- Login uses Django's built-in session login (and HTTP basic auth for scripts).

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
   - Catalogue (OGC API - Records): http://localhost:5050

   Log in at `/admin/` first. The API endpoints require authentication; the catalogue and
   each record's ISO XML are public.

GDAL is installed by the `Dockerfile` to match the system `libgdal`, which is why it is
commented out in `requirements.txt`.

#### Commands

| Task | Command |
|---|---|
| Start in the background | `docker compose up -d` |
| Stop | `docker compose down` |
| Follow the logs | `docker compose logs -f web` |
| Run all tests (API, engine, end-to-end) | `docker compose exec web python manage.py test api` |
| Run only the end-to-end test on `samples/` | `docker compose exec web python manage.py test api.tests_end_to_end` |
| Run the point cloud check | `docker compose exec web python -m api.metadata_engine.test_pointcloud` |
| Run the raster check | `docker compose exec web python -m api.metadata_engine.test_raster` |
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
- **`port is already allocated`:** another program uses port 5432, 8000 or 5050. Stop it, or
  change the port mapping in `docker-compose.yml`. (The catalogue uses 5050 because macOS
  AirPlay takes 5000.)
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
   export DJANGO_DEBUG=true      # development mode (docker-compose sets this for you)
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

Django creates and deletes a temporary `test_diwa` database.

- `api/tests.py`: API gate, storage, retrieval, catalogue view, CORS. The engine and XML
  steps are replaced by fakes here, so these run fast.
- `api/tests_end_to_end.py`: **no fakes.** Every file in `samples/` (up to 50 MB) goes
  through `/infer/` -> fill only the gaps -> `/submit/`, and the stored XML must pass the XSD
  and contain every field. Also checks that unsupported files get a clear error.
- `api/metadata_engine/test_vector.py`: Django test for vector extraction.
- `api/metadata_engine/test_pointcloud.py` and `test_raster.py`: standalone scripts
  (`python -m api.metadata_engine.test_pointcloud`, `...test_raster`).

---

## Endpoints

The API endpoints require authentication (session login, or HTTP basic auth for scripts),
except the ISO XML of published records.

| Method and path | Purpose | Responses |
|---|---|---|
| `POST /api/v1/infer/` | Upload a file (multipart `file`), get a draft record and gap report. Fields it fills are tagged `inferred`. | 200, 400 (bad, unreadable or unsupported file, with an `error` message), 413 (too large) |
| `POST /api/v1/validate/` | Body `{"record": {...}}`. Returns `is_valid`, `gap_report`, `schema_errors`. Always 200 so forms can render the result. | 200 |
| `POST /api/v1/submit/` | Body `{"record": {...}, "qaqc_confirmed": true}`. Runs the same checks, assigns an identifier, stores the record. | 201 (returns `record_id`, `version`, `identifier`, `access_url`), 400 (`qaqc_confirmed` not true), 422 (gaps or schema errors; nothing stored) |
| `GET /api/v1/records/` | Approved records, newest first, paginated (50 per page, `?page=`, `?page_size=` up to 200). | 200 |
| `GET /api/v1/records/<uuid>/` | One approved record by its UUID (the `record_id` from `/submit/`, not the `diwa:` identifier). | 200, 404 |
| `GET /api/v1/records/<uuid>/xml/` | The record's ISO 19139 XML. **Public.** | 200, 404 |
| `GET /api/v1/docs/` | Swagger UI. | |
| `GET /api/v1/schema/` | OpenAPI description. | |

### Catalogue (OGC API - Records)

pygeoapi (service `catalogue`, http://localhost:5050) serves every `APPROVED` record from the
`catalogue_record` database view (`api/migrations/0004_catalogue_view.py`) through
`catalogue/diwa_records.py`. A submitted record appears immediately. Public, CORS enabled.

- Browse: http://localhost:5050/collections/metadata/items (add `?f=json` for JSON)
- Search: `bbox=west,south,east,north`, `datetime=start/end` (`..` = open; matches records
  whose time period overlaps), `q=words` (every word must appear in title, abstract,
  keywords, topic or lineage). Example: `?q=lidar&bbox=19,59,32,71`
- Each record links to its ISO XML (`rel: alternate`) and the data (`rel: enclosure`).

If the record format or `MetadataRecord` changes, update the view in a new migration.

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
| `statistics` | `{min, max, mean, nodata, histogram}` (first band / first numeric field / Z for point clouds). `histogram` is `{bin_edges: [21], counts: [20]}` for the QAQC chart |
| `dataset_date` | date the dataset was created (inferred from file tags or LAS header when present) |
| `format`, `format_version` | e.g. `GTiff`, `LAS` `1.4`; inferred |
| `data_type` | ISO spatial representation type: `vector`, `grid`, ...; inferred |
| `geometry_type` | ISO geometric object type: `point`, `curve`, `surface`, ...; inferred for vector data |
| `contact_name`, `contact_organization`, `contact_role`, `author_name`, `author_organization`, `author_email`, `author_role`, `rights`, `language` | optional; blank values come from `METADATA_DEFAULTS` (`.env`). Roles are ISO `CI_RoleCode` values |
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
| Rasters | `.tif .tiff .asc .hdf .hdf5 .nc` | CRS, WGS84 bbox, format, per-band min / max / mean / nodata and histogram (nodata excluded) (GDAL) |
| Vector | `.geojson .json .kml` | CRS, bounding box, geometry type, numeric stats, format |
| Tabular | `.csv .txt .xls .xlsx` | Lon/lat columns -> bbox, date columns -> temporal extent, numeric stats |
| Archives | `.zip` | Zipped shapefiles are opened via GDAL `/vsizip/` (shapefiles must be zipped; `.shp` alone is not accepted) |
| Point clouds | `.las .laz` | From the header: CRS, WGS84 bbox, Z range, creation date, LAS version, point format, point count. From one pass over the points: mean Z and classification classes (as keywords) |

Every file type also returns a 20-bin value histogram. Anything the engine cannot find becomes a **gap** the user fills in. Fields that cannot be
machine-mined (abstract, lineage, contact, topic category, time zone) are expected to come
from the user. Titles are derived from the filename and keywords from column, attribute or
classification names, so users will usually want to edit them.

---

## Metadata engine (`api/metadata_engine/`)

The engine processes geospatial datasets in two stages.

**Stage 1: metadata extraction**
1. `inference.py` reads the uploaded file and calls `metadata_extraction.py`.
2. `metadata_extraction.py` extracts the available metadata. It picks the extractor by file type: `pointcloud_extraction.py` for LAS/LAZ, `vector_extraction.py` for vector and tabular files, `raster_extraction.py` for rasters.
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
| `metadata_extraction.py` | Dispatches to the extractors, tags gaps | Works |
| `raster_extraction.py` | Raster extraction (CRS, bbox, nodata-safe stats and histogram, in chunks) | Works on all raster samples |
| `vector_extraction.py` | Vector and tabular extraction (CRS, bbox, dates, keywords, stats) | Works on test files |
| `pointcloud_extraction.py` | LAS/LAZ extraction via laspy (header, CRS, WGS84 bbox, Z stats, class keywords) | Works, incl. a 6.6M-point file |
| `histogram.py` | Shared 20-bin histogram helper | Works |
| `iso_mapping.py` | Maps metadata into an ISO structure (YAML) | Works; topic category, time period and lineage are added by the adapter |
| `xml_generation.py` | ISO 19139 XML generation from a JSON file or dict | Works (the API builds its XML in `to_xml()`) |
| `xml_validation.py` | XSD validation | Works |
| `test_raster.py`, `test_pointcloud.py` | Check scripts | Pass |
| `test_vector.py` | Vector extraction Django test | Passes |
| `tests.py` | Engine tests | Empty; real end-to-end tests are in `api/tests_end_to_end.py` |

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
  Fields forwarded: title, abstract, CRS, contact email, keywords, temporal extent, bounding
  box, statistics with histogram, format, format version, data type (`raster` becomes ISO
  `grid`), geometry type and dataset date.
- **`to_xml(record)`** converts an API record to the engine's flat format, filling blank
  optional fields from `settings.METADATA_DEFAULTS` and writing the time period in the
  record's time zone. It calls `iso_mapping.map_iso_metadata()`, adds topic category, time
  period and lineage (which the mapper does not write), writes the XML with pygeometa, and
  declares the GML 3.2 namespace.
- **`validate_xml(xml)`** runs `validate_iso19139()` and returns its errors as a list of
  `"line N: message"` strings.

Changes made to the engine for the API: `map_iso_metadata()` takes a dict already in memory
and reads each field with `get_value()` (a missing field becomes empty), and
`xml_generation.py` was split so `generate_iso19139_from_dict()` can be called with that
dict.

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
│   ├── identifiers.py          identifier + access URL
│   ├── storage.py              atomic store_record()
│   ├── models.py               PostGIS models
│   ├── admin.py                read-only admin
│   ├── tests.py                API tests (engine faked)
│   ├── tests_end_to_end.py     real pipeline on every sample
│   └── metadata_engine/        inference + ISO 19139 generation/validation
│       ├── inference.py
│       ├── metadata_extraction.py
│       ├── raster_extraction.py
│       ├── vector_extraction.py
│       ├── pointcloud_extraction.py
│       ├── histogram.py
│       ├── iso_mapping.py
│       ├── xml_generation.py
│       ├── xml_validation.py
│       └── schemas/            ISO 19139 / GML / XLink XSDs
├── catalogue/                  pygeoapi config + Records provider (task 9)
├── samples/                    sample datasets used by the end-to-end test
├── openapi.yaml                generated API description
├── .env.example                every setting, with comments
├── Dockerfile
├── docker-compose.yml          services: db (PostGIS 16) + web (Django) + catalogue (pygeoapi)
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