"""문서 시험 공통 도우미. 서비스를 거치지 않고 문서·버전·작업 행을 직접 만든다. 이름은 모두 가상이다."""

import hashlib
import itertools
import uuid

from django.utils import timezone

from library.documents.models import Document, DocumentDepartment, DocumentVersion, IndexJob
from library.folders.models import Folder
from organizations.models import Role
from tests.factories import make_membership, make_user

_counter = itertools.count(1)


def make_member_user(org, role=Role.ADMIN):
    user = make_user()
    make_membership(org, user, role)
    return user


def make_document(org, folder=None, user=None, *, title=None, format="pdf", lifecycle="READY", visibility="ORG", departments=(), **extra):
    """문서 행 하나. 폴더를 주지 않으면 조직 루트, 만든 사람을 주지 않으면 새 ADMIN 멤버다."""
    folder = folder or Folder.objects.get(org=org, parent__isnull=True)
    user = user or make_member_user(org)
    document = Document.objects.create(
        org=org,
        folder=folder,
        title=title or f"가상 문서{next(_counter)}.{format}",
        format=format,
        lifecycle=lifecycle,
        visibility=visibility,
        created_by_user=user,
        **extra,
    )
    for department in departments:
        DocumentDepartment.objects.create(org=org, document=document, department=department)
    return document


def make_version(document, user=None, *, version_no=1, status="UPLOADED", **extra):
    user = user or document.created_by_user
    content = f"가상 원본 {document.id} v{version_no}".encode()
    fields = {
        "org": document.org,
        "document": document,
        "version_no": version_no,
        "format": document.format,
        "source": "UPLOAD",
        "status": status,
        "storage_key": f"org/{document.org_id}/sha256/{hashlib.sha256(content).hexdigest()}",
        "sha256": hashlib.sha256(content).hexdigest(),
        "byte_size": len(content),
        "uploaded_by_user": user,
    }
    fields.update(extra)
    return DocumentVersion.objects.create(**fields)


def make_job(version, user=None, *, kind="INITIAL", status="QUEUED", **extra):
    user = user or version.uploaded_by_user
    fields = {
        "org": version.org,
        "document": version.document,
        "version": version,
        "kind": kind,
        "status": status,
        "requested_by_user": user,
    }
    if status in ("READY", "FAILED"):
        fields["finished_at"] = timezone.now()
    if status == "FAILED":
        fields["failure_code"] = "INTERNAL_ERROR"
    if status == "RUNNING":
        fields.update(lease_token=uuid.uuid4(), lease_expires_at=timezone.now(), started_at=timezone.now())
    fields.update(extra)
    return IndexJob.objects.create(**fields)


def make_ready_document(org, folder=None, user=None, **extra):
    """READY 문서 하나와 완료된 첫 버전·작업. 활성 포인터까지 채운다."""
    document = make_document(org, folder, user, **extra)
    version = make_version(document, status="ACTIVE", activated_at=timezone.now())
    job = make_job(version, status="READY")
    Document.objects.filter(pk=document.pk).update(
        active_version_id=version.id, active_index_job_id=job.id, target_index_job_id=job.id
    )
    document.refresh_from_db()
    return document, version, job
