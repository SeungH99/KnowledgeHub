"""편집 서비스(시스템 아키텍처 5.5, 6.1). 서비스는 호출하는 쪽의 트랜잭션 안에서 돈다(뷰의 멱등 서비스가 연 트랜잭션).

잠금 순서(6.1): Document(4) -> EditLease(5) -> EditorDraft(6). 편집 시작·[저장]·충돌 사본 전환은 Document 행을 FOR UPDATE로 잠그고 시작한다.
자동 저장은 Document를 잠그지 않는다(색인 워커의 활성 전환과 기다리지 않으려는 것, 확장 D45). 임시 저장본을 만들거나 지우는 일은 Document를 잠근
서비스(편집 시작, 충돌 사본 전환, 삭제, 버리기)만 하므로 자동 저장은 이미 있는 행만 고친다.
"""

import uuid

from django.conf import settings
from django.core.files.base import ContentFile
from django.utils import timezone
from rest_framework.exceptions import NotFound

from config.api_exceptions import InvalidInput, ProblemError
from config.timeformat import iso
from library.documents import services as document_services
from library.documents import storage
from library.documents.models import Document, DocumentDepartment, DocumentVersion, Lifecycle
from library.editing import access, leases, source
from library.editing.models import DraftKind, EditorDraft
from library.editing.serializers import edit_session_body
from library.folders.scope import check_selectable


def latest_version(document):
    """문서의 최신 버전(활성 버전이 아니라 version_no가 가장 큰 것). 첫 저장 전이면 None."""
    return DocumentVersion.objects.filter(document_id=document.id).order_by("-version_no").first()


def source_content(version):
    """최신 버전의 편집 가능한 내용(원문 문자열). 첫 저장 전이면 빈 문자열이다."""
    return "" if version is None else source.read_version_text(version)


def my_draft(document_id, user_id, kind=DraftKind.DRAFT, *, lock=False):
    queryset = EditorDraft.objects.filter(document_id=document_id, user_id=user_id, kind=kind)
    if lock:
        queryset = queryset.select_for_update()
    return queryset.first()


def new_draft(document, user_id, latest, content):
    """최신 버전을 기준(`base_version`)으로 한 내 일반 임시 저장을 만든다. 호출하는 쪽이 Document를 잠근 상태여야 한다."""
    return EditorDraft.objects.create(
        org_id=document.org_id,
        document=document,
        user_id=user_id,
        base_version=latest,
        content=content,
        kind=DraftKind.DRAFT,
        schema_version=settings.EDITOR_SOURCE_SCHEMA_VERSION,
    )


def autosave(authority, document_id, *, draft_id, base_version_id, lease_token, schema_version, content):
    """자동 저장(`PUT draft/`). 내 일반 임시 저장만 고치고 새 버전은 만들지 않는다. 돌려주는 값은 (임시 저장, 연장된 만료 시각 또는 None)이다.

    순서: 접근 판정(404)과 상태(409) -> 내용 검증(422, 413) -> 임대 연장 UPDATE(5번) -> 내 임시 저장 FOR UPDATE(6번) ->
    `draft_id`와 `base_version_id` 대조(다르면 늦게 온 옛 탭이라 VERSION_CONFLICT) -> 쓰기. Document는 잠그지 않는다.
    임대 연장이 0행이면(다른 사람이 편집 중이거나 임대를 잃음) 만료 시각은 None이고, 임시 저장본은 쓴 그대로 남긴다(호출하는 쪽이 EDIT_LEASE_LOST로 답한다).
    단 지금 살아 있는 임대를 요청자 자신(다른 탭의 다른 토큰)이 쥐고 있으면 그 탭의 임시 저장을 덮어쓰지 않도록 아무것도 쓰지 않고 EDIT_LEASE_LOST를 올린다.
    """
    document = access.get_editable_document(authority, document_id)
    access.require_editable_state(document)
    source.validate_content(document, schema_version, content)
    expires_at = leases.extend(document.id, authority.user_id, lease_token)
    if expires_at is None:
        holder = leases.current(document.id, lock=True)
        if holder is not None and holder.alive and holder.user_id == authority.user_id:
            # 같은 사용자의 다른 탭이 지금 임대를 쥐고 있다. 이 탭의 내용을 쓰면 두 탭이 같은 임시 저장 행을 번갈아 덮어쓴다.
            raise ProblemError("EDIT_LEASE_LOST")
    draft = my_draft(document.id, authority.user_id, lock=True)
    if draft is None or draft.id != draft_id or draft.base_version_id != base_version_id:
        raise ProblemError("VERSION_CONFLICT")
    draft.content = content
    draft.schema_version = schema_version
    draft.updated_at = timezone.now()
    draft.save(update_fields=["content", "schema_version", "updated_at"])
    return draft, expires_at


