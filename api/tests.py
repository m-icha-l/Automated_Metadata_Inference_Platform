from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.db import connection
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from rest_framework.test import APIClient

from api import services
from api.models import MetadataRecord, ProvenanceTag, QAQCConfirmation, RecordVersion

User = get_user_model()

VALID_RECORD = {
    "title": "Test lake survey",
    "abstract": "Depth measurements.",
    "contact_email": "a@example.com",
    "topic_category": "inlandWaters",
    "keywords": [{"keyword": "lakes", "thesaurus": "GEMET"}],
    "lineage": "Measured in 2025.",
    "crs": "EPSG:4326",
    "bounding_box_bbox": [24.0, 64.0, 26.0, 66.0],
    "temporal_extent": {
        "start": "2025-06-01T00:00:00Z",
        "end": "2025-06-30T00:00:00Z",
        "timezone": "Europe/Helsinki",
    },
    "statistics": {"min": 0.5, "max": 12.0, "mean": 4.2, "nodata": -9999},
}


class ApiTestBase(TestCase):
    """Replaces the engine, the identifier and the XML steps with fakes,
    so these tests cover the API gate and the storage only."""

    def setUp(self):
        self.user = User.objects.create_user("tester", password="pw")
        self.client = APIClient()
        self.client.force_authenticate(self.user)

        patches = {
            "to_xml": patch("api.services.to_xml", return_value="<xml/>"),
            "validate_xml": patch("api.services.validate_xml", return_value=[]),
            "assign_identifier": patch(
                "api.services.assign_identifier",
                return_value={"identifier": "diwa:test-1",
                              "access_url": "https://example.org/data/1"},
            ),
        }
        for name, p in patches.items():
            setattr(self, name, p.start())
            self.addCleanup(p.stop)

    def submit(self, record, **extra):
        extra.setdefault("qaqc_confirmed", True)  # the UI sends true after the QAQC popup
        return self.client.post(
            "/api/v1/submit/", {"record": record, **extra}, format="json"
        )

    def assertNothingStored(self):
        self.assertEqual(MetadataRecord.objects.count(), 0)
        self.assertEqual(RecordVersion.objects.count(), 0)
        self.assertEqual(ProvenanceTag.objects.count(), 0)
        self.assertEqual(QAQCConfirmation.objects.count(), 0)


class GapDetectionTests(TestCase):
    def test_empty_record_has_all_gaps(self):
        self.assertEqual(services.find_gaps({}), services.REQUIRED_FIELDS)

    def test_complete_record_has_no_gaps(self):
        self.assertEqual(services.find_gaps(VALID_RECORD), [])


class AuthTests(TestCase):
    def test_unauthenticated_requests_are_rejected(self):
        client = APIClient()
        for url in ("/api/v1/validate/", "/api/v1/submit/"):
            response = client.post(url, {"record": {}}, format="json")
            self.assertIn(response.status_code, (401, 403))
        self.assertIn(client.get("/api/v1/records/").status_code, (401, 403))


class InferTests(ApiTestBase):
    def test_inferred_fields_are_tagged_and_gaps_reported(self):
        draft = {"crs": "EPSG:4326", "bounding_box_bbox": [24.0, 64.0, 26.0, 66.0]}
        with patch("api.services.infer", return_value=draft):
            upload = SimpleUploadedFile("data.tif", b"not really a tiff")
            response = self.client.post("/api/v1/infer/", {"file": upload},
                                        format="multipart")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["draft_record"]["provenance"],
                         {"crs": "inferred", "bounding_box_bbox": "inferred"})
        self.assertIn("title", response.data["gap_report"]["missing_fields"])
        self.assertFalse(response.data["gap_report"]["is_complete"])

    def test_unsupported_file_type_rejected(self):
        upload = SimpleUploadedFile("notes.exe", b"x")
        response = self.client.post("/api/v1/infer/", {"file": upload},
                                    format="multipart")
        self.assertEqual(response.status_code, 400)


