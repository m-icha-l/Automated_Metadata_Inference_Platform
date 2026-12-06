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

function HistogramChart({ histogram }: { histogram: Histogram }) {
  const { bin_edges: edges, counts } = histogram;
  const width = 480;
  const height = 160;
  const padLeft = 10;
  const padRight = 10;
  const padTop = 10;
  const padBottom = 24;
  const plotW = width - padLeft - padRight;
  const plotH = height - padTop - padBottom;
  const maxCount = Math.max(...counts, 1);
  const barW = plotW / counts.length;

  return (
    <div>
      <svg width={width} height={height} role="img" aria-label="Value distribution histogram">
        <line
          x1={padLeft}
          y1={padTop + plotH}
          x2={padLeft + plotW}
          y2={padTop + plotH}
          stroke="currentColor"
        />
        {counts.map((count, i) => {
          const barH = (count / maxCount) * plotH;
          const x = padLeft + i * barW;
          const y = padTop + plotH - barH;
          return (
            <rect
              key={i}
              x={x + 1}
              y={y}
              width={Math.max(barW - 2, 1)}
              height={barH}
              fill="currentColor"
            >
              <title>{`${edges[i]} to ${edges[i + 1]}: ${count}`}</title>
            </rect>
          );
        })}
        <text x={padLeft} y={height - 6} fontSize="11">
          {edges[0]}
        </text>
        <text x={padLeft + plotW} y={height - 6} fontSize="11" textAnchor="end">
          {edges[edges.length - 1]}
        </text>
      </svg>
      <p>
        Bins: {counts.length} | Peak bin count: {maxCount}
      </p>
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
      L.rectangle([
        [south, west],
        [north, 180],
      ]).addTo(map);
      L.rectangle([
        [south, -180],
        [north, east],
      ]).addTo(map);
      map.setView([(south + north) / 2, west], 2);
    } else if (west === east && south === north) {
      L.circleMarker([south, west], { radius: 8 }).addTo(map);
      map.setView([south, west], 12);
    } else {
      const bounds: L.LatLngBoundsExpression = [
        [south, west],
        [north, east],
      ];
      L.rectangle(bounds).addTo(map);
      map.fitBounds(bounds, { padding: [20, 20], maxZoom: 14 });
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

  return (
    <fieldset>
      <legend>Step 3: Visual QAQC Confirmation</legend>

      <section>
        <h3>1. Location (WGS84 Bounding Box)</h3>
        {bbox ? (
          <>
            <p>
              West: <code>{bbox[0]}</code> | South: <code>{bbox[1]}</code> | East:{" "}
              <code>{bbox[2]}</code> | North: <code>{bbox[3]}</code> | Native CRS:{" "}
              <code>{record.crs || "n/a"}</code>
            </p>
            {crossesAntimeridian && (
              <p>
                Note: Antimeridian-crossing box (west &gt; east); stored without a polygon footprint.
              </p>
            )}
            <div ref={mapContainerRef} style={{ height: "300px", width: "100%" }} />
          </>
        ) : (
          <p>No bounding box available.</p>
        )}
        <p>
          <label>
            <input
              type="checkbox"
              checked={locationChecked}
              onChange={(e) => setLocationChecked(e.target.checked)}
            />{" "}
            I confirm the spatial extent / location is correct.
          </label>
        </p>
      </section>

      <section>
        <h3>2. Temporal Extent &amp; Timezone</h3>
        <p>
          Start: <code>{temporal?.start || "n/a"}</code> | End:{" "}
          <code>{temporal?.end || "n/a"}</code> | Timezone:{" "}
          <code>{temporal?.timezone || "n/a"}</code>
        </p>
        <p>
          <label>
            <input
              type="checkbox"
              checked={temporalChecked}
              onChange={(e) => setTemporalChecked(e.target.checked)}
            />{" "}
            I confirm the temporal extent and timezone are correct.
          </label>
        </p>
      </section>

      <section>
        <h3>3. Value Statistics &amp; Distribution</h3>
        {stats ? (
          <>
            <p>
              Min: <code>{stats.min ?? "n/a"}</code> | Max: <code>{stats.max ?? "n/a"}</code> |
              Mean: <code>{stats.mean ?? "n/a"}</code> | NoData:{" "}
              <code>{stats.nodata ?? "n/a"}</code>
            </p>
            {stats.histogram &&
            stats.histogram.counts.length > 0 &&
            stats.histogram.bin_edges.length === stats.histogram.counts.length + 1 ? (
              <HistogramChart histogram={stats.histogram} />
            ) : (
              <p>No value distribution histogram available for this dataset.</p>
            )}
          </>
        ) : (
          <p>No numeric value statistics available for this dataset.</p>
        )}
        <p>
          <label>
            <input
              type="checkbox"
              checked={distributionChecked}
              onChange={(e) => setDistributionChecked(e.target.checked)}
            />{" "}
            I confirm the value statistics / distribution look reasonable.
          </label>
        </p>
      </section>

      <p>
        <button type="button" onClick={onBackToEdit} disabled={submitting}>
          Back to edit
        </button>{" "}
        <button
          type="button"
          disabled={disabled || submitting || !allConfirmed}
          onClick={() => void handleSubmit()}
        >
          {submitting ? "Submitting..." : "Submit Metadata"}
        </button>
      </p>

      {error && <p role="alert">{error}</p>}

      {rejectedValidation && (
        <div>
          {rejectedValidation.gap_report.missing_fields.length > 0 && (
            <p>
              Missing fields: <code>{rejectedValidation.gap_report.missing_fields.join(", ")}</code>
            </p>
          )}
          {rejectedValidation.schema_errors.length > 0 && (
            <ul>
              {rejectedValidation.schema_errors.map((msg, i) => (
                <li key={i}>
                  <code>{msg}</code>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </fieldset>
  );
}
