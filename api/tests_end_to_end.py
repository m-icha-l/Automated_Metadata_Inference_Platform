"""
End-to-end test with the real engine, real XML generation and real XSD validation (no fakes).

For every file in samples/ it does what the upload UI does:
    POST /infer/  ->  fill ONLY the fields in the gap report  ->  POST /submit/
and then checks that the stored ISO 19139 XML is schema-valid and contains every field,
both the ones the engine inferred and the ones the "user" typed.

Run inside Docker:  docker compose exec web python manage.py test api.tests_end_to_end
"""
from pathlib import Path

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from rest_framework.test import APIClient

from api.engine_adapters import validate_xml
from api.models import MetadataRecord, QAQCConfirmation

SAMPLES = Path(__file__).resolve().parent.parent / "samples"
EXTENSIONS = {".tif", ".tiff", ".asc", ".nc", ".hdf", ".hdf5", ".las", ".laz", ".csv", ".geojson"}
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
        for ext in (".tif", ".asc", ".nc", ".las", ".csv", ".geojson"):
            self.assertIn(ext, found, f"no {ext} sample in samples/")

    def test_every_sample_from_upload_to_valid_xml(self):
        for path in sample_files():
            with self.subTest(sample=path.name):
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
        """Photos and Datastream files are not supported: /infer/ must say why, not crash."""
        datastream = SAMPLES / "SampleData" / "SampleData" / "Datastream_set"
        cases = {"field_photo.jpg": b"\xff\xd8\xff\xe0" + b"0" * 100}
        for path in sorted(datastream.glob("*.xlsx")) + sorted(datastream.glob("*.zip")):
            cases[path.name] = path.read_bytes()
        for name, data in cases.items():
            with self.subTest(file=name):
                upload = SimpleUploadedFile(name, data)
                response = self.client.post("/api/v1/infer/", {"file": upload}, format="multipart")
                self.assertEqual(response.status_code, 400)
                self.assertTrue(response.data.get("error"), "the error must explain the problem")
