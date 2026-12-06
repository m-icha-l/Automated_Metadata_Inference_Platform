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
    <fieldset>
      <legend>Step 4: Submission Complete</legend>
      <p>{result.message}</p>
      <dl>
        <dt>Record ID</dt>
        <dd>
          <code>{result.record_id}</code> (version {result.version})
        </dd>
        <dt>Identifier</dt>
        <dd>
          <code>{result.identifier}</code>
        </dd>
        <dt>Access URL (upload target)</dt>
        <dd>
          <code>{result.access_url}</code>{" "}
          <button type="button" onClick={() => void handleCopyAccessUrl()}>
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

      <p>
        {handoffUrl && (
          <>
            <a href={handoffUrl}>Return to Portal</a>{" "}
          </>
        )}
        <button type="button" onClick={onReset}>
          Submit another dataset
        </button>
      </p>
    </fieldset>
  );
}
