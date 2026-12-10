"""POST documents/{id}/file/ — 파일 대기 문서 채우기(API 명세서 3절, 시스템 아키텍처 5.2, ERD 4절, KH02, 확장 D44·D61).

동기 검증 -> 내용 주소 원본 저장 -> 한 트랜잭션(Document FOR UPDATE, UPLOAD_PENDING 확인, 버전 VALIDATED, 작업 QUEUED INITIAL, READY) -> 202.
"""

import hashlib
import os
import uuid

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone

from idempotency.models import IdempotencyRecord
from library.documents import storage
from library.documents.models import Document, DocumentVersion, IndexJob
from library.folders.models import Folder
from library.upload_batch.models import UploadBatch
from organizations.models import Role
from tests.api_client import body, logged_in_client
from tests.document_api import admin_client, api_url, send
from tests.document_helpers import make_document, make_member_user
from tests.factories import make_department, make_membership, make_org, make_user
from tests.format_samples import make_simple_pdf

pytestmark = pytest.mark.django_db

MARKDOWN = "# 가상 구매 절차\n\n승인은 팀장이 한다.".encode()


@pytest.fixture
def org():
    return make_org("가상조직")


@pytest.fixture
def root(org):
    return Folder.objects.get(org=org, parent__isnull=True)


@pytest.fixture
def admin(org):
    client, membership = admin_client(org, "boss")
    return client, membership.user


def pending(org, user, title="가상 구매 절차.md", format="md", batch=None, **extra):
    return make_document(org, user=user, title=title, format=format, lifecycle="UPLOAD_PENDING", upload_batch=batch, **extra)


def file_url(org, document):
    return api_url(org, f"documents/{document.id}/file/")


def put_file(client, org, document, content=MARKDOWN, name="가상 구매 절차.md", **kwargs):
    return send(client, "post", file_url(org, document), {"file": SimpleUploadedFile(name, content)}, multipart=True, **kwargs)


def original_files(settings):
    return [name for _, _, files in os.walk(settings.ORIGINAL_STORAGE_ROOT) for name in files]


def test_filling_a_pending_document_returns_202_and_makes_it_ready_with_a_queued_job(org, admin):
    client, user = admin
    document = pending(org, user)

    response = put_file(client, org, document)

    assert response.status_code == 202
    data = body(response)
    assert data["id"] == str(document.id)
    assert data["lifecycle"] == "READY"
    assert data["pending_expires_at"] is None
    assert data["active_version"] is None
    assert data["job"]["status"] == "QUEUED" and data["job"]["kind"] == "INITIAL" and data["job"]["version_no"] == 1
    assert data["target_job"]["id"] == data["job"]["id"]
    document.refresh_from_db()
    job = IndexJob.objects.get(id=data["job"]["id"])
    version = DocumentVersion.objects.get(document=document)
    assert (document.lifecycle, document.target_index_job_id, document.active_version_id) == ("READY", job.id, None)
    assert (version.version_no, version.status, version.source, version.format) == (1, "VALIDATED", "UPLOAD", "md")
    assert (job.version_id, job.status, job.kind, job.requested_by_user_id) == (version.id, "QUEUED", "INITIAL", user.id)


def test_the_original_is_stored_content_addressed_and_referenced_by_the_version(org, admin, settings):
    client, user = admin
    document = pending(org, user)

    put_file(client, org, document)

    sha = hashlib.sha256(MARKDOWN).hexdigest()
    version = DocumentVersion.objects.get(document=document)
    assert (version.sha256, version.byte_size, version.storage_key) == (sha, len(MARKDOWN), f"org/{org.id}/sha256/{sha}")
    with storage.open_original(version.storage_key) as handle:
        assert handle.read() == MARKDOWN


def test_the_same_key_replays_the_202_and_the_job_count_does_not_change(org, admin):
    # KH02: 같은 키 재전송에서 202 재생과 작업 수 불변
    client, user = admin
    document = pending(org, user)
    key = uuid.uuid4()

    first = put_file(client, org, document, key=key)
    second = put_file(client, org, document, key=key)
    third = put_file(client, org, document, key=key)

    assert (first.status_code, second.status_code, third.status_code) == (202, 202, 202)
    assert body(first) == body(second) == body(third)
    assert IndexJob.objects.filter(document=document).count() == 1
    assert DocumentVersion.objects.filter(document=document).count() == 1
    record = IdempotencyRecord.objects.get(key=key)
    assert (record.operation, record.target_key, record.response_status) == ("documents.file", str(document.id), 202)


