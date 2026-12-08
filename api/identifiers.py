"""
Task 6: persistent identifier and data access URL.

A random, collision-free identifier (<DIWA_IDENTIFIER_PREFIX><uuid>) and an access URL
in the Allas public-bucket scheme (https://a3s.fi/<bucket>/<uuid>/<object>), with the
prefix, bucket URL and object name set in .env.

A different mechanism (DOI, Handle, URN, ...) would only need this file to change.
In services.py:  from .identifiers import assign_identifier 
"""
import uuid

from django.conf import settings


def assign_identifier(record: dict) -> dict:
    """Return {"identifier": ..., "access_url": ...} for a record being submitted.

    Idempotent: a record that already has distribution info keeps it, so a later
    new version of the same record can keep its identifier.
    """
    existing = record.get("distribution")
    if existing:
        return dict(existing)

    token = uuid.uuid4()
    prefix = getattr(settings, "DIWA_IDENTIFIER_PREFIX", "diwa:")
    base = getattr(settings, "DIWA_DATA_BASE_URL", "https://a3s.fi/CHANGE-ME-bucket").rstrip("/")
    object_name = getattr(settings, "DIWA_DATA_OBJECT_NAME", "data.zip")

    return {
        "identifier": f"{prefix}{token}",
        # The uploader must store the data file under exactly this object key.
        "access_url": f"{base}/{token}/{object_name}",
    }