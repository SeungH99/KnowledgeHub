"""편집 서비스(시스템 아키텍처 5.5, 6.1). 서비스는 호출하는 쪽의 트랜잭션 안에서 돈다(뷰의 멱등 서비스가 연 트랜잭션).

잠금 순서(6.1): Document(4) -> EditLease(5) -> EditorDraft(6). 편집 시작·[저장]·충돌 사본 전환은 Document 행을 FOR UPDATE로 잠그고 시작한다.
자동 저장은 Document를 잠그지 않는다(색인 워커의 활성 전환과 기다리지 않으려는 것, 확장 D45). 임시 저장본을 만들거나 지우는 일은 Document를 잠근
서비스(편집 시작, 충돌 사본 전환, 삭제, 버리기)만 하므로 자동 저장은 이미 있는 행만 고친다.
"""

from django.conf import settings
from django.db.models import Max

from library.documents.models import DocumentVersion
from library.editing import access, leases, source
from library.editing.models import DraftKind, EditorDraft
from library.editing.serializers import edit_session_body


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


def start_editing(authority, document_id):
    """편집 시작(`POST edit-lease/`). Document FOR UPDATE 뒤 열람 ACL과 상태를 확인하고 임대를 잡는다.

    남이 살아 있는 임대를 쥐고 있으면 오류가 아니라 읽기 전용으로 연다(임시 저장은 만들지 않는다). 임대를 잡으면 내 일반 임시 저장이 없을 때
    최신 버전을 기준으로 만든다. 이미 있으면 그대로 돌려준다(기준 버전이 낡았으면 [저장]이 VERSION_CONFLICT로 알린다).
    """
    document = access.get_editable_document(authority, document_id, lock=True)
    access.require_editable_state(document)
    latest = latest_version(document)
    content = source_content(latest)
    lease = leases.acquire(document, authority.user_id)
    if lease is None:
        holder = leases.current(document.id).user
        return edit_session_body(
            read_only=True, lease=None, holder=holder, draft=my_draft(document.id, authority.user_id), latest=latest, source_content=content
        )
    draft = my_draft(document.id, authority.user_id, lock=True) or new_draft(document, authority.user_id, latest, content)
    return edit_session_body(read_only=False, lease=lease, holder=None, draft=draft, latest=latest, source_content=content)
