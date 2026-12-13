"""
End-to-end test with the real engine, real XML generation and real XSD validation (no fakes).

For every file in samples/ it does what the upload UI does:
    POST /infer/  ->  fill ONLY the fields in the gap report  ->  POST /submit/
and then checks that the stored ISO 19139 XML is schema-valid and contains every field,
both the ones the engine inferred and the ones the "user" typed.

Run inside Docker:  docker compose exec web python manage.py test api.tests_end_to_end
"""
import tempfile
from pathlib import Path

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from rest_framework.test import APIClient

from api.engine_adapters import validate_xml
from api.metadata_engine import test_vector
from api.metadata_engine.inference import infer_metadata
from api.models import MetadataRecord, QAQCConfirmation

SAMPLES = Path(__file__).resolve().parent.parent / "samples"
EXTENSIONS = {".tif", ".tiff", ".asc", ".nc", ".hdf", ".hdf5", ".las", ".laz", ".csv", ".geojson",
              ".xls", ".xlsx", ".zip"}
# Larger files (e.g. the 177 MB NEON point cloud, which is not in git) are skipped
# to keep the test fast; the engine's own tests cover them.
MAX_SAMPLE_BYTES = 50 * 1024 * 1024

# What the "user" types into the form for fields the engine could not fill.
USER_VALUES = {
    "abstract": "End-to-end test record.",
    "contact_email": "e2e@example.com",
    "topic_category": "environment",
    "lineage": "Created by the end-to-end test from a sample file.",
    "keywords": [{"keyword": "end-to-end test"}],
    "crs": "EPSG:4326",
    "bounding_box_bbox": [24.0, 64.0, 26.0, 66.0],
    "temporal_extent.start": "2024-05-01T08:00:00Z",
    "temporal_extent.end": "2024-05-31T20:00:00Z",
    "temporal_extent.timezone": "Europe/Helsinki",
}


def sample_files():
    return sorted(p for p in SAMPLES.iterdir()
                  if p.suffix.lower() in EXTENSIONS and p.stat().st_size <= MAX_SAMPLE_BYTES)


def make_generated_files(folder: Path) -> list:
    """File types with no real sample in samples/, made here so each is still tested:
    HDF4 and HDF5 from the Lisbon GeoTIFF (a netCDF-4 file is HDF5 inside),
    and the KML / .json / .txt files from test_vector."""
    from osgeo import gdal
    gdal.UseExceptions()
    tif = str(SAMPLES / "LisbonElevation.tif")
    gdal.Translate(str(folder / "lisbon_elevation.hdf"), tif, format="HDF4Image")
    gdal.Translate(str(folder / "lisbon_elevation.hdf5"), tif, format="netCDF",
                   creationOptions=["FORMAT=NC4"])
    for name, text in (("sites.kml", test_vector.KML_TEXT),
                       ("sites.json", test_vector.GEOJSON_TEXT),
                       ("sites.txt", test_vector.TXT_TEXT)):
        (folder / name).write_text(text, encoding="utf-8")
    return [folder / name for name in ("lisbon_elevation.hdf", "lisbon_elevation.hdf5",
                                       "sites.kml", "sites.json", "sites.txt")]


def fill_gaps(draft: dict, gaps: list) -> dict:
    """Puts USER_VALUES into exactly the fields named in the gap report."""
    record = dict(draft)
    for path in gaps:
        if "." in path:
            parent, child = path.split(".", 1)
            record[parent] = {**(record.get(parent) or {}), child: USER_VALUES[path]}
        else:
            record[path] = USER_VALUES[path]
    return record


