import { useState } from "react";
import { API_BASE_URL } from "../config";
import type { SubmitResponse } from "../types/metadata";

interface SubmitResultProps {
  result: SubmitResponse;
  portalReturnUrl: string;
  onReset: () => void;
}

function buildPortalHandoffUrl(base: string, result: SubmitResponse): string {
  const url = new URL(base);
  url.searchParams.set("record_id", result.record_id);
  url.searchParams.set("identifier", result.identifier);
  url.searchParams.set("access_url", result.access_url);
  return url.toString();
}

export function SubmitResult({ result, portalReturnUrl, onReset }: SubmitResultProps) {
  const [copied, setCopied] = useState(false);

  const xmlUrl = `${API_BASE_URL}/api/v1/records/${result.record_id}/xml/`;
  const handoffUrl = portalReturnUrl ? buildPortalHandoffUrl(portalReturnUrl, result) : "";

  async function handleCopyAccessUrl() {
    try {
      await navigator.clipboard.writeText(result.access_url);
      setCopied(true);
    } catch {
      setCopied(false);
    }
  }

  return (
    <section className="card">
      <div className="card-header">
        <div>
          <h2>Submission Complete</h2>
          <p className="card-subtitle">
            Metadata record has been validated, assigned an identifier, and saved.
          </p>
        </div>
        <span className="badge badge-success">Approved</span>
      </div>

      <div className="alert alert-success" style={{ marginTop: 0 }}>
        {result.message}
      </div>

      <dl className="kv-list">
        <dt>Record ID</dt>
        <dd>
          <code>{result.record_id}</code> (version {result.version})
        </dd>
        <dt>Identifier</dt>
        <dd>
          <code>{result.identifier}</code>
        </dd>
        <dt>Access URL</dt>
        <dd>
          <code>{result.access_url}</code>{" "}
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            style={{ marginLeft: 8 }}
            onClick={() => void handleCopyAccessUrl()}
          >
            {copied ? "Copied" : "Copy"}
          </button>
        </dd>
        <dt>ISO 19139 XML</dt>
        <dd>
          <a href={xmlUrl} target="_blank" rel="noreferrer">
            View / Download XML
          </a>
        </dd>
      </dl>

      <div className="actions-row">
        <button type="button" className="btn btn-secondary" onClick={onReset}>
          Submit another dataset
        </button>
        {handoffUrl && (
          <a className="btn btn-primary" href={handoffUrl}>
            Return to Portal
          </a>
        )}
      </div>
    </section>
  );
}
