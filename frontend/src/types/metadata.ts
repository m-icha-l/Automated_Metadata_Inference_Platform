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

export const ISO_ROLE_CODES = [
  "resourceProvider",
  "custodian",
  "owner",
  "user",
  "distributor",
  "originator",
  "pointOfContact",
  "principalInvestigator",
  "processor",
  "publisher",
  "author",
] as const;

export const ISO_DATA_TYPES = [
  "vector",
  "grid",
  "textTable",
  "tin",
  "stereoModel",
  "video",
] as const;

export const ISO_GEOMETRY_TYPES = [
  "complex",
  "composite",
  "curve",
  "point",
  "solid",
  "surface",
] as const;

export type TopicCategory = (typeof ISO_TOPIC_CATEGORIES)[number];
export type RoleCode = (typeof ISO_ROLE_CODES)[number];
export type DataType = (typeof ISO_DATA_TYPES)[number];
export type GeometryType = (typeof ISO_GEOMETRY_TYPES)[number];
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
  dataset_date?: string | null;
  format?: string;
  format_version?: string;
  data_type?: DataType | "";
  geometry_type?: GeometryType | "";
  contact_name?: string;
  contact_organization?: string;
  contact_role?: RoleCode | "";
  author_name?: string;
  author_organization?: string;
  author_email?: string;
  author_role?: RoleCode | "";
  rights?: string;
  language?: string;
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
