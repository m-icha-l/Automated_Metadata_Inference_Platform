
from pathlib import Path

import numpy as np
from osgeo import gdal, osr


RASTER_EXTENSIONS = {
    ".tif", ".tiff", ".asc",
    ".hdf", ".hdf5", ".nc",
}


CHUNK_SIZE = 1024

HISTOGRAM_BINS = 20

gdal.UseExceptions()


def is_raster(file_path):
    """Check whether a file has a supported raster extension."""
    return Path(file_path).suffix.lower() in RASTER_EXTENSIONS


def extract_raster_fields(file_path):
    """Extract common metadata fields from a raster dataset."""
    file_path = Path(file_path)

    if not is_raster(file_path):
        raise ValueError(f"Unsupported raster format: {file_path.suffix}")

    dataset = gdal.Open(str(file_path), gdal.GA_ReadOnly)

    if dataset is None:
        raise RuntimeError(
            f"GDAL could not open raster dataset: {file_path}"
        )

    try:
        if dataset.RasterCount == 0:
            subdatasets = dataset.GetSubDatasets()
            if subdatasets:
                raise ValueError(
                    f"{file_path.name} contains multiple subdatasets. "
                    "A specific subdataset must be selected."
                )
            raise ValueError(
                f"{file_path.name} does not contain raster bands."
            )

        driver = dataset.GetDriver()

        fields = {
            "datatype": "raster",
            "geomtype": "",
            "title": file_path.stem,
            "crs": extract_crs(dataset),
            "bbox": extract_bbox(dataset),
            "format": driver.ShortName if driver else "",
            "format_version": "",
            "keywords": ["raster"],
            "band_statistics": extract_band_statistics(dataset),
        }

        return fields

    finally:
        dataset = None


def _source_ref(dataset):
    """The dataset's CRS, or None.

    Older NetCDF files (COARDS convention) have no projection definition, only
    lon/lat axes whose units are degrees_east / degrees_north. Those grids are in
    WGS84 degrees, so they are treated as EPSG:4326. Without such axes nothing is
    guessed."""
    projection = dataset.GetProjection()
    spatial_ref = osr.SpatialReference()

    if projection:
        try:
            if spatial_ref.ImportFromWkt(projection) != 0:
                return None
        except RuntimeError:
            return None
    else:
        metadata = dataset.GetMetadata() or {}
        lon_units = (metadata.get("lon#units") or metadata.get("longitude#units") or "").lower()
        lat_units = (metadata.get("lat#units") or metadata.get("latitude#units") or "").lower()
        if not (lon_units.startswith("degree") and lat_units.startswith("degree")):
            return None
        spatial_ref.ImportFromEPSG(4326)

    if hasattr(spatial_ref, "SetAxisMappingStrategy"):
        spatial_ref.SetAxisMappingStrategy(
            osr.OAMS_TRADITIONAL_GIS_ORDER
        )

    return spatial_ref


def extract_crs(dataset):
    """Return the dataset CRS as an authority code or WKT."""
    spatial_ref = _source_ref(dataset)

    if spatial_ref is None:
        return ""

    authority = spatial_ref.GetAuthorityCode(None)
    authority_name = spatial_ref.GetAuthorityName(None)

    if authority and authority_name:
        return f"{authority_name}:{authority}"

    return dataset.GetProjection() or spatial_ref.ExportToWkt()


def extract_bbox(dataset):
    """Return [west, south, east, north] in WGS84 coordinates."""
    source_ref = _source_ref(dataset)

    if source_ref is None:
        return []

    target_ref = osr.SpatialReference()
    if target_ref.ImportFromEPSG(4326) != 0:
        return []

    if hasattr(target_ref, "SetAxisMappingStrategy"):
        target_ref.SetAxisMappingStrategy(
            osr.OAMS_TRADITIONAL_GIS_ORDER
        )

    try:
        transform = osr.CoordinateTransformation(
            source_ref, target_ref
        )

        geotransform = dataset.GetGeoTransform()
        width = dataset.RasterXSize
        height = dataset.RasterYSize

        if width <= 0 or height <= 0:
            return []

        steps = 20
        pixel_positions = []

        for i in range(steps + 1):
            fraction = i / steps
            x = fraction * width
            y = fraction * height

            pixel_positions.extend([
                (x, 0),
                (x, height),
                (0, y),
                (width, y),
            ])

        coordinates = []

        for pixel_x, pixel_y in pixel_positions:
            x = (
                geotransform[0]
                + pixel_x * geotransform[1]
                + pixel_y * geotransform[2]
            )
            y = (
                geotransform[3]
                + pixel_x * geotransform[4]
                + pixel_y * geotransform[5]
            )

            lon, lat, _ = transform.TransformPoint(x, y)

            if np.isfinite(lon) and np.isfinite(lat):
                coordinates.append((lon, lat))

        if not coordinates:
            return []

        longitudes = [point[0] for point in coordinates]
        latitudes = [point[1] for point in coordinates]

        return [
            float(min(longitudes)),
            float(min(latitudes)),
            float(max(longitudes)),
            float(max(latitudes)),
        ]

    except Exception:
        return []


