"""활성 전환 트랜잭션과 실패 닫기(시스템 아키텍처 5.3 "활성화 트랜잭션", 6.1 잠금 순서 `Document -> IndexJob`).

파싱, HTML 변환, 정화, 임베딩, 청크 쓰기는 이 트랜잭션 밖에서 끝나 있다. 여기서는 Document, IndexJob 순서로 행을 잠그고 아래를 검사한다.
- 임대: 작업이 RUNNING이고 `lease_token`이 내 토큰이다. 아니면 이 작업은 이제 다른 워커(또는 최대 시도 닫기)의 것이라 아무것도 쓰지 않는다(LEASE_LOST).
  임대 시각이 지났어도 아무도 이어받지 않았으면 토큰이 맞으므로 끝낼 수 있다(만료는 "다시 가져가도 된다"는 뜻일 뿐이다).
- 문서가 지워지지 않았다(DOCUMENT_DELETED), 이 작업이 문서의 현재 목표다(STALE_TARGET).
통과하면 이전 활성 버전이 다른 버전이면 SUPERSEDED, 이 버전을 ACTIVE로 하고 Document의 활성 포인터 쌍과 작업 READY를 같은 트랜잭션에서 쓴다.
검사에서 걸리면 작업은 FAILED(사유 코드)이고 활성 포인터는 바뀌지 않는다. 그 작업이 쓴 청크는 포인터가 아니므로 검색에 보이지 않는다(정리는 나중).

공개 문구와 next_action은 작업 실패 코드 표(library/documents/failures.py)에서 읽는다. 파서가 낸 원문 오류 문구는 작업 행에 두지 않는다(운영 로그에만).
"""

from django.db import transaction
from django.db.models import F
from django.db.models.functions import Coalesce, Now

from library.documents import failures
from library.documents.models import Document, DocumentVersion, IndexJob, JobStatus, VersionStatus

ACTIVATED = "ACTIVATED"
LEASE_LOST = "LEASE_LOST"
STALE_TARGET = "STALE_TARGET"
DOCUMENT_DELETED = "DOCUMENT_DELETED"

_BEFORE_ACTIVATION = (VersionStatus.UPLOADED, VersionStatus.VALIDATED, VersionStatus.INDEXING)


def _lock(claim):
    """Document -> IndexJob 순서로 잠근다. 임대를 잃었으면 (document, None)이다."""
    document = Document.objects.select_for_update().get(pk=claim.document_id)
    job = IndexJob.objects.select_for_update().get(pk=claim.job_id)
    if job.status != JobStatus.RUNNING or job.lease_token != claim.token:
        return document, None
    return document, job


def settle_version(document, job_id, version_id, code):
    """실패로 닫힌 작업의 버전을 정리한다. 실패를 닫는 모든 경로(활성 전환 검사, 처리 실패, 최대 시도 WORKER_LOST)가 이 함수 하나를 쓴다.

    - 활성이었거나 교체된 버전은 그대로다(수동 재색인이 실패해도 검색은 유지된다).
    - 이 작업이 문서의 현재 목표면 버전은 FAILED(재시도가 같은 버전을 다시 쓴다).
    - 목표에서 밀렸거나 문서가 지워졌으면 DISCARDED(INDEXING으로 남지 않는다). 현재 활성 버전이거나 현재 목표 작업의 버전이면 건드리지 않는다.
    """
    version = DocumentVersion.objects.get(pk=version_id)
    if version.status not in _BEFORE_ACTIVATION:
        return
    is_target = document.deleted_at is None and document.target_index_job_id == job_id
    if is_target:
        DocumentVersion.objects.filter(pk=version.pk).update(status=VersionStatus.FAILED, failure_code=code)
        return
    target_version_id = None
    if document.target_index_job_id is not None:
        target_version_id = IndexJob.objects.filter(pk=document.target_index_job_id).values_list("version_id", flat=True).first()
    if version.pk not in (document.active_version_id, target_version_id):
        DocumentVersion.objects.filter(pk=version.pk).update(status=VersionStatus.DISCARDED)


def _close_failed(document, job, code):
    _, next_action = failures.failure_info(code)
    IndexJob.objects.filter(pk=job.pk).update(status=JobStatus.FAILED, failure_code=code, next_action=next_action, finished_at=Now())
    settle_version(document, job.pk, job.version_id, code)


@transaction.atomic
def activate(claim, *, html_storage_key):
    """활성 전환을 시도하고 ACTIVATED, STALE_TARGET, DOCUMENT_DELETED, LEASE_LOST 중 하나를 돌려준다."""
    document, job = _lock(claim)
    if job is None:
        return LEASE_LOST
    if document.deleted_at is not None:
        _close_failed(document, job, DOCUMENT_DELETED)
        return DOCUMENT_DELETED
    if document.target_index_job_id != job.pk:
        _close_failed(document, job, STALE_TARGET)
        return STALE_TARGET

    previous_id = document.active_version_id
    if previous_id is not None and previous_id != job.version_id:
        DocumentVersion.objects.filter(pk=previous_id, status=VersionStatus.ACTIVE).update(status=VersionStatus.SUPERSEDED)
    DocumentVersion.objects.filter(pk=job.version_id).update(
        status=VersionStatus.ACTIVE,
        activated_at=Coalesce(F("activated_at"), Now()),
        html_storage_key=html_storage_key,
        failure_code=None,
    )
    Document.objects.filter(pk=document.pk).update(active_version_id=job.version_id, active_index_job_id=job.pk, updated_at=Now())
    IndexJob.objects.filter(pk=job.pk).update(status=JobStatus.READY, finished_at=Now())
    return ACTIVATED


@transaction.atomic
def fail(claim, code):
    """작업을 실패 코드로 닫는다. 임대를 잃었으면 아무것도 쓰지 않고 False를 돌려준다."""
    document, job = _lock(claim)
    if job is None:
        return False
    _close_failed(document, job, code)
    return True
