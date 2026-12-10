"""묶음 등록·요약·취소 서비스(시스템 아키텍처 5.2·5.7, ERD 4절, 확장 D31·D60·D61·D65).

서비스는 호출하는 쪽의 트랜잭션 안에서 돈다(뷰의 멱등 서비스가 연 트랜잭션). 잠금 순서(시스템 아키텍처 6.1): 부모 Folder 행(위에서 아래)
-> UploadBatch -> Document(id 순). 폴더 잠금 순서는 (깊이, 경로) 순이라 같은 폴더를 만지는 두 묶음이 서로를 기다리며 교착하지 않는다.
"""

import uuid
from dataclasses import dataclass

from django.conf import settings
from django.db import transaction

from rest_framework.exceptions import NotFound

from config.api_exceptions import InvalidInput, ProblemError
from idempotency.models import IdempotencyRecord
from library.documents.models import Document, DocumentDepartment, Lifecycle
from library.folders import services as folder_services
from library.folders.models import Folder
from library.folders.names import FORBIDDEN_NAME_CATEGORIES, clean_folder_name
from library.folders.scope import check_selectable
from library.formats import registry
from library.upload_batch.models import BatchStatus, UploadBatch

import unicodedata

TITLE_MAX_LENGTH = 255
_REPLACE_FILE = "REPLACE_FILE"


@dataclass(frozen=True)
class BatchCreated:
    batch: UploadBatch
    documents: list  # [(요청의 relative_path, Document)] 요청 순서


@dataclass(frozen=True)
class _Accepted:
    index: int
    relative_path: str
    folder_names: tuple
    title: str
    format: str


def _invalid_path(index, message):
    return InvalidInput([{"field": f"/items/{index}/relative_path", "message": message}])


def parse_relative_path(index, relative_path):
    """상대 경로를 (폴더 이름 튜플, 파일 이름)으로 가른다. 구분자는 `/`이고 빈 조각, `.`, `..`, 역슬래시, 제어·서식 문자는 거절한다."""
    if not isinstance(relative_path, str) or not relative_path:
        raise _invalid_path(index, "상대 경로를 입력하세요.")
    if "\\" in relative_path:
        raise _invalid_path(index, "경로 구분자는 /만 쓸 수 있습니다.")
    segments = relative_path.split("/")
    if any(segment in ("", ".", "..") for segment in segments):
        raise _invalid_path(index, "빈 조각이나 . 또는 .. 조각이 있는 경로는 쓸 수 없습니다.")
    *folders, filename = segments
    try:
        folder_names = tuple(clean_folder_name(segment) for segment in folders)
    except ValueError as error:
        raise _invalid_path(index, str(error)) from None
    title = filename.strip()
    if not title or len(title) > TITLE_MAX_LENGTH or any(unicodedata.category(char) in FORBIDDEN_NAME_CATEGORIES for char in title):
        raise _invalid_path(index, "파일 이름은 1자 이상 255자 이하이고 제어·서식 문자가 없어야 합니다.")
    return folder_names, title


def _check_limits(items):
    """접수 단계 상한(OPEN-23). 건너뛸 파일도 클라이언트가 보낸 크기로 센다(요청 하나가 서버에 주는 일의 크기를 줄이는 상한이다)."""
    if len(items) > settings.UPLOAD_BATCH_MAX_FILES:
        raise ProblemError("LIMIT_EXCEEDED", extra={"limit_kind": "BATCH_FILES", "next_action": _REPLACE_FILE})
    if sum(entry["size"] for entry in items) > settings.UPLOAD_BATCH_MAX_BYTES:
        raise ProblemError("LIMIT_EXCEEDED", extra={"limit_kind": "BATCH_BYTES", "next_action": _REPLACE_FILE})


def _classify(items):
    """파일마다 만들 문서(accepted)와 건너뛸 파일(skipped)로 가른다. 이 단계의 거절은 파일 하나만 건너뛰고 나머지는 만든다."""
    accepted, skipped = [], []
    for index, entry in enumerate(items):
        folder_names, title = parse_relative_path(index, entry["relative_path"])
        definition = registry.by_extension(title)
        if definition is None or entry["size"] == 0:
            skipped.append({"relative_path": entry["relative_path"], "reason": "FILE_UNSUPPORTED_TYPE"})
        elif entry["size"] > registry.max_bytes(definition.name):
            skipped.append({"relative_path": entry["relative_path"], "reason": "FILE_TOO_LARGE"})
        else:
            accepted.append(_Accepted(index, entry["relative_path"], folder_names, title, definition.name))
    return accepted, skipped


