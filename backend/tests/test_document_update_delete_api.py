"""PATCH documents/{id}/ (이름 바꾸기·옮기기)와 DELETE documents/{id}/ (API 명세서 3절, ERD 4절, 확장 D33·D61).

내용을 읽지 않으므로 관리 범위만 본다. 재색인하지 않고 열람 범위(DocumentDepartment)는 바뀌지 않는다.
"""

import uuid

import pytest
from django.utils import timezone

from idempotency.models import IdempotencyRecord
from library.documents.models import Document, DocumentDepartment, IndexJob
from library.folders.models import Folder
from tests.api_client import body, logged_in_client
from tests.document_api import admin_client, api_url, send
from tests.document_helpers import make_document, make_ready_document
from tests.factories import make_department, make_folder, make_membership, make_org, make_user

pytestmark = pytest.mark.django_db


@pytest.fixture
def org():
    return make_org("가상조직")


@pytest.fixture
def boss(org):
    client, membership = admin_client(org, "boss")
    return client, membership.user


def patch(client, org, document, data, **kwargs):
    return send(client, "patch", api_url(org, f"documents/{document.id}/"), data, **kwargs)


def delete(client, org, document, **kwargs):
    return send(client, "delete", api_url(org, f"documents/{document.id}/"), None, **kwargs)


# --- 이름 바꾸기 ---


def test_renaming_changes_only_the_title_and_bumps_updated_at(org, boss):
    client, user = boss
    document, version, job = make_ready_document(org, user=user, title="가상 옛 이름.pdf")
    before = Document.objects.get(pk=document.pk).updated_at

    response = patch(client, org, document, {"title": "  가상 새 이름.PDF  "})

    assert response.status_code == 200
    data = body(response)
    assert data["title"] == "가상 새 이름.PDF" and data["format"] == "pdf" and data["lifecycle"] == "READY"
    document.refresh_from_db()
    assert document.title == "가상 새 이름.PDF"
    assert document.updated_at > before
    assert IndexJob.objects.filter(document=document).count() == 1  # 재색인하지 않는다
    assert (document.active_index_job_id, document.target_index_job_id) == (job.id, job.id)


def test_renaming_does_not_change_the_reading_scope(org, boss):
    client, user = boss
    department = make_department(org, "구매팀")
    document, _, _ = make_ready_document(org, user=user, visibility="DEPARTMENTS", departments=[department])

    patch(client, org, document, {"title": "다른 이름.pdf"})

    document.refresh_from_db()
    assert document.visibility == "DEPARTMENTS"
    assert list(DocumentDepartment.objects.filter(document=document).values_list("department_id", flat=True)) == [department.id]


def test_a_no_op_rename_keeps_updated_at(org, boss):
    client, user = boss
    document, _, _ = make_ready_document(org, user=user, title="그대로.pdf")
    before = Document.objects.get(pk=document.pk).updated_at

    response = patch(client, org, document, {"title": "그대로.pdf"})

    assert response.status_code == 200
    assert Document.objects.get(pk=document.pk).updated_at == before


@pytest.mark.parametrize("title", ["", "   ", "확장자 없음", "알 수 없음.hwp", "폴더/이름.pdf", "제어\u0007.pdf", "방향‮.pdf", "가" * 252 + ".pdf"])
def test_a_title_must_be_a_valid_file_name_with_a_supported_extension(org, boss, title):
    client, user = boss
    document, _, _ = make_ready_document(org, user=user)

    response = patch(client, org, document, {"title": title})

    assert (response.status_code, body(response)["code"]) == (400, "INVALID_INPUT")
    assert body(response)["errors"][0]["field"] == "/title"
    assert Document.objects.get(pk=document.pk).title == document.title


def test_changing_the_extension_of_a_document_with_content_is_a_state_conflict(org, boss):
    client, user = boss
    document, _, _ = make_ready_document(org, user=user, title="가상.pdf", format="pdf")

    response = patch(client, org, document, {"title": "가상.md"})

    assert (response.status_code, body(response)["code"]) == (409, "DOCUMENT_STATE_CONFLICT")
    document.refresh_from_db()
    assert (document.title, document.format) == ("가상.pdf", "pdf")


def test_a_draft_without_versions_may_change_its_extension_and_format(org, boss):
    client, user = boss
    document = make_document(org, user=user, title="새 문서.md", format="md", lifecycle="DRAFT")

    response = patch(client, org, document, {"title": "새 문서.txt"})

    assert response.status_code == 200
    assert (body(response)["title"], body(response)["format"]) == ("새 문서.txt", "txt")
    document.refresh_from_db()
    assert (document.title, document.format) == ("새 문서.txt", "txt")


