"""작업 API(API 명세서 3절 jobs 행). 작업은 소속 문서의 관리 범위를 따른다: 보이지 않는 문서의 작업은 없는 작업과 같은 404다."""

from rest_framework.exceptions import NotFound
from rest_framework.response import Response

from config.api_exceptions import InvalidInput
from config.pagination import PagePagination
from config.query_params import parse_uuid
from idempotency.models import IdempotencyRecord
from idempotency.service import read_idempotency_key, run_idempotent
from library.documents import access, services
from library.documents.models import IndexJob
from library.documents.serializers import job_body
from library.documents.views import DocumentApiView, accepted_body
from library.folders import services as folder_services


def _visible_job(authority, job_id):
    job = IndexJob.objects.select_related("version").filter(org_id=authority.org_id, id=job_id).first()
    if job is None or not access.visible_documents(authority).filter(id=job.document_id).exists():
        raise NotFound()
    return job


class DocumentJobList(DocumentApiView):
    def get(self, request, org_id, document_id):
        authority = self.authority()
        document = access.get_visible_document(authority, self.path_id(document_id))
        queryset = IndexJob.objects.filter(org_id=document.org_id, document_id=document.id).select_related("version")
        paginator = PagePagination()
        page = paginator.paginate_queryset(queryset.order_by("-queued_at", "-id"), request, view=self)
        return paginator.get_paginated_response([job_body(job, job.version.version_no) for job in page])


class JobCollection(DocumentApiView):
    def get(self, request, org_id):
        """`?idempotency_key=` : 본인이 보낸 키로 만든 작업을 모두 찾는다. 접수 응답을 잃었을 때 결과를 먼저 확인하는 경로다(8절 5항)."""
        authority = self.authority()
        raw = request.query_params.get("idempotency_key")
        key = parse_uuid(raw) if raw else None
        if key is None:
            raise InvalidInput([{"field": "/idempotency_key", "message": "본인이 보낸 요청 키(UUID)를 보내세요."}])
        # 멱등 범위가 작업+대상+키라 같은 키의 202 기록이 여럿일 수 있다. 계약: 그 키로 만든 보이는 작업을 모두 queued_at DESC, id DESC로 돌려준다.
        records = IdempotencyRecord.objects.filter(
            org_id=authority.org_id, user_id=authority.user_id, key=key, response_status=202
        ).values_list("response_body", flat=True)
        job_ids = {parse_uuid(((body or {}).get("job") or {}).get("id", "")) for body in records} - {None}
        jobs = (
            IndexJob.objects.select_related("version")
            .filter(org_id=authority.org_id, id__in=job_ids, document_id__in=access.visible_documents(authority).values("id"))
            .order_by("-queued_at", "-id")
        )
        paginator = PagePagination()
        page = paginator.paginate_queryset(jobs, request, view=self)
        return paginator.get_paginated_response([job_body(job, job.version.version_no) for job in page])


class JobDetail(DocumentApiView):
    def get(self, request, org_id, job_id):
        job = _visible_job(self.authority(), self.path_id(job_id))
        return Response(job_body(job, job.version.version_no))


class JobRetry(DocumentApiView):
    def post(self, request, org_id, job_id):
        job_id = self.path_id(job_id)
        authority = self.authority()
        folder_services.require_manage(authority)
        key = read_idempotency_key(request)
        _visible_job(authority, job_id)

        def work():
            return 202, accepted_body(services.retry_job(authority, job_id))

        return run_idempotent(
            request,
            key=key,
            membership=self.membership,
            operation="jobs.retry",
            target_key=str(job_id),
            canonical={},
            work=work,
        )
