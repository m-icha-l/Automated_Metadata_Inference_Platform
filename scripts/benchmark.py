"""
Benchmark the metadata engine: how long inference takes and how much memory it uses,
per file type and file size.

Run inside the web container (the engine needs GDAL):

    docker compose exec web python scripts/benchmark.py                   # every file in samples/
    docker compose exec web python scripts/benchmark.py --sizes 10,100,500   # + generated files (MB)
    docker compose exec web python scripts/benchmark.py --sizes 1000 --only raster,pointcloud
    docker compose exec web python scripts/benchmark.py --sizes 10,100 --out benchmark_results.csv

Generated files are written to /tmp/bench inside the container (not into the repo) and
are reused on the next run. Each file runs in a fresh process, so the memory figure is
that file's own peak (it includes ~100-150 MB for Python, Django and GDAL themselves).

The timing is the engine only (engine_adapters.infer, the same call /infer/ makes).
Uploading through the API adds the transfer time on top.
"""
import argparse
import csv
import math
import multiprocessing as mp
import os
import resource
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SAMPLES = ROOT / "samples"
BENCH_DIR = Path("/tmp/bench")
GENERATED_TYPES = ("raster", "csv", "geojson", "pointcloud")


# ---------------------------------------------------------------- generated test files

def _make_raster(path: Path, megabytes: int):
    """Float32 GeoTIFF in ETRS-TM35FIN (EPSG:3067), random values, some nodata."""
    import numpy as np
    from osgeo import gdal, osr

    side = int(math.sqrt(megabytes * 1_000_000 / 4))
    gdal.UseExceptions()
    osr.UseExceptions()
    srs = osr.SpatialReference()
    srs.ImportFromEPSG(3067)
    ds = gdal.GetDriverByName("GTiff").Create(
        str(path), side, side, 1, gdal.GDT_Float32, options=["TILED=YES", "BIGTIFF=IF_SAFER"])
    ds.SetGeoTransform([400000, 10, 0, 7250000, 0, -10])   # around Oulu, 10 m pixels
    ds.SetProjection(srs.ExportToWkt())
    band = ds.GetRasterBand(1)
    band.SetNoDataValue(-9999)
    rng = np.random.default_rng(0)
    for y in range(0, side, 1024):
        rows = min(1024, side - y)
        block = (rng.random((rows, side), dtype=np.float32) * 200).astype(np.float32)
        block[:, :10] = -9999
        band.WriteArray(block, 0, y)
    ds.FlushCache()
    ds = None


def _make_csv(path: Path, megabytes: int):
    """Tabular points with lat/lon columns (Finland), ~32 bytes per row."""
    import numpy as np

    rows = int(megabytes * 1_000_000 / 32)
    rng = np.random.default_rng(0)
    with open(path, "w") as fh:
        fh.write("site_id,lat,lon,depth_m\n")
        done = 0
        while done < rows:
            n = min(200_000, rows - done)
            data = np.column_stack([
                np.arange(done, done + n),
                rng.uniform(64.8, 65.2, n),
                rng.uniform(25.2, 25.8, n),
                rng.uniform(0, 40, n),
            ])
            np.savetxt(fh, data, fmt=["%d", "%.6f", "%.6f", "%.2f"], delimiter=",")
            done += n


def _make_geojson(path: Path, megabytes: int):
    """GeoJSON points (WGS84) with a numeric, an id and a date property, ~150 bytes each."""
    import numpy as np

    features = int(megabytes * 1_000_000 / 150)
    rng = np.random.default_rng(0)
    with open(path, "w") as fh:
        fh.write('{"type": "FeatureCollection", "name": "monitoring_points", "features": [\n')
        done = 0
        while done < features:
            n = min(100_000, features - done)
            lons = rng.uniform(25.2, 25.8, n)
            lats = rng.uniform(64.8, 65.2, n)
            depths = rng.uniform(0, 40, n)
            days = rng.integers(1, 29, n)
            lines = [
                f'{{"type": "Feature", "properties": {{"site_id": {done + i}, "depth_m": {depths[i]:.2f}, '
                f'"date": "2024-06-{days[i]:02d}"}}, "geometry": {{"type": "Point", '
                f'"coordinates": [{lons[i]:.6f}, {lats[i]:.6f}]}}}}'
                for i in range(n)
            ]
            done += n
            fh.write(",\n".join(lines))
            fh.write(",\n" if done < features else "\n")
        fh.write("]}\n")


def _make_pointcloud(path: Path, megabytes: int):
    """LAS 1.4 point format 6 (30 bytes/point) with a WKT CRS (EPSG:3067) and classes."""
    import laspy
    import numpy as np
    from osgeo import osr

    points = int(megabytes * 1_000_000 / 30)
    osr.UseExceptions()
    srs = osr.SpatialReference()
    srs.ImportFromEPSG(3067)

    header = laspy.LasHeader(point_format=6, version="1.4")
    header.scales = [0.01, 0.01, 0.01]
    header.offsets = [400000, 7250000, 0]
    header.global_encoding.wkt = True
    header.vlrs.append(laspy.vlrs.known.WktCoordinateSystemVlr(srs.ExportToWkt()))

    rng = np.random.default_rng(0)
    with laspy.open(path, mode="w", header=header) as writer:
        done = 0
        while done < points:
            n = min(1_000_000, points - done)
            record = laspy.ScaleAwarePointRecord.zeros(n, header=header)
            record.x = rng.uniform(400000, 405000, n)
            record.y = rng.uniform(7250000, 7255000, n)
            record.z = rng.uniform(0, 60, n)
            record.classification = rng.choice([2, 3, 5, 6], n)
            writer.write_points(record)
            done += n


