"""
Checks the raster extractor on small synthetic GeoTIFFs and on the real raster samples.

Run inside Docker, as tests:    docker compose exec web python manage.py test api.metadata_engine.test_raster
or as a script (prints values): docker compose exec -e DJANGO_SETTINGS_MODULE=djangoapp.settings web python -m api.metadata_engine.test_raster
"""
import contextlib
import io
import tempfile
from pathlib import Path

import numpy as np
from django.test import SimpleTestCase
from osgeo import gdal, osr

from api.metadata_engine.inference import infer_metadata
from api.engine_adapters import engine_to_record


gdal.UseExceptions()

SAMPLE_DIR = Path(__file__).resolve().parents[2] / "samples"


# ---------------------------------------------------------
# Helper functions
# ---------------------------------------------------------

def create_raster(
    path: Path,
    values: np.ndarray,
    epsg: int = 4326,
    nodata=-9999,
):
    """Create a small synthetic GeoTIFF for testing."""

    height, width = values.shape

    driver = gdal.GetDriverByName("GTiff")
    dataset = driver.Create(
        str(path),
        width,
        height,
        1,
        gdal.GDT_Float32,
    )

    if dataset is None:
        raise RuntimeError("Could not create synthetic raster.")

    # Geographic coordinates:
    # left=-1, top=2, pixel width=0.1, pixel height=-0.1
    dataset.SetGeoTransform(
        (-1.0, 0.1, 0.0, 2.0, 0.0, -0.1)
    )

    if epsg is not None:
        spatial_ref = osr.SpatialReference()
        spatial_ref.ImportFromEPSG(epsg)

        if hasattr(spatial_ref, "SetAxisMappingStrategy"):
            spatial_ref.SetAxisMappingStrategy(
                osr.OAMS_TRADITIONAL_GIS_ORDER
            )

        dataset.SetProjection(spatial_ref.ExportToWkt())

    band = dataset.GetRasterBand(1)
    band.WriteArray(values)

    if nodata is not None:
        band.SetNoDataValue(nodata)

    band.FlushCache()
    dataset.FlushCache()
    dataset = None


def get_value(metadata, key):
    """Get the value from the common {value, status} structure."""
    return metadata[key]["value"]


# ---------------------------------------------------------
# Synthetic raster tests
# ---------------------------------------------------------

def check_statistics():
    """Test raster statistics, NoData handling and histogram."""

    values = np.array(
        [
            [1, 2, 3, 4],
            [5, 6, -9999, 8],
            [9, 10, 11, 12],
        ],
        dtype=np.float32,
    )

    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "statistics.tif"
        create_raster(path, values)

        raw = infer_metadata(str(path))

        stats = get_value(raw, "band_statistics")[0]

        assert stats["band"] == 1
        assert stats["min"] == 1.0
        assert stats["max"] == 12.0
        assert np.isclose(stats["mean"], 71 / 11)
        assert stats["nodata"] == -9999.0

        histogram = stats["histogram"]

        assert len(histogram["bin_edges"]) == 21
        assert len(histogram["counts"]) == 20
        assert sum(histogram["counts"]) == 11

        print("Statistics and NoData test passed.")


def check_crs_and_bbox():
    """Test CRS extraction and WGS84 bounding box."""

    values = np.array(
        [
            [1, 2, 3, 4],
            [5, 6, 7, 8],
            [9, 10, 11, 12],
        ],
        dtype=np.float32,
    )

    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "spatial.tif"

        create_raster(
            path,
            values,
            epsg=4326,
            nodata=None,
        )

        raw = infer_metadata(str(path))

        assert get_value(raw, "crs") == "EPSG:4326"

        bbox = get_value(raw, "bbox")

        assert len(bbox) == 4
        assert np.allclose(
            bbox,
            [-1.0, 1.7, -0.6, 2.0],
            atol=1e-6,
        )

        print("CRS and bounding box test passed.")


def check_missing_crs():
    """Test behaviour when a raster has no CRS."""

    values = np.array(
        [
            [1, 2],
            [3, 4],
        ],
        dtype=np.float32,
    )

    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "no_crs.tif"

        create_raster(
            path,
            values,
            epsg=None,
            nodata=None,
        )

        raw = infer_metadata(str(path))

        assert get_value(raw, "crs") == ""
        assert get_value(raw, "bbox") == []

        print("Missing CRS test passed.")


def check_nan_nodata():
    """Test that NaN NoData pixels are excluded from statistics."""

    values = np.array(
        [
            [1, 2],
            [np.nan, 4],
        ],
        dtype=np.float32,
    )

    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "nan_nodata.tif"

        create_raster(
            path,
            values,
            nodata=float("nan"),
        )

        raw = infer_metadata(str(path))
        stats = get_value(raw, "band_statistics")[0]

        assert stats["min"] == 1.0
        assert stats["max"] == 4.0
        assert np.isclose(stats["mean"], 7 / 3)
        assert np.isnan(stats["nodata"])
        assert sum(stats["histogram"]["counts"]) == 3

        print("NaN NoData test passed.")


def check_api_record():
    """Test integration with the common API record."""

    values = np.array(
        [
            [10, 20],
            [30, 40],
        ],
        dtype=np.float32,
    )

    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "api_test.tif"
        create_raster(path, values)

        raw = infer_metadata(str(path))
        record = engine_to_record(raw)

        assert record is not None
        assert record["crs"] == "EPSG:4326"
        assert record["bounding_box_bbox"]

        histogram = get_value(
            raw,
            "band_statistics",
        )[0]["histogram"]

        assert record["statistics"]["histogram"] == histogram

        print("API record integration test passed.")


