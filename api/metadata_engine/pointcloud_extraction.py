"""
Point cloud (LAS / LAZ) metadata inference.

Most of the metadata comes from the LAS header, which is read without loading the points:
point count, x/y/z extent, LAS version, point format, creation date and CRS.
One streaming pass over the points (in chunks, so memory stays flat) adds the mean
elevation and the classification classes present, which become keywords.

Returns the same field names as vector_extraction.extract_vector_fields(), so
metadata_extraction.extract_metadata() can merge either one the same way.
"""
from pathlib import Path

import laspy
import numpy as np
from osgeo import osr

try:
    from .vector_extraction import _crs_code, _mine_filename_metadata, _wgs84_srs
    from .histogram import HISTOGRAM_BINS, as_dict, histogram_edges
except ImportError:
    from vector_extraction import _crs_code, _mine_filename_metadata, _wgs84_srs
    from histogram import HISTOGRAM_BINS, as_dict, histogram_edges

osr.UseExceptions()

POINTCLOUD_EXTENSIONS = {".las", ".laz"}

# Points read per chunk in the statistics pass (about 30-40 MB of memory per chunk).
CHUNK_SIZE = 1_000_000
# Above this many points, skip the statistics pass so a huge upload does not stall the
# request; min/max z still come from the header.
MAX_POINTS_FOR_STATS = 100_000_000

# ASPRS standard classes (LAS 1.4, R15). Classes that say nothing about the content
# (never classified, unclassified, noise, reserved) are left out of the keywords.
ASPRS_CLASSES = {
    2: "ground",
    3: "low vegetation",
    4: "medium vegetation",
    5: "high vegetation",
    6: "building",
    9: "water",
    10: "rail",
    11: "road surface",
    13: "wire guard",
    14: "wire conductor",
    15: "transmission tower",
    16: "wire structure connector",
    17: "bridge deck",
}

# GeoTIFF keys used by older LAS files (1.0 - 1.3) to store the CRS as EPSG codes.
GEOKEY_PROJECTED_CRS = 3072
GEOKEY_GEOGRAPHIC_CRS = 2048
GEOKEY_USER_DEFINED = 32767
# Record id of a WKT coordinate system record. The LAS standard files it under the user id
# "LASF_Projection"; libLAS and older PDAL wrote it under "liblas", which laspy reads as
# an unknown record.
WKT_RECORD_ID = 2112


def is_pointcloud(file_path: str) -> bool:
    return Path(file_path).suffix.lower() in POINTCLOUD_EXTENSIONS


def _srs_from_header(header) -> osr.SpatialReference | None:
    """The file's CRS from its WKT record (LAS 1.4) or GeoTIFF keys (older LAS).
    Returns None if the file has no usable CRS."""
    records = list(header.vlrs) + list(getattr(header, "evlrs", None) or [])

    for vlr in records:
        if isinstance(vlr, laspy.vlrs.known.WktCoordinateSystemVlr):
            wkt = vlr.string or ""
        elif getattr(vlr, "record_id", None) == WKT_RECORD_ID and getattr(vlr, "record_data", None):
            wkt = bytes(vlr.record_data).decode("utf-8", errors="ignore")  # e.g. user id "liblas"
        else:
            continue
        wkt = wkt.strip("\x00").strip()
        if wkt:
            srs = osr.SpatialReference()
            try:
                srs.ImportFromWkt(wkt)
                return srs
            except RuntimeError:
                pass

    for vlr in records:
        if isinstance(vlr, laspy.vlrs.known.GeoKeyDirectoryVlr):
            keys = {key.id: key.value_offset for key in vlr.geo_keys}
            for key_id in (GEOKEY_PROJECTED_CRS, GEOKEY_GEOGRAPHIC_CRS):
                code = keys.get(key_id)
                if code and code != GEOKEY_USER_DEFINED:
                    srs = osr.SpatialReference()
                    try:
                        srs.ImportFromEPSG(int(code))
                        return srs
                    except RuntimeError:
                        pass
    return None


