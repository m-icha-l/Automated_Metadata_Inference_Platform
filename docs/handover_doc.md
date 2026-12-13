# Customer Handover Guide

Overview of what the DIWA team needs to configure or replace when integrating this platform into the DIWA Upload Portal.

For detailed setup, UI, engine, or test instructions, see:
- Containers and startup: [setup_doc.md](setup_doc.md)
- Frontend build and customization: [frontend_doc.md](frontend_doc.md)
- Metadata engine and extraction limits: [engine_doc.md](engine_doc.md)
- Automated and acceptance tests: [testing_doc.md](testing_doc.md)

---

## 1. What to Plug In

### Authentication (Login / Portal Session)
- All `/api/v1/*` endpoints require `IsAuthenticated`, except `GET /api/v1/records/<uuid>/xml/` (`AllowAny`) and the public `pygeoapi` catalogue on port `5050`.
- The backend uses Django's default `SessionAuthentication` + `BasicAuthentication` ([djangoapp/settings.py](../djangoapp/settings.py)).
- The frontend sends `credentials: "include"` and `X-CSRFToken` on every request. To plug in portal SSO or reverse-proxy auth, update or replace [AuthBar.tsx](../frontend/src/components/AuthBar.tsx) and `setBasicAuth()` in [client.ts](../frontend/src/api/client.ts) (see [frontend_doc.md](frontend_doc.md)).

### Identifiers & Storage (`DIWA_*` in `.env`)
Set these in `.env` (documented in [.env.example](../.env.example)) and handled in [api/identifiers.py](../api/identifiers.py):
- `DIWA_IDENTIFIER_PREFIX` (placeholder: `diwa:`)
- `DIWA_DATA_BASE_URL` (placeholder: `https://a3s.fi/CHANGE-ME-bucket`)
- `DIWA_DATA_OBJECT_NAME` (default: `data.zip`)

The platform returns `{ record_id, identifier, access_url }` on `POST /api/v1/submit/`. **The DIWA portal is responsible for uploading the actual dataset file to `access_url`.**

### CORS, Portal Return Link & Runtime URLs
- **Backend `.env`:** Set `CORS_ALLOWED_ORIGINS` to the deployed UI/portal origin(s).
- **Frontend (`ui` / `ui-prod`):** Set `VITE_API_BASE_URL`, `VITE_PORTAL_RETURN_URL`, and `VITE_PORTAL_ALLOWED_ORIGINS` (see [frontend_doc.md](frontend_doc.md)).
- The UI only uses `?return_url=...` for the **Return to Portal** link if its origin matches `VITE_PORTAL_ALLOWED_ORIGINS` or `VITE_PORTAL_RETURN_URL`; otherwise it falls back to `VITE_PORTAL_RETURN_URL`.

### Production Django & XML Defaults (`.env`)
- Switch from dev mode (`DJANGO_DEBUG=true` in `docker-compose.yml`) to `DJANGO_DEBUG=false`, and set `SECRET_KEY` and `ALLOWED_HOSTS`.
- Optionally set `MAX_UPLOAD_MB` (default `200`) and `METADATA_*` defaults (language, rights, organization, contact/author names, author email, and roles) in `.env`.
- Update `server.url`, `django_url`, and metadata/contact/provider URLs in [catalogue/pygeoapi-config.yml](../catalogue/pygeoapi-config.yml) for the production domain.

---

## 2. Important Platform Limitations

*(For metadata extraction, file format, and XML engine limitations, see [engine_doc.md, section 14](engine_doc.md#14-limitations).)*

- **Uploaded files are not stored:** `/api/v1/infer/` deletes the uploaded file immediately after metadata extraction; the portal must handle file storage at `access_url`.
- **Development server & admin:** `docker-compose.yml` runs Django's `runserver` (`DJANGO_DEBUG=true`), and `/admin/` is a dev tool (read-only except deleting `MetadataRecord` rows). Deploy behind a production WSGI/ASGI server (e.g. Gunicorn + Nginx).
- **Immediate publishing & no record editing:** Validated submissions become `APPROVED` and appear in the `pygeoapi` catalogue immediately (no review queue). Updating an existing record (`v2+`) is not implemented yet.
- **No search UI or GEMET autocomplete:** A catalogue search UI is not included (`pygeoapi` exposes the OGC API - Records endpoint on `:5050`), and keywords are free-text rather than fetched from GEMET.
- **UI notes:** **"Start empty draft"** bypasses file inference (added for testing/debugging workflows without uploading a file); the QAQC bounding-box map loads tiles from OpenStreetMap (`tile.openstreetmap.org`). Direct API callers (bypassing the UI timezone dropdown) are not rejected for typos in `temporal_extent.timezone`.
