"""편집 요청 본문 검증과 응답 모양(API 명세서 3절 "앱 안 문서 편집"). 검증은 저장 상태와 무관한 형식만 본다. 상태 의존 검증은 서비스가 한다."""

from rest_framework import serializers

from config.timeformat import iso
from library.editing import leases
from library.folders.serializers import ScopeSerializer, StrictSerializer, StrictUUIDField


def draft_body(draft):
    """임시 저장 한 건의 모양(`draft`와 `conflict-copy`가 같다). 없으면 None."""
    if draft is None:
        return None
    return {
        "id": str(draft.id),
        "base_version_id": str(draft.base_version_id) if draft.base_version_id else None,
        "kind": draft.kind,
        "schema_version": draft.schema_version,
        "content": draft.content,
        "updated_at": iso(draft.updated_at),
    }


def latest_version_body(version):
    return {"id": str(version.id), "version_no": version.version_no} if version is not None else None


def edit_session_body(*, read_only, lease, holder, draft, latest, source_content):
    """편집 시작과 충돌 사본 전환의 응답 모양: 읽기 전용 여부, 내 임대, 임대를 쥔 사람, 내 임시 저장, 최신 버전, 최신 버전의 편집 가능한 내용."""
    return {
        "read_only": read_only,
        "lease": {"token": str(lease.token), "expires_at": iso(lease.expires_at)} if lease is not None else None,
        "locked_by": {"display_name": leases.display_name(holder)} if read_only and holder is not None else None,
        "draft": draft_body(draft),
        "latest_version": latest_version_body(latest),
        "source_content": source_content,
    }
