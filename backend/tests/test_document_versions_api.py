"""POST documents/{id}/versions/ (새 버전, 같은 형식만)와 POST documents/{id}/reindex/ (API 명세서 3절, 시스템 아키텍처 5.4, 확장 D54).

교체는 새 DocumentVersion과 IndexJob(REPLACE)을 만들고 목표를 바꾼다. 활성 버전은 성공할 때까지 그대로다. 이전 목표 버전은
활성이 아니고 아직 활성화 전이면 DISCARDED가 된다.
"""

import os
import uuid

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone

from library.documents.models import Document, DocumentVersion, IndexJob
from tests.api_client import body, logged_in_client
from tests.document_api import admin_client, api_url, send
from tests.document_helpers import make_document, make_job, make_member_user, make_ready_document, make_version
from tests.factories import make_department, make_membership, make_org, make_user
from tests.format_samples import make_simple_pdf

pytestmark = pytest.mark.django_db

MARKDOWN = "# 가상 개정판\n\n승인은 팀장이 한다.".encode()


@pytest.fixture
def org():
    return make_org("가상조직")


@pytest.fixture
def boss(org):
    client, membership = admin_client(org, "boss")
    return client, membership.user


def put_version(client, org, document, content=MARKDOWN, name="가상 개정판.md", **kwargs):
    return send(client, "post", api_url(org, f"documents/{document.id}/versions/"), {"file": SimpleUploadedFile(name, content)}, multipart=True, **kwargs)


def reindex(client, org, document, **kwargs):
    return send(client, "post", api_url(org, f"documents/{document.id}/reindex/"), None, **kwargs)


def original_files(settings):
    return [name for _, _, files in os.walk(settings.ORIGINAL_STORAGE_ROOT) for name in files]


def md_document(org, user, **extra):
    return make_ready_document(org, user=user, title="가상.md", format="md", **extra)


# --- 새 버전 ---


def test_a_new_version_returns_202_with_a_replace_job_and_keeps_the_active_version(org, boss):
    client, user = boss
    document, v1, job1 = md_document(org, user)

    response = put_version(client, org, document)

    assert response.status_code == 202
    data = body(response)
    assert data["job"]["kind"] == "REPLACE" and data["job"]["status"] == "QUEUED" and data["job"]["version_no"] == 2
    assert data["version"]["version_no"] == 2
    assert data["active_version"]["id"] == str(v1.id)  # 활성 버전은 성공 때까지 그대로
    assert data["target_job"]["id"] == data["job"]["id"]
    document.refresh_from_db()
    v2 = DocumentVersion.objects.get(document=document, version_no=2)
    new_job = IndexJob.objects.get(id=data["job"]["id"])
    assert (v2.status, v2.source, v2.format) == ("VALIDATED", "UPLOAD", "md")
    assert (new_job.version_id, new_job.kind, new_job.requested_by_user_id) == (v2.id, "REPLACE", user.id)
    assert (document.active_version_id, document.active_index_job_id, document.target_index_job_id) == (v1.id, job1.id, new_job.id)
    v1.refresh_from_db()
    assert v1.status == "ACTIVE"
    assert document.lifecycle == "READY"


def test_the_same_key_replays_the_new_version_202_without_a_second_version(org, boss):
    client, user = boss
    document, _, _ = md_document(org, user)
    key = uuid.uuid4()

    first = put_version(client, org, document, key=key)
    replay = put_version(client, org, document, key=key)

    assert (first.status_code, replay.status_code) == (202, 202)
    assert body(first) == body(replay)
    assert DocumentVersion.objects.filter(document=document).count() == 2
    assert IndexJob.objects.filter(document=document, kind="REPLACE").count() == 1


def test_a_second_new_version_discards_the_unactivated_previous_target(org, boss):
    client, user = boss
    document, v1, _ = md_document(org, user)
    put_version(client, org, document)
    v2 = DocumentVersion.objects.get(document=document, version_no=2)

    put_version(client, org, document, content="# 셋째 개정판".encode())

    v2.refresh_from_db()
    v1.refresh_from_db()
    assert v2.status == "DISCARDED"
    assert v1.status == "ACTIVE"  # 활성 버전은 밀려나도 버리지 않는다
    assert DocumentVersion.objects.get(document=document, version_no=3).status == "VALIDATED"
    assert Document.objects.get(pk=document.pk).target_index_job_id == IndexJob.objects.get(version__version_no=3, document=document).id


def test_replacing_while_the_target_is_a_reindex_of_the_active_version_keeps_that_version_active(org, boss):
    client, user = boss
    document, v1, job1 = md_document(org, user)
    reindex_job = make_job(v1, kind="REINDEX")
    Document.objects.filter(pk=document.pk).update(target_index_job_id=reindex_job.id)

    put_version(client, org, document)

    v1.refresh_from_db()
    assert v1.status == "ACTIVE"


