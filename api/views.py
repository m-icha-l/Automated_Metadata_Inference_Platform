import logging
import os
import re
import tempfile
from pathlib import Path
from typing import cast

from django.conf import settings
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework import generics, parsers, status
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from . import services
from .models import MetadataRecord  # task 8
from .serializers import (
    ErrorSerializer,
    InferInputSerializer,
    InferResponseSerializer,
    RecordSerializer,
    SubmitInputSerializer,
    SubmitResponseSerializer,
    ValidateInputSerializer,
    ValidateResponseSerializer,
)

logger = logging.getLogger(__name__)

EMPTY = (None, "", [], {})


def _gap_report(gaps):
    return {"missing_fields": gaps, "is_complete": not gaps}


def _mark_provenance(record: dict, default: str) -> dict:
    """Fields without a provenance tag get `default` ('inferred' for infer,
    'user' for API clients, which supplied the values themselves)."""
    prov = dict(record.get("provenance") or {})
    for key, value in record.items():
        if key not in ("provenance", "distribution") and value not in EMPTY:
            prov.setdefault(key, default)
    return {**record, "provenance": prov}


class InferMetadataView(APIView):
    """POST /api/v1/infer/ : upload a file, get a draft record and gap report.

    Flow:
      1. check login (permission_classes), file size and file extension
      2. save the upload to a temporary folder (deleted when done)
      3. services.infer -> engine_adapters.infer -> metadata_engine.inference.infer_metadata
           metadata_extraction picks the extractor: point cloud / vector / raster
           detect_gaps marks every field {"value": ..., "status": "inferred"|"missing"}
         engine_adapters.engine_to_record turns that into our record format
      4. tag the found fields as 'inferred' (provenance)
      5. return the draft record + the list of required fields still missing
    """
    permission_classes = [IsAuthenticated]
    parser_classes = [parsers.MultiPartParser, parsers.FormParser]

    @extend_schema(
        request={
            "multipart/form-data": {
                "type": "object",
                "properties": {"file": {"type": "string", "format": "binary"}},
                "required": ["file"],
            }
        },
        responses={200: InferResponseSerializer, 400: ErrorSerializer,
                   413: ErrorSerializer},
    )
    def post(self, request):
        # 1) checks: a file was sent, it is not too large, and its type is supported
        serializer = InferInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = cast(dict, serializer.validated_data)  # a dict once is_valid() has passed
        upload = data["file"]

        if upload.size > settings.MAX_UPLOAD_MB * 1024 * 1024:
            return Response({"error": f"File too large (limit {settings.MAX_UPLOAD_MB} MB)."},
                            status=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE)
        ext = Path(upload.name).suffix.lower()
        if ext not in services.SUPPORTED_EXTENSIONS:
            return Response({"error": f"Unsupported file type '{ext}'."},
                            status=status.HTTP_400_BAD_REQUEST)

        # 2) GDAL and laspy need a real file on disk. The temporary folder and the file
        #    are deleted when this block ends: the API does not keep uploaded data.
        with tempfile.TemporaryDirectory() as tmpdir:
            # safe file name: no paths or odd characters from the user's file name
            raw_name = Path(upload.name).name
            safe_name = re.sub(r"[^A-Za-z0-9._-]", "_", raw_name) if raw_name else ""
            if not safe_name or safe_name.startswith(".") or not safe_name.lower().endswith(ext):
                safe_name = f"upload{ext}"
            path = os.path.join(tmpdir, safe_name)
            with open(path, "wb") as fh:
                for chunk in upload.chunks():
                    fh.write(chunk)
            # 3) run the metadata engine (engine_adapters.infer). A file the engine
            #    cannot read becomes a 400 with the reason, not a crash.
            try:
                draft = services.infer(path, ext)
            except services.UnreadableFile as e:
                return Response({"error": str(e)}, status=status.HTTP_400_BAD_REQUEST)

        # 4) every value found so far came from the file: tag it 'inferred'
        draft = _mark_provenance(draft, "inferred")
        # 5) draft + gap report: find_gaps lists the REQUIRED_FIELDS that are still empty,
        #    i.e. what the user must fill in on the form
        return Response({
            "message": "Metadata inferred successfully",
            "draft_record": draft,
            "gap_report": _gap_report(services.find_gaps(draft)),
        })


class ValidateMetadataView(APIView):
    """POST /api/v1/validate/ : gap detection + ISO 19139 schema validation.
    Always 200; the result is in `is_valid`, so the form can render it."""
    permission_classes = [IsAuthenticated]

    @extend_schema(
        request=ValidateInputSerializer,
        responses={200: ValidateResponseSerializer},
    )
    def post(self, request):
        serializer = ValidateInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = cast(dict, serializer.validated_data)
        result = services.check_record(dict(data["record"]))
        return Response({
            "is_valid": result.is_valid,
            "gap_report": _gap_report(result.gaps),
            "schema_errors": result.schema_errors,
        })


