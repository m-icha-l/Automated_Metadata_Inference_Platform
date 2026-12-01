import csv
import math
import re
import zipfile
from datetime import datetime
from pathlib import Path

import numpy as np
from osgeo import gdal, ogr, osr

try:
    from .histogram import compute_histogram
except ImportError:
    from histogram import compute_histogram

gdal.UseExceptions()

GIS_VECTOR_EXTENSIONS = {".shp", ".geojson", ".json", ".kml"}
TABULAR_EXTENSIONS = {".csv", ".txt", ".xls", ".xlsx"}

LON_CANDIDATES = {
    "lon", "long", "longitude", "lng", "x", "easting",
    "lon_dd", "decimal_longitude", "decimallongitude",
}
LAT_CANDIDATES = {
    "lat", "latitude", "y", "northing",
    "lat_dd", "decimal_latitude", "decimallatitude",
}
ID_CANDIDATES = {"id", "fid", "objectid", "gid", "oid", "uid"}


def _is_id_column(col_name: str) -> bool:
    lower = col_name.strip().lower()
    return (
        lower in ID_CANDIDATES
        or lower.endswith("_id")
        or lower.startswith("id_")
    )


DATE_CANDIDATES = {
    "date", "datetime", "timestamp", "time", "obs_time",
    "observation_time", "measured_at", "utc_time", "created_at",
}
SENTINEL_NODATA = {-9999.0, -999.0, -99999.0, 9999.0, 99999.0}


def is_vector_or_tabular(file_path: str) -> bool:
    ext = Path(file_path).suffix.lower()
    return ext in GIS_VECTOR_EXTENSIONS or ext in TABULAR_EXTENSIONS or ext == ".zip"


def _wgs84_srs() -> osr.SpatialReference:
    srs = osr.SpatialReference()
    srs.ImportFromEPSG(4326)
    srs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    return srs


def _crs_code(srs: osr.SpatialReference | None) -> str:
    if srs is None:
        return ""
    srs_clone = srs.Clone()
    srs_clone.AutoIdentifyEPSG()
    auth_name = srs_clone.GetAuthorityName(None)
    auth_code = srs_clone.GetAuthorityCode(None)
    if auth_name and auth_code:
        return f"{auth_name}:{auth_code}"
    return srs_clone.GetName() or ""


def _parse_iso_datetime(raw_val) -> datetime | None:
    if raw_val is None:
        return None
    if isinstance(raw_val, datetime):
        return raw_val
    text = str(raw_val).strip()
    if not text:
        return None
    # Handle trailing Z and common separators
    cleaned = text.replace("Z", "+00:00").replace("/", "-")
    for fmt in (
        None,
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%d %H:%M",
        "%Y-%m-%d",
        "%Y%m%dT%H%M%S",
        "%Y%m%d",
    ):
        try:
            if fmt is None:
                return datetime.fromisoformat(cleaned)
            return datetime.strptime(cleaned, fmt)
        except ValueError:
            continue
    return None


def _mine_filename_metadata(file_path: str) -> tuple[str, dict]:
    """Derives a clean title and fallback temporal extent from structured filenames."""
    stem = Path(file_path).stem
    temporal = {}

    # Match YYYYMMDDTHHMMSS or YYYY-MM-DD or YYYYMMDD
    iso_dt = re.search(r"(\d{4}-\d{2}-\d{2}(?:[T_ ]\d{2}:\d{2}:\d{2})?)", stem)
    compact_dt = re.search(r"(?<!\d)(\d{8}T\d{6})(?!\d)", stem)
    compact_date = re.search(r"(?<!\d)(\d{8})(?!\d)", stem)

    parsed_dt = None
    if iso_dt:
        parsed_dt = _parse_iso_datetime(iso_dt.group(1).replace("_", "T"))
    elif compact_dt:
        parsed_dt = _parse_iso_datetime(compact_dt.group(1))
    elif compact_date:
        parsed_dt = _parse_iso_datetime(compact_date.group(1))

    if parsed_dt:
        iso_str = parsed_dt.isoformat()
        temporal = {"start": iso_str, "end": iso_str}

    clean_title = re.sub(r"[_-]+", " ", stem).strip()
    return clean_title, temporal


