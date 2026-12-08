"""
Unit tests for single functions: the engine adapter, histograms, identifiers, storage,
serializers, gap detection and the upload/submit views' edge cases.

Positive, negative and exception cases are marked in each test's docstring. See
docks/testing_doc.md for the full test list.

Run inside Docker:  docker compose exec web python manage.py test api.tests_units
"""
import os
from datetime import date
from unittest.mock import patch

import numpy as np
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, TestCase, override_settings
from rest_framework.test import APIClient

from api import engine_adapters, services
from api import tests as api_tests          # module import: its test classes are not re-run here
from api.engine_adapters import (
    _add_optional_sections, _record_to_engine, _value, _with_timezone,
    engine_to_record, to_xml, validate_xml,
)
from api.identifiers import assign_identifier
from api.metadata_engine.histogram import as_dict, compute_histogram, histogram_edges
from api.models import MetadataRecord, ProvenanceTag
from api.serializers import MetadataContentSerializer
from api.storage import _footprint

VALID_RECORD = api_tests.VALID_RECORD


def inferred(value):
    return {"value": value, "status": "inferred"}


# ---------------------------------------------------------------- engine adapter

class ValueHelperTests(SimpleTestCase):

    def test_inferred_field_returns_its_value(self):
        """Positive."""
        self.assertEqual(_value({"crs": inferred("EPSG:3067")}, "crs"), "EPSG:3067")

    def test_missing_or_empty_fields_return_none(self):
        """Negative: missing status, empty values, absent key and wrong shape all give None."""
        raw = {
            "a": {"value": "x", "status": "missing"},
            "b": inferred(""), "c": inferred([]), "d": inferred({}), "e": inferred(None),
            "f": "not a dict",
        }
        for key in ("a", "b", "c", "d", "e", "f", "absent"):
            with self.subTest(key=key):
                self.assertIsNone(_value(raw, key))


class EngineToRecordTests(SimpleTestCase):

    def test_data_types_map_to_iso_codes(self):
        """Positive: the engine's 'raster' is ISO 'grid'; 'vector' stays 'vector'."""
        for engine_value, iso in (("raster", "grid"), ("RASTER", "grid"), ("vector", "vector")):
            with self.subTest(engine_value=engine_value):
                record = engine_to_record({"datatype": inferred(engine_value)})
                self.assertEqual(record["data_type"], iso)

    def test_unknown_data_type_is_left_out(self):
        """Negative: a value with no ISO code becomes a gap, not an invalid field."""
        self.assertNotIn("data_type", engine_to_record({"datatype": inferred("hologram")}))

    def test_time_period_needs_both_start_and_end(self):
        """Negative: a period with only a start is dropped."""
        record = engine_to_record({"temporal_extent": inferred({"start": "2025-01-01T00:00:00"})})
        self.assertNotIn("temporal_extent", record)

    def test_bbox_with_wrong_number_of_values_is_left_out(self):
        """Negative."""
        self.assertNotIn("bounding_box_bbox", engine_to_record({"bbox": inferred([1, 2, 3])}))

    def test_missing_statistics_stay_none(self):
        """Positive: None values are kept as None, not turned into 0."""
        raw = {"band_statistics": inferred([{"min": 1, "max": 5, "mean": None, "nodata": None}])}
        self.assertEqual(engine_to_record(raw)["statistics"],
                         {"min": 1.0, "max": 5.0, "mean": None, "nodata": None})


class InferErrorTests(SimpleTestCase):

    def test_engine_errors_become_unreadable_file(self):
        """Exception: ValueError (unsupported/damaged) and RuntimeError (GDAL) become
        UnreadableFile, which the view turns into a 400 with the message."""
        for error in (ValueError("unsupported format"), RuntimeError("GDAL could not open")):
            with self.subTest(error=type(error).__name__):
                with patch("api.metadata_engine.inference.infer_metadata", side_effect=error):
                    with self.assertRaises(services.UnreadableFile) as caught:
                        engine_adapters.infer("/tmp/x.tif", ".tif")
                self.assertEqual(str(caught.exception), str(error))


