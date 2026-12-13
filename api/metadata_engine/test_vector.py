import json
import tempfile
import zipfile
from pathlib import Path

from django.test import SimpleTestCase
from osgeo import ogr, osr

from api.engine_adapters import engine_to_record
from api.metadata_engine.inference import infer_metadata

SAMPLES = Path(__file__).resolve().parents[2] / "samples"


class VectorPointInferenceTests(SimpleTestCase):
    def test_geojson_point_inference(self):
        geojson = {
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "geometry": {"type": "Point", "coordinates": [25.47, 65.01]},
                    "properties": {"station": "Oulu-1", "discharge_m3s": 120.5, "obs_time": "2026-06-01T10:00:00Z"},
                },
                {
                    "type": "Feature",
                    "geometry": {"type": "Point", "coordinates": [26.00, 65.50]},
                    "properties": {"station": "Oulu-2", "discharge_m3s": -9999, "obs_time": "2026-06-02T12:00:00Z"},
                },
            ],
        }
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "oulu_gages.geojson"
            path.write_text(json.dumps(geojson), encoding="utf-8")

            raw = infer_metadata(str(path))
            self.assertEqual(raw["datatype"]["value"], "vector")
            self.assertEqual(raw["geomtype"]["value"], "point")
            self.assertEqual(raw["crs"]["value"], "EPSG:4326")
            self.assertEqual(raw["bbox"]["value"], [25.47, 65.01, 26.0, 65.5])
            self.assertEqual(raw["band_statistics"]["value"][0]["min"], 120.5)
            self.assertEqual(raw["band_statistics"]["value"][0]["nodata"], -9999.0)

            record = engine_to_record(raw)
            self.assertEqual(record["bounding_box_bbox"], [25.47, 65.01, 26.0, 65.5])
            self.assertEqual(record["statistics"]["mean"], 120.5)
            self.assertEqual(record["temporal_extent"]["start"], "2026-06-01T10:00:00+00:00")

    def test_zipped_projected_shapefile_reprojects_to_wgs84(self):
        with tempfile.TemporaryDirectory() as tmp:
            shp_path = Path(tmp) / "finnish_stations.shp"
            driver = ogr.GetDriverByName("ESRI Shapefile")
            ds = driver.CreateDataSource(str(shp_path))

            srs = osr.SpatialReference()
            srs.ImportFromEPSG(3067)  # ETRS89 / TM35FIN (meters)
            layer = ds.CreateLayer("finnish_stations", srs, ogr.wkbPoint)
            layer.CreateField(ogr.FieldDefn("temp_c", ogr.OFTReal))

            # Approximate Oulu coordinates in EPSG:3067 (~428000 E, 7210000 N)
            feat = ogr.Feature(layer.GetLayerDefn())
            feat.SetField("temp_c", 14.2)
            pt = ogr.Geometry(ogr.wkbPoint)
            pt.AddPoint(428000.0, 7210000.0)
            feat.SetGeometry(pt)
            layer.CreateFeature(feat)
            feat = None
            ds = None

            zip_path = Path(tmp) / "finnish_stations.zip"
            with zipfile.ZipFile(zip_path, "w") as zf:
                for sidecar in Path(tmp).glob("finnish_stations.*"):
                    if sidecar.suffix != ".zip":
                        zf.write(sidecar, arcname=sidecar.name)

            raw = infer_metadata(str(zip_path))
            self.assertEqual(raw["crs"]["value"], "EPSG:3067")
            self.assertEqual(raw["geomtype"]["value"], "point")
            west, south, east, north = raw["bbox"]["value"]
            self.assertTrue(24.0 < west < 27.0)
            self.assertTrue(64.0 < south < 66.0)

    def test_csv_point_table_inference(self):
        csv_text = "site_id,latitude,longitude,ph,date\n1,64.80,25.90,6.8,2026-05-10\n2,64.95,26.10,7.2,2026-05-12\n"
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "water_quality.csv"
            path.write_text(csv_text, encoding="utf-8")

            raw = infer_metadata(str(path))
            self.assertEqual(raw["datatype"]["value"], "vector")
            self.assertEqual(raw["geomtype"]["value"], "point")
            self.assertEqual(raw["crs"]["value"], "EPSG:4326")
            self.assertEqual(raw["bbox"]["value"], [25.9, 64.8, 26.1, 64.95])
            self.assertAlmostEqual(raw["band_statistics"]["value"][0]["mean"], 7.0)
    def test_csv_headers_with_spaces_are_found(self):
        # " lat " / " lon " used to be trimmed in the header list but not when reading
        # the rows, so the coordinates were never found.
        csv_text = "site_id; lat ; lon ; depth \n1;64.80;25.90;3.5\n2;64.95;26.10;4.5\n"
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "spaced_headers.csv"
            path.write_text(csv_text, encoding="utf-8")

            raw = infer_metadata(str(path))
            self.assertEqual(raw["crs"]["value"], "EPSG:4326")
            self.assertEqual(raw["bbox"]["value"], [25.9, 64.8, 26.1, 64.95])
            stats = raw["band_statistics"]["value"][0]
            self.assertEqual(stats["field"], "depth")
            self.assertAlmostEqual(stats["mean"], 4.0)


