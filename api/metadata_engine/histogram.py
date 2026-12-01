"""
Value histograms for the QAQC screen (task 4), shared by the raster, vector and
point cloud extractors so all file types return the same shape:

    {"bin_edges": [e0, e1, ..., e20], "counts": [c0, ..., c19]}

counts[i] is the number of values in [bin_edges[i], bin_edges[i+1]); the last bin
also includes its right edge. Nodata and NaN values are left out by the caller.
"""
import numpy as np

HISTOGRAM_BINS = 20


def histogram_edges(low: float, high: float, bins: int = HISTOGRAM_BINS) -> np.ndarray:
    """Evenly spaced bin edges from low to high. A single-value range is widened
    by 0.5 each side (as numpy does), so the edges always increase."""
    if high <= low:
        low, high = low - 0.5, high + 0.5
    return np.linspace(low, high, bins + 1)


def as_dict(edges: np.ndarray, counts: np.ndarray) -> dict:
    return {
        "bin_edges": [float(e) for e in edges],
        "counts": [int(c) for c in counts],
    }


def compute_histogram(values: np.ndarray, bins: int = HISTOGRAM_BINS) -> dict:
    """Histogram of values that are already in memory. Returns {} for no values."""
    values = np.asarray(values, dtype=np.float64).ravel()
    if values.size == 0:
        return {}
    edges = histogram_edges(float(values.min()), float(values.max()), bins)
    counts, _ = np.histogram(values, bins=edges)
    return as_dict(edges, counts)