class TimezoneTests(SimpleTestCase):

    def test_time_without_offset_gets_the_zones_offset(self):
        """Positive: Helsinki is +02:00 in winter and +03:00 in summer."""
        self.assertEqual(_with_timezone("2025-01-15T12:00:00", "Europe/Helsinki"),
                         "2025-01-15T12:00:00+02:00")
        self.assertEqual(_with_timezone("2025-06-15T12:00:00", "Europe/Helsinki"),
                         "2025-06-15T12:00:00+03:00")

    def test_utc_time_is_converted_to_the_zone(self):
        """Positive: 'Z' is UTC; the moment stays the same, shown in local time."""
        self.assertEqual(_with_timezone("2025-06-01T00:00:00Z", "Europe/Helsinki"),
                         "2025-06-01T03:00:00+03:00")

    def test_no_zone_keeps_the_value(self):
        """Positive."""
        self.assertEqual(_with_timezone("2025-06-01T12:00:00", ""), "2025-06-01T12:00:00")

    def test_invalid_zone_names_keep_the_value_without_crashing(self):
        """Exception: unknown names and path-like strings are typed by users;
        they must not crash XML generation."""
        for zone in ("Mars/Base", "../../etc/passwd", "/absolute"):
            with self.subTest(zone=zone):
                self.assertEqual(_with_timezone("2025-06-01T12:00:00", zone),
                                 "2025-06-01T12:00:00")

    def test_zone_name_with_spaces_is_trimmed(self):
        """Positive: 'Europe/Helsinki ' from a form field still works."""
        self.assertEqual(_with_timezone("2025-06-15T12:00:00", " Europe/Helsinki "),
                         "2025-06-15T12:00:00+03:00")


DEFAULTS = {"contact_organization": "DIWA", "rights": "CC-BY 4.0", "language": "fi",
            "contact_role": "pointOfContact", "author_role": "author"}


@override_settings(METADATA_DEFAULTS=DEFAULTS)
class RecordToEngineTests(SimpleTestCase):

    def flat(self, record):
        return {key: item["value"] for key, item in _record_to_engine(record).items()}

    def test_blank_fields_are_filled_from_defaults(self):
        """Positive: organisation, license and language come from .env when blank."""
        flat = self.flat({"title": "t"})
        self.assertEqual(flat["contact_organization"], "DIWA")
        self.assertEqual(flat["rights"], "CC-BY 4.0")
        self.assertEqual(flat["language"], "fi")

    def test_user_value_beats_the_default(self):
        """Positive."""
        flat = self.flat({"rights": "CC0", "contact_organization": "University of Oulu"})
        self.assertEqual(flat["rights"], "CC0")
        self.assertEqual(flat["contact_organization"], "University of Oulu")

    def test_dataset_date_falls_back_to_the_period_start_in_the_users_zone(self):
        """Positive: 22:30 UTC on 1 June is already 2 June in Helsinki."""
        record = {"temporal_extent": {"start": "2025-06-01T22:30:00Z",
                                      "end": "2025-06-30T00:00:00Z",
                                      "timezone": "Europe/Helsinki"}}
        self.assertEqual(self.flat(record)["identification_creation"], "2025-06-02")

    def test_dataset_date_falls_back_to_today(self):
        """Positive: no date and no time period."""
        self.assertEqual(self.flat({})["identification_creation"], date.today().isoformat())

    def test_extent_crs_is_always_wgs84(self):
        """Positive: the bbox is in WGS84 even when the dataset's own CRS is not."""
        self.assertEqual(self.flat({"crs": "EPSG:3067"})["crs"], 4326)


class OptionalSectionTests(SimpleTestCase):

    def engine_input(self, **values):
        return {key: {"value": value} for key, value in values.items()}

    def test_sections_are_added_when_filled(self):
        """Positive: topic category, time period and lineage."""
        mcf = {"identification": {}}
        _add_optional_sections(mcf, self.engine_input(
            topic_category="inlandWaters", temporal_begin="2025-06-01T00:00:00+03:00",
            temporal_end="2025-06-30T00:00:00+03:00", lineage="Measured by boat."))
        self.assertEqual(mcf["identification"]["topiccategory"], ["inlandWaters"])
        self.assertEqual(mcf["identification"]["extents"]["temporal"][0]["begin"],
                         "2025-06-01T00:00:00+03:00")
        self.assertEqual(mcf["dataquality"]["lineage"]["statement"], "Measured by boat.")

    def test_nothing_is_added_when_empty(self):
        """Negative: empty sections would make the XML invalid."""
        mcf = {"identification": {}}
        _add_optional_sections(mcf, self.engine_input(topic_category="", lineage="",
                                                      temporal_begin="2025-06-01T00:00:00"))
        self.assertEqual(mcf, {"identification": {}})


