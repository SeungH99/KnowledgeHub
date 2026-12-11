"""문서 API(API 명세서 3절). 쓰기는 모두 ADMIN이고 Idempotency-Key가 필수다. 역할 판정은 요청마다 AdminScope로 다시 계산해 멱등 재생 앞에서 한다."""

from django.db.models import Q
from django.utils import timezone
from rest_framework.exceptions import NotFound, PermissionDenied
from rest_framework.parsers import MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView

from config.api_exceptions import InvalidInput
from config.pagination import PagePagination
from config.query_params import parse_uuid
from config.timeformat import iso
from idempotency.service import read_idempotency_key, run_idempotent
from library.documents import access, intake, services, storage
from library.documents.models import Document, JobStatus
from library.documents.serializers import (
    CreateDocumentSerializer,
    UpdateDocumentSerializer,
    document_bodies,
    document_body,
    job_body,
)
from library.folders import services as folder_services
from library.folders.authority import admin_authority
from library.formats.names import FORMAT_NAMES
from organizations.access import ANY_ROLE, OrganizationScopedMixin
from organizations.models import Role
from search.api import allowed_documents
from search.scope import AccessScope


class DocumentApiView(OrganizationScopedMixin, APIView):
    allowed_roles = (Role.ADMIN,)

    def authority(self):
        return admin_authority(self.membership)

    @staticmethod
    def path_id(raw):
        """경로의 ID. 형식이 틀리면 없는 대상과 같은 404다."""
        parsed = parse_uuid(raw)
        if parsed is None:
            raise NotFound()
        return parsed


def accepted_body(accepted):
    """202 접수 응답: 문서 상세에 접수한 작업(`job`)과 그 버전(`version`)을 더한다."""
    return {
        **document_body(accepted.document),
        "job": job_body(accepted.job, accepted.version.version_no),
        "version": {"id": str(accepted.version.id), "version_no": accepted.version.version_no},
    }


def uploaded_file(request):
    uploaded = request.FILES.get("file")
    if uploaded is None:
        raise InvalidInput([{"field": "/file", "message": "file 파트에 파일을 담아 보내세요."}])
    return uploaded


def run_with_stored_original(request, *, membership, holder, **idempotent):
    """원본은 DB 트랜잭션 밖에서 먼저 쓴다. 접수가 거절되거나 예외로 끝나면 이 요청이 새로 쓴 원본을 지운다(고아 원본 방지).

    holder["stored"]는 접수 트랜잭션이 `storage.pin`으로 원본을 다시 썼으면 created=True인 값으로 바뀐다. 정리는 마지막 값을 쓴다.
    """
    try:
        response = run_idempotent(request, membership=membership, **idempotent)
    except BaseException:
        services.discard_unreferenced_original(membership.org_id, holder["stored"])
        raise
    if response.status_code >= 400:
        services.discard_unreferenced_original(membership.org_id, holder["stored"])
    return response


class DocumentUpload(DocumentApiView):
    """파일을 받아 접수하는 경로의 공통 흐름: 키 -> 문서 확인(404) -> 동기 검증 -> 원본 저장 -> 멱등 서비스 안의 접수 트랜잭션."""

    parser_classes = [MultiPartParser]
    operation = None  # 멱등 작업 이름
    service = None  # services의 접수 함수(authority, document_id, stored, file_format) -> Accepted

    def post(self, request, org_id, document_id):
        document_id = self.path_id(document_id)
        authority = self.authority()
        folder_services.require_manage(authority)
        key = read_idempotency_key(request)
        document = access.get_visible_document(authority, document_id)
        uploaded = uploaded_file(request)
        validated = intake.validate_upload(uploaded, expected_format=document.format)
        stored = storage.store(self.organization_id, uploaded)
        holder = {"stored": stored}
        accept = getattr(services, self.service)

        def work():
            holder["stored"] = storage.pin(self.organization_id, stored, uploaded)
            return 202, accepted_body(accept(authority, document_id, holder["stored"], validated.format))

        return run_with_stored_original(
            request,
            membership=self.membership,
            holder=holder,
            key=key,
            operation=self.operation,
            target_key=str(document_id),
            canonical={"sha256": stored.sha256},
            work=work,
        )


class DocumentFile(DocumentUpload):
    operation = "documents.file"
    service = "attach_file"


class DocumentVersions(DocumentUpload):
    operation = "documents.versions"
    service = "add_version"


class DocumentReindex(DocumentApiView):
    def post(self, request, org_id, document_id):
        document_id = self.path_id(document_id)
        authority = self.authority()
        folder_services.require_manage(authority)
        key = read_idempotency_key(request)
        access.get_visible_document(authority, document_id)

        def work():
            return 202, accepted_body(services.reindex_document(authority, document_id))

        return run_idempotent(
            request,
            key=key,
            membership=self.membership,
            operation="documents.reindex",
            target_key=str(document_id),
            canonical={},
            work=work,
        )


def _filter_documents(queryset, params, managed=None):
    """목록의 선택 필터. 모양이 틀린 값은 400이고, 없는·숨은·다른 조직 folder_id는 빈 범위와 같은 응답(빈 목록)이다.

    job_status는 ADMIN만이고 관리 범위 안 문서에만 걸린다(managed가 그 QuerySet). 열람할 수 있을 뿐인 문서의 작업 상태를 거르기로 드러내지 않는다."""
    raw_folder = params.get("folder_id")
    if raw_folder is not None:
        folder_id = parse_uuid(raw_folder)
        if folder_id is None:
            raise InvalidInput([{"field": "/folder_id", "message": "UUID 형식이어야 합니다."}])
        queryset = queryset.filter(folder_id=folder_id)
    raw_format = params.get("format")
    if raw_format is not None:
        if raw_format not in FORMAT_NAMES:
            raise InvalidInput([{"field": "/format", "message": f"{', '.join(FORMAT_NAMES)} 중 하나여야 합니다."}])
        queryset = queryset.filter(format=raw_format)
    raw_status = params.get("job_status")
    if raw_status is not None:
        if raw_status not in JobStatus.values:
            raise InvalidInput([{"field": "/job_status", "message": f"{', '.join(JobStatus.values)} 중 하나여야 합니다."}])
        queryset = queryset.filter(pk__in=managed.values("pk"), target_index_job__status=raw_status)
    return queryset


