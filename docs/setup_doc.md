# Setup & Container Deployment Guide

All services run via Docker Compose (`docker-compose.yml`). You do not need Python, GDAL, PostGIS, or Node.js installed on the host.

## 1. Prerequisites

1. Docker Engine / Docker Desktop with the Compose plugin (`docker compose`).
2. Create `.env` in the repository root from `.env.example` and set at least `DB_PASSWORD`:

```bash
cp .env.example .env
```

For production outside Docker Compose development, also set `DJANGO_DEBUG=false`, `SECRET_KEY`, `ALLOWED_HOSTS`, and `CORS_ALLOWED_ORIGINS` (see `.env.example`).

---

## 2. Containers Overview

| Service | Container | Image / Build | Port | Purpose |
|---|---|---|---|---|
| `db` | `diwa-db` | `postgis/postgis:16-3.4` | `5432` | PostgreSQL 16 + PostGIS spatial database (`diwa-pgdata` volume). Stores `MetadataRecord`, `RecordVersion`, `ProvenanceTag`, `QAQCConfirmation`, and the `catalogue_record` SQL view. |
| `web` | `diwa-web` | Built from root `Dockerfile` (`python:3.12-slim` + GDAL/GEOS/PROJ) | `8000` | Django REST API, metadata inference engine (`api/metadata_engine/`), ISO 19139 XML generation and offline XSD validation. Runs `manage.py migrate` automatically on startup. |
| `catalogue` | `diwa-catalogue` | `geopython/pygeoapi:0.23.5` | `5050` | Public OGC API - Records server reading `catalogue_record` via `catalogue/diwa_records.py`. Starts after `web` is healthy. |
| `ui` | `diwa-ui` | `node:20-alpine` | `5173` | React + TypeScript + Vite dev server with hot reload (`./frontend` mounted, `diwa-ui-node-modules` volume). Starts after `web` is healthy. |
| `ui-prod` | `diwa-ui-prod` | Built from `frontend/Dockerfile` (`node:20-alpine` → `nginx:alpine`) | `8080` | Optional static production UI bundle under Compose profile `prod`. Injects `VITE_API_BASE_URL`, `VITE_PORTAL_RETURN_URL`, and `VITE_PORTAL_ALLOWED_ORIGINS` into `/config.js` at startup. |

---

## 3. Starting Containers

### Full Development Stack (`db`, `web`, `catalogue`, `ui`)

```bash
# First run, or after changing Dockerfile / requirements.txt:
docker compose up --build -d

# Regular start (hot-reloads Python and frontend edits):
docker compose up -d
```

### Starting Individual Containers

Compose automatically starts required upstream dependencies (`db` before `web`; `web` before `catalogue`, `ui`, and `ui-prod`):

```bash
# Database only
docker compose up -d db

# Database + Django API
docker compose up -d web

# Public pygeoapi catalogue (also starts db + web)
docker compose up -d catalogue

# Development Web UI (also starts db + web)
docker compose up -d ui

# Production static Web UI on port 8080 (also starts db + web)
docker compose --profile prod up --build -d ui-prod
```

### Stopping Containers

```bash
# Stop all running services (including prod profile if started)
docker compose --profile prod down

# Stop and delete database + node_modules volumes (destructive)
docker compose --profile prod down -v
```

---

## 4. First-Time User Setup & Verification

1. Create a Django user for authenticating with the API and Web UI:

```bash
docker compose exec web python manage.py createsuperuser
```

2. Verify the running endpoints:
   - Web UI (dev): `http://localhost:5173/`
   - Web UI (prod Nginx, if `ui-prod` started): `http://localhost:8080/`
   - Swagger API Docs: `http://localhost:8000/api/v1/docs/`
   - Django Admin: `http://localhost:8000/admin/`
   - `pygeoapi` Catalogue: `http://localhost:5050/`

---

## 5. Running Tests & Build Checks

```bash
# Backend unit, API, and end-to-end sample pipeline tests
docker compose exec -T web python manage.py test api
docker compose exec -T web python manage.py test api.tests_end_to_end

# Metadata engine checks
docker compose exec -T web python manage.py test api.metadata_engine.test_vector
docker compose exec -T web python manage.py test api.metadata_engine.test_raster
docker compose exec -T web python manage.py test api.metadata_engine.test_raster_netcdf
docker compose exec -T web python manage.py test api.metadata_engine.test_pointcloud
docker compose exec -T -e DJANGO_SETTINGS_MODULE=djangoapp.settings web python -m api.metadata_engine.test_raster
docker compose exec -T web python -m api.metadata_engine.test_pointcloud

# Frontend TypeScript check + production bundle build
docker compose exec -T ui npm run build
```

---

## 6. Troubleshooting

- **First boot exits `web` once on an empty database:** `pg_isready` can pass while PostGIS initializes on the very first start. Re-run `docker compose up -d`.
- **View logs for a service:** `docker compose logs -f web` (or `db`, `catalogue`, `ui`, `ui-prod`).
- **Port conflict (`5432`, `8000`, `5050`, `5173`, `8080`):** Stop the conflicting local process or adjust the host port in `docker-compose.yml`.
- **Session cookie issues in browser:** Access both the UI (`localhost:5173`) and API (`localhost:8000`) via `localhost` consistently rather than mixing `localhost` and `127.0.0.1`.

---

## 7. Running Django on the Host (Optional)

If you prefer a local Python environment instead of the `web` container (the `db` container still runs in Docker):

1. Start the database: `cp .env.example .env` (set `DB_PASSWORD`), then `docker compose up -d db`.
2. Install system GDAL, GEOS, and PROJ (`sudo apt install gdal-bin libgdal-dev libgeos-dev libproj-dev` on Ubuntu/Debian; `brew install gdal geos proj` or `micromamba` `conda-forge` on macOS).
3. Create a venv and install packages:
   ```bash
   python3 -m venv env && source env/bin/activate
   python3 -m pip install -r requirements.txt
   python3 -m pip install --no-build-isolation GDAL=="$(gdal-config --version)"
   ```
4. Export `DB_PASSWORD=...`, `DB_HOST=localhost`, `DJANGO_DEBUG=true` (plus `GDAL_LIBRARY_PATH` / `GEOS_LIBRARY_PATH` if Django cannot locate them), then run `python3 manage.py migrate`, `python3 manage.py createsuperuser`, and `python3 manage.py runserver`.
