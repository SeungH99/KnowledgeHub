"""질의 요청 본문 검증(API 명세서 4절). `history` 같은 모르는 필드는 읽지 않는다(이전 턴은 서버가 저장 턴에서 조립한다, D2)."""

from django.conf import settings
from rest_framework import serializers

from config.query_params import parse_uuid


class StrictText(serializers.CharField):
    """JSON 문자열만 받는다(DRF CharField는 숫자도 문자열로 바꿔 받는다)."""

    def to_internal_value(self, data):
        if not isinstance(data, str):
            self.fail("invalid")
        return super().to_internal_value(data)


class UuidText(serializers.CharField):
    """하이픈 있는 표준 UUID 문자열만 받는다(경로 ID와 같은 규칙). 값은 UUID로 돌려준다."""

    def to_internal_value(self, data):
        text = super().to_internal_value(data) if isinstance(data, str) else self.fail("invalid")
        parsed = parse_uuid(text)
        if parsed is None:
            raise serializers.ValidationError("올바른 ID 형식이 아닙니다.")
        return parsed


class QuerySerializer(serializers.Serializer):
    question = StrictText(required=False, error_messages={"blank": "질문을 입력하세요.", "invalid": "질문은 문자열이어야 합니다."})
    seed_question_id = UuidText(required=False, allow_null=True)
    conversation_id = UuidText(required=False, allow_null=True)
    scope_folder_id = UuidText(required=False, allow_null=True)

    def validate_question(self, value):
        if len(value) > settings.QUERY_QUESTION_MAX_CHARS:
            raise serializers.ValidationError(f"질문은 {settings.QUERY_QUESTION_MAX_CHARS}자 이하여야 합니다.")
        return value

    def validate(self, attrs):
        if ("question" in attrs) == (attrs.get("seed_question_id") is not None):
            raise serializers.ValidationError("질문(question)과 시드 질문(seed_question_id) 중 하나만 보내세요.")
        return attrs