def test_the_same_key_with_a_different_file_is_a_conflict_and_stores_nothing_new(org, admin, settings):
    client, user = admin
    document = pending(org, user)
    key = uuid.uuid4()
    put_file(client, org, document, key=key)
    before = original_files(settings)

    response = put_file(client, org, document, content="# 다른 내용".encode(), key=key)

    assert response.status_code == 409
    assert body(response)["code"] == "IDEMPOTENCY_KEY_CONFLICT"
    assert original_files(settings) == before
    assert IndexJob.objects.filter(document=document).count() == 1


@pytest.mark.parametrize("lifecycle", ["READY", "DRAFT"])
def test_only_a_pending_document_can_be_filled_other_states_are_409_and_leave_nothing(org, admin, settings, lifecycle):
    client, user = admin
    document = make_document(org, user=user, title="가상.md", format="md", lifecycle=lifecycle)

    response = put_file(client, org, document)

    assert response.status_code == 409
    assert body(response)["code"] == "DOCUMENT_STATE_CONFLICT"
    assert not IndexJob.objects.filter(document=document).exists()
    assert not DocumentVersion.objects.filter(document=document).exists()
    assert original_files(settings) == []  # 방금 저장한 원문은 지운다
    document.refresh_from_db()
    assert document.lifecycle == lifecycle


def test_a_409_keeps_an_original_that_another_version_already_uses(org, admin, settings):
    client, user = admin
    first = pending(org, user, "첫째.md")
    put_file(client, org, first)
    second = make_document(org, user=user, title="둘째.md", format="md", lifecycle="READY")

    response = put_file(client, org, second)  # 같은 내용

    assert response.status_code == 409
    assert len(original_files(settings)) == 1
    with storage.open_original(DocumentVersion.objects.get(document=first).storage_key) as handle:
        assert handle.read() == MARKDOWN


def test_a_conflict_409_is_replayed_for_the_same_key(org, admin):
    client, user = admin
    document = make_document(org, user=user, title="가상.md", format="md", lifecycle="READY")
    key = uuid.uuid4()

    first = put_file(client, org, document, key=key)
    second = put_file(client, org, document, key=key)

    assert (first.status_code, second.status_code) == (409, 409)
    assert body(second)["code"] == "DOCUMENT_STATE_CONFLICT"


@pytest.mark.parametrize(
    "content, name, status, code",
    [
        (b"", "빈.md", 415, "FILE_UNSUPPORTED_TYPE"),
        (b"abc", "메모.hwp", 415, "FILE_UNSUPPORTED_TYPE"),
        ("텍스트".encode(), "가짜.pdf", 415, "PDF_UNSUPPORTED_TYPE"),
    ],
)
def test_synchronous_validation_rejects_bad_files_and_stores_nothing(org, admin, settings, content, name, status, code):
    client, user = admin
    document = pending(org, user)

    response = put_file(client, org, document, content=content, name=name)

    assert response.status_code == status
    assert body(response)["code"] == code
    assert body(response)["next_action"] == "REPLACE_FILE"
    assert original_files(settings) == []
    document.refresh_from_db()
    assert document.lifecycle == "UPLOAD_PENDING"


def test_a_file_over_the_cap_is_413(org, admin, settings):
    client, user = admin
    settings.UPLOAD_MAX_BYTES = {**settings.UPLOAD_MAX_BYTES, "md": 10}
    document = pending(org, user)

    response = put_file(client, org, document, content=b"#" * 11)

    assert response.status_code == 413
    assert body(response)["code"] == "FILE_TOO_LARGE"
    assert original_files(settings) == []


def test_an_oversized_pdf_is_413_pdf_too_large(org, admin, settings):
    client, user = admin
    settings.UPLOAD_MAX_BYTES = {**settings.UPLOAD_MAX_BYTES, "pdf": 100}
    document = pending(org, user, "가상.pdf", "pdf")

    response = put_file(client, org, document, content=b"%PDF-1.4 " + b"x" * 200, name="가상.pdf")

    assert (response.status_code, body(response)["code"]) == (413, "PDF_TOO_LARGE")


def test_an_encrypted_pdf_is_422(org, admin, tmp_path):
    from reportlab.pdfgen import canvas

    client, user = admin
    path = tmp_path / "locked.pdf"
    sheet = canvas.Canvas(str(path), encrypt="가상-암호")
    sheet.drawString(72, 720, "secret")
    sheet.showPage()
    sheet.save()
    document = pending(org, user, "가상.pdf", "pdf")

    response = put_file(client, org, document, content=path.read_bytes(), name="가상.pdf")

    assert (response.status_code, body(response)["code"]) == (422, "PDF_ENCRYPTED")


def test_a_valid_pdf_is_accepted(org, admin, tmp_path):
    client, user = admin
    path = tmp_path / "ok.pdf"
    make_simple_pdf(path, [["가상 구매 절차 첫 문단입니다."]])
    document = pending(org, user, "가상.pdf", "pdf")

    response = put_file(client, org, document, content=path.read_bytes(), name="가상.pdf")

    assert response.status_code == 202
    assert DocumentVersion.objects.get(document=document).format == "pdf"


