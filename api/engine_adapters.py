"""
Adapters between the Django skeleton (services.py) and the engine (api/metadata_engine/).

services.py imports infer, to_xml and validate_xml from here. Engine imports are done
inside the functions, so a missing engine library breaks only that step and not the whole API.
"""
import tempfile
from datetime import date
from pathlib import Path

# Fixed values the record does not carry. Organisation, contacts, roles and rights
# come from settings.METADATA_DEFAULTS (set in .env) when the record leaves them blank.
ENGINE_DEFAULTS = {
    "charset": "utf8",
    "hierarchylevel": "dataset",
    "status": "completed",
    "url": "",
    "distribution_description": "",
}

# engine field -> our record field, for plain values
SIMPLE_FIELDS = {
    "title": "title",
    "abstract": "abstract",
    "crs": "crs",
    "contact_email": "contact_email",
    "format": "format",
    "format_version": "format_version",
    "geomtype": "geometry_type",
    "identification_creation": "dataset_date",
}

# The engine's data type -> ISO 19115 MD_SpatialRepresentationTypeCode.
DATA_TYPE_CODES = {"raster": "grid", "grid": "grid", "vector": "vector"}

# Optional record fields that fall back to settings.METADATA_DEFAULTS when blank.
DEFAULTED_FIELDS = (
    "contact_name", "contact_organization", "contact_role",
    "author_name", "author_organization", "author_email", "author_role",
    "rights", "language",
)


def _value(raw: dict, key: str):
    """The engine reports every field as {"value": ..., "status": "inferred"|"missing"|...}.
    Returns the value, or None if the field is missing or empty."""
    item = raw.get(key)
    if not isinstance(item, dict) or item.get("status") == "missing":
        return None
    value = item.get("value")
    return None if value in ("", [], {}, None) else value


def engine_to_record(raw: dict) -> dict:
    """Engine output -> our record format (serializers.MetadataContentSerializer).
    Only fields the engine actually found are included; the rest become gaps."""
    record = {}

    for theirs, ours in SIMPLE_FIELDS.items():
        value = _value(raw, theirs)
        if value is not None:
            record[ours] = value

    data_type = DATA_TYPE_CODES.get(str(_value(raw, "datatype") or "").lower())
    if data_type:
        record["data_type"] = data_type

    keywords = _value(raw, "keywords")
    if keywords:
        record["keywords"] = [{"keyword": str(k)} for k in keywords]

    temporal = _value(raw, "temporal_extent")
    if isinstance(temporal, dict) and temporal.get("start") and temporal.get("end"):
        record["temporal_extent"] = {
            "start": temporal["start"],
            "end": temporal["end"],
            **({"timezone": temporal["timezone"]} if temporal.get("timezone") else {}),
        }
    bbox = _value(raw, "bbox")
    if bbox and len(bbox) == 4:
        record["bounding_box_bbox"] = [float(x) for x in bbox]

    # The engine reports statistics per band; we store one set (band 1).
    bands = _value(raw, "band_statistics")
    if bands:
        first = bands[0]
        record["statistics"] = {
            key: (float(first[key]) if first.get(key) is not None else None)
            for key in ("min", "max", "mean", "nodata")
        }
        # For the QAQC screen's histogram / box plot. Skipped when there were no valid
        # values (e.g. an all-nodata raster): an empty histogram would fail validation.
        histogram = first.get("histogram") or {}
        if histogram.get("counts"):
            record["statistics"]["histogram"] = histogram

    return record


def infer(path: str, ext: str) -> dict:
    """TASK 1: run the engine's inference and convert the result to our record format.

    services.infer is this function (re-exported). Steps:
      infer_metadata(path)  -> metadata_extraction.extract_metadata picks the extractor
                               (pointcloud_extraction / vector_extraction / raster_extraction),
                               then detect_gaps: {field: {"value", "status": inferred|missing}}
      engine_to_record(raw) -> our record, with only the fields that were found
    """
    import zipfile

    from .services import UnreadableFile            # imported late to avoid a circular import
    from .metadata_engine.inference import infer_metadata
    try:
        from xlrd import XLRDError
    except ImportError:                             # xlrd missing: .xls can't be read anyway
        XLRDError = ValueError

    try:
        raw = infer_metadata(path)
    except (ValueError, RuntimeError) as e:
        raise UnreadableFile(str(e))
    except (zipfile.BadZipFile, XLRDError) as e:
        # A damaged or renamed archive or spreadsheet (a .xlsx file is a zip inside).
        # These used to be uncaught, so /infer/ returned 500 instead of 400.
        raise UnreadableFile(
            f"{Path(path).name} could not be opened. The file may be damaged, incomplete "
            f"or not the format its ending says ({e})."
        )
    return engine_to_record(raw)



def _with_timezone(value, tz_name: str) -> str:
    """A datetime (or ISO string) as ISO 8601 in the record's time zone, so the XML
    shows the offset the user chose, e.g. 2025-06-01T03:00:00+03:00."""
    from datetime import datetime
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

    if isinstance(value, str):
        value = datetime.fromisoformat(value.replace("Z", "+00:00"))
    tz_name = (tz_name or "").strip()   # typed in a form: " Europe/Helsinki " still counts
    if tz_name:
        try:
            zone = ZoneInfo(tz_name)
            value = value.replace(tzinfo=zone) if value.tzinfo is None else value.astimezone(zone)
        except (ZoneInfoNotFoundError, ValueError):
            # Not an IANA name. ValueError is what zoneinfo raises for path-like input
            # such as "/etc/x" or "../x"; without catching it, that crashed the XML step.
            pass  # keep the value as given
    return value.isoformat()


