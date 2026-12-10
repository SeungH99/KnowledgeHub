"""문서 서비스(시스템 아키텍처 5.1·5.2·5.4, ERD 4절). 서비스는 호출하는 쪽의 트랜잭션 안에서 돈다(뷰의 멱등 서비스가 연 트랜잭션).

잠금 순서(시스템 아키텍처 6.1): UploadBatch -> Document(id 순). 이 모듈의 서비스는 `Document` 행 하나를 FOR UPDATE로 잠그고 시작한다
(관리 범위와 이름 노출 판정은 같은 쿼리, access.get_visible_document). 내용을 읽지 않는 동작이라 관리 범위만 본다(확장 D33).
"""

from dataclasses import dataclass

from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import NotFound

from config.api_exceptions import ProblemError
from library.documents import access, storage
from library.documents.models import Document, DocumentVersion, IndexJob, JobKind, JobStatus, Lifecycle, VersionSource, VersionStatus
from library.folders.services import require_manage
from library.upload_batch.models import BatchStatus

_REPLACE_FILE = {"next_action": "REPLACE_FILE"}


@dataclass(frozen=True)
class Accepted:
    document: Document
    version: DocumentVersion
    job: IndexJob


def discard_unreferenced_original(org_id, stored):
    """접수가 실패했을 때 이 요청이 새로 쓴 원본을 지운다. 이미 있던 파일이거나 다른 버전이 가리키는 파일은 남긴다."""
    if stored.created and not DocumentVersion.objects.filter(org_id=org_id, storage_key=stored.key).exists():
        storage.delete(stored.key)


def _add_version_and_job(document, authority, stored, *, version_no, kind, retry_of=None):
    """새 DocumentVersion(VALIDATED)과 그 색인 작업(QUEUED)을 만든다. 문서의 목표 포인터와 lifecycle은 호출하는 쪽이 정한다."""
    version = DocumentVersion.objects.create(
        org_id=document.org_id,
        document=document,
        version_no=version_no,
        format=document.format,
        source=VersionSource.UPLOAD,
        status=VersionStatus.VALIDATED,
        storage_key=stored.key,
        sha256=stored.sha256,
        byte_size=stored.byte_size,
        uploaded_by_user_id=authority.user_id,
    )
    job = IndexJob.objects.create(
        org_id=document.org_id,
        document=document,
        version=version,
        kind=kind,
        retry_of_job=retry_of,
        status=JobStatus.QUEUED,
        requested_by_user_id=authority.user_id,
    )
    return version, job


@transaction.atomic
def attach_file(authority, document_id, stored, file_format):
    """파일 대기 문서를 채운다. Document FOR UPDATE 뒤 UPLOAD_PENDING이고 묶음이 취소되지 않았는지 확인하고 첫 버전과 작업을 만든다.

    다른 상태면 409 DOCUMENT_STATE_CONFLICT다. 행이 없거나(취소가 먼저 지웠다) 묶음이 취소됐으면 없는 문서와 같은 404다(확장 D44, D61).
    """
    require_manage(authority)
    document = access.get_visible_document(authority, document_id, lock=True)
    if document.lifecycle != Lifecycle.UPLOAD_PENDING:
        raise ProblemError("DOCUMENT_STATE_CONFLICT")
    if document.upload_batch_id is not None and document.upload_batch.status == BatchStatus.CANCELLED:
        raise NotFound()
    if document.format != file_format:
        raise ProblemError("FORMAT_MISMATCH", extra=_REPLACE_FILE)
    version, job = _add_version_and_job(document, authority, stored, version_no=1, kind=JobKind.INITIAL)
    Document.objects.filter(pk=document.pk).update(
        lifecycle=Lifecycle.READY, target_index_job_id=job.id, updated_at=timezone.now()
    )
    document.refresh_from_db()
    return Accepted(document=document, version=version, job=job)
