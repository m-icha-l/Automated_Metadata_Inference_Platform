"""
Checks the point cloud extractor on small synthetic LAS/LAZ files, so no sample data is needed.

Run inside Docker, as tests:   docker compose exec web python manage.py test api.metadata_engine.test_pointcloud
or as a script (prints values): docker compose exec web python -m api.metadata_engine.test_pointcloud
"""
import tempfile
from pathlib import Path
from types import SimpleNamespace

import laspy
import numpy as np
from django.test import SimpleTestCase
from osgeo import osr

from api.metadata_engine.inference import infer_metadata
from api.metadata_engine.pointcloud_extraction import (
    GEOKEY_PROJECTED_CRS, GEOKEY_USER_DEFINED, _srs_from_header,
    extract_pointcloud_fields, is_pointcloud,
)
from api.engine_adapters import engine_to_record

SAMPLE = Path(__file__).resolve().parents[2] / "samples" / "utm15.las"

# A small area near Oulu, in ETRS-TM35FIN (EPSG:3067), the Finnish national grid.
EASTING, NORTHING = 427_000.0, 7_210_000.0


def make_cloud(path: Path, with_crs: bool = True) -> None:
    header = laspy.LasHeader(point_format=6, version="1.4")
    header.offsets = [EASTING, NORTHING, 0.0]
    header.scales = [0.01, 0.01, 0.01]
    if with_crs:
        srs = osr.SpatialReference()
        srs.ImportFromEPSG(3067)
        header.vlrs.append(laspy.vlrs.known.WktCoordinateSystemVlr(srs.ExportToWkt()))
        header.global_encoding.wkt = True

    rng = np.random.default_rng(0)
    n = 5000
    las = laspy.LasData(header)
    las.x = EASTING + rng.uniform(0, 1000, n)
    las.y = NORTHING + rng.uniform(0, 1000, n)
    las.z = rng.uniform(10, 60, n)
    las.classification = rng.choice([1, 2, 5, 6], n)
    las.write(str(path))


def check(path: Path, with_crs: bool, verbose: bool = True) -> None:
    raw = infer_metadata(str(path))
    value = lambda key: raw[key]["value"]
    record = engine_to_record(raw)

    if verbose:
        print(f"--- {path.name}")
        for key in ("crs", "bbox", "format", "format_version", "keywords", "band_statistics"):
            print(f"{key:16} {value(key)}")
        print(f"{'API record':16} {record}")

    assert value("format") == ("LAZ" if path.suffix == ".laz" else "LAS")
    assert value("format_version") == "1.4"
    assert "ground" in value("keywords") and "building" in value("keywords")
    stats = value("band_statistics")[0]
    assert 10 <= stats["min"] < stats["mean"] < stats["max"] <= 60
    hist = stats["histogram"]
    assert len(hist["bin_edges"]) == len(hist["counts"]) + 1 == 21
    assert sum(hist["counts"]) == 5000, "every point must land in a bin"
    assert record["statistics"]["histogram"] == hist
    if with_crs:
        assert value("crs") == "EPSG:3067", value("crs")
        west, south, east, north = value("bbox")
        assert 25 < west < east < 26 and 64.9 < south < north < 65.1, value("bbox")
        assert record["bounding_box_bbox"] and record["crs"] == "EPSG:3067"
    else:
        assert value("crs") == "" and value("bbox") == []
        assert "bounding_box_bbox" not in record


