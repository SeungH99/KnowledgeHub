"""묶음 요청 본문 검증과 응답 모양(API 명세서 3절). 상한과 경로 규칙은 저장 상태와 무관한 값이라도 서비스(upload_batch/services.py)가 한다."""

from django.utils import timezone
from rest_framework import serializers

from config.timeformat import iso
from library.documents import access
from library.documents.failures import failure_body
from library.documents.models import Document, IndexJob, Lifecycle
from library.documents.serializers import pending_ttl
from library.folders.models import Folder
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


def _stage(document, job, now):
    """파일 단계: 파일 대기, 업로드 안 됨(24시간 안에 안 올라옴), 또는 그 문서 목표 작업의 상태."""
    if document.lifecycle == Lifecycle.UPLOAD_PENDING:
        return "UPLOAD_EXPIRED" if now > document.created_at + pending_ttl() else "UPLOAD_PENDING"
    return job.status if job is not None else "READY"


def summary_body(batch, authority, now=None):
    """묶음 요약(GET upload-batches/{id}/, 취소 응답). 폴더별 수와 파일별 단계는 딸린 문서와 목표 작업에서 계산한다(ERD 2.2)."""
    now = now or timezone.now()
    # 만든 사람이라도 관리 범위가 줄었으면 범위 밖이 된 문서의 이름·상태는 보지 못한다(visible_documents가 같은 규칙이다).
    documents = list(access.visible_documents(authority).filter(upload_batch_id=batch.id).order_by("title", "id"))
    jobs = {
        job.id: job
        for job in IndexJob.objects.filter(id__in=[d.target_index_job_id for d in documents if d.target_index_job_id])
    }
    folder_names = dict(Folder.objects.filter(id__in={d.folder_id for d in documents}).values_list("id", "name"))
    files, counts = [], {}
    for document in documents:
        job = jobs.get(document.target_index_job_id)
        stage = _stage(document, job, now)
        files.append(
            {
                "document_id": str(document.id),
                "title": document.title,
                "stage": stage,
                "failure": failure_body(job) if job is not None else None,
            }
        )
        done, in_progress, failed = counts.setdefault(document.folder_id, [0, 0, 0])
        group = 0 if stage == "READY" else 2 if stage in ("FAILED", "UPLOAD_EXPIRED") else 1
        counts[document.folder_id][group] += 1
    folders = [
        {"folder_id": str(folder_id), "name": folder_names[folder_id], "done": done, "in_progress": in_progress, "failed": failed}
        for folder_id, (done, in_progress, failed) in sorted(counts.items(), key=lambda item: (folder_names[item[0]], str(item[0])))
    ]
    return {
        "id": str(batch.id),
        "status": batch.status,
        "created_at": iso(batch.created_at),
        "folders": folders,
        "files": files,
        "skipped": batch.skipped,
    }
