import csv
import itertools
import math
import re
import zipfile
from datetime import datetime
from pathlib import Path

import numpy as np
from osgeo import gdal, ogr, osr

try:
    from .histogram import as_dict, histogram_edges
except ImportError:
    from histogram import as_dict, histogram_edges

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
# How many rows at the top of a table are searched for the column names.
HEADER_SEARCH_ROWS = 20


def _coordinate_column(headers, candidates) -> str | None:
    """The header of the longitude or latitude column, or None.
    An exact name ("lat", "Longitude") wins. Otherwise a name followed by units or notes
    in brackets also counts, as research spreadsheets often write them:
    "Latitude (decimal degrees N)", "lon [deg]"."""
    lower_map = {h.lower(): h for h in headers}
    exact = next((lower_map[c] for c in candidates if c in lower_map), None)
    if exact:
        return exact
    for h in headers:
        name = re.split(r"[(\[]", h, maxsplit=1)[0].strip().lower()
        if name in candidates:
            return h
    return None


def _filled(row) -> list[str]:
    return [str(v).strip() for v in row if v is not None and str(v).strip()]


def _is_number(text: str) -> bool:
    try:
        float(text.replace(",", "."))
        return True
    except ValueError:
        return False


def _header_row_index(top_rows) -> int:
    """Which of the top rows holds the column names. Spreadsheets often have a title or
    notes above the table.
    1. The first row that names both a longitude and a latitude column.
    2. A table without coordinates (e.g. a data logger file): the first row of at least
       two names, none of them a number, followed by a row with as many cells.
    Returns 0 (the first row, as before) if no row matches."""
    for i, row in enumerate(top_rows):
        names = _filled(row)
        if _coordinate_column(names, LON_CANDIDATES) and _coordinate_column(names, LAT_CANDIDATES):
            return i
    for i, (row, following) in enumerate(zip(top_rows, top_rows[1:])):
        names = _filled(row)
        if (len(names) >= 2 and not any(_is_number(n) for n in names)
                and len(_filled(following)) == len(names)):
            return i
    return 0


_TEXT_DELIMITERS = (",", ";", "\t")


def _split_text_row(row):
    """Some loggers export to Excel with each line as one cell of comma-separated text
    ("2020/06/09,11:00:00,0,1.4232,4.168"). Such a row is split into its values; any
    other row is returned unchanged."""
    filled = [v for v in row if v is not None and str(v).strip()]
    if len(filled) != 1 or not isinstance(filled[0], str):
        return row
    text = filled[0].strip()
    for delimiter in _TEXT_DELIMITERS:
        if delimiter in text:
            return tuple(v.strip() for v in text.split(delimiter))
    return row


def _is_blank(row) -> bool:
    return all(v is None or str(v).strip() == "" for v in row)


_DECIMAL_COMMA = re.compile(r"\s*[-+]?\d+,\d+\s*")


def _decimal_point(value: str) -> str:
    """ "64,8" -> "64.8". Anything else (text, dates, "1,2,3") is returned unchanged."""
    if "," in value and _DECIMAL_COMMA.fullmatch(value):
        return value.replace(",", ".")
    return value


# Fields GDAL's KML reader adds to every KML layer. They say how a map viewer draws
# the placemark (tessellate, extrude, visibility: -1 means "not set"), not anything about
# the data, so they are not keywords or statistics. The time fields (timestamp, begin,
# end) are still used for the time period.
KML_STANDARD_FIELDS = {
    "id", "name", "description", "snippet", "timestamp", "begin", "end",
    "altitudemode", "tessellate", "extrude", "visibility", "draworder", "icon",
}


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
    try:
        srs_clone.AutoIdentifyEPSG()
    except RuntimeError:
        # A custom projection with no EPSG code (e.g. NSIDC's polar stereographic with
        # its own central meridian): GDAL raises "Unsupported SRS" instead of returning.
        pass
    auth_name = srs_clone.GetAuthorityName(None)
    auth_code = srs_clone.GetAuthorityCode(None)
    if auth_name and auth_code:
        return f"{auth_name}:{auth_code}"
    # No code: the full WKT definition, like raster_extraction.extract_crs. A name alone
    # ("Stereographic_North_Pole") would not say which projection it is.
    return srs.ExportToWkt() or ""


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


