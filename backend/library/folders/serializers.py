"""폴더 요청 본문 검증과 응답 모양(API 명세서 3절). 검증은 저장 상태와 무관한 형식만 본다. 상태 의존 검증은 서비스가 한다."""

import unicodedata

from rest_framework import serializers

from config.query_params import parse_uuid
from library.folders.models import FolderDepartment, Visibility
from library.folders.scope import Scope
from organizations.serializers import StringField

NAME_MAX_LENGTH = 200


# 이름에 쓸 수 없는 유니코드 범주: 제어(Cc), 서식(Cf: 방향 덮어쓰기 U+202E, 폭 없는 공백 등), 줄·문단 구분(Zl, Zp).
FORBIDDEN_NAME_CATEGORIES = frozenset({"Cc", "Cf", "Zl", "Zp"})


def clean_folder_name(value):
    """폴더 이름 규칙(요청 본문과 루트 폴더 이름이 같이 쓴다). 공백을 다듬은 뒤 1~200자이고 `/`와 금지 범주 문자가 없어야 한다."""
    name = value.strip()
    if not name or len(name) > NAME_MAX_LENGTH:
        raise ValueError("이름은 1자 이상 200자 이하여야 합니다.")
    if "/" in name or any(unicodedata.category(char) in FORBIDDEN_NAME_CATEGORIES for char in name):
        raise ValueError("슬래시와 제어·서식 문자는 쓸 수 없습니다.")
    return name


class StrictUUIDField(serializers.Field):
    """하이픈 있는 표준 UUID 문자열만 받는다. 경로·쿼리의 parse_uuid와 같은 규칙이다(DRF UUIDField는 하이픈 없는 형식 등도 받는다)."""

    default_error_messages = {"invalid": "하이픈이 있는 UUID 형식이어야 합니다."}

    def to_internal_value(self, data):
        parsed = parse_uuid(data) if isinstance(data, str) else None
        if parsed is None:
            self.fail("invalid")
        return parsed

    def to_representation(self, value):
        return str(value)


class FolderNameField(StringField):
    """폴더 이름 한 칸. 규칙은 clean_folder_name이다."""

    def __init__(self, **kwargs):
        super().__init__(max_length=NAME_MAX_LENGTH, **kwargs)

    def to_internal_value(self, data):
        value = super().to_internal_value(data)
        try:
            return clean_folder_name(value)
        except ValueError as exc:
            raise serializers.ValidationError(str(exc)) from None


class StrictSerializer(serializers.Serializer):
    """정해진 필드만 받는다. 모르는 필드는 400이다(경로·부모를 PATCH로 바꾸는 시도를 막는다)."""

    def to_internal_value(self, data):
        if isinstance(data, dict):
            unknown = sorted(set(data) - set(self.fields))
            if unknown:
                raise serializers.ValidationError({name: "허용하지 않는 필드입니다." for name in unknown})
        return super().to_internal_value(data)


class ScopeSerializer(StrictSerializer):
    visibility = serializers.ChoiceField(choices=Visibility.choices)
    department_ids = serializers.ListField(child=StrictUUIDField(), required=False, default=list)


class CreateFolderSerializer(StrictSerializer):
    parent_id = StrictUUIDField()
    name = FolderNameField()
    default_scope = ScopeSerializer(required=False)


class UpdateFolderSerializer(StrictSerializer):
    name = FolderNameField(required=False)
    default_scope = ScopeSerializer(required=False)

    def validate(self, attrs):
        if ("name" in attrs) == ("default_scope" in attrs):
            raise serializers.ValidationError("name 또는 default_scope 중 하나만 보내세요.")
        return attrs


class MoveFolderSerializer(StrictSerializer):
    new_parent_id = StrictUUIDField()


def scope_of(validated):
    """검증을 마친 default_scope(dict)를 Scope로 바꾼다."""
    return Scope(validated["visibility"], frozenset(validated.get("department_ids", ())))


def scope_json(scope):
    return {"visibility": scope.visibility, "department_ids": sorted(str(item) for item in scope.department_ids)}


def folder_body(folder, *, has_children, department_ids):
    """폴더 응답. 경로(path)는 내부 값이라 내보내지 않는다. 읽기가 ADMIN뿐인 동안 default_scope·created_by_user_id를 항상 싣는다."""
    return {
        "id": str(folder.id),
        "parent_id": str(folder.parent_id) if folder.parent_id else None,
        "name": folder.name,
        "has_children": has_children,
        "default_scope": {"visibility": folder.visibility, "department_ids": sorted(str(item) for item in department_ids)},
        "created_by_user_id": str(folder.created_by_user_id) if folder.created_by_user_id is not None else None,
    }


def department_ids_by_folder(folders):
    mapping = {folder.id: [] for folder in folders}
    rows = FolderDepartment.objects.filter(folder_id__in=list(mapping)).values_list("folder_id", "department_id")
    for folder_id, department_id in rows:
        mapping[folder_id].append(department_id)
    return mapping
