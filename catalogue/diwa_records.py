"""
Task 9: pygeoapi provider for the DIWA catalogue (OGC API - Records).

pygeoapi's built-in PostgreSQL provider already reads the `catalogue_record` view
(created by api/migrations/0004_catalogue_view.py) and handles bbox, paging and sorting.
This subclass adds what an OGC API - Records catalogue needs on top:

  q         keyword search over title, abstract, keywords, topic and lineage
            (each word must match; case-insensitive)
  datetime  matches records whose time period OVERLAPS the requested one, instead
            of comparing a single timestamp column
  record    each item is shaped as an OGC API - Records record: `time` interval,
            `contacts`, `themes`, and links to the ISO 19139 XML and the data itself

Configured in catalogue/pygeoapi-config.yml with
    name: diwa_records.DiwaRecordsProvider
"""
from datetime import date, datetime

from pygeofilter import ast
from sqlalchemy import and_, true

from pygeoapi.provider.sql import PostgreSQLProvider

ISO_TOPIC_SCHEME = (
    "https://standards.iso.org/iso/19139/resources/gmxCodelists.xml#MD_TopicCategoryCode"
)


def _iso(value):
    return value.isoformat() if isinstance(value, (date, datetime)) else value


def _keyword_filter(q: str):
    """q='lake depth' -> search_text ILIKE '%lake%' AND search_text ILIKE '%depth%'."""
    terms = [t for t in q.replace(",", " ").split() if t]
    if not terms:
        return None
    likes = []
    for term in terms:
        escaped = term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        likes.append(ast.Like(
            lhs=ast.Attribute("search_text"), pattern=f"%{escaped}%", nocase=True,
            wildcard="%", singlechar="_", escapechar="\\", not_=False,
        ))
    combined = likes[0]
    for like in likes[1:]:
        combined = ast.And(combined, like)
    return combined


class DiwaRecordsProvider(PostgreSQLProvider):

    def __init__(self, provider_def):
        super().__init__(provider_def)
        # Where the Django API is reachable from the user's browser (for the XML link).
        self.django_url = provider_def.get("django_url", "http://localhost:8000").rstrip("/")

    def query(self, q=None, filterq=None, **kwargs):
        keyword_filter = _keyword_filter(q) if q else None
        if keyword_filter is not None:
            filterq = ast.And(filterq, keyword_filter) if filterq else keyword_filter
        return super().query(q=None, filterq=filterq, **kwargs)

    def _get_datetime_filter(self, datetime_):
        """Overlap test between the requested period and [time_start, time_end].
        Accepts '2020-01-01', '2020-01-01/2021-01-01', '../2021-01-01', '2020-01-01/..'."""
        if datetime_ in (None, "", "../.."):
            return true()

        start_col = self.table_model.time_start
        end_col = self.table_model.time_end
        if "/" in datetime_:
            begin, end = (part.strip() for part in datetime_.split("/", 1))
        else:
            begin = end = datetime_.strip()

        conditions = []
        if begin not in ("", ".."):
            conditions.append(end_col >= begin)    # record has not ended before the period starts
        if end not in ("", ".."):
            conditions.append(start_col <= end)    # record has started before the period ends
        return and_(*conditions) if conditions else true()

    def _sqlalchemy_to_feature(self, item, crs_transform_out=None, select_properties=[]):
        feature = super()._sqlalchemy_to_feature(item, crs_transform_out, select_properties)
        props = feature["properties"]
        props.pop("search_text", None)

        start, end = props.pop("time_start", None), props.pop("time_end", None)
        if start or end:
            feature["time"] = {"interval": [_iso(start) or "..", _iso(end) or ".."]}
        for key in ("created", "updated"):
            if key in props:
                props[key] = _iso(props[key])

        email = props.pop("contact_email", None)
        if email:
            props["contacts"] = [{"emails": [{"value": email}], "roles": ["pointOfContact"]}]

        topic = props.pop("topic_category", None)
        if topic:
            props["themes"] = [{"concepts": [{"id": topic}], "scheme": ISO_TOPIC_SCHEME}]

        links = feature.setdefault("links", [])
        links.append({
            "rel": "alternate",
            "type": "application/xml",
            "title": "ISO 19139 metadata (XML)",
            "href": f"{self.django_url}/api/v1/records/{feature['id']}/xml/",
        })
        if props.get("access_url"):
            links.append({
                "rel": "enclosure",
                "title": "Dataset",
                "href": props["access_url"],
            })
        return feature
