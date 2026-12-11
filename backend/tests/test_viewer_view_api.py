"""GET documents/{id}/view/ 와 view/content/ (API 명세서 5절, 확장 D57·D67): 활성 READY 버전만, 거절은 바이트 단위로 같은 404, 옛 버전 인용은 현재 버전 + notice."""

import os
import uuid

import pytest
from django.utils import timezone

from library.documents import storage
from library.documents.models import Document, DocumentVersion
from organizations.models import DepartmentMembership, Membership
from tests.api_client import body, new_client
from tests.document_api import api_url
from tests.document_helpers import make_document, make_job, make_version
from tests.factories import make_department, make_org
from tests.viewer_helpers import SANITIZED_HTML, make_stored_document, neutral, reader_client

pytestmark = pytest.mark.django_db


@pytest.fixture
def org():
    return make_org("가상조직")


def view_url(org, document_id, query=""):
    return api_url(org, f"documents/{document_id}/view/{query}")


def content_url(org, document_id):
    return api_url(org, f"documents/{document_id}/view/content/")


def replace_with_v2(org, document, old_version):
    """활성 버전을 v2로 바꾼다(교체가 끝난 상태)."""
    DocumentVersion.objects.filter(pk=old_version.pk).update(status="SUPERSEDED")
    new_version = make_version(document, version_no=2, status="ACTIVE", activated_at=timezone.now())
    new_job = make_job(new_version, status="READY", kind="REPLACE")
    html_key = f"org/{org.id}/html/{new_version.id}/{new_job.id}.html"
    storage.put_bytes(html_key, "<p>두 번째 버전 본문</p>".encode())
    DocumentVersion.objects.filter(pk=new_version.pk).update(html_storage_key=html_key)
    Document.objects.filter(pk=document.pk).update(
        active_version_id=new_version.id, active_index_job_id=new_job.id, target_index_job_id=new_job.id
    )
    new_version.refresh_from_db()
    return new_version


def test_an_html_document_view_points_at_the_content_url(org):
    document, version, _, _ = make_stored_document(org, format="md")
    client, _ = reader_client(org, "reader")

    response = client.get(view_url(org, document.id))

    assert response.status_code == 200
    assert body(response) == {
        "document": {"id": str(document.id), "title": document.title, "format": "md"},
        "version": {"id": str(version.id), "version_no": 1},
        "viewer": "html",
        "content_url": f"/api/v1/organizations/{org.id}/documents/{document.id}/view/content/",
        "notice": None,
    }
    assert response["Cache-Control"] == "no-store, private"


def test_a_pdf_document_view_points_at_the_file_url_with_the_pdf_viewer(org):
    document, version, _, _ = make_stored_document(org, format="pdf")
    client, _ = reader_client(org, "reader")

    data = body(client.get(view_url(org, document.id)))

    assert data["viewer"] == "pdfjs"
    assert data["content_url"] == f"/api/v1/organizations/{org.id}/documents/{document.id}/versions/{version.id}/file/"


def test_the_content_is_the_stored_sanitized_html_unchanged_with_isolation_headers(org):
    document, _, _, _ = make_stored_document(org, format="md")
    client, _ = reader_client(org, "reader")

    response = client.get(content_url(org, document.id))

    assert response.status_code == 200
    assert response.content.decode() == SANITIZED_HTML
    assert response["Content-Type"] == "text/html; charset=utf-8"
    assert response["Cache-Control"] == "no-store, private"
    assert response["X-Content-Type-Options"] == "nosniff"
    # 정화 HTML은 style 속성을 쓰지 않으므로 인라인 스타일도 허용하지 않는다(README와 같은 값).
    assert response["Content-Security-Policy"] == "sandbox; default-src 'none'"
    # 화면은 content_url을 iframe src로 열지 않고 가져온 HTML을 srcdoc에 넣는다(시스템 아키텍처 3.5). 그래서 어디서도 프레임에 못 들어간다.
    assert response["X-Frame-Options"] == "DENY"


def test_a_pdf_has_no_html_content_so_view_content_is_404(org):
    document, _, _, _ = make_stored_document(org, format="pdf")
    client, _ = reader_client(org, "reader")

    assert client.get(content_url(org, document.id)).status_code == 404


def test_citing_an_older_version_opens_the_current_version_with_a_notice(org):
    document, v1, _, _ = make_stored_document(org, format="md")
    v2 = replace_with_v2(org, document, v1)
    client, _ = reader_client(org, "reader")

    data = body(client.get(view_url(org, document.id, f"?version_id={v1.id}")))

    assert data["version"] == {"id": str(v2.id), "version_no": 2}
    assert data["notice"] == {
        "cited_version_no": 1,
        "current_version_no": 2,
        "message": "문서가 바뀌었습니다. 인용한 v1 대신 현재 v2을 보여 줍니다",
    }
    assert client.get(content_url(org, document.id)).content.decode() == "<p>두 번째 버전 본문</p>"