class EndToEndTests(TestCase):

    def setUp(self):
        user = get_user_model().objects.create_user("e2e", password="pw")
        self.client = APIClient()
        self.client.force_authenticate(user)

    def test_samples_folder_has_every_file_type(self):
        found = {p.suffix.lower() for p in sample_files()}
        for ext in (".tif", ".asc", ".nc", ".las", ".csv", ".geojson", ".xls", ".zip"):
            self.assertIn(ext, found, f"no {ext} sample in samples/")

    def test_every_sample_from_upload_to_valid_xml(self):
        for path in sample_files():
            with self.subTest(sample=path.name):
                self.run_pipeline(path)

    def test_generated_files_from_upload_to_valid_xml(self):
        """HDF4, HDF5, KML, GeoJSON as .json and .txt: the same steps as the samples."""
        with tempfile.TemporaryDirectory() as tmp:
            for path in make_generated_files(Path(tmp)):
                with self.subTest(file=path.name):
                    self.run_pipeline(path)

    def test_hdf_files_are_read_like_the_geotiff(self):
        # Same elevation values as LisbonElevation.tif. GDAL's HDF4 reader keeps the
        # coordinate system; its HDF5 reader doesn't, so the user enters it on the form.
        with tempfile.TemporaryDirectory() as tmp:
            hdf4, hdf5 = make_generated_files(Path(tmp))[:2]
            for path, file_format, crs in ((hdf4, "HDF4Image", "EPSG:4326"),
                                           (hdf5, "HDF5Image", None)):
                with self.subTest(file=path.name):
                    raw = infer_metadata(str(path))
                    self.assertEqual(raw["format"]["value"], file_format)
                    self.assertEqual(raw["crs"]["value"] or None, crs)
                    stats = raw["band_statistics"]["value"][0]
                    self.assertAlmostEqual(stats["min"], -6.8294, places=3)
                    self.assertAlmostEqual(stats["max"], 217.9408, places=3)

    def test_table_without_coordinates_from_upload_to_valid_xml(self):
        """The Pallas logger file has no coordinates: the location is a gap that the user
        fills in, and the record then passes the same steps as the samples."""
        path = SAMPLES / "SampleData" / "SampleData" / "Datastream_set" / "Pallas_PZ3_20200610.xlsx"
        upload = SimpleUploadedFile(path.name, path.read_bytes())
        response = self.client.post("/api/v1/infer/", {"file": upload}, format="multipart")
        self.assertEqual(response.status_code, 200, response.data)
        gaps = response.data["gap_report"]["missing_fields"]
        self.assertIn("crs", gaps)
        self.assertIn("bounding_box_bbox", gaps)
        self.run_pipeline(path)

    def run_pipeline(self, path: Path):
        # 1) infer: the real engine reads the uploaded file
        upload = SimpleUploadedFile(path.name, path.read_bytes())
        response = self.client.post("/api/v1/infer/", {"file": upload}, format="multipart")
        self.assertEqual(response.status_code, 200, response.data)
        draft = response.data["draft_record"]
        gaps = response.data["gap_report"]["missing_fields"]
        self.assertIn("statistics", draft, "min/max/mean/nodata should always be inferred")

        # 2) the user fills only the gaps, then confirms the QAQC screen and submits
        record = fill_gaps(draft, gaps)
        response = self.client.post("/api/v1/submit/",
                                    {"record": record, "qaqc_confirmed": True}, format="json")
        self.assertEqual(response.status_code, 201, response.data)

        # 3) the stored XML is schema-valid and contains every field
        stored = MetadataRecord.objects.get(id=response.data["record_id"])
        xml = stored.xml_content
        self.assertEqual(validate_xml(xml), [])
        self.assertTrue(QAQCConfirmation.objects.filter(record=stored).exists())

        content = stored.content
        expected = {
            "title": content["title"],
            "abstract": content["abstract"],
            "contact email": content["contact_email"],
            "topic category": f">{content['topic_category']}</gmd:MD_TopicCategoryCode>",
            "lineage": content["lineage"],
            "time period start": "<gml:beginPosition>",
            "time period end": "<gml:endPosition>",
            "bbox west": f"<gco:Decimal>{content['bounding_box_bbox'][0]}",
            "identifier": content["distribution"]["identifier"],
            "access URL": content["distribution"]["access_url"],
        }
        for kw in content["keywords"]:
            expected[f"keyword {kw['keyword']}"] = kw["keyword"]
        # Inferred by the engine for this file type: must survive into the XML too.
        if content.get("format"):
            expected["format"] = f">{content['format']}<"
        if content.get("data_type"):
            expected["data type"] = f'codeListValue="{content["data_type"]}"'
        if content.get("geometry_type"):
            expected["geometry type"] = f'codeListValue="{content["geometry_type"]}"'

        missing = [name for name, needle in expected.items() if needle not in xml]
        self.assertEqual(missing, [], f"fields missing from the XML of {path.name}")

    def test_unreadable_files_get_a_clear_error(self):
        """Photos, the Datastream zip and damaged files: /infer/ must say why, not crash."""
        datastream = SAMPLES / "SampleData" / "SampleData" / "Datastream_set"
        las = (SAMPLES / "utm15.las").read_bytes()
        cases = {
            "field_photo.jpg": b"\xff\xd8\xff\xe0" + b"0" * 100,
            # Point clouds used to crash with a 500 (laspy's own exception was not caught).
            "cut_off_header.las": las[:100],
            "not_a_point_cloud.laz": b"this is not a point cloud" * 10,
            # Damaged archives and spreadsheets used to crash with a 500 (BadZipFile /
            # XLRDError were not caught). A .xlsx file is a zip inside.
            "damaged.zip": b"PK not really a zip" * 10,
            "damaged.xlsx": b"PK not really a spreadsheet" * 10,
            "damaged.xls": b"not an old Excel file" * 10,
        }
        # The Datastream .xlsx is no longer here: tables without coordinates are accepted
        # with the location as a gap (test_table_without_coordinates_...).
        for path in sorted(datastream.glob("*.zip")):
            cases[path.name] = path.read_bytes()
        for name, data in cases.items():
            with self.subTest(file=name):
                upload = SimpleUploadedFile(name, data)
                response = self.client.post("/api/v1/infer/", {"file": upload}, format="multipart")
                self.assertEqual(response.status_code, 400)
                self.assertTrue(response.data.get("error"), "the error must explain the problem")
