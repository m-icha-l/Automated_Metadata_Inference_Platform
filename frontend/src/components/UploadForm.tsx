import { useState, type ChangeEvent, type FormEvent } from "react";
import { ApiError, inferMetadata } from "../api/client";
import { MAX_UPLOAD_BYTES, SUPPORTED_EXTENSIONS } from "../config";
import type { InferResponse } from "../types/metadata";

interface UploadFormProps {
  disabled: boolean;
  onInferred: (result: InferResponse) => void;
  onStartEmpty: () => void;
}

function getExtension(filename: string): string {
  const dot = filename.lastIndexOf(".");
  return dot >= 0 ? filename.slice(dot).toLowerCase() : "";
}

export function UploadForm({ disabled, onInferred, onStartEmpty }: UploadFormProps) {
  const [file, setFile] = useState<File | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  function handleFileChange(e: ChangeEvent<HTMLInputElement>) {
    setError(null);
    const selected = e.target.files?.[0] ?? null;
    if (!selected) {
      setFile(null);
      return;
    }

    const ext = getExtension(selected.name);
    if (!SUPPORTED_EXTENSIONS.includes(ext as (typeof SUPPORTED_EXTENSIONS)[number])) {
      setFile(null);
      setError(`Unsupported file type '${ext || "(none)"}'.`);
      return;
    }

    if (selected.size > MAX_UPLOAD_BYTES) {
      setFile(null);
      setError("File exceeds the 200 MB upload limit.");
      return;
    }

    setFile(selected);
  }

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    if (!file) {
      setError("Select a supported dataset file first.");
      return;
    }

    setLoading(true);
    setError(null);
    try {
      const result = await inferMetadata(file);
      onInferred(result);
    } catch (err) {
      if (err instanceof ApiError) {
        setError(`API error (${err.status}): ${err.message}`);
      } else {
        setError(err instanceof Error ? err.message : "Upload failed.");
      }
    } finally {
      setLoading(false);
    }
  }

  return (
    <fieldset>
      <legend>Step 1: Upload Dataset &amp; Infer Metadata</legend>
      <form onSubmit={handleSubmit}>
        <p>
          Supported formats: {SUPPORTED_EXTENSIONS.join(", ")} (max 200 MB; shapefiles must be zipped).
        </p>
        <p>
          <input
            type="file"
            accept={SUPPORTED_EXTENSIONS.join(",")}
            onChange={handleFileChange}
            disabled={loading}
          />
        </p>
        {file && (
          <p>
            Selected: <code>{file.name}</code> ({(file.size / 1024).toFixed(1)} KB)
          </p>
        )}
        <p>
          <button type="submit" disabled={disabled || loading || !file}>
            {loading ? "Inferring..." : "Upload & Infer"}
          </button>{" "}
          <button type="button" onClick={onStartEmpty} disabled={loading}>
            Start empty draft
          </button>
        </p>
      </form>
      {error && <p role="alert">{error}</p>}
    </fieldset>
  );
}