class _NumericColumn:
    """Statistics for one numeric attribute column, computed while streaming.

    Large files are read twice instead of being held in memory (the same approach as
    the raster and point cloud extractors): pass 1 calls add() for min, max, mean and
    nodata; pass 2 calls add_to_histogram() once the value range is known.
    Memory use therefore stays the same whatever the number of rows."""

    _FLUSH_EVERY = 65_536   # histogram values are binned in batches, not one by one

    def __init__(self, name: str):
        self.name = name
        self.minimum = None
        self.maximum = None
        self.total = 0.0
        self.count = 0
        self.nodata_count = 0
        self.sentinel = None
        self._edges = None
        self._counts = None
        self._buffer: list[float] = []

    @staticmethod
    def _parse(val):
        """("valid", number), ("nodata", sentinel or None), or None for non-numeric text."""
        if val is None or (isinstance(val, str) and val.strip() == ""):
            return "nodata", None
        try:
            num = float(val)
        except (ValueError, TypeError):
            return None
        if math.isnan(num) or math.isinf(num):
            return "nodata", None
        if num in SENTINEL_NODATA:
            return "nodata", num
        return "valid", num

    def add(self, val) -> None:
        parsed = self._parse(val)
        if parsed is None:
            return
        kind, num = parsed
        if kind == "nodata":
            self.nodata_count += 1
            if num is not None:
                self.sentinel = num
            return
        if self.count == 0:
            self.minimum = self.maximum = num
        elif num < self.minimum:
            self.minimum = num
        elif num > self.maximum:
            self.maximum = num
        self.total += num
        self.count += 1

    def start_histogram(self) -> bool:
        """Sets up the bins after pass 1. False if the column had no valid values."""
        if not self.count:
            return False
        self._edges = histogram_edges(self.minimum, self.maximum)
        self._counts = np.zeros(len(self._edges) - 1, dtype=np.int64)
        return True

    def add_to_histogram(self, val) -> None:
        parsed = self._parse(val)
        if parsed is not None and parsed[0] == "valid":
            self._buffer.append(parsed[1])
            if len(self._buffer) >= self._FLUSH_EVERY:
                self._flush()

    def _flush(self) -> None:
        if self._buffer:
            counts, _ = np.histogram(np.asarray(self._buffer, dtype=np.float64), bins=self._edges)
            self._counts += counts
            self._buffer.clear()

    def result(self, band: int) -> dict:
        self._flush()
        return {
            "band": band,
            "field": self.name,
            "min": float(self.minimum),
            "max": float(self.maximum),
            "mean": self.total / self.count,
            "nodata": self.sentinel if self.sentinel is not None else float(self.nodata_count),
            "histogram": as_dict(self._edges, self._counts),
        }


def _numeric_statistics(columns: list[_NumericColumn], rows_again) -> list[dict]:
    """Second pass: histograms for the columns that had valid values.
    rows_again(names) must yield, for each row, a dict {column name: raw value}
    (only the named columns are needed).
    Band numbers follow the column order, as before (columns without values are skipped)."""
    active = [c for c in columns if c.start_histogram()]
    if active:
        for row in rows_again([c.name for c in active]):
            for col in active:
                col.add_to_histogram(row.get(col.name))
    return [col.result(band) for band, col in enumerate(columns, start=1) if col.count]


def _earliest_latest(current: tuple, dt: datetime) -> tuple:
    """Running (earliest, latest) timestamps, so they need not all be kept in memory."""
    earliest, latest = current
    return (dt if earliest is None or dt < earliest else earliest,
            dt if latest is None or dt > latest else latest)