def _record_to_engine(record: dict) -> dict:
    """Our record -> the engine's flat {key: {"value": ...}} input for iso_mapping.map_iso_metadata."""
    from django.conf import settings

    defaults = getattr(settings, "METADATA_DEFAULTS", {})
    pick = lambda field: record.get(field) or defaults.get(field, "")

    distribution = record.get("distribution") or {}
    temporal = record.get("temporal_extent") or {}
    tz_name = temporal.get("timezone") or ""
    today = date.today().isoformat()

    # Dataset date: the user's / inferred date, else the start of the time period,
    # else today (the last resort the XML had before).
    dataset_date = record.get("dataset_date")
    if not dataset_date and temporal.get("start"):
        dataset_date = _with_timezone(temporal["start"], tz_name)[:10]

    flat: dict = dict(ENGINE_DEFAULTS)  # values are mixed types (str, list, int)
    flat.update({
        "identifier": distribution.get("identifier", ""),
        "language": pick("language") or "en",
        "identification_language": pick("language") or "en",
        "metadata_creation": today,
        "title": record.get("title", ""),
        "abstract": record.get("abstract", ""),
        "rights": pick("rights"),
        "identification_creation": str(dataset_date or today)[:10],
        "keywords": [k["keyword"] for k in record.get("keywords") or []],
        "topic_category": record.get("topic_category", ""),
        "lineage": record.get("lineage", ""),
        "temporal_begin": _with_timezone(temporal["start"], tz_name) if temporal.get("start") else "",
        "temporal_end": _with_timezone(temporal["end"], tz_name) if temporal.get("end") else "",
        "datatype": record.get("data_type", ""),
        "geomtype": record.get("geometry_type", ""),
        # Our bbox is always WGS84, so the extent's CRS is 4326 whatever the dataset's own CRS is.
        "crs": 4326,
        "bbox": list(record.get("bounding_box_bbox") or []),
        "author_individualname": pick("author_name"),
        "author_organization": pick("author_organization"),
        "author_email": pick("author_email"),
        "author_role": pick("author_role"),
        "contact_individualname": pick("contact_name"),
        "contact_organization": pick("contact_organization"),
        "contact_email": record.get("contact_email", ""),
        "contact_role": pick("contact_role"),
        "format": record.get("format", ""),
        "format_version": record.get("format_version", ""),
        "distribution_url": distribution.get("access_url", ""),
        "distribution_type": "WWW:LINK",
        "distribution_name": record.get("title", ""),
        "distribution_function": "download",
    })
    return {key: {"value": value} for key, value in flat.items()}


# pygeometa declares the gml prefix with the pre-3.2 namespace, but the ISO 19139 (2007)
# schemas used for validation (and INSPIRE validators) expect GML 3.2. The only GML element
# written is the temporal extent's gml:TimePeriod, which already carries the gml:id GML 3.2
# requires, so declaring the 3.2 namespace is enough to make it valid.
OLD_GML_NS = 'xmlns:gml="http://www.opengis.net/gml"'
GML_32_NS = 'xmlns:gml="http://www.opengis.net/gml/3.2"'


def _add_optional_sections(mcf: dict, engine_input: dict) -> None:
    """Adds the parts the engine's mapper (iso_mapping.py) does not write: topic category,
    time period and lineage. Only when there is a value, so the XML stays XSD-valid."""
    value = lambda key: (engine_input.get(key) or {}).get("value") or ""
    identification = mcf["identification"]

    if value("topic_category"):
        identification["topiccategory"] = [value("topic_category")]

    # ISO 8601 strings that already carry the user's time-zone offset.
    if value("temporal_begin") and value("temporal_end"):
        identification.setdefault("extents", {})["temporal"] = [
            {"begin": value("temporal_begin"), "end": value("temporal_end")}
        ]

    if value("lineage"):
        mcf["dataquality"] = {
            "scope": {"level": value("hierarchylevel") or "dataset"},
            "lineage": {"statement": value("lineage")},
        }


def to_xml(record: dict) -> str:
    """TASK 5: our record -> ISO 19139 XML string.
    The engine's mapper builds the MCF; this adds the optional sections, then pygeometa
    writes the XML (same steps as xml_generation.generate_iso19139_from_dict)."""
    import yaml
    from pygeometa.core import read_mcf
    from pygeometa.schemas.iso19139 import ISO19139OutputSchema
    from .metadata_engine.iso_mapping import map_iso_metadata

    engine_input = _record_to_engine(record)
    mcf = yaml.safe_load(map_iso_metadata(engine_input))
    _add_optional_sections(mcf, engine_input)
    yml = yaml.safe_dump(mcf, sort_keys=False, allow_unicode=True)
    xml = str(ISO19139OutputSchema().write(read_mcf(yml)))
    return xml.replace(OLD_GML_NS, GML_32_NS, 1)


def validate_xml(xml: str) -> list:
    """TASK 5: validate with the engine's XSD check. Returns a list of error strings.
    The engine returns (is_valid, [(message, line), ...])."""
    from .metadata_engine.xml_validation import validate_iso19139

    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "record.xml"
        path.write_text(xml, encoding="utf-8")
        is_valid, errors = validate_iso19139(str(path))

    if is_valid:
        return []
    return [f"line {line}: {message}" if line else str(message) for message, line in errors]