def test_a_failed_previous_target_version_stays_failed(org, boss):
    client, user = boss
    document, v1, _ = md_document(org, user)
    v2 = make_version(document, version_no=2, status="FAILED", failure_code="PDF_NO_TEXT")
    failed = make_job(v2, kind="REPLACE", status="FAILED", failure_code="PDF_NO_TEXT")
    Document.objects.filter(pk=document.pk).update(target_index_job_id=failed.id)

    put_version(client, org, document)

    v2.refresh_from_db()
    assert v2.status == "FAILED"


def test_a_file_of_another_format_is_422_format_mismatch_and_leaves_nothing(org, boss, settings, tmp_path):
    # md 문서에 pdf를 올리면 FORMAT_MISMATCH다(1단계 기본 설정 pdf, md, txt).
    client, user = boss
    document, _, _ = md_document(org, user)
    path = tmp_path / "ok.pdf"
    make_simple_pdf(path, [["가상 문단"]])

    response = put_version(client, org, document, content=path.read_bytes(), name="다른 형식.pdf")

    assert response.status_code == 422
    data = body(response)
    assert (data["code"], data["next_action"]) == ("FORMAT_MISMATCH", "REPLACE_FILE")
    assert original_files(settings) == []
    assert DocumentVersion.objects.filter(document=document).count() == 1
    assert IndexJob.objects.filter(document=document).count() == 1


def test_a_pdf_for_a_docx_document_is_a_format_mismatch_with_docx_enabled(org, boss, settings, tmp_path):
    # 1단계 기본에는 docx가 꺼져 있다. 시험 설정에서 켜고 docx 문서에 pdf 새 버전을 올린다(T17).
    settings.ENABLED_FORMATS = ["pdf", "md", "txt", "docx"]
    client, user = boss
    document, _, _ = make_ready_document(org, user=user, title="가상 규정.docx", format="docx")
    path = tmp_path / "ok.pdf"
    make_simple_pdf(path, [["가상 문단"]])

    response = put_version(client, org, document, content=path.read_bytes(), name="가상 규정.pdf")

    assert (response.status_code, body(response)["code"]) == (422, "FORMAT_MISMATCH")


def test_a_pdf_for_a_docx_document_is_a_format_mismatch_even_when_docx_is_not_enabled(org, boss, tmp_path):
    client, user = boss
    document, _, _ = make_ready_document(org, user=user, title="가상 규정.docx", format="docx")
    path = tmp_path / "ok.pdf"
    make_simple_pdf(path, [["가상 문단"]])

    response = put_version(client, org, document, content=path.read_bytes(), name="가상 규정.pdf")

    assert (response.status_code, body(response)["code"]) == (422, "FORMAT_MISMATCH")


@pytest.mark.parametrize("lifecycle", ["DRAFT", "UPLOAD_PENDING"])
def test_only_a_ready_document_takes_a_new_version(org, boss, settings, lifecycle):
    client, user = boss
    document = make_document(org, user=user, title="가상.md", format="md", lifecycle=lifecycle)

    response = put_version(client, org, document)

    assert (response.status_code, body(response)["code"]) == (409, "DOCUMENT_STATE_CONFLICT")
    assert not DocumentVersion.objects.filter(document=document).exists()
    assert original_files(settings) == []


@pytest.mark.parametrize(
    "content, name, status, code",
    [(b"", "빈.md", 415, "FILE_UNSUPPORTED_TYPE"), (b"abc", "메모.hwp", 415, "FILE_UNSUPPORTED_TYPE"), ("텍스트".encode(), "가짜.pdf", 415, "PDF_UNSUPPORTED_TYPE")],
)
def test_bad_files_are_rejected_before_anything_is_stored(org, boss, settings, content, name, status, code):
    client, user = boss
    document, _, _ = md_document(org, user)

    response = put_version(client, org, document, content=content, name=name)

    assert (response.status_code, body(response)["code"]) == (status, code)
    assert original_files(settings) == []


def test_a_file_over_the_cap_is_413(org, boss, settings):
    client, user = boss
    settings.UPLOAD_MAX_BYTES = {**settings.UPLOAD_MAX_BYTES, "md": 10}
    document, _, _ = md_document(org, user)

    response = put_version(client, org, document, content=b"#" * 11)

    assert (response.status_code, body(response)["code"]) == (413, "FILE_TOO_LARGE")


