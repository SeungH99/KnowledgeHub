"""문서·작업 응답 모양(API 명세서 3절 "문서 상세의 모양"). 목록은 한 번에 관련 행을 읽어 문서마다 쿼리를 보내지 않는다."""

from datetime import timedelta
from pathlib import PurePath

from django.db.models import Max
from django.utils import timezone
from rest_framework import serializers

from config.timeformat import iso
from library.documents.failures import failure_body
from library.documents.models import DocumentDepartment, DocumentVersion, IndexJob, Lifecycle
from library.documents.titles import clean_title
from library.editing import capabilities, leases
from library.editing.models import EditLease, EditorDraft
from library.folders.models import Folder
from library.folders.serializers import StrictSerializer, StrictUUIDField
from library.formats import registry
from organizations.models import User
from organizations.serializers import StringField

# 24시간 안에 안 올라온 파일 대기 문서는 "업로드 안 됨"으로 보인다(확장 D31).
PENDING_TTL = timedelta(hours=24)


def _time(moment):
    return iso(moment) if moment is not None else None


def job_summary(job, version_no):
    """문서 상세의 target_job과 접수 응답의 job이 쓰는 모양."""
    return {
        "id": str(job.id),
        "kind": job.kind,
        "status": job.status,
        "version_no": version_no,
        "queued_at": _time(job.queued_at),
        "finished_at": _time(job.finished_at),
        "failure": failure_body(job),
    }


def job_body(job, version_no):
    """작업 상세(GET jobs/{id}/): 요약에 문서·재시도 원본·시작 시각을 더한다."""
    return {
        **job_summary(job, version_no),
        "document_id": str(job.document_id),
        "retry_of": str(job.retry_of_job_id) if job.retry_of_job_id else None,
        "started_at": _time(job.started_at),
    }


def document_bodies(documents):
    """문서 상세 본문 목록(입력 순서). 폴더 이름, 열람 부서, 활성 버전, 목표 작업을 한 번씩 묶어 읽는다."""
    documents = list(documents)
    folder_names = dict(Folder.objects.filter(id__in={d.folder_id for d in documents}).values_list("id", "name"))
    departments = {}
    rows = DocumentDepartment.objects.filter(document_id__in=[d.id for d in documents]).values_list(
        "document_id", "department_id", "department__name"
    )
    for document_id, department_id, name in rows:
        departments.setdefault(document_id, []).append({"id": str(department_id), "name": name})
    active = {
        version.id: version
        for version in DocumentVersion.objects.filter(id__in={d.active_version_id for d in documents if d.active_version_id})
    }
    targets = {
        job.id: job
        for job in IndexJob.objects.filter(id__in={d.target_index_job_id for d in documents if d.target_index_job_id}).select_related(
            "version"
        )
    }
    holders = {
        lease.document_id: lease.user
        for lease in EditLease.objects.filter(document_id__in=[d.id for d in documents], expires_at__gt=timezone.now()).select_related("user")
    }
    unsaved = [document for document in documents if document.lifecycle == Lifecycle.DRAFT]
    creators = {user.id: user for user in User.objects.filter(id__in={document.created_by_user_id for document in unsaved})}
    last_saved = dict(
        EditorDraft.objects.filter(document_id__in=[document.id for document in unsaved])
        .values("document_id")
        .annotate(last=Max("updated_at"))
        .values_list("document_id", "last")
    )
    bodies = []
    for document in documents:
        version = active.get(document.active_version_id)
        job = targets.get(document.target_index_job_id)
        bodies.append(
            {
                "id": str(document.id),
                "title": document.title,
                "format": document.format,
                "lifecycle": document.lifecycle,
                "pending_expires_at": _time(document.created_at + PENDING_TTL) if document.lifecycle == Lifecycle.UPLOAD_PENDING else None,
                "folder": {"id": str(document.folder_id), "name": folder_names.get(document.folder_id)},
                "visibility": {
                    "type": document.visibility,
                    "departments": sorted(departments.get(document.id, []), key=lambda item: (item["name"], item["id"])),
                },
                "editing_by": {"display_name": leases.display_name(holders[document.id])} if document.id in holders else None,
                "active_version": (
                    {"id": str(version.id), "version_no": version.version_no, "activated_at": _time(version.activated_at)}
                    if version
                    else None
                ),
                "target_job": job_summary(job, job.version.version_no) if job else None,
                "updated_at": _time(document.updated_at),
            }
        )
        if document.lifecycle == Lifecycle.DRAFT:
            # 저장 전 문서는 만든 사람과 ORG_ALL만 본다(확장 D63). ORG_ALL이 남의 것을 버릴 때 보는 것은 이름, 만든 사람, 마지막 저장 시각뿐이다(확장 D51).
            bodies[-1]["created_by"] = {"display_name": leases.display_name(creators[document.created_by_user_id])}
            bodies[-1]["last_saved_at"] = _time(last_saved.get(document.id, document.created_at))
    return bodies


def document_body(document):
    return document_bodies([document])[0]


class TitleField(StringField):
    """문서 표시 이름 한 칸. 규칙은 clean_title이다."""

    def to_internal_value(self, data):
        value = super().to_internal_value(data)
        try:
            return clean_title(value)
        except ValueError as error:
            raise serializers.ValidationError(str(error)) from None


class CreateDocumentSerializer(StrictSerializer):
    """POST folders/{id}/documents/: title(확장자 포함)과 format. 확장자와 format을 형식 표로 대조하고 편집기로 만들 수 있는 형식만 받는다(확장 D59)."""

    title = TitleField()
    format = serializers.CharField()

    def validate(self, attrs):
        suffix = PurePath(attrs["title"]).suffix.lower()
        definition = next((item for item in registry.ALL_FORMATS.values() if suffix in item.extensions), None)
        if definition is None or definition.name != attrs["format"]:
            raise serializers.ValidationError({"title": "이름의 확장자가 format과 맞아야 합니다."})
        if not capabilities.is_editable(definition):
            raise serializers.ValidationError({"format": "이 배포에서 새로 만들 수 없는 형식입니다."})
        return attrs


class UpdateDocumentSerializer(StrictSerializer):
    """PATCH documents/{id}/: title과 folder_id만. 열람 범위(visibility, department_ids)를 보내면 모르는 필드라 400이다."""

    title = TitleField(required=False)
    folder_id = StrictUUIDField(required=False)

    def validate(self, attrs):
        if not attrs:
            raise serializers.ValidationError("title 또는 folder_id 중 하나 이상을 보내세요.")
        return attrs
