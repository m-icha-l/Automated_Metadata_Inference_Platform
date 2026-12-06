import { useState } from "react";
import { AuthBar } from "./components/AuthBar";
import { MetadataEditor } from "./components/MetadataEditor";
import { QaqcReview } from "./components/QaqcReview";
import { SubmitResult } from "./components/SubmitResult";
import { UploadForm } from "./components/UploadForm";
import { API_BASE_URL, getPortalReturnUrl } from "./config";
import type {
  GapReport,
  InferResponse,
  MetadataContent,
  SubmitResponse,
} from "./types/metadata";

export function App() {
  const [authenticated, setAuthenticated] = useState<boolean | null>(null);
  const [statusMessage, setStatusMessage] = useState<string | null>(null);
  const [draft, setDraft] = useState<MetadataContent | null>(null);
  const [draftKey, setDraftKey] = useState(0);
  const [gapReport, setGapReport] = useState<GapReport | null>(null);
  const [qaqcRecord, setQaqcRecord] = useState<MetadataContent | null>(null);
  const [submitResult, setSubmitResult] = useState<SubmitResponse | null>(null);

  const portalReturnUrl = getPortalReturnUrl();

  function handleInferred(result: InferResponse) {
    setStatusMessage(result.message);
    setDraft(result.draft_record);
    setGapReport(result.gap_report);
    setQaqcRecord(null);
    setSubmitResult(null);
    setDraftKey((k) => k + 1);
  }

  function handleStartEmpty() {
    setStatusMessage("Started empty metadata draft.");
    setDraft({});
    setGapReport(null);
    setQaqcRecord(null);
    setSubmitResult(null);
    setDraftKey((k) => k + 1);
  }

  function handleReset() {
    setStatusMessage(null);
    setDraft(null);
    setGapReport(null);
    setQaqcRecord(null);
    setSubmitResult(null);
  }

  return (
    <main>
      <header>
        <h1>DIWA Metadata Platform</h1>
        <p>
          API: <code>{API_BASE_URL}</code>
          {portalReturnUrl && (
            <>
              {" "}
              | Portal return URL: <code>{portalReturnUrl}</code>
            </>
          )}
        </p>
      </header>

      <AuthBar authenticated={authenticated} onAuthChange={setAuthenticated} />

      {!submitResult && (
        <UploadForm
          disabled={!authenticated}
          onInferred={handleInferred}
          onStartEmpty={handleStartEmpty}
        />
      )}

      {statusMessage && !submitResult && <p>{statusMessage}</p>}

      {draft && !qaqcRecord && !submitResult && (
        <MetadataEditor
          key={draftKey}
          initialRecord={draft}
          initialGapReport={gapReport}
          disabled={!authenticated}
          onDraftEdited={() => setQaqcRecord(null)}
          onProceedToQaqc={setQaqcRecord}
        />
      )}

      {qaqcRecord && !submitResult && (
        <QaqcReview
          record={qaqcRecord}
          disabled={!authenticated}
          onBackToEdit={() => {
            setDraft(qaqcRecord);
            setQaqcRecord(null);
          }}
          onSubmitted={setSubmitResult}
        />
      )}

      {submitResult && (
        <SubmitResult
          result={submitResult}
          portalReturnUrl={portalReturnUrl}
          onReset={handleReset}
        />
      )}
    </main>
  );
}

export default App;
