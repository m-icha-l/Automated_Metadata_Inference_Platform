import { useState } from "react";
import diwaLogo from "./assets/diwa-logo.svg";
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

const STEPS = [
  "Upload File",
  "Metadata & Validation",
  "QAQC & Submit",
  "Complete",
] as const;

function CheckIcon() {
  return (
    <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" aria-hidden="true">
      <polyline points="20 6 9 17 4 12" />
    </svg>
  );
}

export function App() {
  const [authenticated, setAuthenticated] = useState<boolean | null>(null);
  const [statusMessage, setStatusMessage] = useState<string | null>(null);
  const [draft, setDraft] = useState<MetadataContent | null>(null);
  const [draftKey, setDraftKey] = useState(0);
  const [gapReport, setGapReport] = useState<GapReport | null>(null);
  const [qaqcRecord, setQaqcRecord] = useState<MetadataContent | null>(null);
  const [submitResult, setSubmitResult] = useState<SubmitResponse | null>(null);

  const portalReturnUrl = getPortalReturnUrl();

  const currentStep = submitResult ? 3 : qaqcRecord ? 2 : draft ? 1 : 0;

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
    <>
      <header className="topbar">
        <div className="topbar-inner">
          <div className="brand">
            <img src={diwaLogo} alt="Digital Waters" className="brand-logo" />
            <span className="brand-divider" aria-hidden="true" />
            <span className="brand-subtitle">DataLake Metadata Portal</span>
          </div>
          <AuthBar
            mode="header"
            authenticated={authenticated}
            onAuthChange={setAuthenticated}
          />
        </div>
      </header>

      <main className="page-container">
        {authenticated === null ? (
          <section className="card card-narrow">
            <p className="card-subtitle" style={{ margin: 0 }}>
              Checking session...
            </p>
          </section>
        ) : authenticated === false ? (
          <AuthBar
            mode="login-card"
            authenticated={authenticated}
            onAuthChange={setAuthenticated}
          />
        ) : (
          <>
            <ol className="stepper" aria-label="Workflow steps">
              {STEPS.map((label, idx) => {
                const isDone = idx < currentStep || (idx === 3 && Boolean(submitResult));
                const isActive = idx === currentStep && !isDone;
                const cls = isDone ? "is-done" : isActive ? "is-active" : "";
                return (
                  <li key={label} style={{ display: "contents" }}>
                    <span className={`step-item ${cls}`}>
                      <span className="step-num">
                        {isDone ? <CheckIcon /> : idx + 1}
                      </span>
                      <span>{label}</span>
                    </span>
                    {idx < STEPS.length - 1 && <span className="step-sep" aria-hidden="true" />}
                  </li>
                );
              })}
            </ol>

            {currentStep === 0 && (
              <UploadForm
                disabled={!authenticated}
                onInferred={handleInferred}
                onStartEmpty={handleStartEmpty}
              />
            )}

            {currentStep === 1 && draft && (
              <>
                {statusMessage && (
                  <div className="alert alert-info" style={{ marginTop: 0, marginBottom: 16 }}>
                    {statusMessage}
                  </div>
                )}
                <MetadataEditor
                  key={draftKey}
                  initialRecord={draft}
                  initialGapReport={gapReport}
                  disabled={!authenticated}
                  onBackToUpload={handleReset}
                  onDraftEdited={() => setQaqcRecord(null)}
                  onProceedToQaqc={setQaqcRecord}
                />
              </>
            )}

            {currentStep === 2 && qaqcRecord && (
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

            {currentStep === 3 && submitResult && (
              <SubmitResult
                result={submitResult}
                portalReturnUrl={portalReturnUrl}
                onReset={handleReset}
              />
            )}
          </>
        )}
      </main>

      <footer className="footer-note">
        API: <code>{API_BASE_URL}</code>
        {portalReturnUrl && (
          <>
            {" "}
            | Portal return URL: <code>{portalReturnUrl}</code>
          </>
        )}
      </footer>
    </>
  );
}

export default App;
