import { useState, type ChangeEvent, type DragEvent, type FormEvent } from "react";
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

function formatFileSize(bytes: number): string {
  if (bytes >= 1024 * 1024) {
    return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
  }
  return `${(bytes / 1024).toFixed(1)} KB`;
}

export function UploadForm({ disabled, onInferred, onStartEmpty }: UploadFormProps) {
  const [file, setFile] = useState<File | null>(null);
  const [dragging, setDragging] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  function validateAndSetFile(selected: File | null) {
    setError(null);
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

  function handleFileChange(e: ChangeEvent<HTMLInputElement>) {
    validateAndSetFile(e.target.files?.[0] ?? null);
  }

  function handleDrop(e: DragEvent<HTMLDivElement>) {
    e.preventDefault();
    setDragging(false);
    if (loading) return;
    validateAndSetFile(e.dataTransfer.files?.[0] ?? null);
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
    <section className="card">
      <div className="card-header">
        <div>
          <h2>Upload Dataset</h2>
          <p className="card-subtitle">
            Upload a geospatial or tabular file to infer ISO 19115 / 19139 metadata automatically.
          </p>
        </div>
      </div>

      <form onSubmit={handleSubmit}>
        <div
          className={`dropzone${dragging ? " is-dragging" : ""}`}
          onDragOver={(e) => {
            e.preventDefault();
            setDragging(true);
          }}
          onDragLeave={() => setDragging(false)}
          onDrop={handleDrop}
        >
          <input
            type="file"
            aria-label="Select dataset file"
            accept={SUPPORTED_EXTENSIONS.join(",")}
            onChange={handleFileChange}
            disabled={loading}
          />
          <svg
            width="28"
            height="28"
            viewBox="0 0 24 24"
            fill="none"
            stroke="#1770b8"
            strokeWidth="1.75"
            strokeLinecap="round"
            strokeLinejoin="round"
            aria-hidden="true"
          >
            <path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4" />
            <polyline points="17 8 12 3 7 8" />
            <line x1="12" y1="3" x2="12" y2="15" />
          </svg>
          <p className="dropzone-title">Drop a dataset file here, or click to browse</p>
          <p className="dropzone-hint">
            Supported: {SUPPORTED_EXTENSIONS.join(", ")} (max 200 MB; shapefiles must be zipped)
          </p>
          {file && (
            <div className="file-pill">
              <strong>{file.name}</strong>
              <span>{formatFileSize(file.size)}</span>
            </div>
          )}
        </div>

        <div className="actions-row">
          <button
            type="button"
            className="btn btn-secondary"
            onClick={onStartEmpty}
            disabled={loading}
          >
            Start empty draft
          </button>
          <button
            type="submit"
            className="btn btn-primary"
            disabled={disabled || loading || !file}
          >
            {loading ? "Inferring metadata..." : "Upload & Infer"}
          </button>
        </div>
      </form>

      {error && (
        <div className="alert alert-danger" role="alert">
          {error}
        </div>
      )}
    </section>
  );
}
