import { useState, type FormEvent } from "react";
import { ApiError, validateMetadata } from "../api/client";
import {
  ISO_TOPIC_CATEGORIES,
  type GapReport,
  type Keyword,
  type MetadataContent,
  type ProvenanceSource,
  type TopicCategory,
  type ValidateResponse,
} from "../types/metadata";

interface MetadataEditorProps {
  initialRecord: MetadataContent;
  initialGapReport: GapReport | null;
  disabled: boolean;
  onDraftEdited?: () => void;
  onProceedToQaqc: (validRecord: MetadataContent) => void;
}

const COMMON_TIMEZONES = [
  "Europe/Helsinki",
  "UTC",
  "Europe/Stockholm",
  "Europe/Oslo",
  "Europe/Berlin",
  "Europe/London",
  "America/New_York",
];

function bboxToStrings(bbox: MetadataContent["bounding_box_bbox"]): [string, string, string, string] {
  if (!bbox || bbox.length !== 4) return ["", "", "", ""];
  return [String(bbox[0]), String(bbox[1]), String(bbox[2]), String(bbox[3])];
}

function ProvenanceTag({ source }: { source?: ProvenanceSource }) {
  if (!source) return null;
  return <span> [{source}]</span>;
}

function MissingTag({ path, missing }: { path: string; missing: string[] }) {
  if (!missing.includes(path)) return null;
  return <strong> (missing)</strong>;
}