def _compute_numeric_stats(columns: dict[str, list]) -> list[dict]:
    """Computes min, max, mean, and nodata counts for numeric attribute columns."""
    stats = []
    for idx, (col_name, raw_values) in enumerate(columns.items(), start=1):
        valid = []
        nodata_count = 0
        detected_sentinel = None

        for val in raw_values:
            if val is None or (isinstance(val, str) and val.strip() == ""):
                nodata_count += 1
                continue
            try:
                num = float(val)
            except (ValueError, TypeError):
                continue

            if math.isnan(num) or math.isinf(num):
                nodata_count += 1
            elif num in SENTINEL_NODATA:
                nodata_count += 1
                detected_sentinel = num
            else:
                valid.append(num)

        if valid:
            arr = np.array(valid, dtype=float)
            stats.append({
                "band": idx,
                "field": col_name,
                "min": float(np.min(arr)),
                "max": float(np.max(arr)),
                "mean": float(np.mean(arr)),
                "nodata": detected_sentinel if detected_sentinel is not None else float(nodata_count),
                "histogram": compute_histogram(arr),
            })
    return stats


def _resolve_gdal_vector_target(file_path: str) -> str:
    """Resolves direct vector paths or /vsizip/ paths for zipped Shapefiles."""
    path = Path(file_path)
    if path.suffix.lower() != ".zip":
        return str(path)

    with zipfile.ZipFile(path, "r") as zf:
        members = [m for m in zf.namelist() if not m.endswith("/") and "__MACOSX" not in m]

    for ext in (".shp", ".geojson", ".json", ".kml"):
        matches = [m for m in members if m.lower().endswith(ext)]
        if matches:
            return f"/vsizip/{path.resolve()}/{matches[0]}"

    raise ValueError("ZIP archive does not contain a supported vector dataset (.shp, .geojson, .json, .kml).")


def _normalize_geom_type(geom_type_code: int) -> str:
    flat = ogr.GT_Flatten(geom_type_code)
    if flat in (ogr.wkbPoint, ogr.wkbMultiPoint):
        return "point"
    if flat in (ogr.wkbLineString, ogr.wkbMultiLineString):
        return "curve"
    if flat in (ogr.wkbPolygon, ogr.wkbMultiPolygon):
        return "surface"
    return ""