class SpreadsheetLayoutTests(SimpleTestCase):
    """Research tables often have a title above the column names and units in the
    names. Both used to give "No recognizable coordinate columns"."""

    def infer_text(self, name, text):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / name
            path.write_text(text, encoding="utf-8")
            return infer_metadata(str(path))

    def test_coordinate_names_with_units_are_found(self):
        raw = self.infer_text("units.csv",
                              "Latitude (decimal degrees N),Longitude [deg E],depth (m)\n"
                              "64.80,25.90,3.5\n64.95,26.10,4.5\n")
        self.assertEqual(raw["crs"]["value"], "EPSG:4326")
        self.assertEqual(raw["bbox"]["value"], [25.9, 64.8, 26.1, 64.95])
        stats = raw["band_statistics"]["value"][0]
        self.assertEqual(stats["field"], "depth (m)")  # not one of the coordinate columns
        self.assertAlmostEqual(stats["mean"], 4.0)

    def test_title_lines_above_the_column_names_are_skipped(self):
        raw = self.infer_text("titled.csv",
                              "Lake depth survey 2025\n\nlat,lon,depth\n"
                              "64.80,25.90,3.5\n64.95,26.10,4.5\n")
        self.assertEqual(raw["bbox"]["value"], [25.9, 64.8, 26.1, 64.95])
        self.assertAlmostEqual(raw["band_statistics"]["value"][0]["mean"], 4.0)

    def test_names_that_only_start_like_coordinates_are_not_used(self):
        # "lateral" and "x_velocity" are not coordinates: the location is left as a gap,
        # and both columns are ordinary values.
        raw = self.infer_text("not_coords.csv", "lateral,x_velocity\n1,2\n3,4\n")
        self.assertEqual(raw["bbox"]["status"], "missing")
        self.assertEqual(raw["crs"]["status"], "missing")
        fields = [s["field"] for s in raw["band_statistics"]["value"]]
        self.assertEqual(fields, ["lateral", "x_velocity"])

    def test_xlsx_with_title_units_and_blank_rows(self):
        import openpyxl
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.append(["Station list, written by the test"])
        ws.append(["Station", "Latitude (decimal degrees N)", "Longitude (decimal degrees E)",
                   "Elevation (m)"])
        ws.append(["Yakutsk", 62.0, 129.7, 98.0])
        ws.append([None, None, None, None])  # blank row: skipped, not counted as nodata
        ws.append(["Churapcha", 62.0, 132.6, 181.0])
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "stations.xlsx"
            wb.save(path)
            raw = infer_metadata(str(path))
        self.assertEqual(raw["format"]["value"], "XLSX")
        self.assertEqual(raw["bbox"]["value"], [129.7, 62.0, 132.6, 62.0])
        stats = raw["band_statistics"]["value"][0]
        self.assertEqual(stats["field"], "Elevation (m)")
        self.assertEqual(stats["nodata"], 0)

    def test_real_xls_samples(self):
        # NSIDC permafrost borehole files (dataset G02189): a title sentence on row 1,
        # column names with units on row 2. The station sheet lists five Yakutian stations.
        for name in ("HPIP_Churapcha_full.xls", "HPIP_Isit_full.xls"):
            with self.subTest(file=name):
                path = SAMPLES / name
                self.assertTrue(path.exists(), f"sample missing: samples/{name}")
                raw = infer_metadata(str(path))
                self.assertEqual(raw["format"]["value"], "XLS")
                self.assertEqual(raw["crs"]["value"], "EPSG:4326")
                self.assertEqual(raw["bbox"]["value"], [125.3, 60.8, 133.4, 67.6])


