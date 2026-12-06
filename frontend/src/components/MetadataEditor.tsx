import { useState, type FormEvent } from "react";
import { ApiError, validateMetadata } from "../api/client";
import {
  ISO_DATA_TYPES,
  ISO_GEOMETRY_TYPES,
  ISO_ROLE_CODES,
  ISO_TOPIC_CATEGORIES,
  type DataType,
  type GapReport,
  type GeometryType,
  type Keyword,
  type MetadataContent,
  type ProvenanceSource,
  type RoleCode,
  type TopicCategory,
  type ValidateResponse,
} from "../types/metadata";

interface MetadataEditorProps {
  initialRecord: MetadataContent;
  initialGapReport: GapReport | null;
  disabled: boolean;
  onBackToUpload?: () => void;
  onDraftEdited?: () => void;
  onProceedToQaqc: (validRecord: MetadataContent) => void;
}

const PRIORITY_TIMEZONES = ["Europe/Helsinki", "UTC"] as const;

const FALLBACK_TIMEZONES = [
  "Europe/Helsinki",
  "UTC",
  "Europe/Stockholm",
  "Europe/Oslo",
  "Europe/Berlin",
  "Europe/London",
  "America/New_York",
];

function buildTimezoneOptions(): string[] {
  let supported: string[] = FALLBACK_TIMEZONES;
  if (typeof Intl !== "undefined" && typeof Intl.supportedValuesOf === "function") {
    try {
      supported = Intl.supportedValuesOf("timeZone");
    } catch {
      supported = FALLBACK_TIMEZONES;
    }
  }
  const rest = supported.filter(
    (tz) => !PRIORITY_TIMEZONES.includes(tz as (typeof PRIORITY_TIMEZONES)[number])
  );
  return [...PRIORITY_TIMEZONES, ...rest];
}

const TIMEZONE_OPTIONS = buildTimezoneOptions();

function bboxToStrings(bbox: MetadataContent["bounding_box_bbox"]): [string, string, string, string] {
  if (!bbox || bbox.length !== 4) return ["", "", "", ""];
  return [String(bbox[0]), String(bbox[1]), String(bbox[2]), String(bbox[3])];
}

function ProvenanceTag({ source }: { source?: ProvenanceSource }) {
  if (!source) return null;
  return (
    <span className={`badge ${source === "inferred" ? "badge-inferred" : "badge-user"}`}>
      {source}
    </span>
  );
}

function MissingTag({ path, missing }: { path: string; missing: string[] }) {
  if (!missing.includes(path)) return null;
  return <span className="badge badge-missing">missing</span>;
}

