# DIWA Metadata Inference Platform

A standalone service that sits between the **DIWA Upload Portal** and data storage. When a
user uploads a geospatial or tabular file, the service reads it, **infers ISO 19115 / 19139
metadata**, highlights missing fields, asks the user to **visually confirm** the result (QAQC),
assigns a persistent identifier, publishes the record to an OGC API - Records catalogue, and
hands the user back to the portal to finish the upload.

> **Status -> implementation done, HANDING OVER to the customer** The backend (upload, inference, ISO 19139 XML generation/validation, PostGIS
> storage, REST API), the Web UI (`frontend/`), and the public `pygeoapi` catalogue are
> implemented. The portal side (opening this service from the DIWA Upload button and sending
> the data file to the returned `access_url`) is DIWA's part. See
> [Customer Handover Guide](docs/handover_doc.md).

---

## Documentation

All detailed setup, integration, engine, and testing guides live in [`docs/`](docs/):

| Guide | Audience & contents |
|---|---|
| [docs/handover_doc.md](docs/handover_doc.md) | **Start here for portal integration:** auth hooks, `DIWA_*` identifiers/URLs, CORS/return links, production flags, and platform limitations |
| [docs/setup_doc.md](docs/setup_doc.md) | Docker Compose services (`db`, `web`, `catalogue`, `ui`, `ui-prod`), startup, test commands, troubleshooting, and optional host setup |
| [docs/frontend_doc.md](docs/frontend_doc.md) | React + TypeScript + Vite UI, Nginx runtime `/config.js`, `VITE_*` variables, and styling/auth customization |
| [docs/engine_doc.md](docs/engine_doc.md) | Supported file types, extraction rules, ISO 19139 XML mapping/validation, memory handling, and extending the engine |
| [docs/testing_doc.md](docs/testing_doc.md) | Automated test inventory (124 tests), benchmarks, bug history, known gaps, and acceptance test results |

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
             │ 4. metadata form: user corrects values, fills gaps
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
 │   c. XML -> offline XSD schema validation                │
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
 │  (set via VITE_* / URL) │   │  each record + its ISO XML   │
 └─────────────────────────┘   └──────────────────────────────┘

  Storage: PostgreSQL + PostGIS (Docker)