MAKERS = {
    "raster": ("tif", _make_raster),
    "csv": ("csv", _make_csv),
    "geojson": ("geojson", _make_geojson),
    "pointcloud": ("las", _make_pointcloud),
}


def generated_files(sizes, only):
    BENCH_DIR.mkdir(exist_ok=True)
    files = []
    for kind in only:
        ext, maker = MAKERS[kind]
        for mb in sizes:
            path = BENCH_DIR / f"generated_{kind}_{mb}MB.{ext}"
            if not path.exists():
                print(f"  generating {path.name} ...", flush=True)
                t = time.perf_counter()
                maker(path, mb)
                print(f"    done in {time.perf_counter() - t:.1f} s", flush=True)
            files.append(path)
    return files


# ---------------------------------------------------------------- one measurement

def _worker(path: str, queue):
    """Runs in a fresh process: set up Django, run the engine once, report."""
    sys.path.insert(0, str(ROOT))
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "djangoapp.settings")
    import django
    django.setup()
    from api import services

    ext = Path(path).suffix.lower()
    start = time.perf_counter()
    try:
        record = services.infer(path, ext)
        result = {"status": "ok", "found": len(record),
                  "gaps": ",".join(services.find_gaps(record))}
    except services.UnreadableFile as e:
        result = {"status": f"unreadable: {e}"[:80], "found": 0, "gaps": ""}
    except Exception as e:                      # report it, don't stop the benchmark
        result = {"status": f"ERROR {type(e).__name__}: {e}"[:80], "found": 0, "gaps": ""}
    result["seconds"] = time.perf_counter() - start
    result["peak_mb"] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024  # Linux: KB
    queue.put(result)


def measure(path: Path, timeout: int) -> dict:
    ctx = mp.get_context("spawn")
    queue = ctx.Queue()
    proc = ctx.Process(target=_worker, args=(str(path), queue))
    proc.start()
    proc.join(timeout)
    if proc.is_alive():
        proc.kill()
        return {"status": f"TIMEOUT after {timeout} s", "seconds": timeout,
                "peak_mb": 0, "found": 0, "gaps": ""}
    if proc.exitcode != 0 or queue.empty():
        # e.g. killed by the out-of-memory killer (exit code -9)
        return {"status": f"CRASHED (exit code {proc.exitcode})", "seconds": 0,
                "peak_mb": 0, "found": 0, "gaps": ""}
    return queue.get()


# ---------------------------------------------------------------- main

def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--sizes", default="",
                        help="comma-separated sizes in MB for generated files, e.g. 10,100,500")
    parser.add_argument("--only", default=",".join(GENERATED_TYPES),
                        help="generated types: raster,csv,geojson,pointcloud")
    parser.add_argument("--no-samples", action="store_true", help="skip the files in samples/")
    parser.add_argument("--timeout", type=int, default=900, help="seconds per file")
    parser.add_argument("--out", help="also write the results to this CSV file")
    args = parser.parse_args()

    files = []
    if not args.no_samples:
        files += sorted(p for p in SAMPLES.iterdir() if p.is_file() and not p.name.startswith("."))
    if args.sizes:
        sizes = [int(s) for s in args.sizes.split(",") if s.strip()]
        only = [k.strip() for k in args.only.split(",") if k.strip()]
        files += generated_files(sizes, only)

    upload_limit = int(os.environ.get("MAX_UPLOAD_MB", "200"))
    print(f"\n{'file':45} {'size MB':>9} {'seconds':>8} {'MB/s':>7} {'peak MB':>8}  result")
    print("-" * 110)
    rows = []
    for path in files:
        size_mb = path.stat().st_size / 1_000_000
        r = measure(path, args.timeout)
        speed = size_mb / r["seconds"] if r["seconds"] > 0.01 else 0
        note = r["status"] if r["status"] != "ok" else f"ok, {r['found']} fields"
        if r["status"] == "ok" and r["gaps"]:
            note += f", missing: {r['gaps']}"
        if size_mb > upload_limit:
            note += f"  [over the {upload_limit} MB upload limit]"
        print(f"{path.name[:45]:45} {size_mb:9.1f} {r['seconds']:8.2f} {speed:7.1f} "
              f"{r['peak_mb']:8.0f}  {note}", flush=True)
        rows.append({"file": path.name, "size_mb": round(size_mb, 2),
                     "seconds": round(r["seconds"], 3), "mb_per_s": round(speed, 1),
                     "peak_mb": round(r["peak_mb"]), "status": r["status"],
                     "fields_found": r["found"], "missing": r["gaps"]})

    if args.out:
        with open(args.out, "w", newline="") as fh:
            writer = csv.DictWriter(fh, fieldnames=rows[0].keys())
            writer.writeheader()
            writer.writerows(rows)
        print(f"\nResults written to {args.out}")


if __name__ == "__main__":
    main()
