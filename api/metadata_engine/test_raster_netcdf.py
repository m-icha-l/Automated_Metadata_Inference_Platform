"""
Tests for the NetCDF fixes in raster_extraction.py: the coordinate system from lat/lon
axes in degrees, and scale_factor / add_offset applied to the statistics.
(The time period isn't read from rasters: raster dates were dropped from the scope.)

Run inside Docker:  docker compose exec web python manage.py test api.metadata_engine.test_raster_netcdf
"""
import tempfile
from pathlib import Path

import numpy as np
from django.test import SimpleTestCase
from osgeo import gdal, osr

from api.metadata_engine.raster_extraction import extract_raster_fields

SAMPLES = Path(__file__).resolve().parents[2] / "samples"


class NetcdfTests(SimpleTestCase):

    def test_real_air_temperature_sample(self):
        """Positive (regression): NCEP reanalysis, lat/lon axes in degrees but no projection
        definition, values stored x 100 (scale_factor 0.01). Used to give no CRS, no bbox
        and statistics of 22700-30260 instead of 227.0-302.6 K."""
        path = SAMPLES / "air_temperature.nc"
        self.assertTrue(path.exists(), f"sample missing: samples/{path.name}")
        fields = extract_raster_fields(str(path))
        self.assertEqual(fields["crs"], "EPSG:4326")
        self.assertEqual(fields["bbox"], [-161.25, 13.75, -28.75, 76.25])
        first = fields["band_statistics"][0]   # first time step, in kelvin
        self.assertAlmostEqual(first["min"], 227.0, places=3)
        self.assertAlmostEqual(first["max"], 302.6, places=3)
        self.assertAlmostEqual(first["histogram"]["bin_edges"][0], 227.0, places=3)

    def test_netcdf_without_degree_axes_gets_no_crs(self):
        """Negative: no projection and no lat/lon axes in degrees: nothing is guessed."""
        fields = extract_raster_fields(str(SAMPLES / "netcdf_small_grid_sample.nc"))
        self.assertEqual(fields["crs"], "")
        self.assertEqual(fields["bbox"], [])

    def test_scale_and_offset_are_applied_to_statistics(self):
        """Stored 0, 10, 20 with scale 0.5 and offset 100 -> 100, 105, 110.
        The NoData value (-9999) is still left out, before scaling."""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "scaled.tif"
            ds = gdal.GetDriverByName("GTiff").Create(str(path), 4, 1, 1, gdal.GDT_Int16)
            srs = osr.SpatialReference()
            srs.ImportFromEPSG(4326)
            ds.SetProjection(srs.ExportToWkt())
            ds.SetGeoTransform([25.0, 0.1, 0, 65.0, 0, -0.1])
            band = ds.GetRasterBand(1)
            band.WriteArray(np.array([[0, 10, 20, -9999]], dtype=np.int16))
            band.SetNoDataValue(-9999)
            band.SetScale(0.5)
            band.SetOffset(100)
            ds = None

            stats = extract_raster_fields(str(path))["band_statistics"][0]
        self.assertEqual((stats["min"], stats["max"], stats["mean"]), (100.0, 110.0, 105.0))
        self.assertEqual(stats["nodata"], -9999.0)
