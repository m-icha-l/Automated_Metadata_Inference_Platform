from datetime import datetime
import numpy as np
from osgeo import gdal

try:
    from .vector_extraction import extract_vector_fields, is_vector_or_tabular
    from .pointcloud_extraction import extract_pointcloud_fields, is_pointcloud
    from .histogram import compute_histogram
    from .raster_extraction import extract_raster_fields, is_raster
except ImportError:
    from vector_extraction import extract_vector_fields, is_vector_or_tabular
    from pointcloud_extraction import extract_pointcloud_fields, is_pointcloud
    from histogram import compute_histogram
    from raster_extraction import extract_raster_fields, is_raster

gdal.UseExceptions()


def extract_metadata(file_path):
    metadata_creation = datetime.today().date().isoformat()

    vector_fields = {}
    band_statistics = []

    if is_pointcloud(file_path):
        # Same field names as the vector extractor, so it is merged the same way.
        vector_fields = extract_pointcloud_fields(file_path)
        band_statistics = vector_fields.get("band_statistics", [])
    elif is_vector_or_tabular(file_path):
        vector_fields = extract_vector_fields(file_path)
        band_statistics = vector_fields.get("band_statistics", [])
    elif is_raster(file_path):
        vector_fields = extract_raster_fields(file_path)
        band_statistics = vector_fields.get("band_statistics", [])
    else:
        raise ValueError(f"Unsupported file format: {file_path}")

    extracted = {
        # Metadata
        "identifier": "",
        "language": "",
        "charset": "",
        "hierarchylevel": "",
        "metadata_creation": metadata_creation,

        # Spatial
        "datatype": vector_fields.get("datatype", ""),
        "geomtype": vector_fields.get("geomtype", ""),

        # Identification
        "title": vector_fields.get("title", ""),
        "abstract": "",
        "identification_language": "",
        "rights": "",
        "url": "",
        "status": "",
        "identification_creation": vector_fields.get("identification_creation", ""),
        "keywords": vector_fields.get("keywords", []),
        "crs": vector_fields.get("crs", ""),
        "bbox": vector_fields.get("bbox", []),
        "temporal_extent": vector_fields.get("temporal_extent", {}),

        # Author contact info
        "author_organization": "",
        "author_individualname": "",
        "author_email": "",
        "author_role": "",

        # Point of contact
        "contact_organization": "",
        "contact_individualname": "",
        "contact_email": "",
        "contact_role": "",

        # Distribution
        "format": vector_fields.get("format", ""),
        "format_version": vector_fields.get("format_version", ""),
        "distribution_url": "",
        "distribution_type": "",
        "distribution_name": "",
        "distribution_description": "",
        "distribution_function": "",

        # Raster band / vector numeric attribute statistics
        "band_statistics": band_statistics,
    }
    return detect_gaps(extracted)


def extract_band_statistics(dataset):
    bands = []

    for band_number in range(1, dataset.RasterCount + 1):
        band = dataset.GetRasterBand(band_number)
        nodata = band.GetNoDataValue()

        # Leave nodata and NaN pixels out, or e.g. -9999 becomes the minimum.
        array = band.ReadAsArray().astype(np.float64)
        valid = array[np.isfinite(array)]
        if nodata is not None:
            valid = valid[valid != nodata]

        bands.append({
            "band": band_number,
            "min": float(np.min(valid)) if valid.size else None,
            "max": float(np.max(valid)) if valid.size else None,
            "mean": float(np.mean(valid)) if valid.size else None,
            "nodata": nodata,
            "histogram": compute_histogram(valid),
        })

    return bands


def detect_gaps(extracted):
    result = {}

    for key, value in extracted.items():
        if value is None or value == "" or value == [] or value == {}:
            status = "missing"
        else:
            status = "inferred"

        result[key] = {
            "value": value,
            "status": status,
        }

    return result