def _extract_gis_vector(file_path: str) -> dict:
    target = _resolve_gdal_vector_target(file_path)
    ds = gdal.OpenEx(target, gdal.OF_VECTOR | gdal.OF_READONLY)
    if ds is None:
        raise RuntimeError(f"GDAL could not open vector dataset: {file_path}")

    try:
        if ds.GetLayerCount() == 0:
            raise ValueError("Vector dataset contains no layers.")

        layer = ds.GetLayer(0)
        driver_name = ds.GetDriver().GetDescription() if ds.GetDriver() else ""
        format_map = {
            "ESRI Shapefile": "ESRI Shapefile",
            "GeoJSON": "GeoJSON",
            "GeoJSONSeq": "GeoJSON",
            "KML": "KML",
            "LIBKML": "KML",
        }
        dataset_format = format_map.get(driver_name, driver_name)

        # CRS detection (default to WGS84 for GeoJSON/KML if omitted per OGC/RFC spec)
        src_srs = layer.GetSpatialRef()
        if src_srs is not None:
            src_srs = src_srs.Clone()
            src_srs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
            crs_str = _crs_code(src_srs)
        elif dataset_format in ("GeoJSON", "KML"):
            src_srs = _wgs84_srs()
            crs_str = "EPSG:4326"
        else:
            crs_str = ""

        target_srs = _wgs84_srs()
        transform = None
        if src_srs is not None and not src_srs.IsSame(target_srs):
            transform = osr.CoordinateTransformation(src_srs, target_srs)

        # Inspect attribute schema
        layer_defn = layer.GetLayerDefn()
        numeric_fields = []
        date_fields = []
        all_field_names = []

        for i in range(layer_defn.GetFieldCount()):
            fdefn = layer_defn.GetFieldDefn(i)
            fname = fdefn.GetName()
            ftype = fdefn.GetType()
            lower_name = fname.lower()
            all_field_names.append(fname)

            if ftype in (ogr.OFTDate, ogr.OFTDateTime) or lower_name in DATE_CANDIDATES:
                date_fields.append(fname)
            elif (
                ftype in (ogr.OFTInteger, ogr.OFTInteger64, ogr.OFTReal)
                and not _is_id_column(fname)
                and lower_name not in LON_CANDIDATES
                and lower_name not in LAT_CANDIDATES
            ):
                numeric_fields.append(fname)

        numeric_columns = {name: [] for name in numeric_fields}
        timestamps = []
        lons, lats = [], []
        geomtype = _normalize_geom_type(layer.GetGeomType())

        layer.ResetReading()
        for feature in layer:
            geom = feature.GetGeometryRef()
            if geom is not None and not geom.IsEmpty():
                if not geomtype:
                    geomtype = _normalize_geom_type(geom.GetGeometryType())

                g_clone = geom.Clone()
                if transform is not None:
                    g_clone.Transform(transform)

                min_x, max_x, min_y, max_y = g_clone.GetEnvelope()
                # Only record bbox if coordinates are valid WGS84 degrees
                if src_srs is not None and -180.0 <= min_x <= 180.0 and -90.0 <= min_y <= 90.0:
                    lons.extend([min_x, max_x])
                    lats.extend([min_y, max_y])

            for fname in numeric_fields:
                if feature.IsFieldSetAndNotNull(fname):
                    numeric_columns[fname].append(feature.GetField(fname))
                else:
                    numeric_columns[fname].append(None)

            for dfname in date_fields:
                if feature.IsFieldSetAndNotNull(dfname):
                    dt = _parse_iso_datetime(feature.GetFieldAsString(dfname))
                    if dt:
                        timestamps.append(dt)

        bbox = [min(lons), min(lats), max(lons), max(lats)] if lons and lats else []
        filename_title, filename_temporal = _mine_filename_metadata(file_path)

        layer_name = layer.GetName() or ""
        generic_names = {"ogrgeojson", "layer0", "entities", "points"}
        title = (
            re.sub(r"[_-]+", " ", layer_name).strip()
            if layer_name and layer_name.lower() not in generic_names
            else filename_title
        )

        temporal_extent = {}
        if timestamps:
            temporal_extent = {
                "start": min(timestamps).isoformat(),
                "end": max(timestamps).isoformat(),
            }
        elif filename_temporal:
            temporal_extent = filename_temporal

        return {
            "datatype": "vector",
            "geomtype": geomtype or "point",
            "title": title,
            "keywords": all_field_names[:15],
            "crs": crs_str,
            "bbox": bbox,
            "format": dataset_format,
            "temporal_extent": temporal_extent,
            "band_statistics": _compute_numeric_stats(numeric_columns),
        }
    finally:
        ds = None


