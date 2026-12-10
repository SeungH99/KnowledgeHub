"""문서 API(API 명세서 3절). 쓰기는 모두 ADMIN이고 Idempotency-Key가 필수다. 역할 판정은 요청마다 AdminScope로 다시 계산해 멱등 재생 앞에서 한다."""

from rest_framework.exceptions import NotFound
from rest_framework.parsers import MultiPartParser
from rest_framework.views import APIView

from config.api_exceptions import InvalidInput
from config.query_params import parse_uuid
from idempotency.service import read_idempotency_key, run_idempotent
from library.documents import access, intake, services, storage
from library.documents.serializers import document_body, job_summary
from library.folders import services as folder_services
from library.folders.authority import admin_authority
from organizations.access import OrganizationScopedMixin
from organizations.models import Role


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
    """202 접수 응답: 문서 상세에 접수한 작업(`job`)을 더한다."""
    return {**document_body(accepted.document), "job": job_summary(accepted.job, accepted.version.version_no)}


def uploaded_file(request):
    uploaded = request.FILES.get("file")
    if uploaded is None:
        raise InvalidInput([{"field": "/file", "message": "file 파트에 파일을 담아 보내세요."}])
    return uploaded


def run_with_stored_original(request, *, membership, stored, **idempotent):
    """원본은 DB 트랜잭션 밖에서 먼저 쓴다. 접수가 거절되거나 예외로 끝나면 이 요청이 새로 쓴 원본을 지운다(고아 원본 방지)."""
    try:
        response = run_idempotent(request, membership=membership, **idempotent)
    except BaseException:
        services.discard_unreferenced_original(membership.org_id, stored)
        raise
    if response.status_code >= 400:
        services.discard_unreferenced_original(membership.org_id, stored)
    return response


class DocumentFile(DocumentApiView):
    parser_classes = [MultiPartParser]

    def post(self, request, org_id, document_id):
        document_id = self.path_id(document_id)
        authority = self.authority()
        folder_services.require_manage(authority)
        key = read_idempotency_key(request)
        document = access.get_visible_document(authority, document_id)
        uploaded = uploaded_file(request)
        validated = intake.validate_upload(uploaded, expected_format=document.format)
        stored = storage.store(self.organization_id, uploaded)

        def work():
            accepted = services.attach_file(authority, document_id, stored, validated.format)
            return 202, accepted_body(accepted)

        return run_with_stored_original(
            request,
            membership=self.membership,
            stored=stored,
            key=key,
            operation="documents.file",
            target_key=str(document_id),
            canonical={"sha256": stored.sha256},
            work=work,
        )