class ValidateTests(ApiTestBase):
    def test_incomplete_record_reports_gaps(self):
        response = self.client.post("/api/v1/validate/", {"record": {}}, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.data["is_valid"])
        self.assertIn("title", response.data["gap_report"]["missing_fields"])

    def test_complete_record_is_valid(self):
        response = self.client.post("/api/v1/validate/", {"record": VALID_RECORD},
                                    format="json")
        self.assertTrue(response.data["is_valid"])


class HistogramTests(ApiTestBase):
    """The value histogram for the QAQC screen must survive validation and storage."""

    HISTOGRAM = {"bin_edges": [0.0, 4.0, 8.0, 12.0], "counts": [5, 3, 1]}

    def record_with(self, histogram):
        return {**VALID_RECORD,
                "statistics": {**VALID_RECORD["statistics"], "histogram": histogram}}

    def test_histogram_is_stored_with_the_record(self):
        response = self.submit(self.record_with(self.HISTOGRAM), qaqc_confirmed=True)
        self.assertEqual(response.status_code, 201, response.data)
        stored = MetadataRecord.objects.get().content["statistics"]["histogram"]
        self.assertEqual(stored, self.HISTOGRAM)

    def test_empty_histogram_from_engine_is_dropped(self):
        """An all-nodata raster gives an empty histogram; the draft must stay submittable."""
        from api.engine_adapters import engine_to_record
        from api.serializers import MetadataContentSerializer
        raw = {"band_statistics": {"status": "inferred", "value": [{
            "band": 1, "min": None, "max": None, "mean": None, "nodata": -9999.0,
            "histogram": {"bin_edges": [], "counts": []},
        }]}}
        record = engine_to_record(raw)
        self.assertNotIn("histogram", record["statistics"])
        self.assertTrue(MetadataContentSerializer(data=record).is_valid())

    def test_mismatched_histogram_is_rejected(self):
        bad = {"bin_edges": [0.0, 4.0], "counts": [5, 3, 1]}  # needs one more edge than counts
        response = self.client.post("/api/v1/validate/", {"record": self.record_with(bad)},
                                    format="json")
        self.assertEqual(response.status_code, 400)


class SubmitGateTests(ApiTestBase):
    """Submission must not bypass gap detection or schema validation."""

    def test_incomplete_record_is_rejected_and_nothing_stored(self):
        record = {k: v for k, v in VALID_RECORD.items() if k != "title"}
        response = self.submit(record)
        self.assertEqual(response.status_code, 422)
        self.assertIn("title", response.data["gap_report"]["missing_fields"])
        self.assertNothingStored()
        self.assign_identifier.assert_not_called()

    def test_schema_errors_are_rejected_and_nothing_stored(self):
        self.validate_xml.return_value = ["element 'x' is not allowed"]
        response = self.submit(VALID_RECORD)
        self.assertEqual(response.status_code, 422)
        self.assertEqual(response.data["schema_errors"], ["element 'x' is not allowed"])
        self.assertNothingStored()
        self.assign_identifier.assert_not_called()

    def test_validate_and_submit_report_the_same_gaps(self):
        validate = self.client.post("/api/v1/validate/", {"record": {}}, format="json")
        submit = self.submit({})
        self.assertEqual(validate.data["gap_report"], submit.data["gap_report"])


class SubmitStorageTests(ApiTestBase):
    def test_valid_record_is_stored_with_version_provenance_and_confirmation(self):
        response = self.submit(VALID_RECORD, qaqc_confirmed=True)
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data["identifier"], "diwa:test-1")

        record = MetadataRecord.objects.get()
        self.assertEqual(record.identifier, "diwa:test-1")
        self.assertIsNotNone(record.footprint)
        self.assertEqual(record.created_by, self.user)

        version = RecordVersion.objects.get()
        self.assertEqual(version.version_number, 1)
        self.assertEqual(
            ProvenanceTag.objects.get(version=version, field_name="title").source,
            "user",
        )

        confirmation = QAQCConfirmation.objects.get()
        self.assertEqual(confirmation.confirmed_by, self.user)
        self.assertIsNotNone(confirmation.confirmed_at)

    def test_unconfirmed_submission_is_rejected_and_nothing_stored(self):
        for extra in ({"qaqc_confirmed": False}, {}):
            response = self.client.post("/api/v1/submit/", {"record": VALID_RECORD, **extra},
                                        format="json")
            self.assertEqual(response.status_code, 400)
            self.assertIn("qaqc_confirmed", response.data)
        self.assertNothingStored()

    def test_failed_write_leaves_no_partial_rows(self):
        with patch("api.storage.QAQCConfirmation.objects.create",
                   side_effect=RuntimeError("boom")):
            with self.assertRaises(RuntimeError):
                self.submit(VALID_RECORD, qaqc_confirmed=True)
        self.assertNothingStored()