class XmlTests(SimpleTestCase):
    """The real XML generation and XSD validation (no fakes)."""

    RECORD = {**VALID_RECORD, "distribution": {"identifier": "diwa:unit-test",
                                              "access_url": "https://example.org/data.zip"}}

    def test_generated_xml_is_schema_valid_and_complete(self):
        """Positive."""
        xml = to_xml(self.RECORD)
        self.assertEqual(validate_xml(xml), [])
        for needle in ("diwa:unit-test", ">inlandWaters</gmd:MD_TopicCategoryCode>",
                       "Measured in 2025.", "<gml:beginPosition>"):
            with self.subTest(needle=needle):
                self.assertIn(needle, xml)

    def test_xml_uses_the_gml_32_namespace(self):
        """Positive: the old namespace pygeometa writes made the time period fail the XSD."""
        xml = to_xml(self.RECORD)
        self.assertIn(engine_adapters.GML_32_NS, xml)
        self.assertNotIn(engine_adapters.OLD_GML_NS, xml)

    def test_schema_invalid_xml_gives_errors_with_line_numbers(self):
        """Negative."""
        errors = validate_xml("<a/>")
        self.assertTrue(errors)
        self.assertTrue(errors[0].startswith("line 1:"))

    def test_malformed_xml_gives_errors_not_a_crash(self):
        """Exception: text that is not even well-formed XML."""
        for text in ("<not-closed", ""):
            with self.subTest(text=text):
                self.assertTrue(validate_xml(text))


# ---------------------------------------------------------------- histogram

class HistogramFunctionTests(SimpleTestCase):

    def test_counts_add_up_and_shape_is_right(self):
        """Positive: 20 bins, 21 edges, every value counted once."""
        values = np.random.default_rng(0).normal(10, 3, 1000)
        hist = compute_histogram(values)
        self.assertEqual(len(hist["bin_edges"]), 21)
        self.assertEqual(len(hist["counts"]), 20)
        self.assertEqual(sum(hist["counts"]), 1000)
        self.assertEqual(hist["bin_edges"][0], values.min())
        self.assertEqual(hist["bin_edges"][-1], values.max())

    def test_empty_input_gives_empty_result(self):
        """Negative."""
        self.assertEqual(compute_histogram(np.array([])), {})

    def test_all_values_equal_widens_the_range(self):
        """Negative (edge case): edges must still increase, or validation rejects them."""
        hist = compute_histogram(np.array([7.0, 7.0, 7.0]))
        self.assertEqual(hist["bin_edges"][0], 6.5)
        self.assertEqual(hist["bin_edges"][-1], 7.5)
        self.assertTrue(all(b > a for a, b in zip(hist["bin_edges"], hist["bin_edges"][1:])))
        self.assertEqual(sum(hist["counts"]), 3)

    def test_result_uses_plain_python_numbers(self):
        """Positive: numpy types cannot be stored as JSON."""
        hist = as_dict(histogram_edges(0, 1, 2), np.array([1, 2], dtype=np.int64))
        self.assertEqual(hist, {"bin_edges": [0.0, 0.5, 1.0], "counts": [1, 2]})
        self.assertIs(type(hist["bin_edges"][0]), float)
        self.assertIs(type(hist["counts"][0]), int)


# ---------------------------------------------------------------- identifiers and storage

@override_settings(DIWA_IDENTIFIER_PREFIX="fi.diwa:", DIWA_DATA_BASE_URL="https://a3s.fi/diwa-data/",
                   DIWA_DATA_OBJECT_NAME="dataset.zip")
