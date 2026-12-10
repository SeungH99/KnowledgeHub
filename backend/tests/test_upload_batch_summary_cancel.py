"""묶음 요약 조회와 취소(API 명세서 3절, 시스템 아키텍처 5.7, ERD 4절 묶음 취소, 확장 D61·D65)."""

import uuid
from datetime import timedelta

import pytest
from django.utils import timezone

from idempotency.models import IdempotencyRecord
from library.documents.models import Document, DocumentDepartment, IndexJob
from library.folders.models import Folder
from library.upload_batch.models import UploadBatch
from organizations.models import Role
from tests.api_client import body, logged_in_client
from tests.document_api import admin_client, api_url, send
from tests.document_helpers import make_document, make_job, make_version
from tests.factories import make_department, make_folder, make_membership, make_org, make_user

pytestmark = pytest.mark.django_db


@pytest.fixture
def org():
    return make_org("가상조직")


@pytest.fixture
def boss(org):
    client, membership = admin_client(org, "boss")
    return client, membership.user


def make_batch(org, user, **extra):
    return UploadBatch.objects.create(org=org, created_by_user=user, **extra)


def pending(org, batch, folder=None, title="가상.md", **extra):
    return make_document(org, folder, batch.created_by_user, title=title, format="md", lifecycle="UPLOAD_PENDING", upload_batch=batch, **extra)


def queued(org, batch, folder=None, title="올라감.md", status="QUEUED", **job_extra):
    document = make_document(org, folder, batch.created_by_user, title=title, format="md", lifecycle="READY", upload_batch=batch)
    version = make_version(document, status="VALIDATED")
    job = make_job(version, status=status, **job_extra)
    Document.objects.filter(pk=document.pk).update(target_index_job_id=job.id)
    return document, job


def summary_url(org, batch):
    return api_url(org, f"upload-batches/{batch.id}/")


def cancel_url(org, batch):
    return api_url(org, f"upload-batches/{batch.id}/cancel/")


def get_summary(client, org, batch):
    return client.get(summary_url(org, batch))


def cancel(client, org, batch, **kwargs):
    return send(client, "post", cancel_url(org, batch), None, **kwargs)


# --- 요약 ---


def test_the_summary_lists_folders_files_stages_and_the_skipped_files(org, boss):
    client, user = boss
    folder_a, folder_b = make_folder(org, name="구매 규정"), make_folder(org, name="업무 매뉴얼")
    batch = make_batch(org, user, skipped=[{"relative_path": "메모.hwp", "reason": "FILE_UNSUPPORTED_TYPE"}])
    waiting = pending(org, batch, folder_a, "대기.md")
    expired = pending(org, batch, folder_a, "만료.md")
    Document.objects.filter(pk=expired.pk).update(created_at=timezone.now() - timedelta(hours=25))
    in_queue, _ = queued(org, batch, folder_a, "큐.md", "QUEUED")
    running, _ = queued(org, batch, folder_b, "실행.md", "RUNNING")
    done, _ = queued(org, batch, folder_b, "완료.md", "READY")
    failed, _ = queued(org, batch, folder_b, "실패.md", "FAILED", failure_code="PDF_NO_TEXT")

    response = get_summary(client, org, batch)

    assert response.status_code == 200
    data = body(response)
    assert set(data) == {"id", "status", "created_at", "folders", "files", "skipped"}
    assert (data["id"], data["status"]) == (str(batch.id), "OPEN")
    assert data["skipped"] == [{"relative_path": "메모.hwp", "reason": "FILE_UNSUPPORTED_TYPE"}]
    assert data["folders"] == [
        {"folder_id": str(folder_a.id), "name": "구매 규정", "done": 0, "in_progress": 2, "failed": 1},
        {"folder_id": str(folder_b.id), "name": "업무 매뉴얼", "done": 1, "in_progress": 1, "failed": 1},
    ]
    stages = {file["title"]: file["stage"] for file in data["files"]}
    assert stages == {
        "대기.md": "UPLOAD_PENDING",
        "만료.md": "UPLOAD_EXPIRED",
        "큐.md": "QUEUED",
        "실행.md": "RUNNING",
        "완료.md": "READY",
        "실패.md": "FAILED",
    }
    failed_file = next(file for file in data["files"] if file["title"] == "실패.md")
    assert failed_file["failure"] == {"code": "PDF_NO_TEXT", "message": "텍스트가 없는 PDF(스캔본)입니다.", "next_action": "REPLACE_FILE"}
    assert failed_file["document_id"] == str(failed.id)
    assert all(file["failure"] is None for file in data["files"] if file["title"] != "실패.md")
    assert response["Cache-Control"] == "no-store"


