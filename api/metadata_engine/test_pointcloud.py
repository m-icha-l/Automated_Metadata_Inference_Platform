"""
Checks the point cloud extractor on small synthetic LAS/LAZ files, so no sample data is needed.

Run inside Docker:  docker compose exec web python -m api.metadata_engine.test_pointcloud
"""
import tempfile
from pathlib import Path

import laspy
import numpy as np
from osgeo import osr

from api.metadata_engine.inference import infer_metadata
from api.engine_adapters import engine_to_record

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


def check(path: Path, with_crs: bool) -> None:
    raw = infer_metadata(str(path))
    value = lambda key: raw[key]["value"]
    record = engine_to_record(raw)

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


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        for name, with_crs in (("cloud.las", True), ("cloud.laz", True), ("no_crs.las", False)):
            path = Path(tmp) / name
            make_cloud(path, with_crs)
            check(path, with_crs)

    # Real sample: LAS 1.2 with the CRS stored as GeoTIFF keys (the pre-1.4 way).
    sample = Path(__file__).resolve().parents[2] / "samples" / "utm15.las"
    if sample.exists():
        raw = infer_metadata(str(sample))
        print(f"--- {sample.name}: crs={raw['crs']['value']} bbox={raw['bbox']['value']}")
        assert raw["crs"]["value"] == "EPSG:26915"
        west, south, east, north = raw["bbox"]["value"]
        assert -94 < west <= east < -93 and 41 < south <= north < 42  # Iowa, USA
        assert raw["format_version"]["value"] == "1.2"
    print("\nAll point cloud checks passed.")