export function MetadataEditor({
  initialRecord,
  initialGapReport,
  disabled,
  onBackToUpload,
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

  function isMissing(path: string): boolean {
    return missingFields.includes(path);
  }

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
      dataset_date: (record.dataset_date || "").trim() || null,
      format: (record.format || "").trim(),
      format_version: (record.format_version || "").trim(),
      data_type: (record.data_type || "") as DataType | "",
      geometry_type: (record.geometry_type || "") as GeometryType | "",
      contact_name: (record.contact_name || "").trim(),
      contact_organization: (record.contact_organization || "").trim(),
      contact_role: (record.contact_role || "") as RoleCode | "",
      author_name: (record.author_name || "").trim(),
      author_organization: (record.author_organization || "").trim(),
      author_email: (record.author_email || "").trim(),
      author_role: (record.author_role || "") as RoleCode | "",
      rights: (record.rights || "").trim(),
      language: (record.language || "").trim(),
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
    <section className="card">
      <div className="card-header">
        <div>
          <h2>Review &amp; Complete Metadata</h2>
          <p className="card-subtitle">
            Verify inferred fields, fill missing required values, and validate against ISO 19139 before QAQC.
          </p>
        </div>
        {missingFields.length > 0 ? (
          <span className="badge badge-missing">{missingFields.length} missing</span>
        ) : (
          validation?.is_valid && <span className="badge badge-success">Valid</span>
        )}
      </div>

      <form onSubmit={handleValidate}>
        <div className="form-section">
          <h3 className="section-title">General Information</h3>

          <div className="field">
            <label className="field-label" htmlFor="meta-title">
              <span>Title</span>
              <ProvenanceTag source={provenance.title} />
              <MissingTag path="title" missing={missingFields} />
            </label>
            <input
              id="meta-title"
              className={`input${isMissing("title") ? " input-missing" : ""}`}
              type="text"
              value={record.title || ""}
              onChange={(e) => updateField("title", e.target.value)}
            />
          </div>

          <div className="grid-2">
            <div className="field">
              <label className="field-label" htmlFor="meta-topic">
                <span>Topic Category</span>
                <ProvenanceTag source={provenance.topic_category} />
                <MissingTag path="topic_category" missing={missingFields} />
              </label>
              <select
                id="meta-topic"
                className={`select${isMissing("topic_category") ? " input-missing" : ""}`}
                value={record.topic_category || ""}
                onChange={(e) =>
                  updateField("topic_category", e.target.value as TopicCategory | "")
                }
              >
                <option value="">-- Select topic category --</option>
                {ISO_TOPIC_CATEGORIES.map((cat) => (
                  <option key={cat} value={cat}>
                    {cat}
                  </option>
                ))}
              </select>
            </div>

            <div className="field">
              <label className="field-label" htmlFor="meta-email">
                <span>Contact Email</span>
                <ProvenanceTag source={provenance.contact_email} />
                <MissingTag path="contact_email" missing={missingFields} />
              </label>
              <input
                id="meta-email"
                className={`input${isMissing("contact_email") ? " input-missing" : ""}`}
                type="email"
                placeholder="researcher@example.fi"
                value={record.contact_email || ""}
                onChange={(e) => updateField("contact_email", e.target.value)}
              />
            </div>
          </div>

          <div className="field">
            <label className="field-label" htmlFor="meta-abstract">
              <span>Abstract</span>
              <ProvenanceTag source={provenance.abstract} />
              <MissingTag path="abstract" missing={missingFields} />
            </label>
            <textarea
              id="meta-abstract"
              className={`textarea${isMissing("abstract") ? " input-missing" : ""}`}
              rows={3}
              value={record.abstract || ""}
              onChange={(e) => updateField("abstract", e.target.value)}
            />
          </div>

          <div className="field">
            <label className="field-label" htmlFor="meta-lineage">
              <span>Lineage</span>
              <ProvenanceTag source={provenance.lineage} />
              <MissingTag path="lineage" missing={missingFields} />
            </label>
            <textarea
              id="meta-lineage"
              className={`textarea${isMissing("lineage") ? " input-missing" : ""}`}
              rows={2}
              value={record.lineage || ""}
              onChange={(e) => updateField("lineage", e.target.value)}
            />
          </div>

          <div className="field">
            <div className="field-label">
              <span>Keywords</span>
              <ProvenanceTag source={provenance.keywords} />
              <MissingTag path="keywords" missing={missingFields} />
            </div>
            {(record.keywords || []).map((kw, idx) => (
              <div className="keyword-row" key={idx}>
                <input
                  className="input"
                  type="text"
                  placeholder="Keyword"
                  value={kw.keyword}
                  onChange={(e) => updateKeyword(idx, { keyword: e.target.value })}
                />
                <input
                  className="input"
                  type="text"
                  placeholder="Thesaurus (GEMET)"
                  value={kw.thesaurus ?? "GEMET"}
                  onChange={(e) => updateKeyword(idx, { thesaurus: e.target.value })}
                />
                <input
                  className="input"
                  type="url"
                  placeholder="URI (optional)"
                  value={kw.uri || ""}
                  onChange={(e) => updateKeyword(idx, { uri: e.target.value })}
                />
                <button
                  type="button"
                  className="btn btn-danger-ghost btn-sm"
                  onClick={() => removeKeyword(idx)}
                >
                  Remove
                </button>
              </div>
            ))}
            <button type="button" className="btn btn-secondary btn-sm" onClick={addKeyword}>
              + Add keyword
            </button>
          </div>
        </div>

        <div className="form-section">
          <h3 className="section-title">Dataset Format &amp; Representation</h3>

          <div className="grid-3">
            <div className="field">
              <label className="field-label" htmlFor="meta-format">
                <span>Format</span>
                <ProvenanceTag source={provenance.format} />
              </label>
              <input
                id="meta-format"
                className="input"
                type="text"
                placeholder="GTiff, LAS, GeoJSON"
                value={record.format || ""}
                onChange={(e) => updateField("format", e.target.value)}
              />
            </div>

            <div className="field">
              <label className="field-label" htmlFor="meta-format-version">
                <span>Format Version</span>
                <ProvenanceTag source={provenance.format_version} />
              </label>
              <input
                id="meta-format-version"
                className="input"
                type="text"
                placeholder="e.g. 1.2"
                value={record.format_version || ""}
                onChange={(e) => updateField("format_version", e.target.value)}
              />
            </div>

            <div className="field">
              <label className="field-label" htmlFor="meta-dataset-date">
                <span>Dataset Date</span>
                <ProvenanceTag source={provenance.dataset_date} />
              </label>
              <input
                id="meta-dataset-date"
                className="input"
                type="date"
                value={record.dataset_date || ""}
                onChange={(e) => updateField("dataset_date", e.target.value)}
              />
            </div>
          </div>

          <div className="grid-2">
            <div className="field">
              <label className="field-label" htmlFor="meta-data-type">
                <span>Spatial Data Type</span>
                <ProvenanceTag source={provenance.data_type} />
              </label>
              <select
                id="meta-data-type"
                className="select"
                value={record.data_type || ""}
                onChange={(e) => updateField("data_type", e.target.value as DataType | "")}
              >
                <option value="">-- Optional --</option>
                {ISO_DATA_TYPES.map((dt) => (
                  <option key={dt} value={dt}>
                    {dt}
                  </option>
                ))}
              </select>
            </div>

            <div className="field">
              <label className="field-label" htmlFor="meta-geometry-type">
                <span>Geometry Type (vector)</span>
                <ProvenanceTag source={provenance.geometry_type} />
              </label>
              <select
                id="meta-geometry-type"
                className="select"
                value={record.geometry_type || ""}
                onChange={(e) =>
                  updateField("geometry_type", e.target.value as GeometryType | "")
                }
              >
                <option value="">-- Optional --</option>
                {ISO_GEOMETRY_TYPES.map((gt) => (
                  <option key={gt} value={gt}>
                    {gt}
                  </option>
                ))}
              </select>
            </div>
          </div>
        </div>

        <div className="form-section">
          <h3 className="section-title">Spatial Information</h3>

          <div className="field">
            <label className="field-label" htmlFor="meta-crs">
              <span>CRS (native)</span>
              <ProvenanceTag source={provenance.crs} />
              <MissingTag path="crs" missing={missingFields} />
            </label>
            <input
              id="meta-crs"
              className={`input${isMissing("crs") ? " input-missing" : ""}`}
              type="text"
              placeholder="EPSG:3067"
              value={record.crs || ""}
              onChange={(e) => updateField("crs", e.target.value)}
            />
          </div>

          <div className="field">
            <div className="field-label">
              <span>Bounding Box (WGS84 lon/lat)</span>
              <ProvenanceTag source={provenance.bounding_box_bbox} />
              <MissingTag path="bounding_box_bbox" missing={missingFields} />
            </div>
            <div className="grid-4">
              <label>
                <span className="card-subtitle">West</span>
                <input
                  className={`input${isMissing("bounding_box_bbox") ? " input-missing" : ""}`}
                  type="text"
                  value={bboxInputs[0]}
                  onChange={(e) => handleBboxChange(0, e.target.value)}
                />
              </label>
              <label>
                <span className="card-subtitle">South</span>
                <input
                  className={`input${isMissing("bounding_box_bbox") ? " input-missing" : ""}`}
                  type="text"
                  value={bboxInputs[1]}
                  onChange={(e) => handleBboxChange(1, e.target.value)}
                />
              </label>
              <label>
                <span className="card-subtitle">East</span>
                <input
                  className={`input${isMissing("bounding_box_bbox") ? " input-missing" : ""}`}
                  type="text"
                  value={bboxInputs[2]}
                  onChange={(e) => handleBboxChange(2, e.target.value)}
                />
              </label>
              <label>
                <span className="card-subtitle">North</span>
                <input
                  className={`input${isMissing("bounding_box_bbox") ? " input-missing" : ""}`}
                  type="text"
                  value={bboxInputs[3]}
                  onChange={(e) => handleBboxChange(3, e.target.value)}
                />
              </label>
            </div>
          </div>
        </div>

        <div className="form-section">
          <h3 className="section-title">
            <span>Temporal Coverage</span>
            <ProvenanceTag source={provenance.temporal_extent} />
          </h3>
          <div className="grid-3">
            <div className="field">
              <label className="field-label" htmlFor="meta-start">
                <span>Start (ISO 8601)</span>
                <MissingTag path="temporal_extent.start" missing={missingFields} />
              </label>
              <input
                id="meta-start"
                className={`input${isMissing("temporal_extent.start") ? " input-missing" : ""}`}
                type="text"
                placeholder="2026-01-01T00:00:00Z"
                value={record.temporal_extent?.start || ""}
                onChange={(e) => updateTemporal("start", e.target.value)}
              />
            </div>

            <div className="field">
              <label className="field-label" htmlFor="meta-end">
                <span>End (ISO 8601)</span>
                <MissingTag path="temporal_extent.end" missing={missingFields} />
              </label>
              <input
                id="meta-end"
                className={`input${isMissing("temporal_extent.end") ? " input-missing" : ""}`}
                type="text"
                placeholder="2026-12-31T23:59:59Z"
                value={record.temporal_extent?.end || ""}
                onChange={(e) => updateTemporal("end", e.target.value)}
              />
            </div>

            <div className="field">
              <label className="field-label" htmlFor="meta-timezone">
                <span>Timezone (IANA)</span>
                <MissingTag path="temporal_extent.timezone" missing={missingFields} />
              </label>
              <select
                id="meta-timezone"
                className={`select${isMissing("temporal_extent.timezone") ? " input-missing" : ""}`}
                value={record.temporal_extent?.timezone || ""}
                onChange={(e) => updateTemporal("timezone", e.target.value)}
              >
                <option value="">-- Select timezone --</option>
                {record.temporal_extent?.timezone &&
                  !TIMEZONE_OPTIONS.includes(record.temporal_extent.timezone) && (
                    <option value={record.temporal_extent.timezone}>
                      {record.temporal_extent.timezone}
                    </option>
                  )}
                {TIMEZONE_OPTIONS.map((tz) => (
                  <option key={tz} value={tz}>
                    {tz}
                  </option>
                ))}
              </select>
            </div>
          </div>
        </div>

        <div className="form-section">
          <details>
            <summary className="section-title" style={{ cursor: "pointer", marginBottom: 8 }}>
              Optional Contacts, Attribution, License &amp; Language (defaults applied by server if blank)
            </summary>

            <div className="grid-3">
              <div className="field">
                <label className="field-label" htmlFor="meta-contact-name">
                  <span>Contact Name</span>
                  <ProvenanceTag source={provenance.contact_name} />
                </label>
                <input
                  id="meta-contact-name"
                  className="input"
                  type="text"
                  value={record.contact_name || ""}
                  onChange={(e) => updateField("contact_name", e.target.value)}
                />
              </div>

              <div className="field">
                <label className="field-label" htmlFor="meta-contact-org">
                  <span>Contact Organization</span>
                  <ProvenanceTag source={provenance.contact_organization} />
                </label>
                <input
                  id="meta-contact-org"
                  className="input"
                  type="text"
                  value={record.contact_organization || ""}
                  onChange={(e) => updateField("contact_organization", e.target.value)}
                />
              </div>

              <div className="field">
                <label className="field-label" htmlFor="meta-contact-role">
                  <span>Contact Role</span>
                  <ProvenanceTag source={provenance.contact_role} />
                </label>
                <select
                  id="meta-contact-role"
                  className="select"
                  value={record.contact_role || ""}
                  onChange={(e) => updateField("contact_role", e.target.value as RoleCode | "")}
                >
                  <option value="">-- Server default (pointOfContact) --</option>
                  {ISO_ROLE_CODES.map((role) => (
                    <option key={role} value={role}>
                      {role}
                    </option>
                  ))}
                </select>
              </div>
            </div>

            <div className="grid-2">
              <div className="field">
                <label className="field-label" htmlFor="meta-author-name">
                  <span>Author Name</span>
                  <ProvenanceTag source={provenance.author_name} />
                </label>
                <input
                  id="meta-author-name"
                  className="input"
                  type="text"
                  value={record.author_name || ""}
                  onChange={(e) => updateField("author_name", e.target.value)}
                />
              </div>

              <div className="field">
                <label className="field-label" htmlFor="meta-author-org">
                  <span>Author Organization</span>
                  <ProvenanceTag source={provenance.author_organization} />
                </label>
                <input
                  id="meta-author-org"
                  className="input"
                  type="text"
                  value={record.author_organization || ""}
                  onChange={(e) => updateField("author_organization", e.target.value)}
                />
              </div>
            </div>

            <div className="grid-2">
              <div className="field">
                <label className="field-label" htmlFor="meta-author-email">
                  <span>Author Email</span>
                  <ProvenanceTag source={provenance.author_email} />
                </label>
                <input
                  id="meta-author-email"
                  className="input"
                  type="email"
                  value={record.author_email || ""}
                  onChange={(e) => updateField("author_email", e.target.value)}
                />
              </div>

              <div className="field">
                <label className="field-label" htmlFor="meta-author-role">
                  <span>Author Role</span>
                  <ProvenanceTag source={provenance.author_role} />
                </label>
                <select
                  id="meta-author-role"
                  className="select"
                  value={record.author_role || ""}
                  onChange={(e) => updateField("author_role", e.target.value as RoleCode | "")}
                >
                  <option value="">-- Server default (author) --</option>
                  {ISO_ROLE_CODES.map((role) => (
                    <option key={role} value={role}>
                      {role}
                    </option>
                  ))}
                </select>
              </div>
            </div>

            <div className="grid-2">
              <div className="field">
                <label className="field-label" htmlFor="meta-rights">
                  <span>Rights / License</span>
                  <ProvenanceTag source={provenance.rights} />
                </label>
                <input
                  id="meta-rights"
                  className="input"
                  type="text"
                  placeholder="CC-BY 4.0"
                  value={record.rights || ""}
                  onChange={(e) => updateField("rights", e.target.value)}
                />
              </div>

              <div className="field">
                <label className="field-label" htmlFor="meta-language">
                  <span>Metadata Language</span>
                  <ProvenanceTag source={provenance.language} />
                </label>
                <input
                  id="meta-language"
                  className="input"
                  type="text"
                  placeholder="en"
                  value={record.language || ""}
                  onChange={(e) => updateField("language", e.target.value)}
                />
              </div>
            </div>
          </details>
        </div>

        {stats && (
          <div className="form-section">
            <h3 className="section-title">
              <span>Inferred Value Statistics (read-only)</span>
              <ProvenanceTag source={provenance.statistics} />
            </h3>
            <div className="stat-grid">
              <div className="stat-box">
                <div className="stat-label">Min</div>
                <div className="stat-value">{stats.min ?? "n/a"}</div>
              </div>
              <div className="stat-box">
                <div className="stat-label">Max</div>
                <div className="stat-value">{stats.max ?? "n/a"}</div>
              </div>
              <div className="stat-box">
                <div className="stat-label">Mean</div>
                <div className="stat-value">
                  {typeof stats.mean === "number" ? Number(stats.mean.toFixed(4)) : "n/a"}
                </div>
              </div>
              <div className="stat-box">
                <div className="stat-label">NoData / Bins</div>
                <div className="stat-value">
                  {stats.nodata ?? "n/a"}
                  {stats.histogram ? ` / ${stats.histogram.counts.length}` : ""}
                </div>
              </div>
            </div>
          </div>
        )}

        <div className="actions-row">
          <div>
            {onBackToUpload && (
              <button type="button" className="btn btn-secondary" onClick={onBackToUpload}>
                Upload different file
              </button>
            )}
          </div>
          <div className="actions-group">
            <button type="submit" className="btn btn-secondary" disabled={disabled || validating}>
              {validating ? "Validating..." : "Validate"}
            </button>
            <button
              type="button"
              className="btn btn-primary"
              disabled={!validation?.is_valid || !validatedRecord}
              onClick={() => validatedRecord && onProceedToQaqc(validatedRecord)}
            >
              Proceed to QAQC
            </button>
          </div>
        </div>
      </form>

      {error && (
        <div className="alert alert-danger" role="alert">
          {error}
        </div>
      )}

      {validation && (
        <div
          className={`alert ${validation.is_valid ? "alert-success" : "alert-danger"}`}
          role="status"
        >
          <strong>
            {validation.is_valid
              ? "Validation passed: all required fields and ISO 19139 schema checks succeeded."
              : "Validation incomplete: resolve the issues below before proceeding to QAQC."}
          </strong>
          {validation.gap_report.missing_fields.length > 0 && (
            <p style={{ margin: "6px 0 0" }}>
              Missing fields: <code>{validation.gap_report.missing_fields.join(", ")}</code>
            </p>
          )}
          {validation.schema_errors.length > 0 && (
            <ul style={{ margin: "6px 0 0", paddingLeft: 18 }}>
              {validation.schema_errors.map((msg, i) => (
                <li key={i}>
                  <code>{msg}</code>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </section>
  );
}