class SubmitMetadataView(APIView):
    """POST /api/v1/submit/ : same gate as /validate/, then identifier + storage.

    Flow:
      1. SubmitInputSerializer: field types, ISO code lists, qaqc_confirmed must be true
      2. tag fields without a tag as 'user' (provenance)
      3. services.check_record: gaps -> to_xml -> validate_xml (the same check /validate/ uses)
      4. identifiers.assign_identifier, then check_record again (the XML now has the identifier)
      5. storage.store_record: ONE transaction: record + version 1 + provenance + QAQC confirmation
    """
    permission_classes = [IsAuthenticated]

    @extend_schema(
        request=SubmitInputSerializer,
        responses={201: SubmitResponseSerializer, 422: ValidateResponseSerializer,
                   501: ErrorSerializer},
    )
    def post(self, request):
        # 1) input checks: field types, ISO code lists (roles, data types...), histogram
        #    shape, and qaqc_confirmed must be true. Anything wrong -> 400 with the field.
        serializer = SubmitInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        # 2) fields the UI already tagged keep their tag ('inferred' from /infer/);
        #    the rest were typed by the user, so they become 'user'
        data = cast(dict, serializer.validated_data)
        record = _mark_provenance(dict(data["record"]), "user")
        record.pop("distribution", None)  # server-assigned only

        # 3) the gate: gaps + schema. Cannot be skipped by API clients.
        #    check_record = find_gaps -> to_xml -> validate_xml (XSD). Failure -> 422,
        #    nothing is stored.
        result = services.check_record(record)
        if not result.is_valid:
            return Response({
                "is_valid": False,
                "gap_report": _gap_report(result.gaps),
                "schema_errors": result.schema_errors,
            }, status=status.HTTP_422_UNPROCESSABLE_ENTITY)

        # 4) identifier + data link (identifiers.py, values from .env). They go into the
        #    XML's distribution info, so re-check the XML with them in it.
        record["distribution"] = services.assign_identifier(record)
        result = services.check_record(record)
        if not result.is_valid:
            logger.error("Record became invalid after identifier assignment: %s",
                         result.schema_errors)
            return Response({"error": "Internal error while finalising the record."},
                            status=status.HTTP_500_INTERNAL_SERVER_ERROR)

        # 5) store_record (task 8) does version + provenance + QAQC + audit atomically:
        #    one database transaction, so a failure leaves no half-stored record.
        #    request.user is saved as who created and who confirmed it.
        stored = services.store_record(
            record, cast(str, result.xml), request.user,  # set: the check passed
            data["qaqc_confirmed"],
        )
        return Response({
            "message": "Metadata successfully submitted and stored.",
            "record_id": stored.id,
            "version": stored.current_version,
            "identifier": record["distribution"]["identifier"],
            "access_url": record["distribution"]["access_url"],
        }, status=status.HTTP_201_CREATED)


class RecordPagination(PageNumberPagination):
    page_size = 50
    page_size_query_param = "page_size"
    max_page_size = 200


# The record list and detail need login; the XML (RecordXmlView) and the catalogue are public.
class RecordListView(generics.ListAPIView):
    """GET /api/v1/records/ : approved records only, paginated."""
    permission_classes = [IsAuthenticated]
    serializer_class = RecordSerializer
    pagination_class = RecordPagination
    queryset = MetadataRecord.objects.filter(status="APPROVED").order_by("-created_at")


class RecordDetailView(generics.RetrieveAPIView):
    """GET /api/v1/records/<uuid>/"""
    permission_classes = [IsAuthenticated]
    serializer_class = RecordSerializer
    queryset = MetadataRecord.objects.filter(status="APPROVED")
    lookup_field = "id"
    lookup_url_kwarg = "record_id"


class RecordXmlView(APIView):
    """GET /api/v1/records/<uuid>/xml/ : the record's ISO 19139 XML.

    Public, like the catalogue (task 9) that links to it as each record's alternate
    representation: only APPROVED (published) records are served."""
    permission_classes = [AllowAny]

    @extend_schema(responses={(200, "application/xml"): OpenApiResponse(
        description="ISO 19139 XML document")})
    def get(self, request, record_id):
        record = get_object_or_404(MetadataRecord, id=record_id, status="APPROVED")
        response = HttpResponse(record.xml_content, content_type="application/xml; charset=utf-8")
        response["Content-Disposition"] = f'inline; filename="{record.id}.xml"'
        return response