# Small files of the remaining vector and tabular types, written by hand like real ones.
# Two sites, depth 3.5 and 4.5. Also used by the end-to-end test (tests_end_to_end.py).
SITES_BBOX = [25.9, 64.8, 26.1, 64.95]
KML_TEXT = """<?xml version="1.0" encoding="UTF-8"?>
<kml xmlns="http://www.opengis.net/kml/2.2">
<Document>
  <Schema name="sites" id="sites"><SimpleField name="depth" type="double"/></Schema>
  <Placemark><name>Site 1</name><TimeStamp><when>2025-06-01T10:00:00Z</when></TimeStamp>
    <ExtendedData><SchemaData schemaUrl="#sites"><SimpleData name="depth">3.5</SimpleData></SchemaData></ExtendedData>
    <Point><coordinates>25.90,64.80</coordinates></Point></Placemark>
  <Placemark><name>Site 2</name><TimeStamp><when>2025-06-03T10:00:00Z</when></TimeStamp>
    <ExtendedData><SchemaData schemaUrl="#sites"><SimpleData name="depth">4.5</SimpleData></SchemaData></ExtendedData>
    <Point><coordinates>26.10,64.95</coordinates></Point></Placemark>
</Document>
</kml>
"""
GEOJSON_TEXT = json.dumps({"type": "FeatureCollection", "features": [
    {"type": "Feature", "properties": {"depth": d},
     "geometry": {"type": "Point", "coordinates": [x, y]}}
    for x, y, d in [(25.9, 64.8, 3.5), (26.1, 64.95, 4.5)]]})
TXT_TEXT = "lat\tlon\tdepth\n64.80\t25.90\t3.5\n64.95\t26.10\t4.5\n"


# A data logger export in Excel: notes above the table, and every line written as one
# cell of comma-separated text (like the Datastream file Pallas_PZ3_20200610.xlsx).
LOGGER_ROWS = [
    "Serial_number:", "1058252", "Location:", "PZ3", "LEVEL", "UNIT: m",
    "Date,Time,ms,LEVEL,TEMPERATURE",
    "2020/06/09,11:00:00,0,1.4232,4.168",
    "2020/06/09,11:15:00,0,1.4205,2.955",
    "2020/06/10,12:15:00,0,1.4507,1.089",
]