class IdentifierTests(SimpleTestCase):

    def test_identifier_and_url_follow_the_settings(self):
        """Positive: prefix, bucket URL and object name come from .env; a trailing
        slash in the bucket URL does not give '//'."""
        result = assign_identifier({})
        token = result["identifier"].removeprefix("fi.diwa:")
        self.assertTrue(result["identifier"].startswith("fi.diwa:"))
        self.assertEqual(result["access_url"], f"https://a3s.fi/diwa-data/{token}/dataset.zip")

    def test_existing_distribution_is_kept(self):
        """Positive: a new version of a record keeps its identifier."""
        existing = {"identifier": "fi.diwa:old", "access_url": "https://example.org/old"}
        self.assertEqual(assign_identifier({"distribution": existing}), existing)

    def test_every_record_gets_a_different_identifier(self):
        """Positive."""
        identifiers = {assign_identifier({})["identifier"] for _ in range(50)}
        self.assertEqual(len(identifiers), 50)


class FootprintTests(SimpleTestCase):

    def test_bbox_becomes_a_wgs84_polygon(self):
        """Positive."""
        polygon = _footprint({"bounding_box_bbox": [24.0, 64.0, 26.0, 66.0]})
        self.assertEqual(polygon.srid, 4326)
        self.assertEqual(polygon.extent, (24.0, 64.0, 26.0, 66.0))

    def test_no_bbox_gives_no_footprint(self):
        """Negative."""
        self.assertIsNone(_footprint({}))
        self.assertIsNone(_footprint({"bounding_box_bbox": None}))

    def test_bbox_across_the_180_meridian_is_skipped(self):
        """Negative: west > east would need two polygons (not supported)."""
        self.assertIsNone(_footprint({"bounding_box_bbox": [170.0, -20.0, -170.0, -10.0]}))


# ---------------------------------------------------------------- serializers and gaps

class SerializerValidationTests(SimpleTestCase):

    def errors_for(self, **fields):
        serializer = MetadataContentSerializer(data={**VALID_RECORD, **fields})
        self.assertFalse(serializer.is_valid(), f"{fields} should be rejected")
        return serializer.errors

    def test_valid_record_passes(self):
        """Positive."""
        self.assertTrue(MetadataContentSerializer(data=VALID_RECORD).is_valid())

    def test_invalid_values_are_rejected_with_the_field_name(self):
        """Negative: each bad value is reported under its own field."""
        cases = {
            "contact_role": "boss",
            "data_type": "raster",              # ISO calls it 'grid'
            "geometry_type": "line",            # ISO calls it 'curve'
            "topic_category": "lakes",
            "dataset_date": "yesterday",
            "contact_email": "not-an-email",
            "provenance": {"title": "guessed"},
        }
        for field, value in cases.items():
            with self.subTest(field=field):
                self.assertIn(field, self.errors_for(**{field: value}))

    def test_bbox_must_be_wgs84_with_south_below_north(self):
        """Negative."""
        for bbox in ([24, 66, 26, 64], [24, 64, 26, 95], [200, 64, 210, 66], [24, 64, 26]):
            with self.subTest(bbox=bbox):
                self.assertIn("bounding_box_bbox", self.errors_for(bounding_box_bbox=bbox))

    def test_time_period_must_not_end_before_it_starts(self):
        """Negative."""
        errors = self.errors_for(temporal_extent={"start": "2025-06-30T00:00:00Z",
                                                  "end": "2025-06-01T00:00:00Z"})
        self.assertIn("temporal_extent", errors)

    def test_histogram_edges_must_increase_and_counts_be_positive(self):
        """Negative."""
        stats = VALID_RECORD["statistics"]
        for histogram in ({"bin_edges": [0, 2, 1], "counts": [1, 1]},
                          {"bin_edges": [0, 1, 2], "counts": [1, -1]}):
            with self.subTest(histogram=histogram):
                errors = self.errors_for(statistics={**stats, "histogram": histogram})
                self.assertIn("statistics", errors)


class GapDetailTests(SimpleTestCase):

    def test_nested_time_zone_gap_is_found(self):
        """Positive: dotted paths reach inside temporal_extent."""
        record = {**VALID_RECORD,
                  "temporal_extent": {**VALID_RECORD["temporal_extent"], "timezone": ""}}
        self.assertEqual(services.find_gaps(record), ["temporal_extent.timezone"])

    def test_empty_keyword_list_is_a_gap(self):
        """Negative."""
        self.assertEqual(services.find_gaps({**VALID_RECORD, "keywords": []}), ["keywords"])

    def test_incomplete_record_is_not_turned_into_xml(self):
        """Positive: check_record stops at the gaps, so no XML is generated."""
        with patch("api.services.to_xml") as fake_to_xml:
            result = services.check_record({"title": "only a title"})
        self.assertFalse(result.is_valid)
        fake_to_xml.assert_not_called()