def _apply_first_save_scope(document, scope):
    """첫 저장의 열람 범위를 Document와 DocumentDepartment에 쓴다(저장 전 문서의 임시 범위를 바꾼다). 새 버전·작업과 같은 트랜잭션이다."""
    DocumentDepartment.objects.filter(org_id=document.org_id, document_id=document.id).delete()
    DocumentDepartment.objects.bulk_create(
        [
            DocumentDepartment(org_id=document.org_id, document_id=document.id, department_id=department_id)
            for department_id in sorted(scope.department_ids, key=str)
        ]
    )
    Document.objects.filter(pk=document.pk).update(visibility=scope.visibility)


def save(authority, document_id, *, draft_id, lease_token, scope, written):
    """[저장]. 서버의 내 임시 저장 내용을 새 버전(source = EDITOR)과 색인 작업으로 만든다. 돌려주는 값은 (Accepted, 새 draft_id)다.

    잠금 순서(6.1): Document FOR UPDATE(4) -> EditLease(5) -> EditorDraft(6). Document를 잠근 뒤 열람 ACL을 다시 판정하고(404),
    첫 저장이면 scope를 검증하고(없으면 400, 관리 범위 밖이면 403), 임대와 "초안 기준 버전 = 최신 버전(활성 버전이 아님)"을 비교한다.
    임대는 내 토큰이거나 비어 있음·만료일 때만 통과한다(ERD 4절): 살아 있는 임대가 다른 토큰이나 다른 사용자에게 있으면 EDIT_LEASE_LOST다.
    기준이 다르거나 draft_id가 다르면 VERSION_CONFLICT다. 모두 통과한 뒤에야 원본 파일을 쓰고
    (`written(stored)`로 알려, 접수가 거절되면 호출하는 쪽이 이 요청이 새로 쓴 파일을 지운다) 범위 갱신, 첫 버전, 작업을 한 트랜잭션에서 만든다.

    성공하면 내 임시 저장은 새 버전을 기준으로 옮기고 draft_id를 새로 매긴다. 같은 draft_id로 다시 온 [저장]과 옛 draft_id의 늦은 자동 저장은
    VERSION_CONFLICT가 되므로, 같은 임시 저장에서 동시에 [저장]이 둘 와도 하나만 성공한다.
    """
    document = access.get_editable_document(authority, document_id, lock=True)
    access.require_editable_state(document)
    first_save = document.lifecycle == Lifecycle.DRAFT
    if first_save:
        if scope is None:
            raise InvalidInput([{"field": "/scope", "message": "첫 저장에는 열람 범위(scope)가 필요합니다."}])
        check_selectable(authority, scope, field="/scope")
    lease = leases.current(document.id, lock=True)
    if lease is not None and lease.alive and (lease.token != lease_token or lease.user_id != authority.user_id):
        raise ProblemError("EDIT_LEASE_LOST")
    draft = my_draft(document.id, authority.user_id, lock=True)
    latest = latest_version(document)
    if draft is None or draft.id != draft_id or draft.base_version_id != (latest.id if latest else None):
        raise ProblemError("VERSION_CONFLICT")
    data = source.validate_content(document, draft.schema_version, draft.content)
    if not data:
        raise InvalidInput([{"field": "/draft_id", "message": "빈 문서는 저장할 수 없습니다."}])

    stored = storage.store(document.org_id, ContentFile(data))
    written(stored)
    stored = storage.pin(document.org_id, stored, ContentFile(data))
    written(stored)
    if first_save:
        _apply_first_save_scope(document, scope)
    accepted = document_services.add_editor_version(authority, document, stored)

    new_draft_id = uuid.uuid4()
    EditorDraft.objects.filter(pk=draft.pk).update(id=new_draft_id, base_version_id=accepted.version.id, updated_at=timezone.now())
    leases.claim(document, authority.user_id, lease_token)
    return accepted, new_draft_id


