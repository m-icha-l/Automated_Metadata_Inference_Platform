"""
Task 9: the `catalogue_record` view that pygeoapi serves as an OGC API - Records collection.

It shows only APPROVED records, one row each, with the JSON record flattened into the
columns the catalogue searches and displays. pygeoapi reads it through
catalogue/diwa_records.py. If MetadataRecord or the record JSON changes shape,
update this view in a new migration.
"""
from django.db import migrations

CREATE_VIEW = r"""
CREATE VIEW catalogue_record AS
SELECT
    r.id::text                                          AS id,
    r.identifier                                        AS identifier,
    'dataset'                                           AS type,
    r.content->>'title'                                 AS title,
    r.content->>'abstract'                              AS description,
    ARRAY(SELECT k->>'keyword' FROM jsonb_array_elements(kw.list) k)
                                                        AS keywords,
    r.content->>'topic_category'                        AS topic_category,
    r.content->>'crs'                                   AS crs,
    (r.content->'temporal_extent'->>'start')::timestamptz AS time_start,
    (r.content->'temporal_extent'->>'end')::timestamptz   AS time_end,
    r.content->'temporal_extent'->>'timezone'           AS timezone,
    r.content->>'contact_email'                         AS contact_email,
    r.access_url                                        AS access_url,
    r.current_version                                   AS version,
    r.created_at                                        AS created,
    r.updated_at                                        AS updated,
    r.footprint                                         AS footprint,
    -- What the q parameter searches: title, abstract, keywords, topic, lineage.
    lower(concat_ws(' ',
        r.content->>'title',
        r.content->>'abstract',
        (SELECT string_agg(k->>'keyword', ' ') FROM jsonb_array_elements(kw.list) k),
        r.content->>'topic_category',
        r.content->>'lineage'
    ))                                                  AS search_text
FROM api_metadatarecord r
CROSS JOIN LATERAL (
    SELECT CASE WHEN jsonb_typeof(r.content->'keywords') = 'array'
                THEN r.content->'keywords' ELSE '[]'::jsonb END AS list
) kw
WHERE r.status = 'APPROVED';
"""


class Migration(migrations.Migration):

    dependencies = [
        ("api", "0003_remove_recordversion_provenance"),
    ]

    operations = [
        migrations.RunSQL(CREATE_VIEW, reverse_sql="DROP VIEW IF EXISTS catalogue_record;"),
    ]