class TablesWithoutCoordinatesTests(SimpleTestCase):
    """Tables without lat/lon or x/y columns used to be rejected. Now the time period and
    statistics are read, and the CRS and bounding box are left as gaps for the form."""

    def infer_file(self, name, write):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / name
            write(path)
            return infer_metadata(str(path))

    def assert_location_is_a_gap(self, raw):
        self.assertEqual(raw["crs"]["status"], "missing")
        self.assertEqual(raw["bbox"]["status"], "missing")
        self.assertEqual(raw["geomtype"]["value"], "")  # no points without coordinates

    def test_csv_without_coordinates(self):
        raw = self.infer_file("station.csv", lambda p: p.write_text(
            "date,level\n2024-05-01,1.5\n2024-05-03,2.5\n", encoding="utf-8"))
        self.assert_location_is_a_gap(raw)
        self.assertEqual(raw["temporal_extent"]["value"],
                         {"start": "2024-05-01T00:00:00", "end": "2024-05-03T00:00:00"})
        stats = raw["band_statistics"]["value"][0]
        self.assertEqual(stats["field"], "level")
        self.assertAlmostEqual(stats["mean"], 2.0)

    def test_logger_xlsx_with_comma_text_in_one_column(self):
        import openpyxl

        def write(path):
            wb = openpyxl.Workbook()
            for line in LOGGER_ROWS:
                wb.active.append([line])
            wb.save(path)

        raw = self.infer_file("logger.xlsx", write)
        self.assert_location_is_a_gap(raw)
        self.assertEqual(raw["keywords"]["value"], ["Date", "Time", "ms", "LEVEL", "TEMPERATURE"])
        # Date and Time columns are read together.
        self.assertEqual(raw["temporal_extent"]["value"],
                         {"start": "2020-06-09T11:00:00", "end": "2020-06-10T12:15:00"})
        stats = {s["field"]: s for s in raw["band_statistics"]["value"]}
        self.assertAlmostEqual(stats["LEVEL"]["min"], 1.4205)
        self.assertAlmostEqual(stats["TEMPERATURE"]["max"], 4.168)

    def test_table_with_only_text_is_still_rejected(self):
        with self.assertRaisesRegex(ValueError, "no numeric or date columns"):
            self.infer_file("names.csv", lambda p: p.write_text(
                "station,owner\nPZ3,Pallas\nPZ4,Pallas\n", encoding="utf-8"))

    def test_real_pallas_logger_file(self):
        path = SAMPLES / "SampleData" / "SampleData" / "Datastream_set" / "Pallas_PZ3_20200610.xlsx"
        if not path.exists():
            self.skipTest(f"{path.name} not in samples/")
        raw = infer_metadata(str(path))
        self.assert_location_is_a_gap(raw)
        self.assertEqual(raw["temporal_extent"]["value"],
                         {"start": "2020-06-09T11:00:00", "end": "2020-06-10T12:15:00"})
        stats = {s["field"]: s for s in raw["band_statistics"]["value"]}
        self.assertAlmostEqual(stats["LEVEL"]["min"], 1.4205)
        self.assertAlmostEqual(stats["LEVEL"]["max"], 1.4626)
        self.assertAlmostEqual(stats["TEMPERATURE"]["min"], 0.968)
        self.assertAlmostEqual(stats["TEMPERATURE"]["max"], 4.168)

    def test_real_smap_log_txt(self):
        # A NASA SMAP processing log: comma-separated text under three note lines, no
        # coordinates. Read like any table; the date comes from the file name.
        path = SAMPLES / "SPL4SM_Vv6030.ldas_obslog.20220731_0000z.txt"
        if not path.exists():
            self.skipTest(f"{path.name} not in samples/")
        raw = infer_metadata(str(path))
        self.assert_location_is_a_gap(raw)
        self.assertEqual(raw["format"]["value"], "TXT")
        self.assertEqual(raw["temporal_extent"]["value"]["start"], "2022-07-31T00:00:00")
        stats = {s["field"]: s for s in raw["band_statistics"]["value"]}
        self.assertEqual(list(stats), ["obs_count"])
        self.assertEqual(stats["obs_count"]["min"], 1845.0)
        self.assertEqual(stats["obs_count"]["max"], 17019.0)


