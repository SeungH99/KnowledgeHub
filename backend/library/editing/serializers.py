"""편집 요청 본문 검증과 응답 모양(API 명세서 3절 "앱 안 문서 편집"). 검증은 저장 상태와 무관한 형식만 본다. 상태 의존 검증은 서비스가 한다."""

from rest_framework import serializers

from config.timeformat import iso
from library.editing import leases
from library.folders.serializers import ScopeSerializer, StrictSerializer, StrictUUIDField


class StrictIntegerField(serializers.Field):
    """JSON 정수만 받는다(문자열 "1"과 불리언은 받지 않는다). 값의 범위는 서비스가 판정한다."""

    default_error_messages = {"invalid": "정수여야 합니다."}

    def to_internal_value(self, data):
        if isinstance(data, bool) or not isinstance(data, int):
            self.fail("invalid")
        return data

    def to_representation(self, value):
        return value


class PutDraftSerializer(StrictSerializer):
    """PUT draft/: 자동 저장 본문의 모양만 본다. content의 스키마·크기는 서비스가 판정한다(없는 문서와 같은 404가 먼저여야 한다)."""

    draft_id = StrictUUIDField()
    base_version_id = StrictUUIDField(allow_null=True)
    lease_token = StrictUUIDField()
    schema_version = StrictIntegerField()
    content = serializers.JSONField(allow_null=True)


class SaveSerializer(StrictSerializer):
    """POST save/: draft_id, lease_token, 첫 저장의 scope(모양은 default_scope와 같다). 내용은 받지 않는다. 서버의 내 임시 저장이 저장된다."""

    draft_id = StrictUUIDField()
    lease_token = StrictUUIDField()
    scope = ScopeSerializer(required=False)


class ConflictCopySerializer(StrictSerializer):
    """POST draft/conflict-copy/: draft_id와 선택 replace_existing(이전 충돌 사본을 덮겠다는 사용자의 확인, 불리언만)."""

    draft_id = StrictUUIDField()
    replace_existing = serializers.BooleanField(required=False, default=False)

    def to_internal_value(self, data):
        if isinstance(data, dict) and "replace_existing" in data and not isinstance(data["replace_existing"], bool):
            raise serializers.ValidationError({"replace_existing": "true 또는 false여야 합니다."})
        return super().to_internal_value(data)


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