```

### Flow summary

1. **Upload & Infer (`POST /api/v1/infer/`):** Checks login, size limit (`MAX_UPLOAD_MB`, default `200`), and supported extensions. The file is read from a temporary directory and deleted immediately afterwards—**only metadata is stored**.
2. **Edit & Validate (`POST /api/v1/validate/`):** The React form highlights gaps reported by the API (`REQUIRED_FIELDS` in `api/services.py`) and checks both completeness and ISO 19139 XSD validity without persisting anything.
3. **Visual QAQC & Submit (`POST /api/v1/submit/`):** The user confirms spatial extent (Leaflet map), temporal extent + timezone, and value statistics/histogram. Submitting requires `qaqc_confirmed: true`, re-runs the validation gate (`services.check_record`), assigns an identifier and `access_url`, and saves record, version history, provenance tags, and QAQC confirmation atomically in PostGIS.
4. **Publish & Handover:** Approved records appear immediately in the public `pygeoapi` catalogue (`:5050`) with links to their public ISO 19139 XML (`/api/v1/records/<uuid>/xml/`). When configured, the UI provides a return link to the DIWA portal with `record_id`, `identifier`, and `access_url`.

### Standalone today, ready for DIWA portal integration

Today the platform runs as a self-contained standalone system with its own login, Web UI, API, database, and public catalogue, while being prepared for smooth integration into the DIWA Upload Portal without rewriting core logic:

- **Drop-in auth & session compatibility:** Every frontend API request sends `credentials: "include"` and `X-CSRFToken`, and Django is configured with `CORS_ALLOW_CREDENTIALS = True`, `CSRF_TRUSTED_ORIGINS`, and `CORS_ALLOWED_ORIGINS` (`djangoapp/settings.py`). Existing portal session cookies or reverse-proxy SSO work directly; the standalone login bar (`AuthBar.tsx` + in-memory Basic Auth in `frontend/src/api/client.ts`) is isolated so it can be replaced cleanly.
- **Portal handoff links:** The UI accepts an allowlisted `?return_url=...` query parameter (validated against `VITE_PORTAL_ALLOWED_ORIGINS` / `VITE_PORTAL_RETURN_URL` in `frontend/src/config.ts`) and renders a **Return to Portal** link after submission carrying `record_id`, `identifier`, and `access_url` so the portal can upload the dataset file to Allas.
- **Runtime configuration without rebuilds:** Production UI containers (`ui-prod`) inject `VITE_API_BASE_URL`, `VITE_PORTAL_RETURN_URL`, and `VITE_PORTAL_ALLOWED_ORIGINS` into `/config.js` at startup (`frontend/docker-entrypoint.d/40-diwa-config.sh`). On the backend, identifier prefixes and Allas bucket URLs (`DIWA_*`), upload limits, XML defaults (`METADATA_*`), and production Django/CORS settings are all environment-driven via `.env` (plus `django_url` and `cors: true` in `catalogue/pygeoapi-config.yml`).

See [docs/handover_doc.md](docs/handover_doc.md) and [docs/frontend_doc.md](docs/frontend_doc.md) for the step-by-step integration checklist.

---

## Quick start (Docker)

Requires Docker Engine / Docker Desktop with the Compose plugin (`docker compose`).

```bash
cp .env.example .env          # set DB_PASSWORD=...
docker compose up --build     # starts db, web, catalogue, and ui
```

In another terminal, create a login user:

```bash
docker compose exec web python manage.py createsuperuser
```

Services:
- **Web UI (dev):** http://localhost:5173/ (or static Nginx `ui-prod` on http://localhost:8080/ with `--profile prod`)
- **Swagger UI (API docs):** http://localhost:8000/api/v1/docs/
- **Django Admin (read-only; delete enabled):** http://localhost:8000/admin/
- **Catalogue (OGC API - Records):** http://localhost:5050/

For full container commands, tests, troubleshooting, and non-Docker setup, see [docs/setup_doc.md](docs/setup_doc.md).

---

## Architecture & API overview

- **REST API & OpenAPI:** Thin HTTP views (`api/views.py`) delegate to `api/services.py`. The API contract is defined in `api/serializers.py` (`MetadataContentSerializer`) and exported to [openapi.yaml](openapi.yaml) via `drf-spectacular`.
  - `POST /api/v1/infer/` — upload file, get draft record + gap report
  - `POST /api/v1/validate/` — check required fields + XSD validity
  - `POST /api/v1/submit/` — validate, assign identifier, store atomically (`qaqc_confirmed: true`)
  - `GET /api/v1/records/` and `GET /api/v1/records/<uuid>/` — approved records (authenticated)
  - `GET /api/v1/records/<uuid>/xml/` — ISO 19139 XML (public)
  - `GET /api/v1/docs/` and `GET /api/v1/schema/` — Swagger UI and OpenAPI schema
- **Inference & XML Engine (`api/metadata_engine/`):** Supports rasters (`.tif`, `.tiff`, `.asc`, `.hdf`, `.hdf5`, `.nc`), vectors (`.geojson`, `.json`, `.kml`, zipped shapefiles/GeoJSON/KML `.zip`), tables (`.csv`, `.txt`, `.xls`, `.xlsx`), and point clouds (`.las`, `.laz`). See [docs/engine_doc.md](docs/engine_doc.md) for extraction rules and limitations.
- **Catalogue (`catalogue/`):** `pygeoapi` (`0.23.5`) serves `APPROVED` records from the `catalogue_record` PostGIS view (`api/migrations/0004_catalogue_view.py`) via `catalogue/diwa_records.py` with `bbox`, `datetime` overlap, and `q` keyword search.

---

## Project layout

```
.
├── djangoapp/                  Django project (settings, urls, wsgi/asgi)
├── api/
│   ├── views.py                thin HTTP layer, no business logic
│   ├── services.py             gap detection + check_record() gate
│   ├── engine_adapters.py      glue: engine <-> API record format & XML
│   ├── serializers.py          record format / API contract
│   ├── identifiers.py          identifier + access URL assignment
│   ├── storage.py              atomic store_record()
│   ├── models.py               PostGIS models (record, versions, provenance, QAQC)
│   ├── admin.py                read-only admin
│   ├── tests.py                API tests (engine faked)
│   ├── tests_units.py          function-level unit tests
│   ├── tests_end_to_end.py     real pipeline on every sample
│   └── metadata_engine/        inference extractors, ISO 19139 mapping, XSD schemas & tests
├── frontend/                   React + TypeScript + Vite Web UI (Dockerfile, nginx, src/)
├── catalogue/                  pygeoapi config + Records provider
├── docs/                       setup, frontend, engine, testing, and handover guides
├── scripts/                    benchmark.py (engine timing & memory benchmarks)
├── samples/                    sample datasets used by automated tests
├── openapi.yaml                generated OpenAPI 3.0 description
├── .env.example                environment configuration template
├── Dockerfile                  backend container (python:3.12-slim + GDAL/GEOS/PROJ)
├── docker-compose.yml          db (PostGIS) + web (Django) + catalogue (pygeoapi) + ui / ui-prod
├── requirements.txt
└── Automated Metadata Inference Platform.pdf   design document
```

---

## Links

- DIWA Upload Portal: https://fip-86-50-231-86.kaj.poutavm.fi/
- GitHub org: https://github.com/DigitalWaters-fi
- GDAL: https://gdal.org/en/stable/
- laspy: https://laspy.readthedocs.io/
