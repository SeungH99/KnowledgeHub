"""열람 API 시험 도우미: 실제 원본 파일과 정화 HTML이 저장소에 있는 활성 문서, 로그인한 읽는 사람 클라이언트. 모든 내용은 가상이다."""

import json

from django.core.files.uploadedfile import SimpleUploadedFile

from library.documents import storage
from library.documents.models import DocumentVersion
from organizations.models import DepartmentMembership, Role
from tests.api_client import body, logged_in_client
from tests.factories import make_membership, make_user
from tests.search_helpers import make_indexed_document

PDF_BYTES = b"%PDF-1.4 " + bytes(range(256)) * 4
MD_BYTES = "# 가상 규정\n\n구매는 팀장 승인을 받는다.\n".encode()
SANITIZED_HTML = '<h1 data-loc=\'{"kind":"heading","para":1,"path":["가상 규정"]}\'>가상 규정</h1><p>구매는 팀장 승인을 받는다.</p>'


def make_stored_document(org, folder=None, user=None, *, format="pdf", content=None, html=None, texts=None, **extra):
    """원본 파일(과 형식이 PDF가 아니면 정화 HTML)이 저장소에 실제로 있는 활성 READY 문서. (문서, 버전, 작업, 청크 목록)을 돌려준다."""
    content = content if content is not None else (PDF_BYTES if format == "pdf" else MD_BYTES)
    document, version, job, chunks = make_indexed_document(org, folder, user, format=format, texts=texts, **extra)
    stored = storage.store(org.id, SimpleUploadedFile(f"가상.{format}", content))
    fields = {"storage_key": stored.key, "sha256": stored.sha256, "byte_size": stored.byte_size}
    if format != "pdf":
        html_key = f"org/{org.id}/html/{version.id}/{job.id}.html"
        storage.put_bytes(html_key, (html if html is not None else SANITIZED_HTML).encode())
        fields["html_storage_key"] = html_key
    DocumentVersion.objects.filter(pk=version.pk).update(**fields)
    version.refresh_from_db()
    return document, version, job, chunks


def reader_client(org, username, role=Role.MEMBER, departments=(), revoked=False):
    """조직의 읽는 사람(기본 MEMBER)으로 로그인한 클라이언트와 사용자."""
    user = make_user(username)
    make_membership(org, user, role, revoked=revoked)
    for department in departments:
        DepartmentMembership.objects.create(org=org, department=department, user=user)
    return logged_in_client(username), user


def neutral(response):
    """같은 응답인지 비교하는 값: 상태, 내용 유형, 캐시 헤더, 요청 ID를 뺀 본문."""
    try:
        data = json.loads(response.content)
        data.pop("request_id", None)
        content = json.dumps(data, sort_keys=True)
    except ValueError:
        content = response.content
    return (response.status_code, response.headers.get("Content-Type"), response.headers.get("Cache-Control"), content)


__all__ = ["body", "make_stored_document", "neutral", "reader_client"]