def convert_to_conflict_copy(authority, document_id, *, draft_id, replace_existing):
    """충돌 사본 전환(확장 D58, D64). 한 트랜잭션에서 내 임시 저장을 CONFLICT_COPY로 보존하고 최신 버전 기준의 새 임시 저장을 만든다.

    잠금 순서(6.1): Document FOR UPDATE(4) -> EditLease(5) -> EditorDraft(6). 이전 충돌 사본이 있고 replace_existing이 아니면 아무것도 바꾸지 않고
    409 DOCUMENT_STATE_CONFLICT(existing_conflict_copy)로 알린다(사용자가 덮기를 확인한 뒤 다시 보낸다). 남이 살아 있는 임대를 쥐고 있으면
    새 임시 저장은 만들지 않고 사본만 보존해 최신 버전을 읽기 전용으로 연다. 사본의 30일은 만든 시각부터다.
    """
    document = access.get_editable_document(authority, document_id, lock=True)
    access.require_editable_state(document)
    if document.lifecycle == Lifecycle.DRAFT:
        raise ProblemError("DOCUMENT_STATE_CONFLICT")  # 버전이 없는 문서는 부딪힐 최신 버전이 없다
    latest = latest_version(document)
    content = source_content(latest)
    source.check_openable(document, content)  # 임대·임시 저장을 건드리기 전에 거절한다
    lease = leases.acquire(document, authority.user_id)
    draft = my_draft(document.id, authority.user_id, lock=True)
    if draft is None or draft.id != draft_id:
        raise ProblemError("VERSION_CONFLICT")
    existing = my_draft(document.id, authority.user_id, DraftKind.CONFLICT_COPY, lock=True)
    if existing is not None and not replace_existing:
        raise ProblemError(
            "DOCUMENT_STATE_CONFLICT",
            extra={"existing_conflict_copy": {"id": str(existing.id), "updated_at": iso(existing.updated_at)}},
        )
    if existing is not None:
        existing.delete()
    draft.kind = DraftKind.CONFLICT_COPY
    draft.updated_at = timezone.now()
    draft.save(update_fields=["kind", "updated_at"])

    if lease is None:
        holder = leases.current(document.id).user
        body = edit_session_body(read_only=True, lease=None, holder=holder, draft=None, latest=latest, source_content=content)
    else:
        body = edit_session_body(
            read_only=False, lease=lease, holder=None, draft=new_draft(document, authority.user_id, latest, content), latest=latest, source_content=content
        )
    return {"conflict_copy": {"id": str(draft.id), "updated_at": iso(draft.updated_at)}, **body}


def read_draft(authority, document_id, kind=DraftKind.DRAFT):
    """내 임시 저장 또는 충돌 사본을 읽는다. 읽을 때마다 관리 범위 AND 열람 ACL을 판정한다. 없으면 404다."""
    document = access.get_editable_document(authority, document_id)
    draft = my_draft(document.id, authority.user_id, kind)
    if draft is None:
        raise NotFound()
    return draft


def start_editing(authority, document_id):
    """편집 시작(`POST edit-lease/`). Document FOR UPDATE 뒤 열람 ACL과 상태를 확인하고 임대를 잡는다.

    남이 살아 있는 임대를 쥐고 있으면 오류가 아니라 읽기 전용으로 연다(임시 저장은 만들지 않는다). 임대를 잡으면 내 일반 임시 저장이 없을 때
    최신 버전을 기준으로 만든다. 이미 있으면 그대로 돌려준다(기준 버전이 낡았으면 [저장]이 VERSION_CONFLICT로 알린다).
    """
    document = access.get_editable_document(authority, document_id, lock=True)
    access.require_editable_state(document)
    latest = latest_version(document)
    content = source_content(latest)
    source.check_openable(document, content)
    lease = leases.acquire(document, authority.user_id)
    if lease is None:
        holder = leases.current(document.id).user
        return edit_session_body(
            read_only=True, lease=None, holder=holder, draft=my_draft(document.id, authority.user_id), latest=latest, source_content=content
        )
    draft = my_draft(document.id, authority.user_id, lock=True) or new_draft(document, authority.user_id, latest, content)
    return edit_session_body(read_only=False, lease=lease, holder=None, draft=draft, latest=latest, source_content=content)
