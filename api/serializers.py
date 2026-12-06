"""
Serializers = the contract between the API, the upload form (task 3),
the QAQC screen (task 4) and the pipeline (tasks 1, 5, 6, 8).
drf-spectacular generates the OpenAPI schema from these.
"""
from rest_framework import serializers

# ISO 19115/19139 MD_TopicCategoryCode
ISO_TOPIC_CATEGORIES = [
    "farming", "biota", "boundaries", "climatologyMeteorologyAtmosphere",
    "economy", "elevation", "environment", "geoscientificInformation",
    "health", "imageryBaseMapsEarthCover", "intelligenceMilitary",
    "inlandWaters", "location", "oceans", "planningCadastre", "society",
    "structure", "transportation", "utilitiesCommunication",
]
PROVENANCE_CHOICES = ["inferred", "user"]
# ISO 19115 CI_RoleCode, for author_role / contact_role
ISO_ROLE_CODES = [
    "resourceProvider", "custodian", "owner", "user", "distributor", "originator",
    "pointOfContact", "principalInvestigator", "processor", "publisher", "author",
]
# ISO 19115 MD_SpatialRepresentationTypeCode
ISO_DATA_TYPES = ["vector", "grid", "textTable", "tin", "stereoModel", "video"]
# ISO 19115 MD_GeometricObjectTypeCode
ISO_GEOMETRY_TYPES = ["complex", "composite", "curve", "point", "solid", "surface"]


class KeywordSerializer(serializers.Serializer):
    keyword = serializers.CharField()
    thesaurus = serializers.CharField(default="GEMET")
    uri = serializers.URLField(required=False, allow_blank=True)


class TemporalExtentSerializer(serializers.Serializer):
    start = serializers.DateTimeField(required=False, allow_null=True)
    end = serializers.DateTimeField(required=False, allow_null=True)
    timezone = serializers.CharField(
        required=False, allow_blank=True, help_text="IANA zone, e.g. Europe/Helsinki"
    )

    def validate(self, attrs):
        start, end = attrs.get("start"), attrs.get("end")
        if start and end and end < start:
            raise serializers.ValidationError("end must not be before start")
        return attrs


class HistogramSerializer(serializers.Serializer):
    """Value distribution for the QAQC screen. counts[i] is the number of values
    between bin_edges[i] and bin_edges[i+1], so there is one more edge than count."""
    bin_edges = serializers.ListField(child=serializers.FloatField(), min_length=2)
    counts = serializers.ListField(child=serializers.IntegerField(min_value=0), min_length=1)

    def validate(self, data):
        if len(data["bin_edges"]) != len(data["counts"]) + 1:
            raise serializers.ValidationError("bin_edges must have one more item than counts")
        if any(b <= a for a, b in zip(data["bin_edges"], data["bin_edges"][1:])):
            raise serializers.ValidationError("bin_edges must be increasing")
        return data


class StatisticsSerializer(serializers.Serializer):
    min = serializers.FloatField(required=False, allow_null=True)
    max = serializers.FloatField(required=False, allow_null=True)
    mean = serializers.FloatField(required=False, allow_null=True)
    nodata = serializers.FloatField(required=False, allow_null=True)
    histogram = HistogramSerializer(required=False)


class DistributionSerializer(serializers.Serializer):
    identifier = serializers.CharField()
    access_url = serializers.URLField()


    def validate_bounding_box_bbox(self, value):
        if value is None:
            return value
        west, south, east, north = value
        if not (-180 <= west <= 180 and -180 <= east <= 180
                and -90 <= south <= 90 and -90 <= north <= 90):
            raise serializers.ValidationError("bbox must be WGS84 lon/lat")
        if south > north:
            raise serializers.ValidationError("south must not exceed north")
        return value