export function MetadataEditor({
  initialRecord,
  initialGapReport,
  disabled,
  onDraftEdited,
  onProceedToQaqc,
}: MetadataEditorProps) {
  const [record, setRecord] = useState<MetadataContent>(() => ({
    ...initialRecord,
    keywords: (initialRecord.keywords || []).map((k) => ({
      keyword: k.keyword || "",
      thesaurus: k.thesaurus || "GEMET",
      uri: k.uri || "",
    })),
    temporal_extent: {
      start: initialRecord.temporal_extent?.start ?? "",
      end: initialRecord.temporal_extent?.end ?? "",
      timezone: initialRecord.temporal_extent?.timezone ?? "",
    },
    provenance: { ...(initialRecord.provenance || {}) },
  }));

  const [bboxInputs, setBboxInputs] = useState<[string, string, string, string]>(() =>
    bboxToStrings(initialRecord.bounding_box_bbox)
  );
  const [gapReport, setGapReport] = useState<GapReport | null>(initialGapReport);
  const [validation, setValidation] = useState<ValidateResponse | null>(null);
  const [validatedRecord, setValidatedRecord] = useState<MetadataContent | null>(null);
  const [validating, setValidating] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const missingFields = validation?.gap_report.missing_fields ?? gapReport?.missing_fields ?? [];
  const provenance = record.provenance || {};

  function invalidateResult() {
    setValidation(null);
    setValidatedRecord(null);
    setError(null);
    onDraftEdited?.();
  }

  function updateField<K extends keyof MetadataContent>(field: K, value: MetadataContent[K]) {
    invalidateResult();
    setRecord((prev) => ({
      ...prev,
      [field]: value,
      provenance: { ...(prev.provenance || {}), [field]: "user" },
    }));
  }

  function handleBboxChange(index: 0 | 1 | 2 | 3, value: string) {
    invalidateResult();
    setBboxInputs((prev) => {
      const next: [string, string, string, string] = [...prev] as [string, string, string, string];
      next[index] = value;
      return next;
    });
    setRecord((prev) => ({
      ...prev,
      provenance: { ...(prev.provenance || {}), bounding_box_bbox: "user" },
    }));
  }

  function updateTemporal(key: "start" | "end" | "timezone", value: string) {
    invalidateResult();
    setRecord((prev) => ({
      ...prev,
      temporal_extent: { ...(prev.temporal_extent || {}), [key]: value },
      provenance: { ...(prev.provenance || {}), temporal_extent: "user" },
    }));
  }

  function updateKeyword(index: number, patch: Partial<Keyword>) {
    invalidateResult();
    setRecord((prev) => {
      const list = [...(prev.keywords || [])];
      list[index] = { ...list[index], ...patch };
      return {
        ...prev,
        keywords: list,
        provenance: { ...(prev.provenance || {}), keywords: "user" },
      };
    });
  }

  function addKeyword() {
    invalidateResult();
    setRecord((prev) => ({
      ...prev,
      keywords: [...(prev.keywords || []), { keyword: "", thesaurus: "GEMET", uri: "" }],
      provenance: { ...(prev.provenance || {}), keywords: "user" },
    }));
  }

  function removeKeyword(index: number) {
    invalidateResult();
    setRecord((prev) => ({
      ...prev,
      keywords: (prev.keywords || []).filter((_, i) => i !== index),
      provenance: { ...(prev.provenance || {}), keywords: "user" },
    }));
  }

  function buildPayload(): MetadataContent {
    const trimmedBbox = bboxInputs.map((v) => v.trim());
    let parsedBbox: [number, number, number, number] | null = null;
    if (trimmedBbox.some((v) => v !== "")) {
      if (trimmedBbox.some((v) => v === "")) {
        throw new Error("Bounding box requires all 4 values (west, south, east, north) or all blank.");
      }
      const nums = trimmedBbox.map(Number);
      if (nums.some((n) => !Number.isFinite(n))) {
        throw new Error("Bounding box coordinates must be valid numbers.");
      }
      parsedBbox = [nums[0], nums[1], nums[2], nums[3]];
    }

    const keywords: Keyword[] = [];
    for (const row of record.keywords || []) {
      const kw = (row.keyword || "").trim();
      const thesaurus = (row.thesaurus || "").trim() || "GEMET";
      const uri = (row.uri || "").trim();
      if (!kw && !uri) continue;
      if (!kw) {
        throw new Error("Every keyword row must include a keyword value.");
      }
      keywords.push(uri ? { keyword: kw, thesaurus, uri } : { keyword: kw, thesaurus });
    }

    const start = (record.temporal_extent?.start || "").trim() || null;
    const end = (record.temporal_extent?.end || "").trim() || null;
    const timezone = (record.temporal_extent?.timezone || "").trim();

    let stats = record.statistics;
    if (stats?.histogram) {
      const { counts, bin_edges } = stats.histogram;
      if (!counts.length || bin_edges.length !== counts.length + 1) {
        const { histogram: _, ...rest } = stats;
        stats = rest;
      }
    }

    const payload: MetadataContent = {
      title: (record.title || "").trim(),
      abstract: (record.abstract || "").trim(),
      contact_email: (record.contact_email || "").trim(),
      topic_category: (record.topic_category || "") as TopicCategory | "",
      keywords,
      lineage: (record.lineage || "").trim(),
      crs: (record.crs || "").trim() || null,
      bounding_box_bbox: parsedBbox,
      temporal_extent: { start, end, timezone },
      provenance: { ...(record.provenance || {}) },
    };

    if (stats) {
      payload.statistics = stats;
    }

    return payload;
  }

  async function handleValidate(e: FormEvent) {
    e.preventDefault();
    setError(null);

    let payload: MetadataContent;
    try {
      payload = buildPayload();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Invalid form input.");
      return;
    }

    setValidating(true);
    try {
      const res = await validateMetadata(payload);
      setValidation(res);
      setGapReport(res.gap_report);
      setValidatedRecord(res.is_valid ? payload : null);
    } catch (err) {
      if (err instanceof ApiError) {
        setError(`Validation request rejected (${err.status}): ${err.message}`);
      } else {
        setError(err instanceof Error ? err.message : "Validation request failed.");
      }
    } finally {
      setValidating(false);
    }
  }

  const stats = record.statistics;

  return (
    <fieldset>
      <legend>Step 2: Review Metadata &amp; Fill Gaps</legend>
      <form onSubmit={handleValidate}>
        <p>
          <label>
            Title
            <ProvenanceTag source={provenance.title} />
            <MissingTag path="title" missing={missingFields} />
            <br />
            <input
              type="text"
              size={60}
              value={record.title || ""}
              onChange={(e) => updateField("title", e.target.value)}
            />
          </label>
        </p>

        <p>
          <label>
            Abstract
            <ProvenanceTag source={provenance.abstract} />
            <MissingTag path="abstract" missing={missingFields} />
            <br />
            <textarea
              rows={3}
              cols={60}
              value={record.abstract || ""}
              onChange={(e) => updateField("abstract", e.target.value)}
            />
          </label>
        </p>

        <p>
          <label>
            Contact Email
            <ProvenanceTag source={provenance.contact_email} />
            <MissingTag path="contact_email" missing={missingFields} />
            <br />
            <input
              type="email"
              size={40}
              value={record.contact_email || ""}
              onChange={(e) => updateField("contact_email", e.target.value)}
            />
          </label>
        </p>

        <p>
          <label>
            Topic Category
            <ProvenanceTag source={provenance.topic_category} />
            <MissingTag path="topic_category" missing={missingFields} />
            <br />
            <select
              value={record.topic_category || ""}
              onChange={(e) => updateField("topic_category", e.target.value as TopicCategory | "")}
            >
              <option value="">-- select topic category --</option>
              {ISO_TOPIC_CATEGORIES.map((cat) => (
                <option key={cat} value={cat}>
                  {cat}
                </option>
              ))}
            </select>
          </label>
        </p>

        <p>
          <label>
            Lineage
            <ProvenanceTag source={provenance.lineage} />
            <MissingTag path="lineage" missing={missingFields} />
            <br />
            <textarea
              rows={2}
              cols={60}
              value={record.lineage || ""}
              onChange={(e) => updateField("lineage", e.target.value)}
            />
          </label>
        </p>

        <fieldset>
          <legend>
            Keywords
            <ProvenanceTag source={provenance.keywords} />
            <MissingTag path="keywords" missing={missingFields} />
          </legend>
          {(record.keywords || []).map((kw, idx) => (
            <p key={idx}>
              <input
                type="text"
                placeholder="keyword"
                value={kw.keyword}
                onChange={(e) => updateKeyword(idx, { keyword: e.target.value })}
              />{" "}
              <input
                type="text"
                placeholder="thesaurus (e.g. GEMET)"
                value={kw.thesaurus ?? "GEMET"}
                onChange={(e) => updateKeyword(idx, { thesaurus: e.target.value })}
              />{" "}
              <input
                type="url"
                placeholder="uri (optional)"
                value={kw.uri || ""}
                onChange={(e) => updateKeyword(idx, { uri: e.target.value })}
              />{" "}
              <button type="button" onClick={() => removeKeyword(idx)}>
                Remove
              </button>
            </p>
          ))}
          <button type="button" onClick={addKeyword}>
            + Add keyword
          </button>
        </fieldset>

        <p>
          <label>
            CRS (native)
            <ProvenanceTag source={provenance.crs} />
            <MissingTag path="crs" missing={missingFields} />
            <br />
            <input
              type="text"
              placeholder="EPSG:3067"
              value={record.crs || ""}
              onChange={(e) => updateField("crs", e.target.value)}
            />
          </label>
        </p>

        <fieldset>
          <legend>
            Bounding Box (WGS84 lon/lat)
            <ProvenanceTag source={provenance.bounding_box_bbox} />
            <MissingTag path="bounding_box_bbox" missing={missingFields} />
          </legend>
          <label>
            West:{" "}
            <input
              type="text"
              size={14}
              value={bboxInputs[0]}
              onChange={(e) => handleBboxChange(0, e.target.value)}
            />
          </label>{" "}
          <label>
            South:{" "}
            <input
              type="text"
              size={14}
              value={bboxInputs[1]}
              onChange={(e) => handleBboxChange(1, e.target.value)}
            />
          </label>{" "}
          <label>
            East:{" "}
            <input
              type="text"
              size={14}
              value={bboxInputs[2]}
              onChange={(e) => handleBboxChange(2, e.target.value)}
            />
          </label>{" "}
          <label>
            North:{" "}
            <input
              type="text"
              size={14}
              value={bboxInputs[3]}
              onChange={(e) => handleBboxChange(3, e.target.value)}
            />
          </label>
        </fieldset>

        <fieldset>
          <legend>
            Temporal Extent
            <ProvenanceTag source={provenance.temporal_extent} />
          </legend>
          <p>
            <label>
              Start (ISO 8601)
              <MissingTag path="temporal_extent.start" missing={missingFields} />
              <br />
              <input
                type="text"
                size={30}
                placeholder="2026-01-01T00:00:00Z"
                value={record.temporal_extent?.start || ""}
                onChange={(e) => updateTemporal("start", e.target.value)}
              />
            </label>
          </p>
          <p>
            <label>
              End (ISO 8601)
              <MissingTag path="temporal_extent.end" missing={missingFields} />
              <br />
              <input
                type="text"
                size={30}
                placeholder="2026-12-31T23:59:59Z"
                value={record.temporal_extent?.end || ""}
                onChange={(e) => updateTemporal("end", e.target.value)}
              />
            </label>
          </p>
          <p>
            <label>
              Timezone (IANA)
              <MissingTag path="temporal_extent.timezone" missing={missingFields} />
              <br />
              <input
                type="text"
                size={25}
                list="iana-timezones"
                placeholder="Europe/Helsinki"
                value={record.temporal_extent?.timezone || ""}
                onChange={(e) => updateTemporal("timezone", e.target.value)}
              />
            </label>
            <datalist id="iana-timezones">
              {COMMON_TIMEZONES.map((tz) => (
                <option key={tz} value={tz} />
              ))}
            </datalist>
          </p>
        </fieldset>

        {stats && (
          <fieldset>
            <legend>
              Inferred Statistics (read-only)
              <ProvenanceTag source={provenance.statistics} />
            </legend>
            <p>
              Min: {stats.min ?? "n/a"} | Max: {stats.max ?? "n/a"} | Mean: {stats.mean ?? "n/a"} |
              NoData: {stats.nodata ?? "n/a"}
              {stats.histogram ? ` | Histogram bins: ${stats.histogram.counts.length}` : ""}
            </p>
          </fieldset>
        )}

        <p>
          <button type="submit" disabled={disabled || validating}>
            {validating ? "Validating..." : "Validate"}
          </button>{" "}
          <button
            type="button"
            disabled={!validation?.is_valid || !validatedRecord}
            onClick={() => validatedRecord && onProceedToQaqc(validatedRecord)}
          >
            Proceed to QAQC
          </button>
        </p>
      </form>

      {error && <p role="alert">{error}</p>}

      {validation && (
        <section>
          <h3>Validation Result</h3>
          <p>
            Status: <strong>{validation.is_valid ? "Valid — ready for QAQC" : "Incomplete / Invalid"}</strong>
          </p>
          {validation.gap_report.missing_fields.length > 0 && (
            <p>
              Missing fields: <code>{validation.gap_report.missing_fields.join(", ")}</code>
            </p>
          )}
          {validation.schema_errors.length > 0 && (
            <div>
              <p>ISO 19139 schema errors:</p>
              <ul>
                {validation.schema_errors.map((msg, i) => (
                  <li key={i}>
                    <code>{msg}</code>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </section>
      )}
    </fieldset>
  );
}
