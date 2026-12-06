interface DiwaRuntimeConfig {
  apiBaseUrl?: string;
  portalReturnUrl?: string;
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

export function getPortalReturnUrl(): string {
  const param = new URLSearchParams(window.location.search).get("return_url");
  return (
    safeHttpUrl(param) ||
    safeHttpUrl(runtimeConfig?.portalReturnUrl) ||
    safeHttpUrl(import.meta.env.VITE_PORTAL_RETURN_URL)
  );
}

// Mirrors MAX_UPLOAD_BYTES and SUPPORTED_EXTENSIONS in api/views.py and api/services.py.
export const MAX_UPLOAD_BYTES = 200 * 1024 * 1024;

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