class OtherVectorFormatTests(SimpleTestCase):
    """KML, GeoJSON saved as .json, and a tab-separated .txt table."""

    def infer_text(self, name, text):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / name
            path.write_text(text, encoding="utf-8")
            return infer_metadata(str(path))

    def check_sites(self, raw, file_format):
        self.assertEqual(raw["format"]["value"], file_format)
        self.assertEqual(raw["crs"]["value"], "EPSG:4326")
        self.assertEqual(raw["bbox"]["value"], SITES_BBOX)
        stats = raw["band_statistics"]["value"]
        self.assertEqual([s["field"] for s in stats], ["depth"])
        self.assertAlmostEqual(stats[0]["mean"], 4.0)

    def test_kml(self):
        raw = self.infer_text("sites.kml", KML_TEXT)
        self.check_sites(raw, "KML")
        self.assertEqual(raw["geomtype"]["value"], "point")
        self.assertEqual(raw["temporal_extent"]["value"]["start"][:10], "2025-06-01")
        self.assertEqual(raw["temporal_extent"]["value"]["end"][:10], "2025-06-03")

    def test_kml_display_fields_are_not_keywords_or_statistics(self):
        # GDAL adds tessellate / extrude / visibility (-1 = not set) to every KML layer.
        # They used to show up as keywords and as the dataset's statistics (min = max = -1).
        raw = self.infer_text("sites.kml", KML_TEXT)
        self.assertEqual(raw["keywords"]["value"], ["depth"])

    def test_geojson_saved_as_json(self):
        self.check_sites(self.infer_text("sites.json", GEOJSON_TEXT), "GeoJSON")

    def test_tab_separated_txt(self):
        self.check_sites(self.infer_text("sites.txt", TXT_TEXT), "TXT")


class CustomProjectionTests(SimpleTestCase):
    """A projection without an EPSG code used to stop the whole upload: GDAL raised
    "OGR Error: Unsupported SRS" while looking for a code."""

    def test_projection_without_epsg_code_is_returned_as_wkt(self):
        from api.metadata_engine.vector_extraction import _crs_code
        srs = osr.SpatialReference()
        # NSIDC polar stereographic with its own central meridian (-80): no EPSG code.
        srs.ImportFromProj4("+proj=stere +lat_0=90 +lat_ts=60 +lon_0=-80 +datum=WGS84 +units=m")
        crs = _crs_code(srs)
        self.assertTrue(crs.startswith("PROJCS["), crs[:40])

    def test_real_zipped_polar_shapefile(self):
        # NSIDC MASIE sea ice extent, 1 Jan 2025: polygons, custom polar projection,
        # zipped on a Mac (the __MACOSX/._*.shp files in the zip must be ignored).
        path = SAMPLES / "masie_ice_r00_v01_2025001_1km.zip"
        self.assertTrue(path.exists(), f"sample missing: samples/{path.name}")
        raw = infer_metadata(str(path))
        self.assertEqual(raw["format"]["value"], "ESRI Shapefile")
        self.assertEqual(raw["geomtype"]["value"], "surface")
        self.assertTrue(raw["crs"]["value"].startswith('PROJCS["Stereographic_North_Pole"'))
        west, south, east, north = raw["bbox"]["value"]
        self.assertLess(west, -179)       # around the whole Arctic
        self.assertGreater(east, 179)
        self.assertTrue(35 < south < 45 and north > 80, raw["bbox"]["value"])


class LineTests(SimpleTestCase):
    """Real line data: Natural Earth river and lake centrelines (1:50m and 1:110m)."""

    def test_real_river_lines(self):
        for name in ("ne_50m_rivers_lake_centerlines.geojson",
                     "ne_110m_rivers_lake_centerlines.zip"):
            with self.subTest(file=name):
                path = SAMPLES / name
                self.assertTrue(path.exists(), f"sample missing: samples/{name}")
                raw = infer_metadata(str(path))
                self.assertEqual(raw["geomtype"]["value"], "curve")   # ISO name for lines
                self.assertEqual(raw["crs"]["value"], "EPSG:4326")
                west, south, east, north = raw["bbox"]["value"]
                self.assertTrue(-170 < west < -130 and east > 125, raw["bbox"]["value"])
                self.assertTrue(-55 < south < -30 and 70 < north < 75, raw["bbox"]["value"])
                self.assertEqual(raw["band_statistics"]["value"][0]["field"], "scalerank")


