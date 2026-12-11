"""문서 서비스(시스템 아키텍처 5.1·5.2·5.4, ERD 4절). 서비스는 호출하는 쪽의 트랜잭션 안에서 돈다(뷰의 멱등 서비스가 연 트랜잭션).

잠금 순서(시스템 아키텍처 6.1): UploadBatch -> Document(id 순). 이 모듈의 서비스는 `Document` 행 하나를 FOR UPDATE로 잠그고 시작한다
(관리 범위와 이름 노출 판정은 같은 쿼리, access.get_visible_document). 내용을 읽지 않는 동작이라 관리 범위만 본다(확장 D33).
"""

from dataclasses import dataclass
from pathlib import PurePath

from django.db import transaction
from django.db.models import Max
from django.utils import timezone
from rest_framework.exceptions import NotFound

from config.api_exceptions import InvalidInput, ProblemError
from library.documents import access, failures, storage
from library.documents.models import (
    Document,
    DocumentDepartment,
    DocumentVersion,
    IndexJob,
    JobKind,
    JobStatus,
    Lifecycle,
    VersionSource,
    VersionStatus,
)
from library.editing import capabilities
from library.editing.models import EditLease, EditorDraft
from library.folders import services as folder_services
from library.folders.scope import effective_default_scope
from library.folders.services import require_manage
from library.formats import registry
from library.upload_batch.models import BatchStatus

_REPLACE_FILE = {"next_action": "REPLACE_FILE"}


@dataclass(frozen=True)
class Accepted:
    document: Document
    version: DocumentVersion
    job: IndexJob


def discard_unreferenced_original(org_id, stored):
    """접수가 실패했을 때 이 요청이 새로 쓴 원본을 지운다. 이미 있던 파일이거나 다른 버전이 가리키는 파일은 남긴다. stored가 None이면 쓴 파일이 없다."""
    if stored is None or not stored.created:
        return
    with transaction.atomic():
        storage.lock_original(stored.key)
        if not DocumentVersion.objects.filter(org_id=org_id, storage_key=stored.key).exists():
            storage.delete(stored.key)


