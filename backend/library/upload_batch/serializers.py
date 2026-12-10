"""묶음 요청 본문 검증과 응답 모양(API 명세서 3절). 상한과 경로 규칙은 저장 상태와 무관한 값이라도 서비스(upload_batch/services.py)가 한다."""

from rest_framework import serializers

from config.timeformat import iso
from library.folders.serializers import ScopeSerializer, StrictSerializer, StrictUUIDField
from organizations.serializers import StringField


class StrictIntegerField(serializers.Field):
    """JSON 정수만 받는다(문자열 "10"이나 true를 정수로 바꿔 받지 않는다)."""

    default_error_messages = {"invalid": "0 이상의 정수여야 합니다."}

    def to_internal_value(self, data):
        if isinstance(data, bool) or not isinstance(data, int) or data < 0:
            self.fail("invalid")
        return data

    def to_representation(self, value):
        return value


class UploadItemSerializer(StrictSerializer):
    relative_path = StringField(max_length=1024)
    size = StrictIntegerField()


class CreateUploadBatchSerializer(StrictSerializer):
    target_folder_id = StrictUUIDField()
    scope = ScopeSerializer()
    items = serializers.ListField(child=UploadItemSerializer(), allow_empty=False)


def created_body(created):
    return {
        "id": str(created.batch.id),
        "status": created.batch.status,
        "created_at": iso(created.batch.created_at),
        "documents": [
            {"id": str(document.id), "relative_path": path, "title": document.title, "folder_id": str(document.folder_id)}
            for path, document in created.documents
        ],
        "skipped": created.batch.skipped,
    }