def test_a_missing_key_or_file_is_invalid_input(org, boss):
    client, user = boss
    document, _, _ = md_document(org, user)

    assert body(put_version(client, org, document, key=None))["errors"][0]["field"] == "Idempotency-Key"
    nofile = send(client, "post", api_url(org, f"documents/{document.id}/versions/"), {"x": "y"}, multipart=True)
    assert (nofile.status_code, body(nofile)["errors"][0]["field"]) == (400, "/file")


def test_versions_of_hidden_or_foreign_or_deleted_documents_are_404_and_members_are_403(org, boss):
    client, user = boss
    purchasing, sales = make_department(org, "구매팀"), make_department(org, "영업팀")
    sales_client, _ = admin_client(org, "sales", sales)
    hidden, _, _ = md_document(org, user, visibility="DEPARTMENTS", departments=[purchasing])
    member = make_user("member")
    make_membership(org, member, "MEMBER")

    assert put_version(sales_client, org, hidden).status_code == 404
    foreign_org = make_org("남의 조직")
    foreign, _, _ = make_ready_document(foreign_org, user=make_member_user(foreign_org))
    assert put_version(client, org, foreign).status_code == 404
    deleted, _, _ = md_document(org, user)
    Document.objects.filter(pk=deleted.pk).update(deleted_at=timezone.now())
    assert put_version(client, org, deleted).status_code == 404
    assert put_version(logged_in_client("member"), org, hidden).status_code == 403
    assert send(client, "post", api_url(org, f"documents/{uuid.uuid4()}/versions/"), {}, multipart=True).status_code == 404


# --- 수동 재색인 ---


def test_reindex_creates_a_reindex_job_on_the_active_version(org, boss):
    client, user = boss
    document, v1, job1 = md_document(org, user)

    response = reindex(client, org, document)

    assert response.status_code == 202
    data = body(response)
    assert data["job"]["kind"] == "REINDEX" and data["job"]["status"] == "QUEUED" and data["job"]["version_no"] == 1
    assert data["target_job"]["id"] == data["job"]["id"]
    new_job = IndexJob.objects.get(id=data["job"]["id"])
    assert (new_job.version_id, new_job.requested_by_user_id) == (v1.id, user.id)
    document.refresh_from_db()
    assert (document.active_index_job_id, document.target_index_job_id) == (job1.id, new_job.id)  # 기존 청크 세트는 성공 때까지 검색에 남는다
    assert DocumentVersion.objects.filter(document=document).count() == 1


def test_reindex_replays_for_the_same_key(org, boss):
    client, user = boss
    document, _, _ = md_document(org, user)
    key = uuid.uuid4()

    first, second = reindex(client, org, document, key=key), reindex(client, org, document, key=key)

    assert (first.status_code, second.status_code) == (202, 202)
    assert body(first) == body(second)
    assert IndexJob.objects.filter(document=document, kind="REINDEX").count() == 1


def test_reindex_without_an_active_version_is_a_state_conflict(org, boss):
    client, user = boss
    document = make_document(org, user=user, title="가상.md", format="md")
    failed = make_job(make_version(document, status="FAILED", failure_code="PDF_NO_TEXT"), status="FAILED", failure_code="PDF_NO_TEXT")
    Document.objects.filter(pk=document.pk).update(target_index_job_id=failed.id)

    response = reindex(client, org, document)

    assert (response.status_code, body(response)["code"]) == (409, "DOCUMENT_STATE_CONFLICT")
    assert IndexJob.objects.filter(document=document).count() == 1


@pytest.mark.parametrize("lifecycle", ["DRAFT", "UPLOAD_PENDING"])
def test_reindex_of_a_document_that_is_not_ready_is_a_state_conflict(org, boss, lifecycle):
    client, user = boss
    document = make_document(org, user=user, title="가상.md", format="md", lifecycle=lifecycle)

    assert reindex(client, org, document).status_code == 409


def test_reindex_discards_an_unactivated_replacement_it_pushes_off_the_target(org, boss):
    client, user = boss
    document, v1, _ = md_document(org, user)
    put_version(client, org, document)
    v2 = DocumentVersion.objects.get(document=document, version_no=2)

    reindex(client, org, document)

    v2.refresh_from_db()
    assert v2.status == "DISCARDED"


def test_reindex_needs_a_key_and_is_hidden_from_other_scopes(org, boss):
    client, user = boss
    purchasing, sales = make_department(org, "구매팀"), make_department(org, "영업팀")
    sales_client, _ = admin_client(org, "sales", sales)
    document, _, _ = md_document(org, user, visibility="DEPARTMENTS", departments=[purchasing])

    assert reindex(client, org, document, key=None).status_code == 400
    assert reindex(sales_client, org, document).status_code == 404
