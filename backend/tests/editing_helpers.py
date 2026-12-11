"""편집 시험 공통 도우미: 실제 원본 파일이 있는 마크다운 문서, 편집 API 호출 함수. 이름과 본문은 모두 가상이다."""

from datetime import timedelta

from django.core.files.base import ContentFile
from django.utils import timezone

from library.documents import storage
from library.documents.models import Document
from library.editing.models import EditLease
from tests.document_api import api_url, send
from tests.document_helpers import make_document, make_job, make_version

SAMPLE = "# 가상 업무 규칙\n\n첫 문단입니다.\n\n둘째 문단입니다.\n"


def store_text(org, text):
    """텍스트를 UTF-8 원본 파일로 저장소에 쓰고 StoredFile을 돌려준다."""
    return storage.store(org.id, ContentFile(text.encode("utf-8")))


def make_text_document(org, user, text=SAMPLE, *, title="가상 문서.md", format="md", folder=None, indexed=True, raw=None, **extra):
    """원본 파일이 있는 READY 문서와 첫 버전·작업. indexed=False면 색인 전(작업 QUEUED, 활성 포인터 없음)이다. (문서, 버전, 작업)을 돌려준다.

    raw(바이트)를 주면 text 대신 그 바이트를 원본 파일로 쓴다(UTF-8이 아닌 파일, 큰 파일, 8 KiB 뒤의 NUL 같은 경계 시험용)."""
    document = make_document(org, folder, user, title=title, format=format, **extra)
    stored = store_text(org, text) if raw is None else storage.store(org.id, ContentFile(raw))
    fields = {"storage_key": stored.key, "sha256": stored.sha256, "byte_size": stored.byte_size}
    if indexed:
        version = make_version(document, user, status="ACTIVE", activated_at=timezone.now(), **fields)
        job = make_job(version, status="READY")
        Document.objects.filter(pk=document.pk).update(
            active_version_id=version.id, active_index_job_id=job.id, target_index_job_id=job.id
        )
    else:
        version = make_version(document, user, status="VALIDATED", **fields)
        job = make_job(version, status="QUEUED")
        Document.objects.filter(pk=document.pk).update(target_index_job_id=job.id)
    document.refresh_from_db()
    return document, version, job


def make_new_document(org, user, *, title="가상 새 문서.md", format="md", **extra):
    """저장 전(DRAFT) 문서 하나(버전 없음)."""
    return make_document(org, None, user, title=title, format=format, lifecycle="DRAFT", **extra)


def expire_lease(document):
    EditLease.objects.filter(document=document).update(expires_at=timezone.now() - timedelta(seconds=1))


def doc_path(org, document, tail):
    return api_url(org, f"documents/{document.id}/{tail}")


def start_editing(client, org, document, **kwargs):
    return send(client, "post", doc_path(org, document, "edit-lease/"), None, **kwargs)


def put_draft(client, org, document, *, draft_id, base_version_id, lease_token, content, schema_version=1, **kwargs):
    data = {
        "draft_id": str(draft_id),
        "base_version_id": str(base_version_id) if base_version_id is not None else None,
        "lease_token": str(lease_token),
        "schema_version": schema_version,
        "content": content,
    }
    return send(client, "put", doc_path(org, document, "draft/"), data, **kwargs)


def save(client, org, document, *, draft_id, lease_token, scope=None, **kwargs):
    data = {"draft_id": str(draft_id), "lease_token": str(lease_token)}
    if scope is not None:
        data["scope"] = scope
    return send(client, "post", doc_path(org, document, "save/"), data, **kwargs)


def conflict_copy(client, org, document, *, draft_id, replace_existing=None, **kwargs):
    data = {"draft_id": str(draft_id)}
    if replace_existing is not None:
        data["replace_existing"] = replace_existing
    return send(client, "post", doc_path(org, document, "draft/conflict-copy/"), data, **kwargs)


def discard(client, org, document, **kwargs):
    return send(client, "post", doc_path(org, document, "discard/"), None, **kwargs)


def get_json(client, url):
    return client.get(url)