def _resolve_gdal_vector_target(file_path: str) -> str:
    """Resolves direct vector paths or /vsizip/ paths for zipped Shapefiles."""
    path = Path(file_path)
    if path.suffix.lower() != ".zip":
        return str(path)

    with zipfile.ZipFile(path, "r") as zf:
        members = [m for m in zf.namelist() if not m.endswith("/") and "__MACOSX" not in m]

    lower_members = {m.lower() for m in members}
    for ext in (".shp", ".geojson", ".json", ".kml"):
        matches = [m for m in members if m.lower().endswith(ext)]
        if not matches:
            continue
        # One dataset per upload: only the first used to be read, without a word.
        if len(matches) > 1:
            names = ", ".join(Path(m).name for m in matches[:5])
            raise ValueError(
                f"The zip contains {len(matches)} {ext} datasets ({names}). "
                "Upload one dataset per zip file."
            )
        if ext == ".shp":
            # A shapefile is several files. Without .shx or .dbf GDAL fails with a
            # technical message ("Set SHAPE_RESTORE_SHX config option ..."), so say plainly
            # what is missing. A missing .prj is fine: the coordinate system is then a gap.
            stem = matches[0][:-4]
            missing = [part for part in (".shx", ".dbf") if (stem + part).lower() not in lower_members]
            if missing:
                raise ValueError(
                    f"The shapefile {Path(stem).name}.shp is missing its {' and '.join(missing)} "
                    "file. A shapefile needs the .shp, .shx and .dbf files (and .prj for the "
                    "coordinate system) zipped together."
                )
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
            kml_standard = dataset_format == "KML" and lower_name in KML_STANDARD_FIELDS
            if not kml_standard:
                all_field_names.append(fname)

            if ftype in (ogr.OFTDate, ogr.OFTDateTime) or lower_name in DATE_CANDIDATES:
                date_fields.append(fname)
            elif (
                ftype in (ogr.OFTInteger, ogr.OFTInteger64, ogr.OFTReal)
                and not kml_standard
                and not _is_id_column(fname)
                and lower_name not in LON_CANDIDATES
                and lower_name not in LAT_CANDIDATES
            ):
                numeric_fields.append(fname)

        # Streamed: features are read one at a time and only running totals are kept
        # (bbox, timestamp range, column statistics), so large files fit in memory.
        numeric_columns = [_NumericColumn(name) for name in numeric_fields]
        time_range = (None, None)
        bbox_acc = None   # [west, south, east, north]
        geomtype = _normalize_geom_type(layer.GetGeomType())

        def numeric_value(feature, fname):
            return feature.GetField(fname) if feature.IsFieldSetAndNotNull(fname) else None

        # Pass 1: geometry, dates and min/max/mean.
        layer.ResetReading()
        for feature in layer:
            geom = feature.GetGeometryRef()
            if geom is not None and not geom.IsEmpty():
                if not geomtype:
                    geomtype = _normalize_geom_type(geom.GetGeometryType())

                if transform is not None:
                    geom = geom.Clone()   # transform a copy, not the feature's own geometry
                    geom.Transform(transform)

                min_x, max_x, min_y, max_y = geom.GetEnvelope()
                # Only record bbox if coordinates are valid WGS84 degrees
                if src_srs is not None and -180.0 <= min_x <= 180.0 and -90.0 <= min_y <= 90.0:
                    if bbox_acc is None:
                        bbox_acc = [min_x, min_y, max_x, max_y]
                    else:
                        bbox_acc = [min(bbox_acc[0], min_x), min(bbox_acc[1], min_y),
                                    max(bbox_acc[2], max_x), max(bbox_acc[3], max_y)]

            for col in numeric_columns:
                col.add(numeric_value(feature, col.name))

            for dfname in date_fields:
                if feature.IsFieldSetAndNotNull(dfname):
                    dt = _parse_iso_datetime(feature.GetFieldAsString(dfname))
                    if dt:
                        time_range = _earliest_latest(time_range, dt)

        # Pass 2: histograms. Geometry is not needed, so GDAL is told to skip it.
        def rows_again(names):
            layer.SetIgnoredFields(["OGR_GEOMETRY"])
            layer.ResetReading()
            for feature in layer:
                yield {name: numeric_value(feature, name) for name in names}

        band_statistics = _numeric_statistics(numeric_columns, rows_again)
        bbox = bbox_acc or []
        filename_title, filename_temporal = _mine_filename_metadata(file_path)

        layer_name = layer.GetName() or ""
        generic_names = {"ogrgeojson", "layer0", "entities", "points"}
        title = (
            re.sub(r"[_-]+", " ", layer_name).strip()
            if layer_name and layer_name.lower() not in generic_names
            else filename_title
        )

        temporal_extent = {}
        earliest, latest = time_range
        if earliest is not None:
            temporal_extent = {
                "start": earliest.isoformat(),
                "end": latest.isoformat(),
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
            "band_statistics": band_statistics,
        }
    finally:
        ds = None


