import { API_BASE_URL } from "../config";
import type {
  InferResponse,
  MetadataContent,
  SubmitResponse,
  ValidateResponse,
} from "../types/metadata";

export interface BasicCredentials {
  username: string;
  password: string;
}

export class ApiError extends Error {
  status: number;
  data: unknown;

  constructor(status: number, message: string, data?: unknown) {
    super(message);
    this.status = status;
    this.data = data;
  }
}

// Held in memory only so portal session auth can replace this cleanly later.
let inMemoryBasicAuth: BasicCredentials | null = null;

export function setBasicAuth(credentials: BasicCredentials | null): void {
  inMemoryBasicAuth = credentials;
}

export function getBasicAuthUsername(): string | null {
  return inMemoryBasicAuth?.username ?? null;
}

function encodeBasicAuth({ username, password }: BasicCredentials): string {
  const bytes = new TextEncoder().encode(`${username}:${password}`);
  let binary = "";
  for (const byte of bytes) {
    binary += String.fromCharCode(byte);
  }
  return `Basic ${btoa(binary)}`;
}

function getCookie(name: string): string | null {
  const prefix = `${name}=`;
  for (const part of document.cookie.split(";")) {
    const trimmed = part.trim();
    if (trimmed.startsWith(prefix)) {
      return decodeURIComponent(trimmed.slice(prefix.length));
    }
  }
  return null;
}

function extractErrorMessage(status: number, data: unknown): string {
  if (data && typeof data === "object") {
    const obj = data as Record<string, unknown>;
    if (typeof obj.error === "string") return obj.error;
    if (typeof obj.detail === "string") return obj.detail;
    return JSON.stringify(obj);
  }
  if (typeof data === "string" && data.trim()) {
    return data;
  }
  return `Request failed with HTTP ${status}`;
}

export async function apiFetch<T>(path: string, init: RequestInit = {}): Promise<T> {
  const method = (init.method || "GET").toUpperCase();
  const headers = new Headers(init.headers);

  if (inMemoryBasicAuth) {
    headers.set("Authorization", encodeBasicAuth(inMemoryBasicAuth));
  }

  if (method !== "GET" && method !== "HEAD" && method !== "OPTIONS") {
    const csrfToken = getCookie("csrftoken");
    if (csrfToken && !headers.has("X-CSRFToken")) {
      headers.set("X-CSRFToken", csrfToken);
    }
  }

  const response = await fetch(`${API_BASE_URL}${path}`, {
    ...init,
    headers,
    credentials: "include",
  });

  const contentType = response.headers.get("content-type") || "";
  const isJson = contentType.includes("application/json");
  const data = isJson ? await response.json().catch(() => null) : await response.text().catch(() => "");

  if (!response.ok) {
    throw new ApiError(response.status, extractErrorMessage(response.status, data), data);
  }

  return data as T;
}

export async function checkAuth(): Promise<boolean> {
  try {
    await apiFetch("/api/v1/records/?page_size=1");
    return true;
  } catch (err) {
    if (err instanceof ApiError && (err.status === 401 || err.status === 403)) {
      return false;
    }
    throw err;
  }
}

export async function inferMetadata(file: File): Promise<InferResponse> {
  const body = new FormData();
  body.append("file", file);
  return apiFetch<InferResponse>("/api/v1/infer/", {
    method: "POST",
    body,
  });
}

export async function validateMetadata(record: MetadataContent): Promise<ValidateResponse> {
  return apiFetch<ValidateResponse>("/api/v1/validate/", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ record }),
  });
}

export async function submitMetadata(
  record: MetadataContent,
  qaqcConfirmed: boolean
): Promise<SubmitResponse> {
  return apiFetch<SubmitResponse>("/api/v1/submit/", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ record, qaqc_confirmed: qaqcConfirmed }),
  });
}