def _ensure_folders(authority, target, accepted):
    """필요한 폴더 경로를 위에서 아래로 만든다. 대상 아래 이미 있는 이름은 그 폴더에 합친다. {폴더 이름 튜플: Folder}를 돌려준다.

    (깊이, 이름) 순으로 처리해 부모가 먼저 잠기고, 쓰는 폴더 행은 모두 FOR UPDATE로 잠근다. 문서를 넣는 폴더를 잠가 두면
    같은 폴더를 지우려는 요청이 이 트랜잭션이 끝난 뒤 문서를 세어 FOLDER_NOT_EMPTY가 된다(폴더 지우기 잠금 순서).
    """
    needed = {()}
    for entry in accepted:
        for depth in range(1, len(entry.folder_names) + 1):
            needed.add(entry.folder_names[:depth])
    resolved = {(): target}
    for names in sorted(needed - {()}, key=lambda names: (len(names), names)):
        parent = resolved[names[:-1]]
        existing = Folder.objects.filter(
            org_id=authority.org_id, parent_id=parent.id, name=names[-1], deleted_at__isnull=True
        ).first()
        if existing is not None:
            resolved[names] = folder_services.lock_live_folder(authority.org_id, existing.id)
        else:
            resolved[names] = folder_services.create_folder(authority, parent.id, names[-1])
    return resolved


def _create_documents(authority, batch, accepted, folders, scope):
    documents = [
        Document(
            id=uuid.uuid4(),
            org_id=authority.org_id,
            folder=folders[entry.folder_names],
            title=entry.title,
            format=entry.format,
            lifecycle=Lifecycle.UPLOAD_PENDING,
            upload_batch=batch,
            visibility=scope.visibility,
            created_by_user_id=authority.user_id,
        )
        for entry in accepted
    ]
    Document.objects.bulk_create(documents)
    DocumentDepartment.objects.bulk_create(
        [
            DocumentDepartment(org_id=authority.org_id, document_id=document.id, department_id=department_id)
            for document in documents
            for department_id in sorted(scope.department_ids, key=str)
        ]
    )
    return documents


@transaction.atomic
def create_upload_batch(authority, target_folder_id, scope, items):
    """묶음 한 건을 만든다. items는 [{"relative_path": str, "size": int}]이고 scope는 모든 문서의 열람 범위다."""
    folder_services.require_manage(authority)
    if not items:
        raise InvalidInput([{"field": "/items", "message": "파일을 하나 이상 보내세요."}])
    _check_limits(items)
    check_selectable(authority, scope, field="/scope")
    accepted, skipped = _classify(items)

    target = folder_services.lock_live_folder(authority.org_id, target_folder_id)
    folders = _ensure_folders(authority, target, accepted)
    batch = UploadBatch.objects.create(org_id=authority.org_id, created_by_user_id=authority.user_id, skipped=skipped)
    batch.refresh_from_db()
    documents = _create_documents(authority, batch, accepted, folders, scope)
    return BatchCreated(batch=batch, documents=[(entry.relative_path, document) for entry, document in zip(accepted, documents)])


def get_batch(authority, batch_id, lock=False):
    """묶음 하나. 만든 사람과 ORG_ALL만 읽는다(확장 D65). 없는 묶음, 남의 묶음, 다른 조직 묶음은 모두 같은 404다."""
    queryset = UploadBatch.objects.filter(org_id=authority.org_id, id=batch_id)
    if not authority.org_all:
        queryset = queryset.filter(created_by_user_id=authority.user_id)
    if lock:
        queryset = queryset.select_for_update()
    batch = queryset.first()
    if batch is None:
        raise NotFound()
    return batch


@transaction.atomic
def cancel_upload_batch(authority, batch_id):
    """묶음을 취소한다(확장 D61). 잠금 순서: UploadBatch -> Document(id 순). 이미 취소된 묶음은 그대로 돌려준다.

    그 묶음의 UPLOAD_PENDING 문서만 물리 삭제하고(열람 부서 행 포함) 올라간 파일과 폴더는 남긴다. 문서를 잠근 쿼리의 WHERE가 lifecycle을
    다시 평가하므로, 취소와 파일 도착이 겹쳐 READY가 된 문서는 잠금을 얻은 뒤 걸러져 보존된다. 지워진 문서를 대상으로 가진 멱등 기록은 무효화한다.
    """
    folder_services.require_manage(authority)
    batch = get_batch(authority, batch_id, lock=True)
    if batch.status == BatchStatus.CANCELLED:
        return batch
    batch.status = BatchStatus.CANCELLED
    batch.save(update_fields=["status"])
    waiting = list(
        Document.objects.select_for_update()
        .filter(org_id=batch.org_id, upload_batch_id=batch.id, lifecycle=Lifecycle.UPLOAD_PENDING)
        .order_by("id")
        .values_list("id", flat=True)
    )
    DocumentDepartment.objects.filter(org_id=batch.org_id, document_id__in=waiting).delete()
    Document.objects.filter(org_id=batch.org_id, id__in=waiting).delete()
    IdempotencyRecord.objects.filter(org_id=batch.org_id, target_key__in=[str(document_id) for document_id in waiting]).delete()
    return batch
