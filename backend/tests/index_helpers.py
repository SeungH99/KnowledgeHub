"""색인 워커 시험 도우미. 가상 문서·버전·작업 행을 직접 만든다."""

import datetime

from django.utils import timezone

from library.documents.models import Document, IndexJob
from tests.document_helpers import make_document, make_job, make_member_user, make_version

BASE_TIME = datetime.datetime(2026, 12, 1, tzinfo=datetime.UTC)


def queued_job(org, user, minute=0, *, format="md", kind="INITIAL", **job_extra):
    """QUEUED 작업 하나(문서 READY, 목표 포인터가 이 작업, 버전 VALIDATED). queued_at은 기준 시각 + minute분이라 순서를 정할 수 있다."""
    document = make_document(org, user=user, format=format)
    version = make_version(document, user, status="VALIDATED")
    job = make_job(version, user, kind=kind, queued_at=BASE_TIME + datetime.timedelta(minutes=minute), **job_extra)
    Document.objects.filter(pk=document.pk).update(target_index_job_id=job.id)
    return job


def running_job(org, user, *, expires_in=60, attempt=1, minute=0, **job_extra):
    """임대가 expires_in초 뒤에 끝나는 RUNNING 작업(음수면 이미 만료)."""
    job = queued_job(org, user, minute, **job_extra)
    IndexJob.objects.filter(pk=job.pk).update(
        status="RUNNING",
        lease_token="00000000-0000-4000-8000-000000000001",
        lease_owner="다른-워커",
        lease_expires_at=timezone.now() + datetime.timedelta(seconds=expires_in),
        started_at=timezone.now(),
        attempt=attempt,
    )
    job.refresh_from_db()
    return job


def requester(org):
    return make_member_user(org)


def stored_job(org, user, content, *, format="md", minute=0, kind="INITIAL"):
    """실제 원본 파일을 저장소에 쓰고 그것을 가리키는 QUEUED 작업을 만든다(처리 시험용)."""
    from django.core.files.uploadedfile import SimpleUploadedFile

    from library.documents import storage

    stored = storage.store(org.id, SimpleUploadedFile(f"가상.{format}", content))
    document = make_document(org, user=user, format=format)
    version = make_version(document, user, status="VALIDATED", storage_key=stored.key, sha256=stored.sha256, byte_size=stored.byte_size)
    job = make_job(version, user, kind=kind, queued_at=BASE_TIME + datetime.timedelta(minutes=minute))
    Document.objects.filter(pk=document.pk).update(target_index_job_id=job.id)
    return job