class RetrievalTests(ApiTestBase):
    def test_list_and_detail(self):
        self.submit(VALID_RECORD)
        listing = self.client.get("/api/v1/records/")
        self.assertEqual(listing.status_code, 200)
        self.assertEqual(listing.data["count"], 1)

        record_id = MetadataRecord.objects.get().id
        detail = self.client.get(f"/api/v1/records/{record_id}/")
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail.data["record"]["title"], "Test lake survey")


class CatalogueTests(ApiTestBase):
    """Task 9: the catalogue_record view pygeoapi serves, and the public XML link."""

    def catalogue_rows(self):
        with connection.cursor() as cur:
            cur.execute("SELECT id, title, keywords, time_start, time_end, search_text, "
                        "ST_AsText(footprint) FROM catalogue_record")
            return cur.fetchall()

    def test_published_record_appears_in_catalogue(self):
        self.submit(VALID_RECORD)
        rows = self.catalogue_rows()
        self.assertEqual(len(rows), 1)
        record_id, title, keywords, start, end, search_text, footprint = rows[0]
        self.assertEqual(record_id, str(MetadataRecord.objects.get().id))
        self.assertEqual(title, "Test lake survey")
        self.assertEqual(keywords, ["lakes"])
        self.assertEqual((start.year, start.month, end.day), (2025, 6, 30))
        self.assertIn("lakes", search_text)
        self.assertIn("depth measurements", search_text)  # abstract, lower-cased
        self.assertTrue(footprint.startswith("POLYGON"))

    def test_unpublished_record_is_not_in_catalogue(self):
        self.submit(VALID_RECORD)
        MetadataRecord.objects.update(status="PENDING_REVIEW")
        self.assertEqual(self.catalogue_rows(), [])

    def test_xml_is_public_for_published_records(self):
        self.submit(VALID_RECORD)
        record_id = MetadataRecord.objects.get().id
        anonymous = APIClient()
        response = anonymous.get(f"/api/v1/records/{record_id}/xml/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/xml; charset=utf-8")
        self.assertEqual(response.content, b"<xml/>")  # to_xml is faked in ApiTestBase

        MetadataRecord.objects.update(status="PENDING_REVIEW")
        self.assertEqual(anonymous.get(f"/api/v1/records/{record_id}/xml/").status_code, 404)



class CorsTests(TestCase):
    """A browser UI on another address may call the API only from allowed origins."""

    def preflight(self, origin):
        # What a browser sends before a cross-origin POST with a JSON body.
        return self.client.options(
            "/api/v1/validate/",
            HTTP_ORIGIN=origin,
            HTTP_ACCESS_CONTROL_REQUEST_METHOD="POST",
            HTTP_ACCESS_CONTROL_REQUEST_HEADERS="content-type",
        )

    def test_dev_frontend_is_allowed(self):
        response = self.preflight("http://localhost:5173")
        self.assertEqual(response["Access-Control-Allow-Origin"], "http://localhost:5173")
        self.assertEqual(response["Access-Control-Allow-Credentials"], "true")
        self.assertIn("POST", response["Access-Control-Allow-Methods"])

    def test_unknown_site_is_not_allowed(self):
        response = self.preflight("https://evil.example.com")
        self.assertNotIn("Access-Control-Allow-Origin", response)