def test_citing_the_active_version_has_no_notice(org):
    document, v1, _, _ = make_stored_document(org, format="md")
    client, _ = reader_client(org, "reader")

    assert body(client.get(view_url(org, document.id, f"?version_id={v1.id}")))["notice"] is None


def test_a_version_id_of_another_document_or_unknown_is_404_and_a_malformed_one_is_400(org):
    document, _, _, _ = make_stored_document(org, format="md")
    other, other_version, _, _ = make_stored_document(org, format="md")
    client, _ = reader_client(org, "reader")

    assert client.get(view_url(org, document.id, f"?version_id={other_version.id}")).status_code == 404
    assert client.get(view_url(org, document.id, f"?version_id={uuid.uuid4()}")).status_code == 404
    assert client.get(view_url(org, document.id, "?version_id=oops")).status_code == 400


def test_a_malformed_version_id_does_not_reveal_a_document_the_reader_cannot_see(org):
    purchasing = make_department(org, "구매팀")
    hidden, _, _, _ = make_stored_document(org, format="md", visibility="DEPARTMENTS", departments=[purchasing])
    client, _ = reader_client(org, "reader")

    assert client.get(view_url(org, hidden.id, "?version_id=oops")).status_code == 404


def denied_documents(org):
    purchasing = make_department(org, "구매팀")
    restricted, _, _, _ = make_stored_document(org, format="md", visibility="DEPARTMENTS", departments=[purchasing])
    deleted, _, _, _ = make_stored_document(org, format="md")
    Document.objects.filter(pk=deleted.pk).update(deleted_at=timezone.now())
    other, _, _, _ = make_stored_document(make_org("다른 조직"), format="md")
    draft = make_document(org, lifecycle="DRAFT", format="md")
    pending = make_document(org, lifecycle="UPLOAD_PENDING", format="md")
    no_active = make_document(org, lifecycle="READY", format="md")
    return [restricted.id, deleted.id, other.id, draft.id, pending.id, no_active.id, uuid.uuid4(), "not-a-uuid"]


def test_missing_unauthorized_deleted_draft_pending_and_unindexed_documents_are_the_same_404(org):
    client, _ = reader_client(org, "reader")

    denied = denied_documents(org)
    responses = [client.get(view_url(org, document_id)) for document_id in denied]
    content_responses = [client.get(content_url(org, document_id)) for document_id in denied]

    assert {response.status_code for response in responses + content_responses} == {404}
    assert len({neutral(response) for response in responses + content_responses}) == 1
    assert responses[0]["Cache-Control"] == "no-store, private"


def test_a_missing_stored_html_is_the_same_404(org):
    document, version, _, _ = make_stored_document(org, format="md")
    os.remove(storage.local_path(version.html_storage_key))
    client, _ = reader_client(org, "reader")

    assert client.get(content_url(org, document.id)).status_code == 404


def test_revocation_applies_to_the_very_next_view_and_a_repeat_is_refused(org):
    purchasing = make_department(org, "구매팀")
    document, _, _, _ = make_stored_document(org, format="md", visibility="DEPARTMENTS", departments=[purchasing])
    client, user = reader_client(org, "reader", departments=[purchasing])
    assert client.get(view_url(org, document.id)).status_code == 200
    assert client.get(content_url(org, document.id)).status_code == 200

    DepartmentMembership.objects.filter(org=org, user=user).delete()

    for url in (view_url(org, document.id), content_url(org, document.id)):
        assert client.get(url).status_code == 404
        assert client.get(url, HTTP_IF_NONE_MATCH='"x"', HTTP_IF_MODIFIED_SINCE="Wed, 01 Jan 2031 00:00:00 GMT").status_code == 404


def test_revoking_the_membership_refuses_the_next_content_request(org):
    document, _, _, _ = make_stored_document(org, format="md")
    client, user = reader_client(org, "reader")
    assert client.get(content_url(org, document.id)).status_code == 200

    Membership.objects.filter(org=org, user=user).update(revoked_at=timezone.now())

    assert client.get(content_url(org, document.id)).status_code == 404


def test_an_unauthenticated_request_is_401(org):
    document, _, _, _ = make_stored_document(org, format="md")

    assert new_client().get(view_url(org, document.id)).status_code == 401
    assert new_client().get(content_url(org, document.id)).status_code == 401