# ---------------------------------------------------------
# Real sample raster tests
# ---------------------------------------------------------


def check_real_samples():
    """Test raster extraction using the five selected sample files.
    Returns (passed, failed) so the test runner can fail when a sample fails."""

    print("\nRUNNING REAL RASTER SAMPLE TESTS")
    print("=" * 60)

    sample_dir = SAMPLE_DIR   # not relative to the current directory

    sample_files = [
        "cymuds00ag.asc",
        "eu_pasture.tiff",
        "GeogToWGS84GeoKey5.tif",
        "LisbonElevation.tif",
        "netcdf_small_grid_sample.nc",
    ]

    passed = 0
    failed = 0

    for filename in sample_files:
        file_path = sample_dir / filename

        print(f"\nTesting: {filename}")
        print("-" * 50)

        try:
            if not file_path.exists():
                raise FileNotFoundError(
                    f"Sample file not found: {file_path}"
                )

            # Open the file with GDAL to inspect its raster structure.
            dataset = gdal.Open(str(file_path))

            if dataset is None:
                raise RuntimeError(
                    f"GDAL could not open {filename}"
                )

            print(f"GDAL driver: {dataset.GetDriver().ShortName}")
            print(f"Raster width: {dataset.RasterXSize}")
            print(f"Raster height: {dataset.RasterYSize}")
            print(f"Raster bands: {dataset.RasterCount}")

            dataset = None

            # Extract metadata using the project's inference engine.
            raw = infer_metadata(str(file_path))

            assert raw is not None
            assert isinstance(raw, dict)

            # Read extracted raster metadata.
            crs = get_value(raw, "crs")
            bbox = get_value(raw, "bbox")
            raster_format = get_value(raw, "format")
            band_statistics = get_value(raw, "band_statistics")

            print(f"CRS: {crs if crs else 'Not available'}")
            print(f"Bounding box: {bbox}")
            print(f"Format: {raster_format}")

            # All five selected files should have a detected format.
            assert raster_format

            # Validate CRS and bounding box when available.
            if crs:
                print("CRS extraction: passed")
            else:
                print("CRS extraction: skipped (no CRS available)")

            if bbox:
                assert len(bbox) == 4
                print("Bounding box extraction: passed")
            else:
                print("Bounding box extraction: skipped (no bounding box)")

            # Validate statistics.
            if filename == "netcdf_small_grid_sample.nc":
                # This sample contains only fill-value-looking values.
                # Do not require meaningful statistics from it.
                print(
                    "Statistics validation: skipped "
                    "(sample contains no meaningful raster measurements)"
                )
            else:
                assert band_statistics
                for band in band_statistics:
                    assert band["min"] is not None
                    assert band["max"] is not None
                    assert band["mean"] is not None
                    assert band["histogram"] is not None

                print("Band statistics validation: passed")

            # Validate conversion into the common API record.
            record = engine_to_record(raw)

            assert record is not None
            assert isinstance(record, dict)

            if crs:
                assert record.get("crs") == crs
            else:
                assert not record.get("crs")

            print("API record integration: passed")
            print("Metadata extraction: passed")

            passed += 1
            print("RESULT: PASSED")

        except Exception as error:
            failed += 1
            print(f"RESULT: FAILED")
            print(f"Reason: {error}")

    print("\n" + "=" * 60)
    print("REAL RASTER SAMPLE TEST SUMMARY")
    print("=" * 60)
    print(f"Passed: {passed}")
    print(f"Failed: {failed}")
    print(f"Total: {len(sample_files)}")

    if failed == 0:
        print("\nAll selected raster samples passed.")
    else:
        print("\nSome selected raster samples failed.")

    return passed, failed


# ---------------------------------------------------------
# The same checks for the test runner (manage.py test)
# ---------------------------------------------------------

class RasterTests(SimpleTestCase):
    """Runs each check above as a test. Their printed output is hidden unless a check fails."""

    def run_quietly(self, check):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            result = check()
        return result, output.getvalue()

    def test_statistics_nodata_and_histogram(self):
        """Positive: min/max/mean without the -9999 pixel, 21 edges / 20 counts, 11 values counted."""
        self.run_quietly(check_statistics)

    def test_crs_and_wgs84_bbox(self):
        """Positive: EPSG:4326 and the exact bbox."""
        self.run_quietly(check_crs_and_bbox)

    def test_raster_without_crs(self):
        """Negative: no CRS, so CRS and bbox are empty (they become gaps)."""
        self.run_quietly(check_missing_crs)

    def test_nan_nodata_is_left_out_of_statistics(self):
        """Negative (edge case): NaN nodata pixels are not counted."""
        self.run_quietly(check_nan_nodata)

    def test_engine_output_converts_to_api_record(self):
        """Positive: CRS, bbox and histogram survive into the API record."""
        self.run_quietly(check_api_record)

    def test_real_samples(self):
        """Positive: the five real raster samples (GeoTIFF, ASCII grid, NetCDF)."""
        (passed, failed), output = self.run_quietly(check_real_samples)
        self.assertEqual(failed, 0, output)
        self.assertEqual(passed, 5)



# ---------------------------------------------------------
# Run all tests
# ---------------------------------------------------------

if __name__ == "__main__":
    print("\nRUNNING SYNTHETIC RASTER TESTS")
    print("=" * 60)

    check_statistics()
    check_crs_and_bbox()
    check_missing_crs()
    check_nan_nodata()
    check_api_record()

    check_real_samples()

    print("\nRaster extraction checks completed.")