# ---------------------------------------------------------------- views

class UploadEdgeCaseTests(api_tests.ApiTestBase):

    def upload(self, name, data=b"data"):
        return self.client.post("/api/v1/infer/", {"file": SimpleUploadedFile(name, data)},
                                format="multipart")

    @override_settings(MAX_UPLOAD_MB=0)
    def test_file_over_the_upload_limit_gets_413(self):
        """Negative: the engine is never called."""
        with patch("api.services.infer") as fake_infer:
            response = self.upload("big.tif")
        self.assertEqual(response.status_code, 413)
        self.assertIn("limit", response.data["error"])
        fake_infer.assert_not_called()

    def test_request_without_a_file_gets_400(self):
        """Negative."""
        response = self.client.post("/api/v1/infer/", {}, format="multipart")
        self.assertEqual(response.status_code, 400)
        self.assertIn("file", response.data)

    def test_unsafe_file_names_are_cleaned_and_the_temp_file_is_deleted(self):
        """Positive: odd characters are replaced, hidden names are renamed, and the
        uploaded copy is gone after the request (the API does not keep data)."""
        seen = []

        def fake_infer(path, ext):
            seen.append(path)
            self.assertTrue(os.path.exists(path))
            return {}

        with patch("api.services.infer", side_effect=fake_infer):
            self.assertEqual(self.upload("my data (1).tif").status_code, 200)
            self.assertEqual(self.upload(".hidden.tif").status_code, 200)

        self.assertEqual(os.path.basename(seen[0]), "my_data__1_.tif")
        self.assertEqual(os.path.basename(seen[1]), "upload.tif")
        for path in seen:
            self.assertFalse(os.path.exists(path))


class SubmitEdgeCaseTests(api_tests.ApiTestBase):

    def test_client_supplied_identifier_is_ignored(self):
        """Negative: identifiers and data links are assigned by the server only."""
        record = {**VALID_RECORD, "distribution": {"identifier": "fake:1",
                                                  "access_url": "https://evil.example.com"}}
        response = self.submit(record)
        self.assertEqual(response.status_code, 201)
        self.assertEqual(MetadataRecord.objects.get().identifier, "diwa:test-1")

    def test_failure_after_the_identifier_gives_500_and_stores_nothing(self):
        """Exception: the second XML check fails (should never happen in practice)."""
        self.validate_xml.side_effect = [[], ["unexpected error"]]
        response = self.submit(VALID_RECORD)
        self.assertEqual(response.status_code, 500)
        self.assertNothingStored()

    def test_inferred_tags_from_the_draft_are_kept(self):
        """Positive: fields the engine found stay 'inferred'; typed fields become 'user'."""
        response = self.submit({**VALID_RECORD, "provenance": {"crs": "inferred"}})
        self.assertEqual(response.status_code, 201)
        tags = dict(ProvenanceTag.objects.values_list("field_name", "source"))
        self.assertEqual(tags["crs"], "inferred")
        self.assertEqual(tags["title"], "user")

    def test_bad_time_zone_is_handled_not_a_crash(self):
        """Exception: a path-like time zone used to crash XML generation with a 500."""
        record = {**VALID_RECORD,
                  "temporal_extent": {**VALID_RECORD["temporal_extent"], "timezone": "/etc/x"}}
        self.validate_xml.reset_mock()
        with patch("api.services.to_xml", wraps=to_xml):
            response = self.client.post("/api/v1/validate/", {"record": record}, format="json")
        self.assertEqual(response.status_code, 200)


class NotFoundTests(TestCase):

    def test_unknown_record_gives_404(self):
        """Negative: detail (logged in) and XML (public) for an ID that does not exist."""
        missing = "00000000-0000-0000-0000-000000000000"
        anonymous = APIClient()
        self.assertEqual(anonymous.get(f"/api/v1/records/{missing}/xml/").status_code, 404)

        user = api_tests.User.objects.create_user("reader", password="pw")
        client = APIClient()
        client.force_authenticate(user)
        self.assertEqual(client.get(f"/api/v1/records/{missing}/").status_code, 404)