def test_a_pending_file_may_be_renamed_with_the_same_format_but_not_a_new_one(org, boss):
    client, user = boss
    document = make_document(org, user=user, title="대기.md", format="md", lifecycle="UPLOAD_PENDING")

    assert patch(client, org, document, {"title": "대기 이름.md"}).status_code == 200
    assert patch(client, org, document, {"title": "대기 이름.pdf"}).status_code == 409


# --- 옮기기 ---


def test_moving_changes_only_the_folder(org, boss):
    client, user = boss
    source, target = make_folder(org, name="원본 폴더"), make_folder(org, name="대상 폴더")
    document, _, _ = make_ready_document(org, source, user)

    response = patch(client, org, document, {"folder_id": str(target.id)})

    assert response.status_code == 200
    assert body(response)["folder"] == {"id": str(target.id), "name": "대상 폴더"}
    document.refresh_from_db()
    assert document.folder_id == target.id and document.title == document.title
    assert IndexJob.objects.filter(document=document).count() == 1


def test_title_and_folder_can_change_together(org, boss):
    client, user = boss
    target = make_folder(org, name="대상 폴더")
    document, _, _ = make_ready_document(org, user=user)

    response = patch(client, org, document, {"title": "함께.pdf", "folder_id": str(target.id)})

    assert response.status_code == 200
    assert (body(response)["title"], body(response)["folder"]["id"]) == ("함께.pdf", str(target.id))


def test_moving_to_a_missing_deleted_or_foreign_folder_is_404(org, boss):
    client, user = boss
    document, _, _ = make_ready_document(org, user=user)
    deleted = make_folder(org, name="지움")
    Folder.objects.filter(id=deleted.id).update(deleted_at=timezone.now())
    foreign = make_folder(make_org("남의 조직"))

    for folder_id in (uuid.uuid4(), deleted.id, foreign.id):
        response = patch(client, org, document, {"folder_id": str(folder_id)})
        assert (response.status_code, body(response)["code"]) == (404, "NOT_FOUND")
    assert Document.objects.get(pk=document.pk).folder_id == document.folder_id


@pytest.mark.parametrize(
    "data, field",
    [
        ({}, ""),
        ({"visibility": "ORG"}, "/visibility"),
        ({"department_ids": []}, "/department_ids"),
        ({"title": "a.pdf", "lifecycle": "READY"}, "/lifecycle"),
        ({"folder_id": "not-a-uuid"}, "/folder_id"),
        ({"title": 5}, "/title"),
    ],
)
def test_patch_accepts_only_title_and_folder_id(org, boss, data, field):
    client, user = boss
    document, _, _ = make_ready_document(org, user=user)

    response = patch(client, org, document, data)

    assert (response.status_code, body(response)["code"]) == (400, "INVALID_INPUT")
    assert field in {error["field"] for error in body(response)["errors"]}


def test_patch_replays_for_the_same_key_and_conflicts_for_a_different_body(org, boss):
    client, user = boss
    document, _, _ = make_ready_document(org, user=user)
    key = uuid.uuid4()

    first = patch(client, org, document, {"title": "첫째.pdf"}, key=key)
    replay = patch(client, org, document, {"title": "첫째.pdf"}, key=key)
    conflict = patch(client, org, document, {"title": "둘째.pdf"}, key=key)

    assert (first.status_code, replay.status_code, conflict.status_code) == (200, 200, 409)
    assert body(first) == body(replay)
    assert body(conflict)["code"] == "IDEMPOTENCY_KEY_CONFLICT"
    assert patch(client, org, document, {"title": "셋째.pdf"}, key=None).status_code == 400


def test_documents_outside_the_scope_cannot_be_renamed_or_moved(org):
    purchasing, sales = make_department(org, "구매팀"), make_department(org, "영업팀")
    owner_client, owner = admin_client(org, "owner", purchasing)
    sales_client, _ = admin_client(org, "sales", sales)
    document, _, _ = make_ready_document(org, user=owner.user, visibility="DEPARTMENTS", departments=[purchasing])

    assert patch(sales_client, org, document, {"title": "침범.pdf"}).status_code == 404
    assert patch(owner_client, org, document, {"title": "정상.pdf"}).status_code == 200
    assert delete(sales_client, org, document).status_code == 404
    assert Document.objects.get(pk=document.pk).deleted_at is None