def _iter_band_chunks(band, width, height):
    """Yield raster chunks without reading the whole band at once."""
    for y_offset in range(0, height, CHUNK_SIZE):
        chunk_height = min(CHUNK_SIZE, height - y_offset)

        for x_offset in range(0, width, CHUNK_SIZE):
            chunk_width = min(CHUNK_SIZE, width - x_offset)

            array = band.ReadAsArray(
                x_offset,
                y_offset,
                chunk_width,
                chunk_height,
            )

            if array is None:
                raise RuntimeError(
                    "GDAL failed to read a raster chunk."
                )

            yield array


def _valid_values(array, nodata):
    """Return finite, non-NoData values from a raster chunk."""
    if np.iscomplexobj(array):
        return np.array([], dtype=np.float64)

    valid_mask = np.isfinite(array)

    if nodata is not None and not np.isnan(nodata):
        valid_mask &= array != nodata

    return array[valid_mask].astype(np.float64, copy=False)


def _scaled(values, band):
    """Stored values -> real values: value * scale + offset.

    NetCDF and HDF files often store values as integers with a scale_factor /
    add_offset (e.g. temperature x 100). NoData is removed before this, while the
    values are still in stored units, so it still matches."""
    scale = band.GetScale() or 1.0
    offset = band.GetOffset() or 0.0

    if scale == 1.0 and offset == 0.0:
        return values

    return values * scale + offset


def extract_band_statistics(dataset):
    """Calculate NoData-safe statistics and histograms in chunks."""
    bands = []

    width = dataset.RasterXSize
    height = dataset.RasterYSize

    for band_number in range(1, dataset.RasterCount + 1):
        band = dataset.GetRasterBand(band_number)
        nodata = band.GetNoDataValue()

        minimum = None
        maximum = None
        total = 0.0
        valid_count = 0

        # First pass: calculate min, max and mean.
        for array in _iter_band_chunks(band, width, height):
            values = _scaled(_valid_values(array, nodata), band)

            if values.size == 0:
                continue

            chunk_min = float(np.min(values))
            chunk_max = float(np.max(values))

            minimum = (
                chunk_min if minimum is None
                else min(minimum, chunk_min)
            )
            maximum = (
                chunk_max if maximum is None
                else max(maximum, chunk_max)
            )

            total += float(np.sum(values, dtype=np.float64))
            valid_count += int(values.size)

        mean = total / valid_count if valid_count else None

        # Second pass: calculate a consistent histogram using
        # the min and max found during the first pass.
        histogram = {
            "bin_edges": [],
            "counts": [],
        }

        if valid_count:
            if minimum == maximum:
                bin_edges = np.linspace(
                    minimum - 0.5,
                    maximum + 0.5,
                    HISTOGRAM_BINS + 1,
                )
            else:
                bin_edges = np.linspace(
                    minimum,
                    maximum,
                    HISTOGRAM_BINS + 1,
                )

            counts = np.zeros(HISTOGRAM_BINS, dtype=np.int64)

            for array in _iter_band_chunks(band, width, height):
                values = _scaled(_valid_values(array, nodata), band)

                if values.size:
                    chunk_counts, _ = np.histogram(
                        values,
                        bins=bin_edges,
                    )
                    counts += chunk_counts

            histogram = {
                "bin_edges": bin_edges.tolist(),
                "counts": counts.tolist(),
            }

        bands.append({
            "band": band_number,
            "min": minimum,
            "max": maximum,
            "mean": float(mean) if mean is not None else None,
            "nodata": float(nodata) if nodata is not None else None,
            "histogram": histogram,
        })

    return bands