def _add_version_and_job(document, authority, stored, *, version_no, kind, source=VersionSource.UPLOAD):
    """새 DocumentVersion(VALIDATED)과 그 색인 작업(QUEUED)을 만든다. 문서의 목표 포인터와 lifecycle은 호출하는 쪽이 정한다."""
    version = DocumentVersion.objects.create(
        org_id=document.org_id,
        document=document,
        version_no=version_no,
        format=document.format,
        source=source,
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


def _retarget(document, new_job):
    """문서의 목표를 새 작업으로 바꾼다. 이전 목표 버전이 활성 버전이 아니고 아직 활성화 전이면 DISCARDED로 한다(시스템 아키텍처 5.4).

    이전 목표의 작업 행은 그대로 둔다. 목표가 아니게 된 작업은 끝나도 활성화하지 못한다(워커의 활성 전환 검사, 이슈 6).
    """
    previous_id = document.target_index_job_id
    if previous_id is not None and previous_id != new_job.id:
        previous = IndexJob.objects.select_related("version").get(id=previous_id)
        discardable = (VersionStatus.UPLOADED, VersionStatus.VALIDATED, VersionStatus.INDEXING)
        if (
            previous.version_id != document.active_version_id
            and previous.version_id != new_job.version_id
            and previous.version.status in discardable
        ):
            DocumentVersion.objects.filter(pk=previous.version_id).update(status=VersionStatus.DISCARDED)
    Document.objects.filter(pk=document.pk).update(target_index_job_id=new_job.id, updated_at=timezone.now())


def add_editor_version(authority, document, stored):
    """편집기 [저장]이 만든 원본(`stored`)을 문서의 새 버전으로 접수한다. document는 호출하는 쪽이 FOR UPDATE로 잠근 행이다.

    새 DocumentVersion(source = EDITOR, VALIDATED)과 색인 작업(QUEUED)을 만들고 업로드 접수와 같은 길로 목표를 바꾼다: 첫 저장(저장 전 문서)은
    INITIAL 작업이고 문서를 READY로 올리며, 그 뒤는 REPLACE 작업이고 활성 버전은 색인이 끝날 때까지 그대로다. 워커가 큐 행을 가져가 색인한다.
    """
    latest = DocumentVersion.objects.filter(document_id=document.id).aggregate(latest=Max("version_no"))["latest"] or 0
    first = document.lifecycle == Lifecycle.DRAFT
    kind = JobKind.INITIAL if first else JobKind.REPLACE
    version, job = _add_version_and_job(document, authority, stored, version_no=latest + 1, kind=kind, source=VersionSource.EDITOR)
    if first:
        Document.objects.filter(pk=document.pk).update(lifecycle=Lifecycle.READY, target_index_job_id=job.id, updated_at=timezone.now())
    else:
        _retarget(document, job)
    document.refresh_from_db()
    return Accepted(document=document, version=version, job=job)


def _lock_ready_document(authority, document_id):
    document = access.get_visible_document(authority, document_id, lock=True)
    if document.lifecycle != Lifecycle.READY:
        raise ProblemError("DOCUMENT_STATE_CONFLICT")
    return document


@transaction.atomic
def add_version(authority, document_id, stored, file_format):
    """새 버전(교체): 새 DocumentVersion(version_no + 1, 문서와 같은 형식만)과 IndexJob(REPLACE), 목표 교체. 활성 버전은 성공 때까지 그대로다."""
    require_manage(authority)
    document = _lock_ready_document(authority, document_id)
    if document.format != file_format:
        raise ProblemError("FORMAT_MISMATCH", extra=_REPLACE_FILE)
    latest = DocumentVersion.objects.filter(document_id=document.id).aggregate(latest=Max("version_no"))["latest"] or 0
    version, job = _add_version_and_job(document, authority, stored, version_no=latest + 1, kind=JobKind.REPLACE)
    _retarget(document, job)
    document.refresh_from_db()
    return Accepted(document=document, version=version, job=job)


@transaction.atomic
def reindex_document(authority, document_id):
    """수동 재색인: 활성 버전에 새 IndexJob(REINDEX)를 만들고 목표를 바꾼다. 기존 청크 세트는 성공할 때까지 검색에 남는다."""
    require_manage(authority)
    document = _lock_ready_document(authority, document_id)
    if document.active_version_id is None:
        raise ProblemError("DOCUMENT_STATE_CONFLICT")
    version = DocumentVersion.objects.get(pk=document.active_version_id)
    job = IndexJob.objects.create(
        org_id=document.org_id,
        document=document,
        version=version,
        kind=JobKind.REINDEX,
        status=JobStatus.QUEUED,
        requested_by_user_id=authority.user_id,
    )
    _retarget(document, job)
    document.refresh_from_db()
    return Accepted(document=document, version=version, job=job)


@transaction.atomic
def retry_job(authority, job_id):
    """실패한 현재 목표 작업을 다시 시도한다: 같은 버전에 새 IndexJob(RETRY, retry_of)을 만들고 목표를 바꾼다.

    현재 목표가 아니거나 실패 상태가 아니면 409 JOB_NOT_RETRYABLE이다. 입력 자체 실패(파일을 바꿔야 하는 실패)도 같은 코드이고
    `next_action: REPLACE_FILE`을 싣는다. 잠금 순서: Document -> (읽기만 하는) IndexJob.
    """
    require_manage(authority)
    found = IndexJob.objects.filter(org_id=authority.org_id, id=job_id).values_list("document_id", flat=True).first()
    if found is None:
        raise NotFound()
    document = _lock_ready_document(authority, found)
    job = IndexJob.objects.select_related("version").get(pk=job_id)
    if document.target_index_job_id != job.id or job.status != JobStatus.FAILED:
        raise ProblemError("JOB_NOT_RETRYABLE")
    if failures.failure_body(job)["next_action"] == failures.REPLACE_FILE:
        raise ProblemError("JOB_NOT_RETRYABLE", extra=_REPLACE_FILE)
    version = job.version
    if version.status == VersionStatus.FAILED:
        DocumentVersion.objects.filter(pk=version.pk).update(status=VersionStatus.VALIDATED, failure_code=None)
        version.refresh_from_db()
    retry = IndexJob.objects.create(
        org_id=document.org_id,
        document=document,
        version=version,
        kind=JobKind.RETRY,
        retry_of_job=job,
        status=JobStatus.QUEUED,
        requested_by_user_id=authority.user_id,
    )
    _retarget(document, retry)
    document.refresh_from_db()
    return Accepted(document=document, version=version, job=retry)


def _format_of_title(title, current_format):
    """표시 이름의 확장자가 가리키는 형식(레지스트리 8개 중). 모르는 확장자면 400이다.

    문서의 지금 형식과 같은 확장자면 이 배포에 꺼진 형식이어도 통과한다(이미 있는 문서의 이름 바꾸기). 다른 형식으로 바꾸려면 켜진 형식이어야 한다.
    """
    suffix = PurePath(title).suffix.lower()
    definition = next((item for item in registry.ALL_FORMATS.values() if suffix in item.extensions), None)
    if definition is None or (definition.name != current_format and definition not in registry.enabled_formats()):
        raise InvalidInput([{"field": "/title", "message": "지원하는 형식의 확장자로 끝나야 합니다."}])
    return definition.name


def _may_change_format(document):
    """확장자(= format) 바꾸기는 저장 전 문서이고 버전이 없고 임시 저장(충돌 사본 포함)에 내용이 없을 때만 된다(DR38, 시스템 아키텍처 5.5).

    임시 저장 행이 있어도 내용이 빈 문자열이면 비어 있는 것이다(새 문서를 열면 빈 임시 저장이 생긴다). 호출하는 쪽이 Document 행을 잠근 상태이고,
    이 문서의 EditorDraft 행을 FOR UPDATE로 잠근 뒤에 확인한다(잠금 순서 4 -> 6). 진행 중인 자동 저장의 첫 내용을 기다렸다가 보므로
    "비어 있다"고 보고 확장자를 바꾼 뒤 내용이 새 형식 아래 들어가지 않는다.
    """
    if document.lifecycle != Lifecycle.DRAFT or DocumentVersion.objects.filter(document_id=document.id).exists():
        return False
    list(EditorDraft.objects.select_for_update().filter(document_id=document.id).values_list("pk", flat=True))
    return not EditorDraft.objects.filter(document_id=document.id).exclude(content="").exists()


@transaction.atomic
def create_document(authority, folder_id, title, file_format):
    """새 문서 만들기(저장 전 DRAFT, 버전·작업 없음, 확장 D59). 임시 열람 범위는 대상 폴더의 effective_default_scope를 복사한다.

    대상 Folder 행을 FOR UPDATE로 잠근다(잠금 순서 2번). 같은 폴더를 지우려는 요청이 이 트랜잭션 뒤에 문서를 세어 FOLDER_NOT_EMPTY가 된다.
    """
    require_manage(authority)
    folder = folder_services.lock_live_folder(authority.org_id, folder_id)
    scope = effective_default_scope(authority, folder)
    document = Document.objects.create(
        org_id=authority.org_id,
        folder=folder,
        title=title,
        format=file_format,
        lifecycle=Lifecycle.DRAFT,
        visibility=scope.visibility,
        created_by_user_id=authority.user_id,
    )
    DocumentDepartment.objects.bulk_create(
        [
            DocumentDepartment(org_id=authority.org_id, document_id=document.id, department_id=department_id)
            for department_id in sorted(scope.department_ids, key=str)
        ]
    )
    return document


@transaction.atomic
def update_document(authority, document_id, *, title=None, folder_id=None):
    """표시 이름 바꾸기와 같은 조직 안 폴더 옮기기. 재색인하지 않고 열람 범위는 바뀌지 않는다. 내용을 읽지 않으므로 관리 범위만 본다(확장 D33).

    잠금 순서: 대상 Folder 행 -> Document. 대상 폴더를 잠가 두면 같은 폴더를 지우려는 요청이 이 트랜잭션 뒤에 문서를 센다.
    """
    require_manage(authority)
    target = folder_services.lock_live_folder(authority.org_id, folder_id) if folder_id is not None else None
    document = access.get_visible_document(authority, document_id, lock=True)
    changes = {}
    if title is not None and title != document.title:
        new_format = _format_of_title(title, document.format)
        if new_format != document.format:
            if document.lifecycle == Lifecycle.DRAFT and not capabilities.is_editable_format(new_format):
                # 편집기가 없는 형식(PDF 등)으로 바꾸면 그 문서는 편집 시작·자동 저장·저장이 모두 409라 갇힌다.
                raise InvalidInput([{"field": "/title", "message": "이 배포의 편집기로 열 수 있는 형식의 확장자여야 합니다."}])
            if not _may_change_format(document):
                raise ProblemError("DOCUMENT_STATE_CONFLICT")
            changes["format"] = new_format
        changes["title"] = title
    if target is not None and target.id != document.folder_id:
        changes["folder_id"] = target.id
    if changes:
        Document.objects.filter(pk=document.pk).update(updated_at=timezone.now(), **changes)
        document.refresh_from_db()
    return document


@transaction.atomic
def delete_document(authority, document_id):
    """문서를 소프트 삭제한다. 커밋 즉시 목록·검색·인용·원문에서 빠지고, 청크와 원본 정리는 매일 정리가 나중에 한다.

    저장 전·파일 대기 문서는 지우지 않는다(409. 저장 전은 버리기, 파일 대기는 묶음 취소). 목표 작업을 비워 진행 중인 작업이
    끝나도 활성화하지 못하게 한다. 그 문서의 편집 임대와 임시 저장(충돌 사본 포함)도 같은 트랜잭션에서 지운다(시스템 아키텍처 5.5, 잠금 순서 4 -> 5 -> 6).
    """
    require_manage(authority)
    document = access.get_visible_document(authority, document_id, lock=True)
    if document.lifecycle != Lifecycle.READY:
        raise ProblemError("DOCUMENT_STATE_CONFLICT")
    now = timezone.now()
    _delete_editing_rows(document)
    Document.objects.filter(pk=document.pk).update(deleted_at=now, target_index_job_id=None, updated_at=now)
    document.refresh_from_db()
    return document


def _delete_editing_rows(document):
    """문서의 편집 임대와 모든 사용자의 임시 저장(충돌 사본 포함)을 지운다. 호출하는 쪽이 Document 행을 잠근 상태다."""
    EditLease.objects.filter(document_id=document.id).delete()
    EditorDraft.objects.filter(document_id=document.id).delete()


@transaction.atomic
def discard_document(authority, document_id):
    """저장 전(DRAFT) 문서 버리기(확장 D51). 만든 사람 또는 ORG_ALL이 한다(남의 저장 전 문서는 get_visible_document가 이미 404로 가린다).

    문서와 그 임대·임시 저장(충돌 사본 포함)·열람 부서를 같은 트랜잭션에서 물리 삭제한다. 내용은 읽지 않고 알림·감사 기록도 없다.
    DRAFT가 아니면 409다(버전이 생긴 문서는 삭제, 파일 대기 문서는 묶음 취소).
    """
    require_manage(authority)
    document = access.get_visible_document(authority, document_id, lock=True)
    if document.lifecycle != Lifecycle.DRAFT:
        raise ProblemError("DOCUMENT_STATE_CONFLICT")
    _delete_editing_rows(document)
    DocumentDepartment.objects.filter(org_id=document.org_id, document_id=document.id).delete()
    Document.objects.filter(pk=document.pk).delete()
    return document.id
