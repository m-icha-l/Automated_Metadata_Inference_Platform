import { useEffect, useRef, useState } from "react";
import L from "leaflet";
import "leaflet/dist/leaflet.css";
import { ApiError, submitMetadata } from "../api/client";
import type { Histogram, MetadataContent, SubmitResponse, ValidateResponse } from "../types/metadata";

interface QaqcReviewProps {
  record: MetadataContent;
  disabled: boolean;
  onBackToEdit: () => void;
  onSubmitted: (result: SubmitResponse) => void;
}

function formatEdge(val: number): string {
  return Number.isInteger(val) ? String(val) : Number(val.toFixed(3)).toString();
}

function summarizeCrs(crs: string | null | undefined): { short: string; full: string | null } {
  const value = (crs || "").trim();
  if (!value) return { short: "n/a", full: null };
  if (value.length <= 60) return { short: value, full: null };
  const match = value.match(/^(PROJCS|GEOGCS|PROJCRS|GEOGCRS|COMPOUNDCRS)\["([^"]+)"/);
  const short = match ? `${match[1]}: ${match[2]} (WKT)` : `${value.slice(0, 48)}...`;
  return { short, full: value };
}

function HistogramChart({ histogram }: { histogram: Histogram }) {
  const { bin_edges: edges, counts } = histogram;
  const [hoveredIdx, setHoveredIdx] = useState<number | null>(null);

  const width = 460;
  const height = 180;
  const padLeft = 36;
  const padRight = 12;
  const padTop = 12;
  const padBottom = 28;
  const plotW = width - padLeft - padRight;
  const plotH = height - padTop - padBottom;
  const maxCount = Math.max(...counts, 1);
  const barW = plotW / counts.length;

  return (
    <div className="histogram-box">
      <svg
        className="histogram-svg"
        viewBox={`0 0 ${width} ${height}`}
        role="img"
        aria-label="Value distribution histogram"
      >
        {[0.25, 0.5, 0.75, 1].map((frac) => {
          const y = padTop + plotH * (1 - frac);
          return (
            <line
              key={frac}
              x1={padLeft}
              y1={y}
              x2={padLeft + plotW}
              y2={y}
              stroke="#e2e8f0"
              strokeWidth="1"
            />
          );
        })}

        <line
          x1={padLeft}
          y1={padTop + plotH}
          x2={padLeft + plotW}
          y2={padTop + plotH}
          stroke="#94a3b8"
          strokeWidth="1"
        />

        {counts.map((count, i) => {
          const barH = (count / maxCount) * plotH;
          const x = padLeft + i * barW;
          const y = padTop + plotH - barH;
          const active = hoveredIdx === i;
          return (
            <rect
              key={i}
              x={x + 1}
              y={y}
              width={Math.max(barW - 2, 1)}
              height={barH}
              rx="1.5"
              fill={active ? "#4ca9ff" : "#1770b8"}
              onMouseEnter={() => setHoveredIdx(i)}
              onMouseLeave={() => setHoveredIdx(null)}
            >
              <title>{`${formatEdge(edges[i])} to ${formatEdge(edges[i + 1])}: ${count}`}</title>
            </rect>
          );
        })}

        <text x={padLeft - 4} y={padTop + 9} fontSize="10" fill="#64748b" textAnchor="end">
          {maxCount}
        </text>
        <text x={padLeft - 4} y={padTop + plotH} fontSize="10" fill="#64748b" textAnchor="end">
          0
        </text>
        <text x={padLeft} y={height - 8} fontSize="10" fill="#64748b">
          {formatEdge(edges[0])}
        </text>
        <text x={padLeft + plotW} y={height - 8} fontSize="10" fill="#64748b" textAnchor="end">
          {formatEdge(edges[edges.length - 1])}
        </text>
      </svg>

      <div className="histogram-meta">
        <span>Bins: {counts.length}</span>
        <span>
          {hoveredIdx !== null
            ? `Range ${formatEdge(edges[hoveredIdx])} .. ${formatEdge(edges[hoveredIdx + 1])}: ${counts[hoveredIdx]}`
            : `Peak bin count: ${maxCount}`}
        </span>
      </div>
    </div>
  );
}