class MetadataContentSerializer(serializers.Serializer):
    """The metadata record itself. Every field is optional here: completeness
    is enforced by gap detection (services.find_gaps), not by the serializer,
    so drafts can be round-tripped through the form."""

    title = serializers.CharField(required=False, allow_blank=True)
    abstract = serializers.CharField(required=False, allow_blank=True)
    contact_email = serializers.EmailField(required=False, allow_blank=True)
    topic_category = serializers.ChoiceField(
        choices=ISO_TOPIC_CATEGORIES, required=False, allow_blank=True
    )
    keywords = KeywordSerializer(many=True, required=False)
    lineage = serializers.CharField(required=False, allow_blank=True)
    crs = serializers.CharField(required=False, allow_null=True, allow_blank=True)
    bounding_box_bbox = serializers.ListField(
        child=serializers.FloatField(), min_length=4, max_length=4,
        required=False, allow_null=True,
        help_text="[west, south, east, north] in WGS84 lon/lat",
    )
    temporal_extent = TemporalExtentSerializer(required=False)
    statistics = StatisticsSerializer(required=False)

    # Inferred by the engine when possible, editable by the user.
    dataset_date = serializers.DateField(
        required=False, allow_null=True,
        help_text="Creation date of the dataset. If empty, the start of temporal_extent is used.",
    )
    format = serializers.CharField(required=False, allow_blank=True,
                                   help_text="File format, e.g. GTiff, LAS, GeoJSON")
    format_version = serializers.CharField(required=False, allow_blank=True)
    data_type = serializers.ChoiceField(choices=ISO_DATA_TYPES, required=False, allow_blank=True,
                                        help_text="ISO spatial representation type")
    geometry_type = serializers.ChoiceField(choices=ISO_GEOMETRY_TYPES, required=False,
                                            allow_blank=True, help_text="For vector data")

    # Optional. Blank values are filled from the server's METADATA_DEFAULTS (.env).
    contact_name = serializers.CharField(required=False, allow_blank=True)
    contact_organization = serializers.CharField(required=False, allow_blank=True)
    contact_role = serializers.ChoiceField(choices=ISO_ROLE_CODES, required=False, allow_blank=True)
    author_name = serializers.CharField(required=False, allow_blank=True)
    author_organization = serializers.CharField(required=False, allow_blank=True)
    author_email = serializers.EmailField(required=False, allow_blank=True)
    author_role = serializers.ChoiceField(choices=ISO_ROLE_CODES, required=False, allow_blank=True)
    rights = serializers.CharField(required=False, allow_blank=True,
                                   help_text="License or use constraints, e.g. CC-BY 4.0")
    language = serializers.CharField(required=False, allow_blank=True,
                                     help_text="Metadata language code, e.g. en, fi")

    distribution = DistributionSerializer(
        read_only=True, help_text="Assigned by the server on submission"
    )
    provenance = serializers.DictField(
        child=serializers.ChoiceField(choices=PROVENANCE_CHOICES),
        required=False,
        help_text="Per-field origin: 'inferred' or 'user'",
    )

    def validate_bounding_box_bbox(self, value):
        if value is None:
            return value
        west, south, east, north = value
        if not (-180 <= west <= 180 and -180 <= east <= 180
                and -90 <= south <= 90 and -90 <= north <= 90):
            raise serializers.ValidationError("bbox must be WGS84 lon/lat")
        if south > north:
            raise serializers.ValidationError("south must not exceed north")
        return value

class GapReportSerializer(serializers.Serializer):
    missing_fields = serializers.ListField(
        child=serializers.CharField(), help_text="Dotted paths, e.g. temporal_extent.start"
    )
    is_complete = serializers.BooleanField()


# infer 
class InferInputSerializer(serializers.Serializer):
    file = serializers.FileField()


class InferResponseSerializer(serializers.Serializer):
    message = serializers.CharField()
    draft_record = MetadataContentSerializer()
    gap_report = GapReportSerializer()


# validate 
class ValidateInputSerializer(serializers.Serializer):
    record = MetadataContentSerializer()


class ValidateResponseSerializer(serializers.Serializer):
    is_valid = serializers.BooleanField()
    gap_report = GapReportSerializer()
    schema_errors = serializers.ListField(child=serializers.CharField())


# submit 
class SubmitInputSerializer(serializers.Serializer):
    record = MetadataContentSerializer()
    # Task 4: the user must confirm location, time and values on the QAQC screen.
    # The confirmation (who, when, which version) is stored with the record history.
    qaqc_confirmed = serializers.BooleanField(
        default=False,
        help_text="Must be true: the user confirmed the record on the QAQC screen.",
    )

    def validate_qaqc_confirmed(self, value):
        if not value:
            raise serializers.ValidationError(
                "Confirm location, time and values on the QAQC screen before submitting."
            )
        return value


class SubmitResponseSerializer(serializers.Serializer):
    message = serializers.CharField()
    record_id = serializers.UUIDField()
    version = serializers.IntegerField()
    identifier = serializers.CharField()
    access_url = serializers.URLField()


# retrieval
class RecordSerializer(serializers.Serializer):
    # Assumes task 8 models: MetadataRecord(id, status, current_version,
    # content JSON, created_at, updated_at). Adjust `source` once they exist.
    id = serializers.UUIDField(read_only=True)
    status = serializers.CharField(read_only=True)
    current_version = serializers.IntegerField(read_only=True)
    record = MetadataContentSerializer(source="content", read_only=True)
    created_at = serializers.DateTimeField(read_only=True)
    updated_at = serializers.DateTimeField(read_only=True)


class ErrorSerializer(serializers.Serializer):
    error = serializers.CharField()
    