def _wgs84_bbox(srs: osr.SpatialReference, mins, maxs) -> list:
    """Converts the header extent to [west, south, east, north] in WGS84 degrees.
    Samples points along each edge, because a projected rectangle is not a
    rectangle in lon/lat. Returns [] if the conversion fails or looks wrong."""
    src = srs.Clone()
    src.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)  # LAS x = easting/longitude
    try:
        transform = osr.CoordinateTransformation(src, _wgs84_srs())
    except RuntimeError:
        return []

    min_x, min_y, min_z = (float(v) for v in mins)
    max_x, max_y, max_z = (float(v) for v in maxs)
    z = (min_z + max_z) / 2
    steps = np.linspace(0.0, 1.0, 21)
    edge_points = (
        [(min_x + t * (max_x - min_x), min_y) for t in steps]
        + [(min_x + t * (max_x - min_x), max_y) for t in steps]
        + [(min_x, min_y + t * (max_y - min_y)) for t in steps]
        + [(max_x, min_y + t * (max_y - min_y)) for t in steps]
    )

    lons, lats = [], []
    for x, y in edge_points:
        try:
            lon, lat, _ = transform.TransformPoint(x, y, z)
        except RuntimeError:
            continue
        if np.isfinite(lon) and np.isfinite(lat) and -180 <= lon <= 180 and -90 <= lat <= 90:
            lons.append(lon)
            lats.append(lat)

    if not lons:
        return []
    return [min(lons), min(lats), max(lons), max(lats)]


def _point_statistics(reader, point_count: int, z_min: float, z_max: float
                      ) -> tuple[float | None, list[int], dict]:
    """Mean elevation, classification codes present and an elevation histogram,
    in one chunked pass. The bins come from the header's z range, so each chunk
    can add its counts without holding all points in memory."""
    if point_count == 0 or point_count > MAX_POINTS_FOR_STATS:
        return None, [], {}

    edges = histogram_edges(z_min, z_max, HISTOGRAM_BINS)
    counts = np.zeros(HISTOGRAM_BINS, dtype=np.int64)
    z_sum = 0.0
    classes = set()
    for chunk in reader.chunk_iterator(CHUNK_SIZE):
        z = np.asarray(chunk.z, dtype=np.float64)
        z_sum += float(z.sum())
        # Clip so points that fall a rounding error outside the header range still count.
        counts += np.histogram(np.clip(z, edges[0], edges[-1]), bins=edges)[0]
        classes.update(int(c) for c in np.unique(np.asarray(chunk.classification)))
    return z_sum / point_count, sorted(classes), as_dict(edges, counts)


def extract_pointcloud_fields(file_path: str) -> dict:
    """Entry point returning inferred point cloud fields to merge into metadata_extraction."""
    ext = Path(file_path).suffix.lower()

    # A broken file (empty, cut off, or not a LAS/LAZ file at all) fails while reading,
    # with laspy's own LaspyException or a low-level error from the point data.
    # They all become a ValueError, which the API turns into a 400 with this message
    # instead of a 500 crash.
    try:
        with laspy.open(file_path) as reader:
            header = reader.header
            point_count = int(header.point_count)
            version = f"{header.version.major}.{header.version.minor}"

            srs = _srs_from_header(header)
            crs_str = _crs_code(srs) if srs is not None else ""
            bbox = _wgs84_bbox(srs, header.mins, header.maxs) if srs is not None else []

            z_mean, classes, z_histogram = _point_statistics(
                reader, point_count, float(header.mins[2]), float(header.maxs[2]))
    except (laspy.errors.LaspyException, ValueError, RuntimeError, EOFError, OSError) as e:
        raise ValueError(
            f"{Path(file_path).name} could not be read as a LAS/LAZ point cloud. "
            f"The file may be damaged, incomplete or not a point cloud ({e})."
        ) from e

    class_names = [ASPRS_CLASSES[c] for c in classes if c in ASPRS_CLASSES]
    keywords = ["point cloud", "lidar"] + class_names

    filename_title, filename_temporal = _mine_filename_metadata(file_path)
    creation_date = header.creation_date.isoformat() if header.creation_date else ""

    return {
        # ISO 19115 has no "point cloud" representation type; points are vector data.
        "datatype": "vector",
        "geomtype": "point",
        "title": filename_title,
        "keywords": keywords,
        "crs": crs_str,
        "bbox": bbox,
        # A date in the file name wins; otherwise the LAS header's creation date
        # as a one-day period the user can correct on the QAQC screen.
        "temporal_extent": filename_temporal or (
            {"start": creation_date + "T00:00:00", "end": creation_date + "T23:59:59"}
            if creation_date else {}
        ),
        "identification_creation": creation_date,
        "format": "LAZ" if ext == ".laz" else "LAS",
        "format_version": version,
        # Same shape as raster band statistics, so the API maps it the same way.
        "band_statistics": [{
            "band": 1,
            "field": "Z",
            "min": float(header.mins[2]),
            "max": float(header.maxs[2]),
            "mean": z_mean,
            "nodata": None,
            "histogram": z_histogram,
        }],
        "point_count": point_count,
        "point_format": int(header.point_format.id),
    }