export function QaqcReview({ record, disabled, onBackToEdit, onSubmitted }: QaqcReviewProps) {
  const mapContainerRef = useRef<HTMLDivElement | null>(null);
  const [locationChecked, setLocationChecked] = useState(false);
  const [temporalChecked, setTemporalChecked] = useState(false);
  const [distributionChecked, setDistributionChecked] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [rejectedValidation, setRejectedValidation] = useState<ValidateResponse | null>(null);

  const bbox = record.bounding_box_bbox;
  const crossesAntimeridian = Boolean(bbox && bbox[0] > bbox[2]);

  useEffect(() => {
    const container = mapContainerRef.current;
    if (!container || !bbox) return;

    const [west, south, east, north] = bbox;
    const map = L.map(container);
    L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
      attribution: "&copy; OpenStreetMap contributors",
    }).addTo(map);

    if (west > east) {
      L.rectangle(
        [
          [south, west],
          [north, 180],
        ],
        { color: "#1770b8", weight: 2 }
      ).addTo(map);
      L.rectangle(
        [
          [south, -180],
          [north, east],
        ],
        { color: "#1770b8", weight: 2 }
      ).addTo(map);
      map.setView([(south + north) / 2, west], 2);
    } else if (west === east && south === north) {
      L.circleMarker([south, west], {
        radius: 8,
        color: "#1770b8",
        fillColor: "#4ca9ff",
        fillOpacity: 0.7,
      }).addTo(map);
      map.setView([south, west], 12);
    } else {
      const bounds: L.LatLngBoundsExpression = [
        [south, west],
        [north, east],
      ];
      L.rectangle(bounds, { color: "#1770b8", weight: 2 }).addTo(map);
      map.fitBounds(bounds, { padding: [24, 24], maxZoom: 14 });
    }

    return () => {
      map.remove();
    };
  }, [bbox]);

  const allConfirmed = locationChecked && temporalChecked && distributionChecked;

  async function handleSubmit() {
    if (!allConfirmed) return;
    setSubmitting(true);
    setError(null);
    setRejectedValidation(null);
    try {
      const res = await submitMetadata(record, true);
      onSubmitted(res);
    } catch (err) {
      if (err instanceof ApiError && err.status === 422 && err.data && typeof err.data === "object") {
        setRejectedValidation(err.data as ValidateResponse);
        setError("Server validation gate rejected the submission.");
      } else if (err instanceof ApiError) {
        setError(`Submit failed (${err.status}): ${err.message}`);
      } else {
        setError(err instanceof Error ? err.message : "Submit failed.");
      }
    } finally {
      setSubmitting(false);
    }
  }

  const stats = record.statistics;
  const temporal = record.temporal_extent;
  const crsInfo = summarizeCrs(record.crs);
  const hasFormatInfo = Boolean(
    record.format || record.format_version || record.data_type || record.geometry_type || record.dataset_date
  );

  return (
    <section className="card">
      <div className="card-header">
        <div>
          <h2>Visual QAQC Confirmation</h2>
          <p className="card-subtitle">
            Verify spatial extent, temporal coverage, and data value distribution before submitting.
          </p>
        </div>
      </div>

      <div className="qaqc-grid">
        <div className="qaqc-panel qaqc-panel-full">
          <h3>1. Spatial Extent &amp; Location</h3>
          {bbox ? (
            <>
              <div className="stat-grid">
                <div className="stat-box">
                  <div className="stat-label">West</div>
                  <div className="stat-value">{formatEdge(bbox[0])}</div>
                </div>
                <div className="stat-box">
                  <div className="stat-label">South</div>
                  <div className="stat-value">{formatEdge(bbox[1])}</div>
                </div>
                <div className="stat-box">
                  <div className="stat-label">East</div>
                  <div className="stat-value">{formatEdge(bbox[2])}</div>
                </div>
                <div className="stat-box">
                  <div className="stat-label">North</div>
                  <div className="stat-value">{formatEdge(bbox[3])}</div>
                </div>
              </div>
              <div className="crs-row">
                <span className="stat-label" style={{ marginRight: 8 }}>
                  Native CRS
                </span>
                <code>{crsInfo.short}</code>
                {crsInfo.full && (
                  <details>
                    <summary>View full WKT definition</summary>
                    <code style={{ display: "block", marginTop: 6 }}>{crsInfo.full}</code>
                  </details>
                )}
              </div>
              {hasFormatInfo && (
                <div className="crs-row">
                  <span className="stat-label" style={{ marginRight: 8 }}>
                    Dataset Details
                  </span>
                  <span>
                    Format: <code>{record.format || "n/a"}</code>
                    {record.format_version ? ` v${record.format_version}` : ""} | Data type:{" "}
                    <code>{record.data_type || "n/a"}</code>
                    {record.geometry_type ? (
                      <>
                        {" "}
                        | Geometry: <code>{record.geometry_type}</code>
                      </>
                    ) : null}
                    {record.dataset_date ? (
                      <>
                        {" "}
                        | Date: <code>{record.dataset_date}</code>
                      </>
                    ) : null}
                  </span>
                </div>
              )}
              {crossesAntimeridian && (
                <div className="alert alert-warning">
                  Antimeridian-crossing box (west &gt; east); stored without a polygon footprint.
                </div>
              )}
              <div ref={mapContainerRef} className="qaqc-map" />
            </>
          ) : (
            <p className="card-subtitle">No bounding box available.</p>
          )}
          <label className="check-label">
            <input
              type="checkbox"
              checked={locationChecked}
              onChange={(e) => setLocationChecked(e.target.checked)}
            />
            <span>I confirm the spatial extent / location is correct.</span>
          </label>
        </div>

        <div className="qaqc-panel">
          <h3>2. Temporal Extent &amp; Timezone</h3>
          <dl className="kv-list">
            <dt>Start</dt>
            <dd>
              <code>{temporal?.start || "n/a"}</code>
            </dd>
            <dt>End</dt>
            <dd>
              <code>{temporal?.end || "n/a"}</code>
            </dd>
            <dt>Timezone</dt>
            <dd>
              <code>{temporal?.timezone || "n/a"}</code>
            </dd>
          </dl>
          <label className="check-label">
            <input
              type="checkbox"
              checked={temporalChecked}
              onChange={(e) => setTemporalChecked(e.target.checked)}
            />
            <span>I confirm the temporal extent and timezone are correct.</span>
          </label>
        </div>

        <div className="qaqc-panel">
          <h3>3. Value Statistics &amp; Distribution</h3>
          {stats ? (
            <>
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
                  <div className="stat-label">NoData</div>
                  <div className="stat-value">{stats.nodata ?? "n/a"}</div>
                </div>
              </div>
              {stats.histogram &&
              stats.histogram.counts.length > 0 &&
              stats.histogram.bin_edges.length === stats.histogram.counts.length + 1 ? (
                <HistogramChart histogram={stats.histogram} />
              ) : (
                <p className="card-subtitle">
                  No value distribution histogram available for this dataset.
                </p>
              )}
            </>
          ) : (
            <p className="card-subtitle">
              No numeric value statistics available for this dataset.
            </p>
          )}
          <label className="check-label">
            <input
              type="checkbox"
              checked={distributionChecked}
              onChange={(e) => setDistributionChecked(e.target.checked)}
            />
            <span>I confirm the value statistics / distribution look reasonable.</span>
          </label>
        </div>
      </div>

      <div className="actions-row">
        <button
          type="button"
          className="btn btn-secondary"
          onClick={onBackToEdit}
          disabled={submitting}
        >
          Back to metadata form
        </button>
        <button
          type="button"
          className="btn btn-primary"
          disabled={disabled || submitting || !allConfirmed}
          onClick={() => void handleSubmit()}
        >
          {submitting ? "Submitting..." : "Submit Metadata"}
        </button>
      </div>

      {error && (
        <div className="alert alert-danger" role="alert">
          {error}
        </div>
      )}

      {rejectedValidation && (
        <div className="alert alert-danger">
          {rejectedValidation.gap_report.missing_fields.length > 0 && (
            <p style={{ margin: 0 }}>
              Missing fields: <code>{rejectedValidation.gap_report.missing_fields.join(", ")}</code>
            </p>
          )}
          {rejectedValidation.schema_errors.length > 0 && (
            <ul style={{ margin: "6px 0 0", paddingLeft: 18 }}>
              {rejectedValidation.schema_errors.map((msg, i) => (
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