def test_a_file_of_another_format_than_the_document_is_422_format_mismatch(org, admin, settings):
    client, user = admin
    document = pending(org, user, "가상.pdf", "pdf")

    response = put_file(client, org, document)  # 마크다운 파일

    assert (response.status_code, body(response)["code"]) == (422, "FORMAT_MISMATCH")
    assert original_files(settings) == []


def test_a_missing_file_part_is_invalid_input(org, admin):
    client, user = admin
    document = pending(org, user)

    response = send(client, "post", file_url(org, document), {"other": "x"}, multipart=True)

    assert response.status_code == 400
    assert body(response)["errors"][0]["field"] == "/file"


def test_a_missing_key_is_invalid_input(org, admin):
    client, user = admin

    response = put_file(client, org, pending(org, user), key=None)

    assert (response.status_code, body(response)["errors"][0]["field"]) == (400, "Idempotency-Key")


def test_documents_that_do_not_exist_or_are_out_of_scope_are_404(org, admin):
    client, user = admin
    foreign_org = make_org("남의 조직")
    foreign = pending(foreign_org, make_member_user(foreign_org))
    purchasing, sales = make_department(org, "구매팀"), make_department(org, "영업팀")
    sales_admin, sales_membership = admin_client(org, "sales", sales)
    hidden = pending(org, user, visibility="DEPARTMENTS", departments=[purchasing])

    assert put_file(client, org, foreign).status_code == 404
    assert put_file(sales_admin, org, hidden).status_code == 404
    assert send(client, "post", api_url(org, f"documents/{uuid.uuid4()}/file/"), {}, multipart=True).status_code == 404
    assert send(client, "post", api_url(org, "documents/not-a-uuid/file/"), {}, multipart=True).status_code == 404


def test_a_colleague_cannot_fill_someone_elses_pending_file_but_org_all_can(org):
    purchasing = make_department(org, "구매팀")
    owner_client, owner = admin_client(org, "owner", purchasing)
    colleague_client, _ = admin_client(org, "colleague", purchasing)
    boss_client, _ = admin_client(org, "boss")
    kwargs = {"visibility": "DEPARTMENTS", "departments": [purchasing]}

    first = pending(org, owner.user, **kwargs)
    second = pending(org, owner.user, "둘째.md", **kwargs)

    assert put_file(colleague_client, org, first).status_code == 404
    assert put_file(boss_client, org, first).status_code == 202
    assert put_file(owner_client, org, second).status_code == 202


def test_a_pending_document_of_a_cancelled_batch_is_404_and_the_original_is_removed(org, admin, settings):
    client, user = admin
    batch = UploadBatch.objects.create(org=org, created_by_user=user, status="CANCELLED")
    document = pending(org, user, batch=batch)

    response = put_file(client, org, document)

    assert response.status_code == 404
    assert original_files(settings) == []
    assert not IndexJob.objects.exists()


def test_members_get_403_and_anonymous_get_401(org, admin):
    _, user = admin
    document = pending(org, user)
    member = make_user("member")
    make_membership(org, member, Role.MEMBER)

    assert put_file(logged_in_client("member"), org, document).status_code == 403


def test_filling_bumps_the_documents_updated_at(org, admin):
    client, user = admin
    document = pending(org, user)
    Document.objects.filter(pk=document.pk).update(updated_at=timezone.now() - timezone.timedelta(days=1))
    before = Document.objects.get(pk=document.pk).updated_at

    put_file(client, org, document)

    assert Document.objects.get(pk=document.pk).updated_at > before


def test_a_failing_request_removes_an_original_it_had_to_rewrite_after_a_concurrent_cleanup(org, admin, settings, monkeypatch):
    client, user = admin
    document = make_document(org, user=user, title="가상.md", format="md", lifecycle="READY")  # 채우기가 409로 끝난다
    real_pin = storage.pin
    storage.store(org.id, SimpleUploadedFile("먼저.md", MARKDOWN))  # 다른 요청이 같은 내용을 먼저 써 두었다: 이 요청은 created=False를 받는다

    def pin_after_a_cleanup_deleted_the_file(org_id, stored, uploaded):
        storage.delete(stored.key)  # 같은 내용을 먼저 쓴 다른 요청의 실패 정리가 그 사이 지웠다
        return real_pin(org_id, stored, uploaded)

    monkeypatch.setattr(storage, "pin", pin_after_a_cleanup_deleted_the_file)

    response = put_file(client, org, document)

    assert response.status_code == 409
    assert original_files(settings) == []  # 이 요청이 다시 쓴 파일이 고아로 남지 않는다