class PointCloudTests(SimpleTestCase):

    def run_check(self, name, with_crs=True):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / name
            make_cloud(path, with_crs)
            check(path, with_crs, verbose=False)

    def test_las_with_wkt_crs(self):
        """Positive: LAS 1.4 with a WKT CRS: format, CRS, WGS84 bbox, classes, statistics, histogram."""
        self.run_check("cloud.las")

    def test_laz_compressed(self):
        """Positive: the same cloud compressed as LAZ."""
        self.run_check("cloud.laz")

    def test_las_without_crs(self):
        """Negative: no CRS, so CRS and bbox become gaps."""
        self.run_check("no_crs.las", with_crs=False)

    def test_real_sample_with_geotiff_keys(self):
        """Positive: LAS 1.2 stores the CRS as GeoTIFF keys (the pre-1.4 way)."""
        fields = extract_pointcloud_fields(str(SAMPLE))
        self.assertEqual(fields["crs"], "EPSG:26915")
        self.assertEqual(fields["format_version"], "1.2")
        west, south, east, north = fields["bbox"]
        self.assertAlmostEqual(west, -93.3516, places=3)
        self.assertAlmostEqual(south, 41.5771, places=3)

    def test_user_defined_geotiff_key_means_no_crs(self):
        """Negative: key value 32767 means 'user-defined', which is not an EPSG code."""
        vlr = laspy.vlrs.known.GeoKeyDirectoryVlr()
        vlr.geo_keys = [SimpleNamespace(id=GEOKEY_PROJECTED_CRS, value_offset=GEOKEY_USER_DEFINED)]
        self.assertIsNone(_srs_from_header(SimpleNamespace(vlrs=[vlr], evlrs=[])))

    def test_broken_wkt_means_no_crs(self):
        """Exception: an unreadable WKT record is skipped, not a crash."""
        vlr = laspy.vlrs.known.WktCoordinateSystemVlr("this is not WKT")
        self.assertIsNone(_srs_from_header(SimpleNamespace(vlrs=[vlr], evlrs=[])))

    def test_file_with_no_points(self):
        """Negative (edge case): header only; no mean and no histogram, and the
        empty histogram is left out of the record so it can still be submitted."""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "empty_cloud.las"
            laspy.LasData(laspy.LasHeader(point_format=6, version="1.4")).write(str(path))
            fields = extract_pointcloud_fields(str(path))
            self.assertEqual(fields["point_count"], 0)
            stats = fields["band_statistics"][0]
            self.assertIsNone(stats["mean"])
            self.assertEqual(stats["histogram"], {})
            self.assertNotIn("histogram", engine_to_record(infer_metadata(str(path)))["statistics"])

    def test_extension_check_ignores_case(self):
        """Positive and negative."""
        for name in ("a.las", "a.LAS", "a.Laz"):
            self.assertTrue(is_pointcloud(name), name)
        for name in ("a.tif", "a.las.txt", "las"):
            self.assertFalse(is_pointcloud(name), name)

    def test_damaged_file_gives_a_clear_error(self):
        """Exception: laspy's own error becomes a ValueError with a clear message
        (the API returns 400 instead of 500)."""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "damaged.las"
            path.write_bytes(SAMPLE.read_bytes()[:100])
            with self.assertRaises(ValueError) as caught:
                extract_pointcloud_fields(str(path))
            self.assertIn("could not be read as a LAS/LAZ point cloud", str(caught.exception))

    def test_wkt_record_written_by_liblas_is_read(self):
        """Positive (regression): libLAS / older PDAL store the WKT under the user id
        "liblas", which laspy doesn't recognise. The CRS used to be reported missing."""
        srs = osr.SpatialReference()
        srs.ImportFromEPSG(3067)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "liblas_wkt.laz"
            header = laspy.LasHeader(point_format=3, version="1.2")
            header.offsets = [EASTING, NORTHING, 0.0]
            header.scales = [0.01, 0.01, 0.01]
            header.vlrs.append(laspy.VLR(user_id="liblas", record_id=2112,
                                         description="OGR variant of OpenGIS WKT SRS",
                                         record_data=srs.ExportToWkt().encode() + b"\x00"))
            las = laspy.LasData(header)
            las.x = np.array([EASTING, EASTING + 1000])
            las.y = np.array([NORTHING, NORTHING + 1000])
            las.z = np.array([10.0, 20.0])
            las.write(str(path))

            fields = extract_pointcloud_fields(str(path))
        self.assertEqual(fields["crs"], "EPSG:3067")
        west, south, east, north = fields["bbox"]
        self.assertTrue(25 < west < east < 26 and 64 < south < north < 66, fields["bbox"])

    def test_real_autzen_sample(self):
        """Positive: Autzen Stadium (Oregon), LAS 1.2 LAZ, 10.6 million points. Its CRS is a
        custom Oregon Lambert projection (no EPSG code) stored in a "liblas" WKT record.
        56 MB, so not in git: skipped when the file isn't there."""
        path = SAMPLE.parent / "autzen.laz"
        if not path.exists():
            self.skipTest("samples/autzen.laz not present (too large for git)")
        fields = extract_pointcloud_fields(str(path))
        self.assertTrue(fields["crs"].startswith('PROJCS["NAD_1983_HARN_Lambert_Conformal_Conic"'))
        west, south, east, north = fields["bbox"]
        self.assertAlmostEqual(west, -123.0756, places=3)
        self.assertAlmostEqual(north, 44.0628, places=3)
        self.assertEqual(fields["point_count"], 10_653_336)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        for name, with_crs in (("cloud.las", True), ("cloud.laz", True), ("no_crs.las", False)):
            path = Path(tmp) / name
            make_cloud(path, with_crs)
            check(path, with_crs)

    # Real sample: LAS 1.2 with the CRS stored as GeoTIFF keys (the pre-1.4 way).
    sample = SAMPLE
    if sample.exists():
        raw = infer_metadata(str(sample))
        print(f"--- {sample.name}: crs={raw['crs']['value']} bbox={raw['bbox']['value']}")
        assert raw["crs"]["value"] == "EPSG:26915"
        west, south, east, north = raw["bbox"]["value"]
        assert -94 < west <= east < -93 and 41 < south <= north < 42  # Iowa, USA
        assert raw["format_version"]["value"] == "1.2"
    print("\nAll point cloud checks passed.")
