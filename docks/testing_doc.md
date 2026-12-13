# Testing

How the platform is tested, what each test checks, and what testing found.

**Last full run: 10 December 2026. All 124 automated tests pass: 69 positive, 42 negative, 10 exception and 3 mixed tests ([counts by level](#test-counts)).**

## Contents
1. [How to run the tests](#1-how-to-run-the-tests)
2. [Test levels](#2-test-levels)
3. [Unit and API tests](#3-unit-and-api-tests)
   - [Function-level unit tests](#function-level-unit-tests-apitests_unitspy)
4. [Engine tests](#4-engine-tests)
5. [End-to-end tests](#5-end-to-end-tests)
6. [Performance tests](#6-performance-tests)
7. [Bugs found by testing](#7-bugs-found-by-testing)
8. [Known gaps](#8-known-gaps)
9. [Acceptance tests](#9-acceptance-tests)

---

## 1. How to run the tests

Run everything inside Docker. The engine needs GDAL, which is installed only in the container.

```bash
docker compose up -d

# All automated tests: 124 tests, about 45–80 s
docker compose exec web python manage.py test api

# One group at a time
docker compose exec web python manage.py test api.tests                            # API tests
docker compose exec web python manage.py test api.tests_units                      # function-level unit tests
docker compose exec web python manage.py test api.tests_end_to_end                 # real pipeline on samples/
docker compose exec web python manage.py test api.metadata_engine.test_vector      # vector / tabular engine
docker compose exec web python manage.py test api.metadata_engine.test_pointcloud  # point cloud engine
docker compose exec web python manage.py test api.metadata_engine.test_raster       # raster engine

# The point cloud and raster tests can also run as scripts that print the values
docker compose exec web python -m api.metadata_engine.test_pointcloud
docker compose exec -e DJANGO_SETTINGS_MODULE=djangoapp.settings web python -m api.metadata_engine.test_raster

# Performance: time and peak memory per file type and size
docker compose exec web python scripts/benchmark.py                      # files in samples/
docker compose exec web python scripts/benchmark.py --sizes 10,100,500   # plus generated files
```

Add `-v 2` to `manage.py test` to list every test by name.

> **Running tests from VS Code's Testing panel fails** with GDAL and CRS errors. That's because VS Code uses the local Python environment, which has no GDAL. Use the Docker commands above.

---

## 2. Test levels

| Level | What it checks | Where | Uses the real engine? |
|---|---|---|---|
| **Unit / API** | One endpoint in isolation: validation, gap detection, storage, permissions | `api/tests.py` | No. Engine, XML and identifier are replaced with fakes (`ApiTestBase`), so the tests are fast and check only the API logic |
| **Unit (function level)** | Single functions: engine adapter, time zones, defaults, XML, histograms, identifiers, footprints, serializers, upload and submit edge cases | `api/tests_units.py` | Partly. XML and XSD tests use the real code; view tests use the same fakes as `api/tests.py` |
| **Engine** | Each extractor reads files correctly | `api/metadata_engine/test_vector.py`, `test_pointcloud.py`, `test_raster.py`, `test_raster_netcdf.py` | Yes |
| **End-to-end** | The whole path a user takes: upload → fill gaps → submit → schema-valid XML | `api/tests_end_to_end.py` | Yes. No fakes: real engine, real XML, real XSD validation |
| **Performance** | Time and memory as files grow | `scripts/benchmark.py` | Yes |
| **Acceptance** | Each user story works from the user's point of view | Section 9 | Yes, manual |

**Test types used in the tables below:**
- **Positive:** valid input gives the expected result.
- **Negative:** invalid input is rejected or handled correctly.
- **Exception:** an error raised inside the code is handled (for example rolled back, or turned into a clear message).
- **Mixed:** one test checks both cases, for example "Positive + Negative".
- **(regression)** after a type means the test was added with a bug fix, so the bug can't come back unnoticed.

### Test counts

| Level | IDs | Positive | Negative | Exception | Mixed | Total |
|---|---|---|---|---|---|---|
| Unit / API | U-01…U-22 | 9 | 11 | 1 | 1 | **22** |
| Unit (function level) | N-01…N-50 | 26 | 19 | 5 | 0 | **50** |
| Engine: vector and tabular | E-01…E-26 | 18 | 6 | 2 | 0 | **26** |
| Engine: point cloud | P-01…P-11 | 5 | 3 | 2 | 1 | **11** |
| Engine: raster and NetCDF | R-01…R-09 | 6 | 3 | 0 | 0 | **9** |
| End-to-end | T-01…T-06 | 5 | 0 | 0 | 1 | **6** |
| **All** | | **69** | **42** | **10** | **3** | **124** |

10 of these are marked as regression tests: they were added with a bug fix (section 7). Counted from the tables below; the counts match the number of tests the test runner finds (124).

---

## 3. Unit and API tests

File: `api/tests.py`. The fixture `VALID_RECORD` is a complete, valid record (lake survey, EPSG:4326, Finland bbox, June 2025).

| ID | Test | Type | Input | Expected result | Result |
|---|---|---|---|---|---|
| U-01 | `GapDetectionTests.test_empty_record_has_all_gaps` | Negative | Empty record | Every required field is reported missing | Pass |
| U-02 | `GapDetectionTests.test_complete_record_has_no_gaps` | Positive | `VALID_RECORD` | No gaps | Pass |
| U-03 | `AuthTests.test_unauthenticated_requests_are_rejected` | Negative | `/validate/`, `/submit/`, `/records/` without login | 401 or 403 | Pass |
| U-04 | `InferTests.test_inferred_fields_are_tagged_and_gaps_reported` | Positive | Upload; engine returns CRS + bbox | 200, both fields tagged `inferred`, `title` in the gap report, `is_complete` false | Pass |
| U-05 | `InferTests.test_unsupported_file_type_rejected` | Negative | `notes.exe` | 400 | Pass |
| U-06 | `ValidateTests.test_incomplete_record_reports_gaps` | Negative | Empty record to `/validate/` | 200, `is_valid` false, `title` missing | Pass |
| U-07 | `ValidateTests.test_complete_record_is_valid` | Positive | `VALID_RECORD` to `/validate/` | `is_valid` true | Pass |
| U-08 | `HistogramTests.test_histogram_is_stored_with_the_record` | Positive | Record with a 3-bin histogram, submitted | 201, histogram stored unchanged | Pass |
| U-09 | `HistogramTests.test_empty_histogram_from_engine_is_dropped` | Negative (edge case) | Engine output from an all-nodata raster (empty histogram) | Histogram left out, record still valid | Pass |
| U-10 | `HistogramTests.test_mismatched_histogram_is_rejected` | Negative | 2 bin edges for 3 counts | 400 | Pass |
| U-11 | `SubmitGateTests.test_incomplete_record_is_rejected_and_nothing_stored` | Negative | Record without `title`, submitted | 422, `title` in the gap report, nothing stored, no identifier assigned | Pass |
| U-12 | `SubmitGateTests.test_schema_errors_are_rejected_and_nothing_stored` | Negative | XML validation returns an error | 422 with the schema error, nothing stored, no identifier | Pass |
| U-13 | `SubmitGateTests.test_validate_and_submit_report_the_same_gaps` | Positive | Same empty record to `/validate/` and `/submit/` | Identical gap reports | Pass |
| U-14 | `SubmitStorageTests.test_valid_record_is_stored_with_version_provenance_and_confirmation` | Positive | `VALID_RECORD`, `qaqc_confirmed: true` | 201 with identifier; record has footprint and creator; version 1; `title` tagged `user`; QAQC confirmation with user and time | Pass |
| U-15 | `SubmitStorageTests.test_unconfirmed_submission_is_rejected_and_nothing_stored` | Negative | `qaqc_confirmed: false`, and missing entirely | 400 naming `qaqc_confirmed`, nothing stored | Pass |
| U-16 | `SubmitStorageTests.test_failed_write_leaves_no_partial_rows` | Exception | Database write fails partway (`RuntimeError` while saving the confirmation) | Error raised, whole transaction rolled back: no record, version, tags or confirmation | Pass |
| U-17 | `RetrievalTests.test_list_and_detail` | Positive | One submitted record | List count 1; detail returns the title | Pass |
| U-18 | `CatalogueTests.test_published_record_appears_in_catalogue` | Positive | One submitted record | One row in the `catalogue_record` view with title, keywords, time period, lower-case search text and polygon footprint | Pass |
| U-19 | `CatalogueTests.test_unpublished_record_is_not_in_catalogue` | Negative | Record set to `PENDING_REVIEW` | Not in the catalogue view | Pass |
| U-20 | `CatalogueTests.test_xml_is_public_for_published_records` | Positive + Negative | XML requested without login | 200 with `application/xml` for a published record; 404 once unpublished | Pass |
| U-21 | `CorsTests.test_dev_frontend_is_allowed` | Positive | Browser preflight from `http://localhost:5173` | Origin allowed, credentials allowed, POST allowed | Pass |
| U-22 | `CorsTests.test_unknown_site_is_not_allowed` | Negative | Preflight from `https://evil.example.com` | No `Access-Control-Allow-Origin` header | Pass |

### Function-level unit tests (`api/tests_units.py`)

Each test's docstring states its type.

| ID | Test | Type | What it checks | Result |
|---|---|---|---|---|
| N-01 | `ValueHelperTests.test_inferred_field_returns_its_value` | Positive | `_value` returns an inferred value | Pass |
| N-02 | `ValueHelperTests.test_missing_or_empty_fields_return_none` | Negative | `missing` status, empty string/list/dict, `None`, absent key, non-dict → `None` | Pass |
| N-03 | `EngineToRecordTests.test_data_types_map_to_iso_codes` | Positive | `raster` / `RASTER` → `grid`, `vector` → `vector` | Pass |
| N-04 | `EngineToRecordTests.test_unknown_data_type_is_left_out` | Negative | A data type with no ISO code becomes a gap | Pass |
| N-05 | `EngineToRecordTests.test_time_period_needs_both_start_and_end` | Negative | A period with only a start is dropped | Pass |
| N-06 | `EngineToRecordTests.test_bbox_with_wrong_number_of_values_is_left_out` | Negative | A 3-number bbox is dropped | Pass |
| N-07 | `EngineToRecordTests.test_missing_statistics_stay_none` | Positive | `None` statistics stay `None`, not 0 | Pass |
| N-08 | `InferErrorTests.test_engine_errors_become_unreadable_file` | Exception | `ValueError` and `RuntimeError` from the engine become `UnreadableFile` with the same message | Pass |
| N-09 | `TimezoneTests.test_time_without_offset_gets_the_zones_offset` | Positive | Helsinki: `+02:00` in winter, `+03:00` in summer | Pass |
| N-10 | `TimezoneTests.test_utc_time_is_converted_to_the_zone` | Positive | `00:00Z` → `03:00+03:00` | Pass |
| N-11 | `TimezoneTests.test_no_zone_keeps_the_value` | Positive | Empty zone leaves the time unchanged | Pass |
| N-12 | `TimezoneTests.test_invalid_zone_names_keep_the_value_without_crashing` | Exception | `Mars/Base`, `../../etc/passwd`, `/absolute` don't crash (bug B-6) | Pass |
| N-13 | `TimezoneTests.test_zone_name_with_spaces_is_trimmed` | Positive | `" Europe/Helsinki "` still works (bug B-6) | Pass |
| N-14 | `RecordToEngineTests.test_blank_fields_are_filled_from_defaults` | Positive | Organisation, license, language from `METADATA_DEFAULTS` | Pass |
| N-15 | `RecordToEngineTests.test_user_value_beats_the_default` | Positive | User-entered values win over defaults | Pass |
| N-16 | `RecordToEngineTests.test_dataset_date_falls_back_to_the_period_start_in_the_users_zone` | Positive | 22:30 UTC on 1 June → dataset date 2 June (Helsinki) | Pass |
| N-17 | `RecordToEngineTests.test_dataset_date_falls_back_to_today` | Positive | No date and no period → today | Pass |
| N-18 | `RecordToEngineTests.test_extent_crs_is_always_wgs84` | Positive | Extent CRS is 4326 even for an EPSG:3067 dataset | Pass |
| N-19 | `OptionalSectionTests.test_sections_are_added_when_filled` | Positive | Topic category, time period and lineage added to the MCF | Pass |
| N-20 | `OptionalSectionTests.test_nothing_is_added_when_empty` | Negative | Empty values add no sections (they'd break the XSD) | Pass |
| N-21 | `XmlTests.test_generated_xml_is_schema_valid_and_complete` | Positive | Real XML passes XSD and contains identifier, topic, lineage, time period | Pass |
| N-22 | `XmlTests.test_xml_uses_the_gml_32_namespace` | Positive | GML 3.2 namespace present, old one absent (bug B-5) | Pass |
| N-23 | `XmlTests.test_schema_invalid_xml_gives_errors_with_line_numbers` | Negative | Invalid XML → errors starting with `line 1:` | Pass |
| N-24 | `XmlTests.test_malformed_xml_gives_errors_not_a_crash` | Exception | Unclosed tag and empty text → error list, no exception | Pass |
| N-25 | `HistogramFunctionTests.test_counts_add_up_and_shape_is_right` | Positive | 21 edges, 20 counts, 1,000 values counted once, edges = min/max | Pass |
| N-26 | `HistogramFunctionTests.test_empty_input_gives_empty_result` | Negative | No values → `{}` | Pass |
| N-27 | `HistogramFunctionTests.test_all_values_equal_widens_the_range` | Negative (edge case) | Constant values → range ±0.5, edges still increase | Pass |
| N-28 | `HistogramFunctionTests.test_result_uses_plain_python_numbers` | Positive | Plain `float` / `int`, so it can be stored as JSON | Pass |
| N-29 | `IdentifierTests.test_identifier_and_url_follow_the_settings` | Positive | Prefix, bucket URL and object name from settings; no `//` | Pass |
| N-30 | `IdentifierTests.test_existing_distribution_is_kept` | Positive | A record with a distribution keeps it | Pass |
| N-31 | `IdentifierTests.test_every_record_gets_a_different_identifier` | Positive | 50 calls → 50 different identifiers | Pass |
| N-32 | `FootprintTests.test_bbox_becomes_a_wgs84_polygon` | Positive | Polygon with SRID 4326 and the right extent | Pass |
| N-33 | `FootprintTests.test_no_bbox_gives_no_footprint` | Negative | Missing or `None` bbox → no footprint | Pass |
| N-34 | `FootprintTests.test_bbox_across_the_180_meridian_is_skipped` | Negative | West > east → no footprint | Pass |
| N-35 | `SerializerValidationTests.test_valid_record_passes` | Positive | `VALID_RECORD` is accepted | Pass |
| N-36 | `SerializerValidationTests.test_invalid_values_are_rejected_with_the_field_name` | Negative | Bad role, data type, geometry type, topic, date, email and provenance value, each reported under its field | Pass |
| N-37 | `SerializerValidationTests.test_bbox_must_be_wgs84_with_south_below_north` | Negative | South > north, latitude 95, longitude 200, 3 numbers → rejected | Pass |
| N-38 | `SerializerValidationTests.test_time_period_must_not_end_before_it_starts` | Negative | End before start → rejected | Pass |
| N-39 | `SerializerValidationTests.test_histogram_edges_must_increase_and_counts_be_positive` | Negative | Decreasing edges and negative counts → rejected | Pass |
| N-40 | `GapDetailTests.test_nested_time_zone_gap_is_found` | Positive | Empty `temporal_extent.timezone` is the only gap | Pass |
| N-41 | `GapDetailTests.test_empty_keyword_list_is_a_gap` | Negative | `keywords: []` is a gap | Pass |
| N-42 | `GapDetailTests.test_incomplete_record_is_not_turned_into_xml` | Positive | `check_record` stops at gaps; `to_xml` isn't called | Pass |
| N-43 | `UploadEdgeCaseTests.test_file_over_the_upload_limit_gets_413` | Negative | Over `MAX_UPLOAD_MB` → 413, engine not called | Pass |
| N-44 | `UploadEdgeCaseTests.test_request_without_a_file_gets_400` | Negative | No file → 400 naming `file` | Pass |
| N-45 | `UploadEdgeCaseTests.test_unsafe_file_names_are_cleaned_and_the_temp_file_is_deleted` | Positive | `my data (1).tif` → `my_data__1_.tif`; `.hidden.tif` → `upload.tif`; temp file gone afterwards | Pass |
| N-46 | `SubmitEdgeCaseTests.test_client_supplied_identifier_is_ignored` | Negative | A `distribution` sent by the client is replaced by the server's | Pass |
| N-47 | `SubmitEdgeCaseTests.test_failure_after_the_identifier_gives_500_and_stores_nothing` | Exception | Second XML check fails → 500, nothing stored | Pass |
| N-48 | `SubmitEdgeCaseTests.test_inferred_tags_from_the_draft_are_kept` | Positive | `crs` stays `inferred`, `title` becomes `user` | Pass |
| N-49 | `SubmitEdgeCaseTests.test_bad_time_zone_is_handled_not_a_crash` | Exception | `/validate/` with time zone `/etc/x` returns 200, not 500 (bug B-6) | Pass |
| N-50 | `NotFoundTests.test_unknown_record_gives_404` | Negative | Unknown ID → 404 for detail and XML | Pass |

---

## 4. Engine tests

### Vector and tabular (`api/metadata_engine/test_vector.py`, run by the test runner)

| ID | Test | Type | Input | Expected result | Result |
|---|---|---|---|---|---|
| E-01 | `test_geojson_point_inference` | Positive | GeoJSON with 2 points, one value `-9999` | Vector / point, EPSG:4326, exact bbox, `-9999` recognised as nodata, time period from `obs_time` | Pass |
| E-02 | `test_zipped_projected_shapefile_reprojects_to_wgs84` | Positive | Zipped shapefile in EPSG:3067 | CRS EPSG:3067, bbox converted to WGS84 degrees | Pass |
| E-03 | `test_csv_point_table_inference` | Positive | CSV with `latitude` / `longitude` columns | Point, EPSG:4326, exact bbox, mean of `ph` = 7.0 | Pass |
| E-04 | `test_csv_headers_with_spaces_are_found` | Negative (regression) | Semicolon CSV with headers `" lat ; lon ; depth "` | Coordinates found, bbox correct, `depth` statistics computed (bug B-2) | Pass |
| E-05 | `SpreadsheetLayoutTests.test_coordinate_names_with_units_are_found` | Positive (regression) | CSV with headers `Latitude (decimal degrees N)`, `Longitude [deg E]`, `depth (m)` | Coordinates found, bbox correct, statistics from `depth (m)` (bug B-7) | Pass |
| E-06 | `SpreadsheetLayoutTests.test_title_lines_above_the_column_names_are_skipped` | Positive (regression) | CSV with a title line and a blank line above the column names | Column names found on line 3, bbox and mean correct (bug B-7) | Pass |
| E-07 | `SpreadsheetLayoutTests.test_names_that_only_start_like_coordinates_are_not_used` | Negative | CSV with columns `lateral`, `x_velocity` | Not taken as coordinates: location left as a gap, both columns used as values | Pass |
| E-08 | `SpreadsheetLayoutTests.test_xlsx_with_title_units_and_blank_rows` | Positive | Generated `.xlsx`: title row, column names with units, a blank row between the data rows | Format XLSX, bbox correct, blank row not counted as nodata | Pass |
| E-09 | `SpreadsheetLayoutTests.test_real_xls_samples` | Positive | The two real NSIDC `.xls` samples (title on row 1, names with units on row 2) | Format XLS, EPSG:4326, bbox 125.3–133.4 E, 60.8–67.6 N (the five Yakutian stations) | Pass |
| E-10 | `OtherVectorFormatTests.test_kml` | Positive | Hand-written KML: 2 placemarks with a `depth` value and a timestamp | Format KML, point, EPSG:4326, exact bbox, mean depth 4.0, time period 1–3 June 2025 | Pass |
| E-11 | `OtherVectorFormatTests.test_kml_display_fields_are_not_keywords_or_statistics` | Negative (regression) | Same KML | Keywords are only `depth`; GDAL's KML display fields (`tessellate`, `extrude`, `visibility`…) are not used (bug B-8) | Pass |
| E-12 | `OtherVectorFormatTests.test_geojson_saved_as_json` | Positive | GeoJSON with the `.json` ending | Format GeoJSON, exact bbox, mean depth 4.0 | Pass |
| E-13 | `OtherVectorFormatTests.test_tab_separated_txt` | Positive | Tab-separated `.txt` with `lat` / `lon` / `depth` columns | Format TXT, exact bbox, mean depth 4.0 | Pass |
| E-14 | `CustomProjectionTests.test_projection_without_epsg_code_is_returned_as_wkt` | Exception (regression) | Polar stereographic projection with its own central meridian (no EPSG code) | Returned as its WKT definition instead of raising "Unsupported SRS" (bug B-9) | Pass |
| E-15 | `CustomProjectionTests.test_real_zipped_polar_shapefile` | Positive | The real MASIE sea ice shapefile, zipped on a Mac (contains `__MACOSX/._*.shp` files) | Shapefile, polygons ("surface"), projection as WKT, bbox around the whole Arctic (−180…180, about 39–84 N) | Pass |
| E-16 | `LineTests.test_real_river_lines` | Positive | Real line data: Natural Earth river and lake centrelines as GeoJSON (1:50m) and as a zipped shapefile (1:110m) | Lines ("curve"), EPSG:4326, bbox across all continents, statistics from `scalerank` | Pass |
| E-17 | `EuropeanCsvTests.test_decimal_commas_with_semicolons` | Positive (regression) | `;`-separated CSV with decimal commas (`64,80`) and ä/ö in the text | Coordinates, bbox, statistics and time period found (bug B-12) | Pass |
| E-18 | `EuropeanCsvTests.test_comma_separated_files_are_not_changed` | Negative | `,`-separated CSV with a quoted `"1,234"` | Not read as 1.234: stays text and is left out of the statistics | Pass |
| E-19 | `ZippedShapefileProblemTests.test_two_shapefiles_in_one_zip_give_a_clear_error` | Negative (regression) | Zip with `lakes.shp` and `rivers.shp` | Clear error naming both files, "Upload one dataset per zip file" (bug B-13) | Pass |
| E-20 | `ZippedShapefileProblemTests.test_missing_shx_gives_a_plain_message` | Exception (regression) | Zipped shapefile without its `.shx` file | Plain message "lakes.shp is missing its .shx file…", not GDAL's "SHAPE_RESTORE_SHX" (bug B-13) | Pass |
| E-21 | `ZippedShapefileProblemTests.test_missing_prj_still_works_without_a_coordinate_system` | Positive | Zipped shapefile without its `.prj` file | Still read; coordinate system left as a gap for the user | Pass |
| E-22 | `TablesWithoutCoordinatesTests.test_csv_without_coordinates` | Positive | CSV with only `date` and `level` columns | Accepted: CRS and bounding box marked missing, time period and statistics read (B-15) | Pass |
| E-23 | `TablesWithoutCoordinatesTests.test_logger_xlsx_with_comma_text_in_one_column` | Positive | Generated logger `.xlsx`: note rows above the table, every line as one cell of comma-separated text, separate `Date` and `Time` columns | Text split into columns, header found below the notes, `Date` + `Time` read together as the time period, statistics for `LEVEL` and `TEMPERATURE` (B-15) | Pass |
| E-24 | `TablesWithoutCoordinatesTests.test_table_with_only_text_is_still_rejected` | Negative | CSV with only text columns (`station`, `owner`) | Still rejected: "…no numeric or date columns…" | Pass |
| E-25 | `TablesWithoutCoordinatesTests.test_real_pallas_logger_file` | Positive | The real Datastream file `Pallas_PZ3_20200610.xlsx` | Time period 9 June 2020 11:00 – 10 June 2020 12:15; water level 1.4205–1.4626 m; temperature 0.968–4.168 °C; location left as a gap (B-15) | Pass |
| E-26 | `TablesWithoutCoordinatesTests.test_real_smap_log_txt` | Positive | The real NASA SMAP processing log `.txt` (three note lines, then comma-separated rows, no coordinates) | Format TXT, location left as a gap, date 31 July 2022 from the file name, statistics only from `obs_count` (1,845–17,019) | Pass |

### Point cloud (`api/metadata_engine/test_pointcloud.py`, run by the test runner)

Builds small synthetic LAS/LAZ files (5,000 points near Oulu, EPSG:3067, classes 1/2/5/6), so most tests need no sample data. It can still run as a script that prints the values.

| ID | Test | Type | Expected result | Result |
|---|---|---|---|---|
| P-01 | `test_las_with_wkt_crs` | Positive | Format LAS 1.4, CRS EPSG:3067, bbox in Finland, classes as keywords, min < mean < max within 10–60, 21 edges / 20 counts, every point in a bin | Pass |
| P-02 | `test_laz_compressed` | Positive | Same as P-01, format LAZ | Pass |
| P-03 | `test_las_without_crs` | Negative | Empty CRS and bbox; bbox left out of the record so it becomes a gap | Pass |
| P-04 | `test_real_sample_with_geotiff_keys` | Positive | `utm15.las` (LAS 1.2, CRS in GeoTIFF keys) → EPSG:26915, bbox in Iowa, version 1.2 | Pass |
| P-05 | `test_user_defined_geotiff_key_means_no_crs` | Negative | Key value 32767 ("user-defined") → no CRS | Pass |
| P-06 | `test_broken_wkt_means_no_crs` | Exception | Unreadable WKT record is skipped, no crash | Pass |
| P-07 | `test_file_with_no_points` | Negative (edge case) | 0 points → no mean, empty histogram, histogram left out of the record | Pass |
| P-08 | `test_extension_check_ignores_case` | Positive + Negative | `.las`, `.LAS`, `.Laz` accepted; `.tif`, `.las.txt` not | Pass |
| P-09 | `test_damaged_file_gives_a_clear_error` | Exception | Cut-off file → `ValueError` "could not be read as a LAS/LAZ point cloud" (bug B-3) | Pass |
| P-10 | `test_wkt_record_written_by_liblas_is_read` | Positive (regression) | Generated LAZ whose WKT record has the user id `liblas` (as libLAS and older PDAL write it) | CRS EPSG:3067 and bbox near Oulu found (bug B-10) | Pass |
| P-11 | `test_real_autzen_sample` | Positive | Real `autzen.laz` (Autzen Stadium, Oregon; LAS 1.2, 10.6 million points, 56 MB). **Skipped if the file is missing**, because it's too large for git | Custom Oregon Lambert projection as WKT, bbox at Eugene, Oregon, point count | Pass |

### Raster (`api/metadata_engine/test_raster.py`, run by the test runner)

Each `check_...` function is run by a test in `RasterTests`. Synthetic GeoTIFFs are 2×2 to 4×3 pixels around (-1, 2) in EPSG:4326.

| ID | Test (check) | Type | Expected result | Result |
|---|---|---|---|---|
| R-01 | `test_statistics_nodata_and_histogram` (`check_statistics`) | Positive | min 1, max 12, mean 71/11 without the `-9999` pixel; 21 edges / 20 counts; 11 values counted | Pass |
| R-02 | `test_crs_and_wgs84_bbox` (`check_crs_and_bbox`) | Positive | EPSG:4326, bbox `[-1.0, 1.7, -0.6, 2.0]` | Pass |
| R-03 | `test_raster_without_crs` (`check_missing_crs`) | Negative | Empty CRS and bbox, so they become gaps | Pass |
| R-04 | `test_nan_nodata_is_left_out_of_statistics` (`check_nan_nodata`) | Negative (edge case) | NaN pixel not counted: min 1, max 4, mean 7/3, 3 values in the histogram | Pass |
| R-05 | `test_engine_output_converts_to_api_record` (`check_api_record`) | Positive | CRS, bbox and histogram survive into the API record | Pass |
| R-06 | `test_real_samples` (`check_real_samples`) | Positive | All 5 real raster samples extracted (format, bbox when present, statistics, API record). Fails if any sample fails | Pass (5/5) |

### NetCDF fixes (`api/metadata_engine/test_raster_netcdf.py`, run by the test runner)

| ID | Test | Type | What it checks | Result |
|---|---|---|---|---|
| R-07 | `test_real_air_temperature_sample` | Positive (regression) | Real `air_temperature.nc` (lat/lon axes in degrees, no projection, values stored ×100): EPSG:4326, bbox −161.25, 13.75, −28.75, 76.25, statistics 227.0–302.6 K (bug B-14) | Pass |
| R-08 | `test_netcdf_without_degree_axes_gets_no_crs` | Negative | `netcdf_small_grid_sample.nc` (no projection, no lat/lon axes): no coordinate system is guessed | Pass |
| R-09 | `test_scale_and_offset_are_applied_to_statistics` | Positive | Generated GeoTIFF stored as 0/10/20 with scale 0.5 and offset 100 → statistics 100/105/110; the NoData value is still left out | Pass |

---

## 5. End-to-end tests

File: `api/tests_end_to_end.py`. **No fakes**: the real engine, real XML generation and real XSD validation.

| ID | Test | Type | What it does | Result |
|---|---|---|---|---|
| T-01 | `test_samples_folder_has_every_file_type` | Positive | Checks that `samples/` has a `.tif`, `.asc`, `.nc`, `.las`, `.csv`, `.geojson`, `.xls` and `.zip` sample | Pass |
| T-02 | `test_every_sample_from_upload_to_valid_xml` | Positive | For **every sample up to 50 MB**: `POST /infer/` → fill **only** the fields in the gap report → `POST /submit/` → the stored XML passes ISO 19139 XSD validation and contains every field (title, abstract, contact, topic, lineage, time period, bbox, keywords, identifier, access URL, and the inferred format, data type and geometry type) | Pass |
| T-03 | `test_unreadable_files_get_a_clear_error` | Negative + Exception | Uploads a JPG, the Datastream `.zip` file, a LAS file with a cut-off header, a fake `.laz`, and damaged `.zip`, `.xlsx` and `.xls` files (bug B-11). The engine raises an error, and `/infer/` must turn it into a 400 with an explanation, not a crash (bug B-3) | Pass |
| T-04 | `test_generated_files_from_upload_to_valid_xml` | Positive | The T-02 steps for the file types without a real sample, generated by the test: **HDF4** (`.hdf`) and **HDF5** (`.hdf5`) made from `LisbonElevation.tif`, and the **KML**, **`.json`** and **`.txt`** files from E-10…E-13 | Pass |
| T-05 | `test_hdf_files_are_read_like_the_geotiff` | Positive | The generated HDF4 and HDF5 files give the same elevation range as the GeoTIFF (−6.8 to 217.9 m). HDF4 keeps the coordinate system (EPSG:4326); HDF5 doesn't (GDAL's HDF5 reader doesn't read it), so the user enters it on the form | Pass |
| T-06 | `test_table_without_coordinates_from_upload_to_valid_xml` | Positive | The real Pallas logger `.xlsx` (no coordinates): `/infer/` returns 200 with `crs` and `bounding_box_bbox` in the gap report; after the user fills them, the T-02 steps pass (B-15) | Pass |

### Sample files (`samples/`)

| File | Type | Size |
|---|---|---|
| `GeogToWGS84GeoKey5.tif` | Raster (GeoTIFF) | 4 KB |
| `LisbonElevation.tif` | Raster (GeoTIFF) | 0.9 MB |
| `eu_pasture.tiff` | Raster (GeoTIFF) | 2.1 MB |
| `cymuds00ag.asc` | Raster (ASCII grid, no CRS) | 255 KB |
| `netcdf_small_grid_sample.nc` | Raster (NetCDF, no CRS) | 6 KB |
| `air_temperature.nc` | Raster (NetCDF, NCEP reanalysis air temperature over North America, 2013–2014, 4 times a day = 2,920 time steps; lat/lon axes and a time axis) | 7.7 MB |
| `utm15.las` | Point cloud (LAS 1.2, a single point) | 0.5 KB |
| `NEON-DS-Sample-LiDAR-Point-Cloud.las` | Point cloud (LAS 1.3) | 177 MB (not in git; skipped by T-02) |
| `autzen.laz` | Point cloud (LAZ, LAS 1.2, 10.6 million points, coordinate system in a `liblas` WKT record) | 56 MB (not in git; skipped by T-02, used by P-11; full pipeline passed when run separately: 6 s) |
| `oulu_lake_depths.csv` | Tabular | 2 KB |
| `HPIP_Churapcha_full.xls` | Tabular (old Excel, NSIDC permafrost boreholes, 3 sheets; only the first is read) | 52 KB |
| `HPIP_Isit_full.xls` | Tabular (old Excel, same layout) | 54 KB |
| `masie_ice_r00_v01_2025001_1km.zip` | Vector (zipped shapefile: NSIDC MASIE Arctic sea ice extent, 1 Jan 2025, 1,024 polygons, custom polar projection) | 378 KB |
| `ne_110m_rivers_lake_centerlines.zip` | Vector (zipped shapefile: Natural Earth rivers and lake centrelines, 1:110m, lines) | 22 KB |
| `ne_50m_rivers_lake_centerlines.geojson` | Vector (GeoJSON: Natural Earth rivers and lake centrelines, 1:50m, 462 lines) | 827 KB |
| `SPL4SM_Vv6030.ldas_obslog.20220731_0000z.txt` | Text (NASA SMAP processing log, no coordinates; since B-15 accepted with the location as a gap and statistics from `obs_count`; used by E-26, not T-02, which doesn't pick up `.txt`) | 17 KB |
| `oulu_monitoring_sites.geojson` | Vector | 1 KB |

---

## 6. Performance tests

Run with `scripts/benchmark.py` on Docker Desktop (macOS, 4.1 GB memory for Docker), 7–8 December 2026. **Time** is the engine only (the same call `/infer/` makes), without upload time. **Peak memory** includes about 140 MB for Python, Django and GDAL themselves. Generated files are random data in Finland (EPSG:3067 or WGS84).

### Sample files
All 9 samples finish in under 1 second each. The 185 MB NEON point cloud takes 0.97 s with 212 MB peak memory.

### Generated files

| File type | Size | Time | Peak memory | Result |
|---|---|---|---|---|
| Raster (GeoTIFF) | 105 MB | 1.4 s | 287 MB | OK |
| Raster (GeoTIFF) | 508 MB | 3.4 s | 382 MB | OK |
| Point cloud (LAS) | 100 MB | 3.0 s | 240 MB | OK |
| Point cloud (LAS) | 500 MB | 2.2 s | 240 MB | OK |
| CSV, **before fix** | 104 MB | 12.7 s | **1,815 MB** | OK but heavy |
| CSV, **before fix** | 532 MB | – | – | **Crashed (out of memory)** |
| CSV, after fix | 104 MB | 20.5 s | 137 MB | OK |
| CSV, after fix | 532 MB | 132 s | 138 MB | OK |
| GeoJSON, before fix | 110 MB | 49.8 s | 346 MB | OK |
| GeoJSON, after fix | 110 MB | 47.3 s | 175 MB | OK |
| GeoJSON, after fix | 555 MB | 261 s | 300 MB | OK |

### Conclusions
- **Raster and point cloud files scale well.** They're read in chunks, so memory stays flat as files grow, and 500 MB takes only a few seconds.
- **CSV and vector files** used to need about 17× the file size in memory and crashed at around 500 MB (bug B-1). They're now read in two streaming passes, so memory stays at about 140 MB whatever the file size. The cost is that CSV takes roughly 1.6× longer, because the file is read twice.
- **GeoJSON is the slowest format,** at about 2 MB/s. Most of the time is spent in GDAL's per-feature calls.
- **The default upload limit is 200 MB** (`MAX_UPLOAD_MB`). Raster and point cloud files could go well beyond it as far as the engine is concerned.

---

## 7. Bugs found by testing

| ID | Bug | Found by | Status |
|---|---|---|---|
| B-1 | Large CSV and vector files ran out of memory: all rows were loaded into Python lists (about 17× the file size), so a 532 MB CSV crashed | Performance test | **Fixed** (8 Dec 2026): streaming in two passes. Old and new output compared on 16 files: identical |
| B-2 | CSV headers with spaces (`" lat "`) weren't matched to the row values, so the coordinates were never found | Edge-case comparison during the B-1 fix | **Fixed** (8 Dec 2026); regression test E-04 |
| B-3 | A corrupted or fake `.las` / `.laz` file raised `LaspyException`, which wasn't caught, so `/infer/` returned **500** instead of 400. Files with cut-off point data gave a 400, but with cryptic messages ("buffer size must be a multiple of element size") | Negative testing | **Fixed** (8 Dec 2026): every reading error becomes a 400 with a clear message. Checked on 6 broken files (cut header, fake, empty, cut point data in LAS and LAZ, garbage after the header); regression cases added to T-03 |
| B-4 | An all-nodata raster gave an empty histogram, which then failed validation, so the draft couldn't be submitted | Testing with real rasters | **Fixed**; test U-09 |
| B-5 | XML with a time period failed XSD validation, because pygeometa writes the pre-3.2 GML namespace | End-to-end test | **Fixed** (namespace switched to GML 3.2); covered by T-02 and N-22 |
| B-6 | A path-like time zone (`/etc/x`, `../x`) made `zoneinfo` raise `ValueError`, which wasn't caught, so `/validate/` and `/submit/` returned **500**. The time zone is a free-text field. A zone with spaces (`" Europe/Helsinki "`) was silently ignored | Writing unit tests (N-12, N-13, N-49 failed first) | **Fixed** (8 Dec 2026): `ValueError` caught and the zone name trimmed in `engine_adapters._with_timezone` |
| B-7 | Spreadsheets and CSV files with a **title row above the column names**, or **units in the column names** (`Latitude (decimal degrees N)`), were rejected with "No recognizable coordinate columns". Only exact names like `lat` were accepted, and row 1 was always taken as the column names. Blank rows in Excel files were counted as nodata | Testing the real NSIDC `.xls` samples (both rejected) | **Fixed** (8 Dec 2026): the column names are looked for in the top 20 rows, and a name followed by units in brackets counts. Names like `lateral` still don't. Old and new output compared on every tabular sample: identical apart from the two `.xls` files, which now work. Tests E-05…E-09; both files also pass T-02 |
| B-8 | KML files got meaningless keywords and statistics: GDAL's KML reader adds display fields to every layer (`tessellate`, `extrude`, `visibility`, `drawOrder`, …; −1 = not set), and these were reported as the dataset's keywords and as its statistics (min = max = −1) | Writing the KML test (E-10) | **Fixed** (8 Dec 2026): KML display fields are left out of keywords and statistics; the KML time fields are still used for the time period. Regression test E-11 |
| B-9 | A vector or point cloud file in a **projection without an EPSG code** (for example NSIDC's polar stereographic with central meridian −80°) was rejected: GDAL raised "OGR Error: Unsupported SRS" while looking for a code, and the whole upload failed. Without that error, only the projection's name would have been returned, which doesn't define it | Testing the real MASIE shapefile | **Fixed** (8 Dec 2026): the error is caught and the projection is returned as its full WKT definition, the same way raster files already did (the UI shows it in short form). Tests E-14, E-15; the file also passes T-02 |
| B-10 | A LAS/LAZ file whose coordinate system is stored in a WKT record with the user id `liblas` (written by libLAS and older PDAL versions) was reported as having **no coordinate system**, so the coordinate system and bounding box were left for the user. laspy reads such a record as unknown, and the code only looked for the standard record type. The file's GeoTIFF keys were also no help: they describe a custom projection (user-defined, 32767), not an EPSG code | Testing the real `autzen.laz` sample | **Fixed** (8 Dec 2026): any record with the WKT record id (2112) is read, whatever its user id. Autzen now gets its projection (as WKT) and a correct bbox (Eugene, Oregon). Tests P-10, P-11; the file also passes the full pipeline |
| B-11 | A **damaged or renamed `.zip`, `.xlsx` or `.xls` file** crashed `/infer/` with **500**: Python's `BadZipFile` (a `.xlsx` is a zip inside) and xlrd's `XLRDError` weren't caught. Every other damaged format already gave a 400 | Edge-case testing with damaged files of every accepted type (10 formats tried) | **Fixed** (8 Dec 2026): both errors become a 400 with a plain message ("could not be opened … may be damaged, incomplete or not the format its ending says") in `engine_adapters.infer`. Regression cases added to T-03 |
| B-12 | A CSV with **decimal commas** (`64,8`, columns separated by `;`), as Finnish and other European Excel versions save it, was rejected with "Coordinate columns contain no valid numeric coordinates" | Edge-case testing | **Fixed** (8 Dec 2026): in files separated by `;`, tab or `\|`, a number with one comma is read as a decimal comma. Files separated by `,` are unchanged, because there `"1,234"` can be a thousands separator. Tests E-17, E-18 |
| B-13 | **Zipped shapefile problems:** a zip with two shapefiles silently read only the first; a zip without the `.shx` (or `.dbf`) file gave GDAL's technical message "Set SHAPE_RESTORE_SHX config option to YES…" | Team task list (edge cases), confirmed by testing | **Fixed** (8 Dec 2026): two datasets of the same type in one zip give a clear error naming them; a missing `.shx` / `.dbf` gives a plain message saying which file is missing. A missing `.prj` is still accepted (the coordinate system becomes a gap). Tests E-19…E-21 |
| B-14 | **NetCDF grids:** a file with `lat` / `lon` axes in degrees but no projection definition (older COARDS convention) got **no coordinate system or bounding box**, and values stored as integers with a scale factor were reported **unscaled** (air temperature 22,700–30,260 instead of 227.0–302.6 K) | Testing the real `air_temperature.nc` sample | **Fixed** (8 Dec 2026) in `raster_extraction.py`: such grids are treated as WGS84 (EPSG:4326) when both axes are in degrees, and the scale factor and offset are applied to the statistics. Old and new output compared on every raster sample: only `air_temperature.nc` changes. Tests R-07…R-09 |
| B-15 | **Tables without coordinate columns were rejected** ("No recognizable coordinate columns"), although their time period and values could be read. Example: the Datastream logger file `Pallas_PZ3_20200610.xlsx`, whose location is only the name "PZ3", with note rows above the table and every line written as one cell of comma-separated text | Testing the real Datastream sample (listed as a known gap first) | **Changed** (9 Dec 2026): such tables are accepted, the CRS and bounding box are left as gaps for the user (submitting stays blocked until they are filled), and the time period and statistics are read. Excel rows written as one cell of comma text are split into columns, the header is found below note rows, and separate `Date` and `Time` columns are read together. A table with no numeric or date columns at all is still rejected. Samples with coordinates give the same output as before. Tests E-22…E-25, T-06 |

---

## 8. Known gaps

- **Settings:** that Django refuses to start without `DJANGO_SECRET_KEY` when debug is off isn't tested (it needs a separate process).
- **Some file types are tested only with generated files:** `.hdf`, `.hdf5`, `.kml` and `.json` (T-04, T-05, E-10…E-12). `.xlsx` has one real sample (the Pallas logger file, E-25, T-06) and `.txt` one (the SMAP log, which has no coordinates). Every accepted file type now has an automated test, but real files from DIWA's own data may still show problems the generated files don't.
- **Edge cases checked by hand on 8 December 2026** (results as expected, not automated):
  - Works: CSV saved as Scandinavian ANSI (Windows-1252) with ä/ö; GeoJSON with no features (accepted, no bbox); CSV in a projected grid such as TM35FIN (accepted; coordinate system and bbox left for the user, since the numbers aren't degrees).
  - Clear 400 error: broken GeoJSON, CSV with only a header row, CSV with text in the coordinate columns, empty zip, and damaged `.tif`, `.nc`, `.hdf`, `.hdf5`, `.kml`, `.asc` and zipped shapefile.
- **Date columns are only recognised by English names** (`date`, `datetime`, `timestamp`, `time`, …). A Finnish name such as `pvm` or `päivämäärä` isn't used for the time period, so the user enters it on the form.
- **CSV saved as UTF-16** (Excel's "Unicode text") is rejected with "No recognizable coordinate columns". Workaround: save as "CSV UTF-8".
- **Polygons and areas around a pole:** the bounding box is calculated from the polygons' corner points, so an area that covers the North Pole gets a northern edge at its highest corner (83.6° N for the MASIE sea ice), not 90° N. The user can correct it on the form.
- **Not found automatically from the MASIE file:** the date, because the file name has it as year + day of year (`2025001` = 1 January 2025), which isn't recognised; and meaningful statistics, because its only number column is a row number (`INDEX`, 0–1023). Points, lines and polygons are now all tested with real data.
- **NetCDF: time period and time steps.** The time period isn't read from raster files (raster dates were dropped from the scope), so for a NetCDF file such as `air_temperature.nc` the user enters it on the form, although the file has a time axis (here 1 January 2013 to 31 December 2014). The statistics shown come from the first band, which in a NetCDF file is the first time step (227.0–302.6 K here; over all 2,920 steps the range is 221.0–317.4 K).
- **ASCII grids (`.asc`) never get a coordinate system:** the format keeps it in a separate `.prj` file, which can't be uploaded with it. The user enters the coordinate system and bounding box on the form.
- **LAS/LAZ coordinate systems given only as GeoTIFF parameters** (a user-defined projection without a WKT record) are not read: only GeoTIFF keys holding an EPSG code are used. The user enters the coordinate system on the form. Autzen works because it also has a WKT record.
- **HDF5: the coordinate system isn't read.** GDAL's HDF5 reader doesn't pick up the georeferencing, so the user enters the coordinate system and bounding box on the form (T-05). `.h5` / `.he5` files are not accepted; renamed to `.hdf5` they work if they hold a single gridded layer. Satellite products with many datasets (for example ICESat-2 ATL04) are rejected with "contains multiple subdatasets".
- **Excel files with several sheets:** only the first sheet is read. In the NSIDC samples the soil temperature sheets are not used.
- **Tables without coordinates: the location is always entered by the user.** Since B-15 they are accepted, but the platform doesn't look up a location from a station name ("PZ3") or a file name. The platform also can't tell data from a log file: the NASA SMAP processing log `.txt` is now accepted too, because it has a number column (`obs_count`).
- **The catalogue provider** (`catalogue/diwa_records.py`) has no unit tests. It needs pygeoapi installed, and the web container doesn't have it. The catalogue view it reads is tested (U-18, U-19).
- **Upload time through the API** isn't measured. The benchmark times the engine only.

### Very large point clouds (tested only partly)

Two real airborne LiDAR files from Oulankajoki (Jäkälämutka) were used to test very large point clouds:

| File | Size | Points |
|---|---|---|
| `Oulankajoki_Jakalamutka_TM35FIN_N2000_every10th-002.laz` | 2.5 GB | 182 million |
| `Oulankajoki_Jakalamutka_TM35FIN_N2000_allpoints-003.laz` | about 7 GB or more (copy not completed) | 1.82 billion |

**What was tested and worked** (the 2.5 GB file, 8 December 2026):
- The file is read in **0.6 seconds with 139 MB of memory**, because only the file header is read.
- Found automatically: format (LAZ 1.4), coordinate system, bounding box (29.61–29.64 E, 66.29–66.30 N, which is correct for Oulanka), height range (76.0–200.5 m) and the file's date.
- The 1.82-billion-point file's header was also read successfully (0.8 seconds) before testing stopped.

**What could not be tested, and why:**
- **The full statistics pass on files this large.** For files with more than 100 million points, the platform deliberately skips the pass that computes the mean height, the height histogram and the point classes (ground, vegetation, buildings), so that one huge upload can't hold up the service. For these files those values are therefore not filled in, and the user doesn't see a histogram on the QAQC screen. We started a run to measure how long the full pass would take on the 182-million-point file, but stopped it: the files were too large for the development laptop.
- **The complete 1.82-billion-point file.** Copying it filled the development machine's disk and the copy failed. A file of this size needs a server with enough disk space and memory, which the development setup doesn't have.
- **Uploading through the web interface or API.** Both files are far over the current upload limit (200 MB by default), so they would be rejected as too large. Files of this size would be better read directly from storage (for example Allas) than uploaded through the browser.

**Notes on the results:**
- **The coordinate system is what the file declares,** not what the file name says. The name says TM35FIN (EPSG:3067), but the file itself states WGS 84 / UTM zone 35N (EPSG:32635). In Finland the two differ by less than a metre, so the location is correct, and the user can correct the coordinate system on the QAQC screen. The N2000 height system in the name isn't recorded in the file, so it can't be detected automatically.
- **The date is the file's creation date** (when it was processed), which may differ from when the area was scanned. The user can correct it on the QAQC screen.

**Recommendation:** test files of this size on the production server. If large point clouds are common, reading them directly from Allas and raising the 100-million-point limit for statistics would be the next improvements.

### RIEGL VUX-120 data delivered as zip files (8 December 2026)

Two zip files of the same Oulankajoki area, scanned with a RIEGL VUX-120 laser scanner and processed in TerraScan, were tested as uploaded and also unzipped.

| File | Contents | Result as uploaded (`.zip`) | Result when unzipped |
|---|---|---|---|
| `Riegl VUX120 data-…-004.zip` (29 MB) | LAZ point cloud: 25 cm surface model with colour, 10.6 million points | **Rejected with a clear message** (400): "ZIP archive does not contain a supported vector dataset". 0.6 s | **Works.** 1.9 s, 242 MB of memory. Format (LAZ 1.4), date, heights 137.0–190.4 m (mean 147.3 m) and a histogram of all points found. Coordinate system and bounding box not found (see below) |
| `Riegl VUX120 data-…-005.zip` (60 MB) | 339 MB text file: the same surface model as plain `X Y Z` numbers on a 25 cm grid | **Rejected with a clear message** (400), same as above. 0.3 s | **Rejected with a clear message** (400): "No recognizable coordinate columns". 0.3 s |

None of the four cases crashed: each either worked or told the user why the file couldn't be read.

**End-to-end test with the unzipped LAZ file: passed** (3.3 s). The file was run through the same steps as test T-02: upload to `/infer/`, fill only the fields in the gap report, submit with QAQC confirmation, then check the stored ISO 19139 XML. The record was stored with an identifier, the XML passed schema validation and contains every field, and a map footprint was saved.
- **Found automatically from the file:** title, format, format version, data type, geometry type, date, time period, keywords and height statistics with histogram.
- **Filled in as a user would:** abstract, contact email, topic category, lineage, **and the coordinate system and bounding box**, because the file doesn't contain them. In the test these were filled with the test's standard values, not the real Oulanka location.

**Limitations shown by these files:**
1. **Zipped point clouds are not supported.** Zip files are accepted only for shapefiles (which consist of several files). A point cloud inside a zip has to be unzipped and uploaded as `.las` / `.laz`.
2. **Coordinate text files without a header row are not supported.** The tabular reader needs named columns (for example `lat` / `lon` or `x` / `y`), separated by commas, semicolons, tabs or `|`. A file of plain space-separated `X Y Z` numbers isn't recognised. Such files are better converted to LAS/LAZ or GeoTIFF before upload.
3. **The coordinate system can only be read if the file contains it.** This RIEGL/TerraScan LAZ file has no coordinate system records at all (its only header record is the compression information), although its name says TM35FIN. The platform doesn't guess the coordinate system from the file name, so the coordinate system and bounding box are reported as missing, and the user enters them on the form. The same applies to the point classes: every point is class 1 ("unclassified"), so no class keywords are added.

---

## 9. Acceptance tests

One acceptance test per user story, run by hand in the UI (http://localhost:5173) from the researcher's point of view. The user stories were written by the team from the customer's requirements and the implemented features, grouped by data type (raster, vector, point cloud) plus the steps every upload goes through (flow).

**Before testing:** start the platform (`docker compose up`), create a user if needed (`docker compose exec web python manage.py createsuperuser`), and log in to the UI. All test files are in `samples/`.

**How to fill in:** run the steps, write what actually happened in "Actual result", then Pass or Fail, your name and the date. If something fails, describe it and add it to section 7 as a bug.

### User stories

| ID | User story |
|---|---|
| US-R1 | As a researcher, I want to upload a raster file so that its coordinate system, extent and format are filled in automatically. |
| US-R2 | As a researcher, I want to see the value statistics of my raster so that I can check the data before publishing. |
| US-R3 | As a researcher, I want to upload NetCDF climate data so that it gets real values and a location. |
| US-V1 | As a researcher, I want to upload a GeoJSON file or a zipped shapefile so that the geometry type and extent are filled in automatically. |
| US-V2 | As a researcher, I want to upload a CSV or Excel table with coordinate columns so that it is treated as point data. |
| US-V3 | As a researcher, I want a clear message if my zipped shapefile is incomplete so that I know what to fix. |
| US-P1 | As a researcher, I want to upload a LAS/LAZ point cloud so that its format, version, extent and date are filled in automatically. |
| US-P2 | As a researcher, I want to see the height distribution of my point cloud so that I can spot errors. |
| US-F1 | As a researcher, I want to see which required fields are missing so that I know what to fill in. |
| US-F2 | As a researcher, I want to review everything on a QAQC screen before publishing so that no wrong metadata is published. |
| US-F3 | As a researcher, I want my record published to the catalogue with an identifier so that others can find it. |
| US-F4 | As a researcher, I want a clear error message if my file can't be read so that I know what went wrong. |
| US-F5 | As a user, I want to log in so that only authorised people can submit metadata. |

### Acceptance tests

| ID | Story | Steps | Expected result | Also automated | Actual result | Pass / Fail | Tester, date |
|---|---|---|---|---|---|---|---|
| A-01 | US-R1 | 1. Upload `LisbonElevation.tif`. 2. Look at the draft. | Coordinate system (EPSG:4326), bounding box (Lisbon area), format and data type "grid" are filled in and marked *inferred* | R-02, R-06, T-02 | CRS ESPG:4326, bounding box abound Lisbon (verified with https://bboxfinder.com/), format GTiff, data type "grid" are filled in and marked as "inferred". | Pass | SR, 11.12.2026 |
| A-02 | US-R2 | 1. Upload `LisbonElevation.tif`. 2. Fill in the missing fields. 3. Go to the QAQC screen. | Min, max, mean and nodata are shown, with a histogram of the values (about −7 to 218) | R-01, R-06, U-08 | QAQC screen shows min, max and mean as expected (-6.83, 217.94, 38.76), nodata as n/a. Histogram values are shown too as expected. | Pass | SR, 11.12.2026 |
| A-03 | US-R3 | 1. Upload `air_temperature.nc`. 2. Look at the draft and the statistics. | Coordinate system EPSG:4326, a bounding box over North America, temperatures 227.0–302.6 (kelvin), not 22,700–30,260 | R-07 | CRS ESPG:4326, bounding box over North America (checked with https://bboxfinder.com), temperatures in right format 227.0-302.6. | Pass | SR, 11.12.2026 |
| A-04 | US-V1 | 1. Upload `oulu_monitoring_sites.geojson`. 2. Start again and upload `masie_ice_r00_v01_2025001_1km.zip`. | GeoJSON: geometry "point", EPSG:4326, bounding box around Oulu. Shapefile: geometry "surface", polar projection (WKT), bounding box around the Arctic | E-01, E-15, T-02 | GeoJSON's geometry type is "point" as expected, CRS ESPG:4326 and bounding box is around Oulu (verified again with https://bboxfinder.com). Shapefile's geometry is "surface", polar stereographic projection as WKT (true scale 60° N, central meridian −80°), bounding box around Arctic (verified similarly than before) | Pass | SR, 11.12.2026 |
| A-05 | US-V2 | 1. Upload `oulu_lake_depths.csv`. 2. Start again and upload `HPIP_Churapcha_full.xls`. | Both: geometry "point", EPSG:4326 and a bounding box (CSV: around Oulu; Excel: Yakutia, 125–133 E, 61–68 N); statistics of a number column | E-03, E-09, T-02 | Both uploads have geometry inferred as "point" like expected, CSV's bbox around Oulu, Excel's around Yakutia (both checked again with https://bboxfinder.com) | Pass | SR, 11.12.2026 |
| A-06 | US-V3 | 1. Unzip `masie_ice_r00_v01_2025001_1km.zip`, delete the `.shx` file and zip the rest. 2. Upload the new zip. | A readable message: "…is missing its .shx file. A shapefile needs the .shp, .shx and .dbf files…". No crash, no technical GDAL text | E-20 | The portal gives a clear message: "API error (400): The shapefile masie_ice_r00_v01_2025001_1km.shp is missing its .shx file. A shapefile needs the .shp, .shx and .dbf files (and .prj for the coordinate system) zipped together." | Pass | SR, 11.12.2026 |
| A-07 | US-P1 | 1. Upload `utm15.las`. 2. Look at the draft. | Format LAS, version 1.2, coordinate system EPSG:26915, a bounding box in Iowa (USA), keywords "point cloud" and "lidar" | P-04, T-02 | Format confirmed as LAS, version 1.2, CRS ESPG:26915. Bbox around Iowa (-93, 42, -93, 42), keywords: point cloud, lidar (and ground). | Pass | SR, 11.12.2026 |
| A-08 | US-P2 | 1. Upload `autzen.laz` (56 MB; if it's missing, use `NEON-DS-Sample-LiDAR-Point-Cloud.las`). 2. Fill in the missing fields. 3. Go to the QAQC screen. | Min, max and mean height and a height histogram are shown; for Autzen also the date 17 July 2013 and a bounding box at Eugene, Oregon | P-01, P-11 | Min, max, mean values (406.14, 615.26, 434.12) are shown with histogram values. Date is 2013-07-17T00:00:00 as expected and bounding box at Eugene. | Pass | SR, 11.12.2026 |
| A-09 | US-F1 | 1. Upload `LisbonElevation.tif`. 2. Look at which fields are marked. 3. Try to continue or submit with one required field (e.g. abstract) empty. | Abstract, contact email, topic category, lineage and the time period are marked *missing*. With a required field empty the record is not accepted, and the missing field is named | U-01, U-06, U-11, U-13 | Platform returns a message with missing fields: "Validation incomplete: resolve the issues below before proceeding to QAQC.Missing fields: abstract, contact_email, topic_category, lineage, temporal_extent.start, temporal_extent.end, temporal_extent.timezone" | Pass | SR, 11.12.2026 |
| A-10 | US-F2 | 1. Upload `LisbonElevation.tif` and fill in all missing fields. 2. Go to the QAQC screen. 3. Tick only one or two of the three boxes and try to submit. 4. Tick all three and submit. | Three sections are shown: location (bounding box, map, coordinate system, format), time period and time zone, and value statistics with a histogram. Nothing can be edited here ("Back to metadata form" returns to the form). "Submit Metadata" stays disabled until all three boxes are ticked | U-14, U-15 | Three section shown in the QAQC, "Submit Metadata" stays disabled when ticking only one or two boxes. With all three ticked: "Metadata successfully submitted and stored."| Pass| SR, 11.12.2026 |
| A-11 | US-F3 | 1. Complete A-10. 2. Note the identifier shown. 3. Open the catalogue (http://localhost:5050) and find the record. 4. Open its XML link. | An identifier is shown after submitting. The record appears in the catalogue with its title, and the XML link opens the ISO 19139 document | U-17, U-18, U-20, T-02 | Identifier is shown after succesfully submitting the record, and it appeard with the title and XML link opens the ISO document.| Pass | SR, 11.12.2026 |
| A-12 | US-F4 | 1. Rename any text file to `damaged.xlsx`. 2. Upload it. | A readable error: "…could not be opened. The file may be damaged, incomplete or not the format its ending says". No crash or blank page | T-03, P-09 | An error message was shown: "API error (400): damaged.xlsx could not be opened. The file may be damaged, incomplete or not the format its ending says (File is not a zip file)." | Pass | SR, 11.12.2026 |
| A-13 | US-F5 | 1. Open the UI in a private browser window. 2. Try to upload without logging in. 3. Log in with a wrong password. 4. Log in with the right one. | Without logging in, the upload isn't possible (a login card is shown). A wrong password gives an error. After logging in, the upload step opens | U-03 | Login card shown, can't upload, when trying with wrong password: "Invalid credentials or API rejected authentication." and with right credentials, upload step opens.| Pass | SR, 11.12.2026 |

*"Also automated" lists the automated tests that check the same thing. They don't replace the manual run: an acceptance test checks the story from the user's side, in the real UI.*
