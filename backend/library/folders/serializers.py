"""폴더 요청 본문 검증과 응답 모양(API 명세서 3절). 검증은 저장 상태와 무관한 형식만 본다. 상태 의존 검증은 서비스가 한다."""

from rest_framework import serializers

from library.folders.models import FolderDepartment, Visibility
from library.folders.scope import Scope
from organizations.serializers import StringField

NAME_MAX_LENGTH = 200


class FolderNameField(StringField):
    """공백을 다듬은 뒤 1~200자이고 `/`와 제어 문자(줄 바꿈 포함)가 없어야 한다."""

    def __init__(self, **kwargs):
        super().__init__(max_length=NAME_MAX_LENGTH, **kwargs)

    def to_internal_value(self, data):
        value = super().to_internal_value(data)
        if "/" in value or any(ord(char) < 32 or ord(char) == 127 for char in value):
            raise serializers.ValidationError("슬래시와 제어 문자는 쓸 수 없습니다.")
        return value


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
    department_ids = serializers.ListField(child=serializers.UUIDField(), required=False, default=list)

    def to_scope(self):
        return Scope(self.validated_data["visibility"], frozenset(self.validated_data["department_ids"]))


class CreateFolderSerializer(StrictSerializer):
    parent_id = serializers.UUIDField()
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
    new_parent_id = serializers.UUIDField()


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