def test_an_org_all_admin_outside_the_documents_departments_can_still_rename_and_delete(org, boss):
    # 이름 바꾸기·옮기기·지우기는 내용을 읽지 않으므로 관리 범위만 본다(확장 D33). ORG_ALL은 조직 전체가 관리 범위다.
    client, _ = boss
    purchasing = make_department(org, "구매팀")
    owner_client, owner = admin_client(org, "owner", purchasing)
    document, _, _ = make_ready_document(org, user=owner.user, visibility="DEPARTMENTS", departments=[purchasing])

    assert patch(client, org, document, {"title": "관리자.pdf"}).status_code == 200
    assert delete(client, org, document).status_code == 200


def test_members_and_other_organizations_cannot_patch_or_delete(org, boss):
    _, user = boss
    document, _, _ = make_ready_document(org, user=user)
    member = make_user("member")
    make_membership(org, member, "MEMBER")
    outsider_client, _ = admin_client(make_org("다른 조직"), "outsider")

    assert patch(logged_in_client("member"), org, document, {"title": "x.pdf"}).status_code == 403
    assert delete(logged_in_client("member"), org, document).status_code == 403
    assert patch(outsider_client, org, document, {"title": "x.pdf"}).status_code == 404


# --- 삭제 ---


def test_deleting_soft_deletes_the_document_and_clears_the_target(org, boss):
    client, user = boss
    document, version, job = make_ready_document(org, user=user)

    response = delete(client, org, document)

    assert response.status_code == 200
    data = body(response)
    assert set(data) == {"id", "deleted_at"} and data["id"] == str(document.id) and data["deleted_at"].endswith("Z")
    document.refresh_from_db()
    assert document.deleted_at is not None and document.target_index_job_id is None
    assert document.active_index_job_id == job.id  # 청크·원본 정리는 나중에(매일 정리)
    assert client.get(api_url(org, f"documents/{document.id}/")).status_code == 404
    assert str(document.id) not in [item["id"] for item in body(client.get(api_url(org, "documents/")))["results"]]


def test_the_same_key_replays_the_delete_and_a_new_key_is_404(org, boss):
    client, user = boss
    document, _, _ = make_ready_document(org, user=user)
    key = uuid.uuid4()

    first = delete(client, org, document, key=key)
    replay = delete(client, org, document, key=key)
    fresh = delete(client, org, document)

    assert (first.status_code, replay.status_code, fresh.status_code) == (200, 200, 404)
    assert body(first) == body(replay)
    assert IdempotencyRecord.objects.filter(key=key).count() == 1


@pytest.mark.parametrize("lifecycle", ["DRAFT", "UPLOAD_PENDING"])
def test_drafts_and_pending_files_cannot_be_deleted_this_way(org, boss, lifecycle):
    client, user = boss
    document = make_document(org, user=user, title="가상.md", format="md", lifecycle=lifecycle)

    response = delete(client, org, document)

    assert (response.status_code, body(response)["code"]) == (409, "DOCUMENT_STATE_CONFLICT")
    assert Document.objects.get(pk=document.pk).deleted_at is None


def test_a_deleted_document_does_not_block_deleting_its_folder_but_blocks_purging_it(org, boss):
    client, user = boss
    folder = make_folder(org, name="폴더")
    document, _, _ = make_ready_document(org, folder, user)

    delete(client, org, document)

    from library.folders import occupancy

    assert occupancy.count_documents(org.id, folder.id) == 0  # 폴더 지우기는 막지 않는다
    assert folder.id in occupancy.folder_ids_with_documents(org.id)  # 물리 정리는 문서 정리 뒤


def test_a_document_of_a_format_this_deployment_disabled_can_still_be_renamed_with_the_same_extension(org, boss):
    # docx는 1단계 기본 설정에서 꺼져 있다. 이미 있는 docx 문서의 이름 바꾸기는 확장자가 그대로면 된다.
    client, user = boss
    document, _, _ = make_ready_document(org, user=user, title="가상 규정.docx", format="docx")

    response = patch(client, org, document, {"title": "가상 새 규정.DOCX"})

    assert response.status_code == 200
    assert (body(response)["title"], body(response)["format"]) == ("가상 새 규정.DOCX", "docx")


def test_the_extension_of_a_disabled_format_is_still_refused_for_a_different_document_format(org, boss):
    client, user = boss
    document = make_document(org, user=user, title="새 문서.md", format="md", lifecycle="DRAFT")

    response = patch(client, org, document, {"title": "새 문서.docx"})

    assert (response.status_code, body(response)["code"]) == (400, "INVALID_INPUT")
