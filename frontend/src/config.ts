interface DiwaRuntimeConfig {
  apiBaseUrl?: string;
  portalReturnUrl?: string;
  portalAllowedOrigins?: string;
}

declare global {
  interface Window {
    __DIWA_CONFIG__?: DiwaRuntimeConfig;
  }
}

const runtimeConfig = typeof window !== "undefined" ? window.__DIWA_CONFIG__ : undefined;

const rawApiBase = (
  runtimeConfig?.apiBaseUrl ||
  import.meta.env.VITE_API_BASE_URL ||
  "http://localhost:8000"
).trim();
export const API_BASE_URL = rawApiBase.replace(/\/+$/, "");

function safeHttpUrl(candidate: string | null | undefined): string {
  if (!candidate) return "";
  try {
    const parsed = new URL(candidate);
    if (parsed.protocol === "http:" || parsed.protocol === "https:") {
      return parsed.toString();
    }
  } catch {
    return "";
  }
  return "";
}

function parseAllowedOrigins(raw: string | undefined, fallbackUrl: string): Set<string> {
  const origins = new Set<string>();
  if (fallbackUrl) {
    origins.add(new URL(fallbackUrl).origin);
  }
  for (const item of (raw || "").split(",")) {
    const trimmed = item.trim();
    if (!trimmed) continue;
    try {
      const parsed = new URL(trimmed);
      if (parsed.protocol === "http:" || parsed.protocol === "https:") {
        origins.add(parsed.origin);
      }
    } catch {
      // Ignore malformed origin entries.
    }
  }
  return origins;
}

export function getPortalReturnUrl(): string {
  const fallbackUrl =
    safeHttpUrl(runtimeConfig?.portalReturnUrl) ||
    safeHttpUrl(import.meta.env.VITE_PORTAL_RETURN_URL);

  const rawAllowed =
    runtimeConfig?.portalAllowedOrigins !== undefined
      ? runtimeConfig.portalAllowedOrigins
      : import.meta.env.VITE_PORTAL_ALLOWED_ORIGINS;
  const allowedOrigins = parseAllowedOrigins(rawAllowed, fallbackUrl);

  const param = safeHttpUrl(new URLSearchParams(window.location.search).get("return_url"));
  if (param && allowedOrigins.has(new URL(param).origin)) {
    return param;
  }
  return fallbackUrl;
}

// Mirrors SUPPORTED_EXTENSIONS in api/services.py; file size limits are enforced by the API.
export const SUPPORTED_EXTENSIONS = [
  ".zip",
  ".geojson",
  ".json",
  ".kml",
  ".csv",
  ".txt",
  ".xls",
  ".xlsx",
  ".tif",
  ".tiff",
  ".asc",
  ".hdf",
  ".hdf5",
  ".nc",
  ".las",
  ".laz",
] as const;