def _read_tabular_rows(file_path: str) -> tuple[list[str], list[dict], str]:
    ext = Path(file_path).suffix.lower()

    if ext in (".csv", ".txt"):
        with open(file_path, "r", encoding="utf-8-sig", errors="replace") as f:
            sample = f.read(4096)
            f.seek(0)
            try:
                dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
            except csv.Error:
                dialect = csv.excel
            reader = csv.DictReader(f, dialect=dialect)
            headers = [h.strip() for h in (reader.fieldnames or []) if h]
            rows = list(reader)
        return headers, rows, ("CSV" if ext == ".csv" else "TXT")

    if ext == ".xlsx":
        import openpyxl
        wb = openpyxl.load_workbook(file_path, read_only=True, data_only=True)
        ws = wb.active
        row_iter = ws.iter_rows(values_only=True)
        raw_headers = next(row_iter, ())
        headers = [str(h).strip() if h is not None else "" for h in raw_headers]
        rows = [
            {headers[i]: row[i] for i in range(min(len(headers), len(row))) if headers[i]}
            for row in row_iter
        ]
        wb.close()
        return [h for h in headers if h], rows, "XLSX"

    if ext == ".xls":
        import xlrd
        wb = xlrd.open_workbook(file_path)
        ws = wb.sheet_by_index(0)
        if ws.nrows == 0:
            return [], [], "XLS"
        headers = [str(ws.cell_value(0, c)).strip() for c in range(ws.ncols)]
        rows = [
            {headers[c]: ws.cell_value(r, c) for c in range(ws.ncols) if headers[c]}
            for r in range(1, ws.nrows)
        ]
        return [h for h in headers if h], rows, "XLS"

    raise ValueError(f"Unsupported tabular format: {ext}")


def _extract_tabular_points(file_path: str) -> dict:
    headers, rows, dataset_format = _read_tabular_rows(file_path)
    if not headers or not rows:
        raise ValueError("Tabular file is empty or missing headers.")

    lower_map = {h.lower(): h for h in headers}
    lon_col = next((lower_map[c] for c in LON_CANDIDATES if c in lower_map), None)
    lat_col = next((lower_map[c] for c in LAT_CANDIDATES if c in lower_map), None)

    if not lon_col or not lat_col:
        raise ValueError("No recognizable coordinate columns (lat/lon or x/y) found in tabular dataset.")

    xs, ys = [], []
    for row in rows:
        try:
            x_val = float(row[lon_col])
            y_val = float(row[lat_col])
            if not (math.isnan(x_val) or math.isnan(y_val)):
                xs.append(x_val)
                ys.append(y_val)
        except (ValueError, TypeError, KeyError):
            continue

    if not xs or not ys:
        raise ValueError("Coordinate columns contain no valid numeric coordinates.")

    min_x, max_x = min(xs), max(xs)
    min_y, max_y = min(ys), max(ys)

    # Infer EPSG:4326 if values fall in valid geographic degree bounds; otherwise leave CRS as gap
    if -180.0 <= min_x <= 180.0 and -180.0 <= max_x <= 180.0 and -90.0 <= min_y <= 90.0 and -90.0 <= max_y <= 90.0:
        crs_str = "EPSG:4326"
        bbox = [min_x, min_y, max_x, max_y]
    else:
        crs_str = ""
        bbox = []

    date_cols = [h for h in headers if h.lower() in DATE_CANDIDATES]
    numeric_cols = [
        h for h in headers
        if h not in (lon_col, lat_col)
        and not _is_id_column(h)
        and h not in date_cols
    ]

    numeric_data = {col: [row.get(col) for row in rows] for col in numeric_cols}
    timestamps = []
    for col in date_cols:
        for row in rows:
            dt = _parse_iso_datetime(row.get(col))
            if dt:
                timestamps.append(dt)

    filename_title, filename_temporal = _mine_filename_metadata(file_path)
    temporal_extent = (
        {"start": min(timestamps).isoformat(), "end": max(timestamps).isoformat()}
        if timestamps
        else filename_temporal
    )

    return {
        "datatype": "vector",
        "geomtype": "point",
        "title": filename_title,
        "keywords": headers[:15],
        "crs": crs_str,
        "bbox": bbox,
        "format": dataset_format,
        "temporal_extent": temporal_extent,
        "band_statistics": _compute_numeric_stats(numeric_data),
    }


def extract_vector_fields(file_path: str) -> dict:
    """Entry point returning inferred vector/tabular fields to merge into metadata_extraction."""
    ext = Path(file_path).suffix.lower()
    if ext in TABULAR_EXTENSIONS:
        return _extract_tabular_points(file_path)
    return _extract_gis_vector(file_path)