def test_deleted_documents_are_not_in_the_summary(org, boss):
    client, user = boss
    batch = make_batch(org, user)
    document, _ = queued(org, batch)
    Document.objects.filter(pk=document.pk).update(deleted_at=timezone.now())

    data = body(get_summary(client, org, batch))

    assert data["files"] == [] and data["folders"] == []


def test_only_the_creator_and_org_all_can_read_a_batch_and_everyone_else_gets_the_same_404(org, boss):
    client, user = boss
    purchasing, sales = make_department(org, "구매팀"), make_department(org, "영업팀")
    owner_client, owner = admin_client(org, "owner", purchasing)
    colleague_client, _ = admin_client(org, "colleague", purchasing)
    other_dept_client, _ = admin_client(org, "other", sales)
    batch = make_batch(org, owner.user)

    assert get_summary(owner_client, org, batch).status_code == 200
    assert get_summary(client, org, batch).status_code == 200  # ORG_ALL
    not_found = [get_summary(colleague_client, org, batch), get_summary(other_dept_client, org, batch)]
    missing = client.get(api_url(org, f"upload-batches/{uuid.uuid4()}/"))
    malformed = client.get(api_url(org, "upload-batches/not-a-uuid/"))
    assert [response.status_code for response in not_found] == [404, 404]
    assert {response.content.replace(response["X-Request-ID"].encode(), b"") for response in not_found + [missing, malformed]} == {
        not_found[0].content.replace(not_found[0]["X-Request-ID"].encode(), b"")
    }


def test_members_get_403_and_other_organizations_get_404(org, boss):
    _, user = boss
    batch = make_batch(org, user)
    member = make_user("member")
    make_membership(org, member, Role.MEMBER)
    outsider_org = make_org("다른 조직")
    outsider, _ = admin_client(outsider_org, "outsider")

    assert get_summary(logged_in_client("member"), org, batch).status_code == 403
    assert outsider.get(summary_url(org, batch)).status_code == 404


# --- 취소 ---


def test_cancelling_deletes_the_pending_documents_and_keeps_the_uploaded_ones_and_folders(org, boss):
    client, user = boss
    folder = make_folder(org, name="묶음이 만든 폴더")
    department = make_department(org, "구매팀")
    batch = make_batch(org, user)
    waiting = [pending(org, batch, folder, f"대기{n}.md", visibility="DEPARTMENTS", departments=[department]) for n in range(3)]
    uploaded, job = queued(org, batch, folder, "올라감.md")
    other_batch_waiting = pending(org, make_batch(org, user), folder, "다른 묶음.md")

    response = cancel(client, org, batch)

    assert response.status_code == 200
    data = body(response)
    assert data["status"] == "CANCELLED"
    assert [file["title"] for file in data["files"]] == ["올라감.md"]
    batch.refresh_from_db()
    assert batch.status == "CANCELLED"
    assert not Document.objects.filter(id__in=[d.id for d in waiting]).exists()  # 취소 뒤 대기 0
    assert not DocumentDepartment.objects.filter(document_id__in=[d.id for d in waiting]).exists()
    assert Document.objects.filter(id=uploaded.id, lifecycle="READY").exists()
    assert IndexJob.objects.filter(id=job.id).exists()
    assert Folder.objects.filter(id=folder.id, deleted_at__isnull=True).exists()
    assert Document.objects.filter(id=other_batch_waiting.id).exists()  # 다른 묶음은 건드리지 않는다


def test_cancelling_invalidates_the_idempotency_records_of_the_deleted_documents(org, boss):
    client, user = boss
    batch = make_batch(org, user)
    waiting = pending(org, batch)
    kept, _ = queued(org, batch)
    stale = IdempotencyRecord.objects.create(
        org=org, user=user, operation="documents.file", target_key=str(waiting.id), key=uuid.uuid4(),
        request_hash="0" * 64, response_status=409, response_body={"code": "DOCUMENT_STATE_CONFLICT"},
    )
    survivor = IdempotencyRecord.objects.create(
        org=org, user=user, operation="documents.file", target_key=str(kept.id), key=uuid.uuid4(),
        request_hash="1" * 64, response_status=202, response_body={"id": str(kept.id)},
    )

    cancel(client, org, batch)

    assert not IdempotencyRecord.objects.filter(id=stale.id).exists()
    assert IdempotencyRecord.objects.filter(id=survivor.id).exists()