def _tabular_source(file_path: str):
    """(headers, rows, format). rows() returns a fresh iterator of {header: value} dicts,
    so the file can be read twice without holding every row in memory.
    rows(names) may return only the named columns (used by the second pass)."""
    ext = Path(file_path).suffix.lower()

    if ext in (".csv", ".txt"):
        with open(file_path, "r", encoding="utf-8-sig", errors="replace") as f:
            sample = f.read(4096)
            f.seek(0)
            try:
                dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
            except csv.Error:
                dialect = csv.excel
            top = list(itertools.islice(csv.reader(f, dialect=dialect), HEADER_SEARCH_ROWS))
        skip = _header_row_index(top)  # title or note lines above the column names
        headers = [h.strip() for h in (top[skip] if top else []) if h and h.strip()]
        # Finnish and other European Excel versions write "64,8" and separate columns with
        # ";". In such files a number with one comma can only be a decimal comma. Files
        # separated by "," are left as they are ("1,234" could be a thousands separator).
        decimal_commas = dialect.delimiter != ","

        def rows(names=None):
            # csv.reader + zip gives the same dicts as csv.DictReader (blank lines skipped,
            # missing cells absent, duplicate headers: last one wins), but faster.
            with open(file_path, "r", encoding="utf-8-sig", errors="replace") as f:
                reader = csv.reader(f, dialect=dialect)
                if decimal_commas:
                    reader = ([_decimal_point(v) for v in row] for row in reader)
                for _ in range(skip):
                    next(reader, None)
                # Header names are trimmed here too, so " lat " in the file matches the
                # trimmed "lat" in headers (otherwise the column's values were never found).
                raw = [h.strip() for h in (next(reader, None) or [])]
                if names is None:
                    for row in reader:
                        if row:
                            yield dict(zip(raw, row))
                    return
                position = {name: i for i, name in enumerate(raw)}
                wanted = [(name, position[name]) for name in names if name in position]
                for row in reader:
                    if row:
                        yield {name: row[i] for name, i in wanted if i < len(row)}

        return headers, rows, ("CSV" if ext == ".csv" else "TXT")

    if ext == ".xlsx":
        import openpyxl

        def open_sheet():
            wb = openpyxl.load_workbook(file_path, read_only=True, data_only=True)
            return wb, wb.active.iter_rows(values_only=True)

        wb, row_iter = open_sheet()
        try:
            top = [_split_text_row(r) for r in itertools.islice(row_iter, HEADER_SEARCH_ROWS)]
        finally:
            wb.close()
        skip = _header_row_index(top)  # title or note rows above the column names
        headers = [str(h).strip() if h is not None else "" for h in (top[skip] if top else ())]

        def rows(names=None):
            wb, row_iter = open_sheet()
            try:
                for row in itertools.islice(row_iter, skip + 1, None):
                    row = _split_text_row(row)
                    if not _is_blank(row):  # empty rows are skipped, as in CSV files
                        yield {headers[i]: row[i] for i in range(min(len(headers), len(row))) if headers[i]}
            finally:
                wb.close()

        return [h for h in headers if h], rows, "XLSX"

    if ext == ".xls":
        import xlrd
        # Old .xls files hold at most 65,536 rows, so xlrd loading the sheet is fine.
        wb = xlrd.open_workbook(file_path)
        ws = wb.sheet_by_index(0)
        if ws.nrows == 0:
            return [], lambda names=None: iter(()), "XLS"
        top = [_split_text_row(ws.row_values(r)) for r in range(min(HEADER_SEARCH_ROWS, ws.nrows))]
        skip = _header_row_index(top)  # title or note rows above the column names
        headers = [str(v).strip() for v in top[skip]]

        def rows(names=None):
            for r in range(skip + 1, ws.nrows):
                values = _split_text_row(ws.row_values(r))
                if not _is_blank(values):  # empty rows are skipped, as in CSV files
                    yield {headers[c]: values[c] for c in range(min(len(headers), len(values))) if headers[c]}

        return [h for h in headers if h], rows, "XLS"

    raise ValueError(f"Unsupported tabular format: {ext}")


def _has_rows(rows) -> bool:
    iterator = rows()
    try:
        return next(iterator, None) is not None
    finally:
        close = getattr(iterator, "close", None)
        if close:
            close()


