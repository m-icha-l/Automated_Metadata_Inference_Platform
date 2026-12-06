export const ISO_TOPIC_CATEGORIES = [
  "farming",
  "biota",
  "boundaries",
  "climatologyMeteorologyAtmosphere",
  "economy",
  "elevation",
  "environment",
  "geoscientificInformation",
  "health",
  "imageryBaseMapsEarthCover",
  "intelligenceMilitary",
  "inlandWaters",
  "location",
  "oceans",
  "planningCadastre",
  "society",
  "structure",
  "transportation",
  "utilitiesCommunication",
] as const;

export type TopicCategory = (typeof ISO_TOPIC_CATEGORIES)[number];
export type ProvenanceSource = "inferred" | "user";

export interface Keyword {
  keyword: string;
  thesaurus?: string;
  uri?: string;
}

export interface TemporalExtent {
  start?: string | null;
  end?: string | null;
  timezone?: string;
}

export interface Histogram {
  bin_edges: number[];
  counts: number[];
}

export interface Statistics {
  min?: number | null;
  max?: number | null;
  mean?: number | null;
  nodata?: number | null;
  histogram?: Histogram;
}

export interface Distribution {
  identifier: string;
  access_url: string;
}

export interface MetadataContent {
  title?: string;
  abstract?: string;
  contact_email?: string;
  topic_category?: TopicCategory | "";
  keywords?: Keyword[];
  lineage?: string;
  crs?: string | null;
  bounding_box_bbox?: [number, number, number, number] | null;
  temporal_extent?: TemporalExtent;
  statistics?: Statistics;
  distribution?: Distribution;
  provenance?: Record<string, ProvenanceSource>;
}

export interface GapReport {
  missing_fields: string[];
  is_complete: boolean;
}

export interface InferResponse {
  message: string;
  draft_record: MetadataContent;
  gap_report: GapReport;
}

export interface ValidateResponse {
  is_valid: boolean;
  gap_report: GapReport;
  schema_errors: string[];
}

export interface SubmitResponse {
  message: string;
  record_id: string;
  version: number;
  identifier: string;
  access_url: string;
}
