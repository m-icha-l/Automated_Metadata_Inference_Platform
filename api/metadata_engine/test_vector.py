import json
import tempfile
import zipfile
from pathlib import Path

from django.test import SimpleTestCase
from osgeo import ogr, osr

from api.engine_adapters import engine_to_record
from api.metadata_engine.inference import infer_metadata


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