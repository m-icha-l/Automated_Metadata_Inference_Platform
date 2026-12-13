# DIWA Metadata Platform - Web UI

React + TypeScript + Vite interface for the DIWA Metadata Inference API (`Upload/Infer -> Metadata Form & Validation -> Visual QAQC -> Submit & Portal Handoff`).

## Development (Docker)

From the repository root:

```bash
docker compose up -d
```

- UI dev server: `http://localhost:5173/`
- Backend API: `http://localhost:8000/`

Use `localhost` (rather than `127.0.0.1`) consistently in the browser if using Django session cookies.

## Production Container

A multi-stage `Dockerfile` in `frontend/` builds static assets (`dist/`) and serves them via `nginx:alpine`.

Run locally via the `prod` Compose profile (port `8080`, allowed by Django `DEV_FRONTEND_ORIGINS`):

```bash
docker compose --profile prod up --build -d ui-prod
```

Or build and run standalone:

```bash
docker build -t diwa-metadata-ui ./frontend
docker run -p 8080:80 \
  -e VITE_API_BASE_URL=https://api.example.org \
  -e VITE_PORTAL_RETURN_URL=https://fip-86-50-231-86.kaj.poutavm.fi/ \
  diwa-metadata-ui
```

At container startup, `frontend/docker-entrypoint.d/40-diwa-config.sh` writes `/usr/share/nginx/html/config.js` from `VITE_API_BASE_URL`, `VITE_PORTAL_RETURN_URL`, and `VITE_PORTAL_ALLOWED_ORIGINS`, so environment URLs can be changed without rebuilding the image.

## Configuration

| Variable | Purpose | Default |
|---|---|---|
| `VITE_API_BASE_URL` | Django REST API base URL reachable by the browser | `http://localhost:8000` |
| `VITE_PORTAL_RETURN_URL` | Fallback portal URL for the post-submit handoff link (overridden by allowlisted `?return_url=...`) | `""` |
| `VITE_PORTAL_ALLOWED_ORIGINS` | Comma-separated origins allowed for `?return_url=...` (fallback URL origin is also allowed) | `""` |

Ensure the deployed UI origin is listed in the backend `CORS_ALLOWED_ORIGINS` environment variable (in `.env` for Django).

## Integration & Customization Guide

- **API & Auth (`frontend/src/api/client.ts`):** All requests send `credentials: "include"`, and mutating requests send `X-CSRFToken` (from the `csrftoken` cookie) so portal/Django session cookies work directly. Remove or replace `frontend/src/components/AuthBar.tsx` and `setBasicAuth()` when integrating portal SSO/reverse-proxy auth.
- **Data Contract (`frontend/src/types/metadata.ts`):** Mirrors `api/serializers.py` (`MetadataContentSerializer`). Required-field rules are never hardcoded in the frontend; `MetadataEditor.tsx` reads initial gaps from `POST /api/v1/infer/` and `gap_report.missing_fields` / `schema_errors` from `POST /api/v1/validate/`.
- **Styling (`frontend/src/styles/` & `frontend/src/components/`):** Design tokens (`--color-primary-*`, `--color-bg`, radii, shadows) live in `frontend/src/styles/tokens.css`, matching the DIWA DataLake Upload Portal (`Inter` font, `#1770b8` primary, `#f5f7fa` background). Components use plain CSS classes in `frontend/src/styles/app.css` with no external UI framework (`leaflet/dist/leaflet.css` is used for the QAQC map).