def _extract_tabular_points(file_path: str) -> dict:
    headers, rows, dataset_format = _tabular_source(file_path)
    if not headers or not _has_rows(rows):
        raise ValueError("Tabular file is empty or missing headers.")

    lon_col = _coordinate_column(headers, LON_CANDIDATES)
    lat_col = _coordinate_column(headers, LAT_CANDIDATES)
    has_coordinates = bool(lon_col and lat_col)
    if not has_coordinates:
        # A table without coordinates (e.g. a data logger at a named station): the time
        # period and statistics are still read, and the CRS and bounding box are left as
        # gaps for the user to fill in on the form.
        lon_col = lat_col = None

    date_cols = [h for h in headers if h.lower() in DATE_CANDIDATES]
    # Separate "Date" and "Time" columns ("2020/06/09", "11:00:00") are read together.
    lower_names = {h.lower(): h for h in date_cols}
    date_time_pair = (
        (lower_names["date"], lower_names["time"])
        if "date" in lower_names and "time" in lower_names else None
    )
    numeric_columns = [
        _NumericColumn(h) for h in headers
        if h not in (lon_col, lat_col)
        and not _is_id_column(h)
        and h not in date_cols
    ]

    # Pass 1, streamed row by row: coordinate range, dates, min/max/mean.
    min_x = min_y = max_x = max_y = None
    time_range = (None, None)
    for row in rows():
        try:
            if not has_coordinates:
                raise KeyError
            x_val = float(row[lon_col])
            y_val = float(row[lat_col])
            if not (math.isnan(x_val) or math.isnan(y_val)):
                if min_x is None:
                    min_x = max_x = x_val
                    min_y = max_y = y_val
                else:
                    if x_val < min_x: min_x = x_val
                    elif x_val > max_x: max_x = x_val
                    if y_val < min_y: min_y = y_val
                    elif y_val > max_y: max_y = y_val
        except (ValueError, TypeError, KeyError):
            pass

        for col in numeric_columns:
            col.add(row.get(col.name))

        if date_time_pair:
            day, clock = (row.get(c) for c in date_time_pair)
            dt = _parse_iso_datetime(f"{day} {clock}") or _parse_iso_datetime(day)
            if dt:
                time_range = _earliest_latest(time_range, dt)
        else:
            for col in date_cols:
                dt = _parse_iso_datetime(row.get(col))
                if dt:
                    time_range = _earliest_latest(time_range, dt)

    if has_coordinates and min_x is None:
        raise ValueError("Coordinate columns contain no valid numeric coordinates.")
    if not has_coordinates and time_range[0] is None and not any(c.count for c in numeric_columns):
        raise ValueError(
            "No recognizable coordinate columns (lat/lon or x/y) and no numeric or date "
            "columns found in tabular dataset."
        )

    # Infer EPSG:4326 if values fall in valid geographic degree bounds; otherwise leave CRS as gap
    if not has_coordinates:
        crs_str = ""
        bbox = []
    elif -180.0 <= min_x <= 180.0 and -180.0 <= max_x <= 180.0 and -90.0 <= min_y <= 90.0 and -90.0 <= max_y <= 90.0:
        crs_str = "EPSG:4326"
        bbox = [min_x, min_y, max_x, max_y]
    else:
        crs_str = ""
        bbox = []

    # Pass 2: histograms.
    band_statistics = _numeric_statistics(numeric_columns, rows)

    filename_title, filename_temporal = _mine_filename_metadata(file_path)
    earliest, latest = time_range
    temporal_extent = (
        {"start": earliest.isoformat(), "end": latest.isoformat()}
        if earliest is not None
        else filename_temporal
    )

    return {
        "datatype": "vector",
        "geomtype": "point" if has_coordinates else "",
        "title": filename_title,
        "keywords": headers[:15],
        "crs": crs_str,
        "bbox": bbox,
        "format": dataset_format,
        "temporal_extent": temporal_extent,
        "band_statistics": band_statistics,
    }


def extract_vector_fields(file_path: str) -> dict:
    """Entry point returning inferred vector/tabular fields to merge into metadata_extraction."""
    ext = Path(file_path).suffix.lower()
    if ext in TABULAR_EXTENSIONS:
        return _extract_tabular_points(file_path)
    return _extract_gis_vector(file_path)