class EuropeanCsvTests(SimpleTestCase):
    """Finnish and other European Excel versions write decimal commas ("64,8") and use
    ";" between columns. Such files used to be rejected: "no valid numeric coordinates"."""

    def infer_text(self, name, text):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / name
            path.write_text(text, encoding="utf-8")
            return infer_metadata(str(path))

    def test_decimal_commas_with_semicolons(self):
        raw = self.infer_text("finnish.csv",
                              "paikka;lat;lon;syvyys;date\n"
                              "Järvi;64,80;25,90;3,5;2025-06-01\n"
                              "Lähde;64,95;26,10;4,5;2025-06-03\n")
        self.assertEqual(raw["bbox"]["value"], SITES_BBOX)
        stats = raw["band_statistics"]["value"][0]
        self.assertEqual(stats["field"], "syvyys")
        self.assertAlmostEqual(stats["mean"], 4.0)
        self.assertEqual(raw["temporal_extent"]["value"]["start"][:10], "2025-06-01")

    def test_comma_separated_files_are_not_changed(self):
        # With "," between columns a quoted "1,234" may be a thousands separator:
        # it is not turned into 1.234, it stays text (and is left out of the statistics).
        raw = self.infer_text("english.csv",
                              'lat,lon,depth,visitors\n64.80,25.90,3.5,"1,234"\n'
                              '64.95,26.10,4.5,"2,345"\n')
        self.assertEqual(raw["bbox"]["value"], SITES_BBOX)
        fields = [s["field"] for s in raw["band_statistics"]["value"]]
        self.assertEqual(fields, ["depth"])


class ZippedShapefileProblemTests(SimpleTestCase):
    """Zips that hold the wrong set of files must get a plain error, not a silent
    choice or GDAL's own message."""

    def make_shapefile(self, folder: Path, name: str) -> list:
        srs = osr.SpatialReference()
        srs.ImportFromEPSG(4326)
        ds = ogr.GetDriverByName("ESRI Shapefile").CreateDataSource(str(folder / f"{name}.shp"))
        layer = ds.CreateLayer(name, srs, ogr.wkbPoint)
        feature = ogr.Feature(layer.GetLayerDefn())
        feature.SetGeometry(ogr.CreateGeometryFromWkt("POINT (25.9 64.8)"))
        layer.CreateFeature(feature)
        ds = None
        return sorted(folder.glob(f"{name}.*"))

    def zip_and_infer(self, folder: Path, files: list):
        zip_path = folder / "upload.zip"
        with zipfile.ZipFile(zip_path, "w") as zf:
            for f in files:
                zf.write(f, f.name)
        return infer_metadata(str(zip_path))

    def test_two_shapefiles_in_one_zip_give_a_clear_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            files = self.make_shapefile(folder, "lakes") + self.make_shapefile(folder, "rivers")
            with self.assertRaisesRegex(ValueError, r"2 \.shp datasets \(lakes\.shp, rivers\.shp\)"):
                self.zip_and_infer(folder, files)

    def test_missing_shx_gives_a_plain_message(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            files = [f for f in self.make_shapefile(folder, "lakes") if f.suffix != ".shx"]
            with self.assertRaises(ValueError) as caught:
                self.zip_and_infer(folder, files)
            message = str(caught.exception)
            self.assertIn("lakes.shp is missing its .shx file", message)
            self.assertNotIn("SHAPE_RESTORE_SHX", message)

    def test_missing_prj_still_works_without_a_coordinate_system(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            files = [f for f in self.make_shapefile(folder, "lakes") if f.suffix != ".prj"]
            raw = self.zip_and_infer(folder, files)
            self.assertEqual(raw["geomtype"]["value"], "point")
            self.assertFalse(raw["crs"]["value"])