def _reader_item(document):
    return {
        "id": str(document.id),
        "title": document.title,
        "format": document.format,
        "folder_id": str(document.folder_id),
        "updated_at": iso(document.updated_at),
    }


class DocumentCollection(DocumentApiView):
    """GET documents/. ADMIN: 관리 범위 안 문서(저장 전·파일 대기는 만든 사람과 ORG_ALL) 합집합 열람할 수 있는 READY 문서.
    MEMBER·DEMO: 열람할 수 있는 READY 문서만(`search.allowed_documents`), 항목은 id, title, format, folder_id, updated_at뿐이다."""

    allowed_roles = ANY_ROLE

    def get(self, request, org_id):
        readable = allowed_documents(AccessScope(org_id=self.organization_id, user_id=request.user.id))
        params = request.query_params
        paginator = PagePagination()
        if self.membership.role != Role.ADMIN:
            if "job_status" in params:
                raise PermissionDenied()
            page = paginator.paginate_queryset(_filter_documents(readable, params).order_by("-updated_at", "-id"), request, view=self)
            return paginator.get_paginated_response([_reader_item(document) for document in page])
        managed = access.visible_documents(self.authority())
        union = Document.objects.filter(Q(pk__in=managed.values("pk")) | Q(pk__in=readable.values("pk")))
        page = paginator.paginate_queryset(_filter_documents(union, params, managed).order_by("-updated_at", "-id"), request, view=self)
        managed_ids = set(managed.filter(pk__in=[document.id for document in page]).values_list("pk", flat=True))
        bodies = []
        for document, item in zip(page, document_bodies(page), strict=True):
            if document.id in managed_ids:
                bodies.append({**item, "can_manage": True})
            else:
                # 관리 범위 밖이지만 열람할 수 있는 문서는 MEMBER와 같은 5개 필드뿐이다(열람 부서, 상태, 작업 같은 관리 정보를 싣지 않는다).
                # can_manage가 false면 GET documents/{id}/(관리 범위 안만)가 404라 화면이 상세로 잇지 않는다.
                bodies.append(_reader_item(document) | {"can_manage": False})
        return paginator.get_paginated_response(bodies)


class FolderDocuments(DocumentApiView):
    """POST folders/{folder_id}/documents/: 새 문서 만들기. 이름 확정(Enter) 때 한 번 부른다. 같은 키 두 번에 문서는 하나다(확장 D59)."""

    def post(self, request, org_id, folder_id):
        folder_id = self.path_id(folder_id)
        authority = self.authority()
        folder_services.require_manage(authority)
        key = read_idempotency_key(request)
        serializer = CreateDocumentSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        def work():
            document = services.create_document(authority, folder_id, data["title"], data["format"])
            return 201, document_body(document)

        return run_idempotent(
            request,
            key=key,
            membership=self.membership,
            operation="folders.documents.create",
            target_key=str(folder_id),
            canonical={"title": data["title"], "format": data["format"]},
            work=work,
        )


class DocumentDiscard(DocumentApiView):
    """POST documents/{id}/discard/: 저장 전 문서 버리기(만든 사람 또는 ORG_ALL, 확장 D51). 알림·감사 기록은 없다."""

    def post(self, request, org_id, document_id):
        document_id = self.path_id(document_id)
        authority = self.authority()
        folder_services.require_manage(authority)
        key = read_idempotency_key(request)

        def work():
            discarded_id = services.discard_document(authority, document_id)
            return 200, {"id": str(discarded_id), "discarded_at": iso(timezone.now())}

        return run_idempotent(
            request,
            key=key,
            membership=self.membership,
            operation="documents.discard",
            target_key=str(document_id),
            canonical={},
            work=work,
        )


class DocumentDetail(DocumentApiView):
    def get(self, request, org_id, document_id):
        document = access.get_visible_document(self.authority(), self.path_id(document_id))
        return Response(document_body(document))

    def patch(self, request, org_id, document_id):
        document_id = self.path_id(document_id)
        authority = self.authority()
        folder_services.require_manage(authority)
        key = read_idempotency_key(request)
        serializer = UpdateDocumentSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        folder_id = data.get("folder_id")

        def work():
            document = services.update_document(authority, document_id, title=data.get("title"), folder_id=folder_id)
            return 200, document_body(document)

        return run_idempotent(
            request,
            key=key,
            membership=self.membership,
            operation="documents.update",
            target_key=str(document_id),
            canonical={"title": data.get("title"), "folder_id": str(folder_id) if folder_id else None},
            work=work,
        )

    def delete(self, request, org_id, document_id):
        document_id = self.path_id(document_id)
        authority = self.authority()
        folder_services.require_manage(authority)
        key = read_idempotency_key(request)

        def work():
            document = services.delete_document(authority, document_id)
            return 200, {"id": str(document.id), "deleted_at": iso(document.deleted_at)}

        return run_idempotent(
            request,
            key=key,
            membership=self.membership,
            operation="documents.delete",
            target_key=str(document_id),
            canonical={},
            work=work,
        )