def test_after_a_cancel_the_same_key_for_filling_is_not_replayed_it_is_a_404(org, boss):
    from django.core.files.uploadedfile import SimpleUploadedFile

    client, user = boss
    batch = make_batch(org, user)
    waiting = pending(org, batch)
    key = uuid.uuid4()
    url = api_url(org, f"documents/{waiting.id}/file/")
    upload = lambda: {"file": SimpleUploadedFile("가상.md", "# 가상".encode())}  # noqa: E731
    # 채우기 요청의 저장된 결과가 있어도(예: 상태가 맞지 않아 저장된 409) 문서가 지워지면 재생하지 않는다.
    IdempotencyRecord.objects.create(
        org=org, user=user, operation="documents.file", target_key=str(waiting.id), key=key, request_hash="2" * 64,
        response_status=409, response_body={"code": "DOCUMENT_STATE_CONFLICT", "request_id": "x"},
    )
    cancel(client, org, batch)

    response = send(client, "post", url, upload(), key=key, multipart=True)

    assert response.status_code == 404


def test_cancelling_twice_returns_the_same_summary_and_the_same_key_replays(org, boss):
    client, user = boss
    batch = make_batch(org, user)
    pending(org, batch)
    key = uuid.uuid4()

    first = cancel(client, org, batch, key=key)
    replay = cancel(client, org, batch, key=key)
    again = cancel(client, org, batch)

    assert (first.status_code, replay.status_code, again.status_code) == (200, 200, 200)
    assert body(first) == body(replay) == body(again)
    assert body(again)["status"] == "CANCELLED"


def test_only_the_creator_and_org_all_can_cancel_and_others_get_404_without_effect(org, boss):
    client, _ = boss
    purchasing, sales = make_department(org, "구매팀"), make_department(org, "영업팀")
    owner_client, owner = admin_client(org, "owner", purchasing)
    colleague_client, _ = admin_client(org, "colleague", purchasing)
    other_dept_client, _ = admin_client(org, "other", sales)
    batch = make_batch(org, owner.user)
    waiting = pending(org, batch)

    assert cancel(colleague_client, org, batch).status_code == 404  # 부서 B 관리자의 타 묶음 404
    assert cancel(other_dept_client, org, batch).status_code == 404
    assert Document.objects.filter(id=waiting.id).exists()
    assert cancel(owner_client, org, batch).status_code == 200
    second = make_batch(org, owner.user)
    pending(org, second)
    assert cancel(client, org, second).status_code == 200  # ORG_ALL


def test_a_cancel_needs_a_key_and_a_known_batch(org, boss):
    client, user = boss
    batch = make_batch(org, user)

    missing_key = cancel(client, org, batch, key=None)
    unknown = send(client, "post", api_url(org, f"upload-batches/{uuid.uuid4()}/cancel/"), None)

    assert (missing_key.status_code, body(missing_key)["errors"][0]["field"]) == (400, "Idempotency-Key")
    assert unknown.status_code == 404
    assert UploadBatch.objects.get(id=batch.id).status == "OPEN"


def test_a_creator_whose_admin_scope_shrank_no_longer_sees_titles_of_documents_outside_it(org):
    from organizations.models import AdminScope

    purchasing, sales = make_department(org, "구매팀"), make_department(org, "영업팀")
    client, owner = admin_client(org, "owner", purchasing, sales)
    batch = make_batch(org, owner.user, skipped=[{"relative_path": "메모.hwp", "reason": "FILE_UNSUPPORTED_TYPE"}])
    mine = make_document(org, None, owner.user, title="구매 문서.md", format="md", lifecycle="UPLOAD_PENDING", upload_batch=batch, visibility="DEPARTMENTS", departments=[purchasing])
    make_document(org, None, owner.user, title="영업 비밀.md", format="md", lifecycle="UPLOAD_PENDING", upload_batch=batch, visibility="DEPARTMENTS", departments=[sales])
    AdminScope.objects.filter(org=org, user=owner.user, department=sales).delete()  # 관리 범위가 줄었다

    data = body(get_summary(client, org, batch))

    assert [file["title"] for file in data["files"]] == ["구매 문서.md"]
    assert [folder["folder_id"] for folder in data["folders"]] == [str(mine.folder_id)]
    assert sum(folder["in_progress"] for folder in data["folders"]) == 1  # 숨은 문서는 수에도 들어가지 않는다
    assert data["skipped"] == [{"relative_path": "메모.hwp", "reason": "FILE_UNSUPPORTED_TYPE"}]
    cancelled = body(cancel(client, org, batch))
    assert cancelled["files"] == [] and cancelled["status"] == "CANCELLED"
