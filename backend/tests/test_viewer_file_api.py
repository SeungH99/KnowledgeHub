"""GET documents/{id}/versions/{vid}/file/ (API 명세서 5절, 시스템 아키텍처 4.4): PDF는 Range 206·416, 그 밖은 내려받기. 조각마다 판정한다."""

import os

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone

from library.documents import storage
from library.documents.models import Document, DocumentVersion
from organizations.models import DepartmentMembership, Membership
from tests.api_client import new_client
from tests.document_api import api_url
from tests.document_helpers import make_job, make_version
from tests.factories import make_department, make_org
from tests.viewer_helpers import MD_BYTES, PDF_BYTES, make_stored_document, neutral, reader_client

pytestmark = pytest.mark.django_db


@pytest.fixture
def org():
    return make_org("가상조직")


def file_url(org, document, version):
    return api_url(org, f"documents/{document.id}/versions/{version.id}/file/")


def read(response):
    return b"".join(response.streaming_content) if response.streaming else response.content


def test_a_pdf_is_served_whole_with_range_support_and_no_store_private(org):
    document, version, _, _ = make_stored_document(org)
    client, _ = reader_client(org, "reader")

    response = client.get(file_url(org, document, version))

    assert response.status_code == 200
    assert read(response) == PDF_BYTES
    assert response["Content-Type"] == "application/pdf"
    assert response["Accept-Ranges"] == "bytes"
    assert response["Content-Length"] == str(len(PDF_BYTES))
    assert response["Cache-Control"] == "no-store, private"
    assert "attachment" not in response.get("Content-Disposition", "")
    assert response["X-Content-Type-Options"] == "nosniff"


@pytest.mark.parametrize(
    "header, first, last",
    [
        ("bytes=0-9", 0, 9),
        ("bytes=10-", 10, len(PDF_BYTES) - 1),
        ("bytes=-5", len(PDF_BYTES) - 5, len(PDF_BYTES) - 1),
        ("bytes=100-99999999", 100, len(PDF_BYTES) - 1),
        ("bytes=5-5", 5, 5),
    ],
)
def test_a_single_range_is_a_206_with_content_range(org, header, first, last):
    document, version, _, _ = make_stored_document(org)
    client, _ = reader_client(org, "reader")

    response = client.get(file_url(org, document, version), HTTP_RANGE=header)

    assert response.status_code == 206
    assert read(response) == PDF_BYTES[first : last + 1]
    assert response["Content-Range"] == f"bytes {first}-{last}/{len(PDF_BYTES)}"
    assert response["Content-Length"] == str(last - first + 1)
    assert response["Cache-Control"] == "no-store, private"


@pytest.mark.parametrize("header", [f"bytes={len(PDF_BYTES)}-", f"bytes={len(PDF_BYTES) + 50}-{len(PDF_BYTES) + 60}", "bytes=-0"])
def test_an_unsatisfiable_range_is_416_with_the_size(org, header):
    document, version, _, _ = make_stored_document(org)
    client, _ = reader_client(org, "reader")

    response = client.get(file_url(org, document, version), HTTP_RANGE=header)

    assert response.status_code == 416
    assert response["Content-Range"] == f"bytes */{len(PDF_BYTES)}"
    assert response["Cache-Control"] == "no-store, private"
    assert response["Content-Type"].startswith("application/problem+json")


@pytest.mark.parametrize("header", ["bytes=abc", "items=0-4", "bytes=9-3", "bytes=0-4,10-12", "bytes=--5"])
def test_a_malformed_or_multi_range_header_is_ignored_and_the_whole_file_is_sent(org, header):
    document, version, _, _ = make_stored_document(org)
    client, _ = reader_client(org, "reader")

    response = client.get(file_url(org, document, version), HTTP_RANGE=header)

    assert response.status_code == 200
    assert read(response) == PDF_BYTES


def test_download_flag_makes_a_pdf_an_attachment(org):
    document, version, _, _ = make_stored_document(org)
    client, _ = reader_client(org, "reader")

    response = client.get(file_url(org, document, version) + "?download=1")

    assert response.status_code == 200
    assert response["Content-Disposition"].startswith("attachment;")
    assert "filename*=" in response["Content-Disposition"]


def test_a_non_pdf_original_is_always_an_attachment_and_the_original_bytes(org):
    document, version, _, _ = make_stored_document(org, format="md")
    client, _ = reader_client(org, "reader")

    response = client.get(file_url(org, document, version))

    assert response.status_code == 200
    assert read(response) == MD_BYTES
    assert response["Content-Disposition"].startswith("attachment;")
    assert response["Cache-Control"] == "no-store, private"


def test_only_the_active_version_is_served(org):
    document, old_version, old_job, _ = make_stored_document(org)
    DocumentVersion.objects.filter(pk=old_version.pk).update(status="SUPERSEDED")
    new_version = make_version(document, version_no=2, status="ACTIVE", activated_at=timezone.now())
    new_job = make_job(new_version, status="READY", kind="REPLACE")
    Document.objects.filter(pk=document.pk).update(
        active_version_id=new_version.id, active_index_job_id=new_job.id, target_index_job_id=new_job.id
    )
    stored = storage.store(org.id, SimpleUploadedFile("v2.pdf", b"%PDF-1.4 v2"))
    DocumentVersion.objects.filter(pk=new_version.pk).update(storage_key=stored.key)
    client, _ = reader_client(org, "reader")

    assert client.get(file_url(org, document, old_version)).status_code == 404
    assert read(client.get(file_url(org, document, new_version))) == b"%PDF-1.4 v2"


def test_every_denial_is_the_same_404_including_a_range_request(org):
    purchasing = make_department(org, "구매팀")
    restricted, restricted_version, _, _ = make_stored_document(org, visibility="DEPARTMENTS", departments=[purchasing])
    deleted, deleted_version, _, _ = make_stored_document(org)
    Document.objects.filter(pk=deleted.pk).update(deleted_at=timezone.now())
    other_doc, other_version, _, _ = make_stored_document(make_org("다른 조직"))
    ok, ok_version, _, _ = make_stored_document(org)
    client, _ = reader_client(org, "reader")

    urls = [
        file_url(org, restricted, restricted_version),
        file_url(org, deleted, deleted_version),
        api_url(org, f"documents/{other_doc.id}/versions/{other_version.id}/file/"),
        api_url(org, f"documents/{ok.id}/versions/{restricted_version.id}/file/"),
        api_url(org, f"documents/{ok.id}/versions/{ok_version.id}x/file/"),
        api_url(org, f"documents/not-a-uuid/versions/{ok_version.id}/file/"),
        api_url(org, "documents/00000000-0000-4000-8000-000000000000/versions/00000000-0000-4000-8000-000000000001/file/"),
    ]
    responses = [client.get(url) for url in urls] + [client.get(urls[0], HTTP_RANGE="bytes=0-9")]

    assert {response.status_code for response in responses} == {404}
    assert len({neutral(response) for response in responses}) == 1
    assert responses[0]["Cache-Control"] == "no-store, private"


def test_a_missing_stored_file_is_the_same_404_not_a_500(org):
    document, version, _, _ = make_stored_document(org)
    os.remove(storage.local_path(version.storage_key))
    client, _ = reader_client(org, "reader")

    assert client.get(file_url(org, document, version)).status_code == 404


def test_revoking_access_refuses_the_next_range_piece_and_a_repeated_request(org):
    purchasing = make_department(org, "구매팀")
    document, version, _, _ = make_stored_document(org, visibility="DEPARTMENTS", departments=[purchasing])
    client, user = reader_client(org, "reader", departments=[purchasing])
    first = client.get(file_url(org, document, version), HTTP_RANGE="bytes=0-9")
    assert first.status_code == 206
    assert first["Cache-Control"] == "no-store, private"

    DepartmentMembership.objects.filter(org=org, user=user).delete()

    assert client.get(file_url(org, document, version), HTTP_RANGE="bytes=10-19").status_code == 404
    assert client.get(file_url(org, document, version)).status_code == 404


def test_revoking_the_membership_refuses_the_next_request(org):
    document, version, _, _ = make_stored_document(org)
    client, user = reader_client(org, "reader")
    assert client.get(file_url(org, document, version)).status_code == 200

    Membership.objects.filter(org=org, user=user).update(revoked_at=timezone.now())

    assert client.get(file_url(org, document, version)).status_code == 404


def test_an_unauthenticated_request_is_401(org):
    document, version, _, _ = make_stored_document(org)

    assert new_client().get(file_url(org, document, version)).status_code == 401


@pytest.mark.parametrize(
    "format, content_type",
    [("pdf", "application/pdf"), ("md", "text/markdown; charset=utf-8"), ("txt", "text/plain; charset=utf-8")],
)
def test_the_content_type_comes_from_the_format_not_from_the_editable_title(org, format, content_type):
    document, version, _, _ = make_stored_document(org, format=format, title="가상.exe")
    client, _ = reader_client(org, "reader")

    response = client.get(file_url(org, document, version))

    assert response.status_code == 200
    assert response["Content-Type"] == content_type
