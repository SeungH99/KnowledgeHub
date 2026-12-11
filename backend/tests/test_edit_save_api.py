"""POST documents/{id}/save/ ([저장], API 명세서 3절, 시스템 아키텍처 5.5, 확장 D45·D60).

[저장]이 새 DocumentVersion(source = EDITOR)과 색인 작업(QUEUED)을 만든다. 서버가 Document FOR UPDATE 뒤 임대(내 토큰)와
초안의 기준 버전 = 최신 버전(활성 버전이 아님)을 비교한다. 첫 저장은 scope가 필수이고 범위 갱신, 첫 버전, 작업이 한 트랜잭션이다.
"""

import hashlib
import uuid
from datetime import timedelta

import pytest
from django.core.files.base import ContentFile
from django.utils import timezone

from config.api_exceptions import ProblemError
from library.documents import services as document_services
from library.documents import storage
from library.documents.models import Document, DocumentDepartment, DocumentVersion, IndexJob
from library.editing.models import EditLease, EditorDraft
from organizations.models import DepartmentMembership, Membership, Role
from tests.api_client import body, logged_in_client
from tests.document_api import admin_client, send
from tests.document_helpers import make_job, make_version
from tests.editing_helpers import (
    doc_path,
    expire_lease,
    make_new_document,
    make_text_document,
    put_draft,
    save,
    start_editing,
)
from tests.factories import make_department, make_folder, make_membership, make_org, make_user

pytestmark = pytest.mark.django_db


@pytest.fixture
def org():
    return make_org("가상조직")


@pytest.fixture
def boss(org):
    client, membership = admin_client(org, "boss")
    return client, membership.user


@pytest.fixture
def second(org):
    client, membership = admin_client(org, "second")
    return client, membership.user


def open_and_edit(client, org, document, content=None):
    """편집을 시작하고(content가 있으면 자동 저장까지) 시작 응답을 돌려준다."""
    opened = body(start_editing(client, org, document))
    if content is not None:
        response = put_draft(
            client,
            org,
            document,
            draft_id=opened["draft"]["id"],
            base_version_id=opened["draft"]["base_version_id"],
            lease_token=opened["lease"]["token"],
            content=content,
        )
        assert response.status_code == 200
    return opened


def do_save(client, org, document, opened, **kwargs):
    return save(client, org, document, draft_id=opened["draft"]["id"], lease_token=opened["lease"]["token"], **kwargs)


def file_bytes(version):
    with storage.open_original(version.storage_key) as handle:
        return handle.read()


# --- 새 버전과 색인 작업 ---


def test_saving_creates_an_editor_version_and_a_queued_replace_job_for_the_worker(org, boss):
    client, user = boss
    document, v1, job1 = make_text_document(org, user)
    opened = open_and_edit(client, org, document, "# 고친 제목\n\n새 본문\n")

    response = do_save(client, org, document, opened)

    assert response.status_code == 202
    data = body(response)
    v2 = DocumentVersion.objects.get(document=document, version_no=2)
    job2 = IndexJob.objects.get(version=v2)
    assert (v2.source, v2.status, v2.format, v2.editor_source) == ("EDITOR", "VALIDATED", "md", None)
    assert (job2.kind, job2.status, job2.requested_by_user_id) == ("REPLACE", "QUEUED", user.id)
    assert data["version"] == {"id": str(v2.id), "version_no": 2}
    assert data["job"]["id"] == str(job2.id) and data["job"]["kind"] == "REPLACE" and data["job"]["status"] == "QUEUED"
    document.refresh_from_db()
    assert document.target_index_job_id == job2.id
    assert document.active_version_id == v1.id and document.active_index_job_id == job1.id  # 활성 버전은 색인이 끝날 때까지 그대로다
    assert file_bytes(v2) == "# 고친 제목\n\n새 본문\n".encode()
    assert v2.sha256 == hashlib.sha256(file_bytes(v2)).hexdigest() and v2.byte_size == len(file_bytes(v2))


def test_opening_and_saving_without_changes_keeps_the_bytes_identical(org, boss):
    client, user = boss
    original = "# 가상 업무 규칙\r\n\r\n첫 문단입니다.\r\n\r\n끝 \n"
    document, v1, _ = make_text_document(org, user, original)
    opened = open_and_edit(client, org, document)

    response = do_save(client, org, document, opened)

    assert response.status_code == 202
    v2 = DocumentVersion.objects.get(document=document, version_no=2)
    assert file_bytes(v2) == file_bytes(v1) == original.encode()
    assert (v2.sha256, v2.storage_key) == (v1.sha256, v1.storage_key)


def test_a_utf8_file_with_a_bom_round_trips_byte_for_byte(org, boss):
    client, user = boss
    raw = b"\xef\xbb\xbf# BOM title\n\ntext\n"
    document, v1, _ = make_text_document(org, user, "placeholder")
    stored = storage.store(org.id, ContentFile(raw))
    DocumentVersion.objects.filter(pk=v1.pk).update(storage_key=stored.key, sha256=stored.sha256, byte_size=stored.byte_size)
    opened = open_and_edit(client, org, document)

    do_save(client, org, document, opened)

    assert file_bytes(DocumentVersion.objects.get(document=document, version_no=2)) == raw


def test_a_cp949_original_is_saved_as_utf8_with_the_same_characters(org, boss):
    client, user = boss
    raw = "한글 본문입니다\n".encode("cp949")
    document, v1, _ = make_text_document(org, user, "placeholder")
    stored = storage.store(org.id, ContentFile(raw))
    DocumentVersion.objects.filter(pk=v1.pk).update(storage_key=stored.key, sha256=stored.sha256, byte_size=stored.byte_size)
    opened = open_and_edit(client, org, document)
    assert opened["source_content"] == "한글 본문입니다\n"

    do_save(client, org, document, opened)

    assert file_bytes(DocumentVersion.objects.get(document=document, version_no=2)) == "한글 본문입니다\n".encode("utf-8")


def test_the_saved_content_is_the_servers_draft_not_the_request(org, boss):
    client, user = boss
    document, _, _ = make_text_document(org, user)
    opened = open_and_edit(client, org, document, "서버 임시 저장 내용")

    send(client, "post", doc_path(org, document, "save/"), {"draft_id": opened["draft"]["id"], "lease_token": opened["lease"]["token"]})

    assert file_bytes(DocumentVersion.objects.get(document=document, version_no=2)) == "서버 임시 저장 내용".encode()


def test_after_saving_the_draft_follows_the_new_version_with_a_new_draft_id(org, boss):
    client, user = boss
    document, _, _ = make_text_document(org, user)
    opened = open_and_edit(client, org, document, "첫 저장 내용")
    EditLease.objects.filter(document=document).update(expires_at=timezone.now() + timedelta(minutes=1))

    data = body(do_save(client, org, document, opened))

    v2 = DocumentVersion.objects.get(document=document, version_no=2)
    draft = EditorDraft.objects.get(document=document, user=user, kind="DRAFT")
    assert data["draft"] == {"id": str(draft.id), "base_version_id": str(v2.id)}
    assert draft.id != uuid.UUID(opened["draft"]["id"]) and draft.base_version_id == v2.id and draft.content == "첫 저장 내용"
    assert EditLease.objects.get(document=document).expires_at > timezone.now() + timedelta(minutes=9)
    # 새 draft_id와 기준으로 편집을 이어 간다. 옛 draft_id의 늦은 자동 저장은 거절된다.
    follow = put_draft(client, org, document, draft_id=draft.id, base_version_id=v2.id, lease_token=opened["lease"]["token"], content="이어서")
    late = put_draft(
        client, org, document, draft_id=opened["draft"]["id"], base_version_id=opened["draft"]["base_version_id"],
        lease_token=opened["lease"]["token"], content="늦은 자동 저장",
    )
    assert follow.status_code == 200
    assert late.status_code == 409 and body(late)["code"] == "VERSION_CONFLICT"
    assert EditorDraft.objects.get(pk=draft.id).content == "이어서"


def test_saving_twice_with_the_same_draft_makes_only_one_version(org, boss):
    client, user = boss
    document, _, _ = make_text_document(org, user)
    opened = open_and_edit(client, org, document, "한 번만")

    first = do_save(client, org, document, opened)
    second_try = do_save(client, org, document, opened)

    assert first.status_code == 202
    assert second_try.status_code == 409 and body(second_try)["code"] == "VERSION_CONFLICT"
    assert DocumentVersion.objects.filter(document=document).count() == 2


def test_the_same_key_replays_the_accepted_response_and_makes_one_version(org, boss):
    client, user = boss
    document, _, _ = make_text_document(org, user)
    opened = open_and_edit(client, org, document, "키 재전송")
    key = uuid.uuid4()

    first = do_save(client, org, document, opened, key=key)
    again = do_save(client, org, document, opened, key=key)

    assert (first.status_code, again.status_code) == (202, 202)
    assert body(first) == body(again)
    assert DocumentVersion.objects.filter(document=document).count() == 2


# --- 충돌: 기준 버전 = 최신 버전 ---


def test_a_save_after_someone_else_saved_a_newer_version_is_a_conflict(org, boss):
    client, user = boss
    document, v1, _ = make_text_document(org, user)
    opened = open_and_edit(client, org, document, "내 수정")
    DocumentVersion.objects.filter(pk=v1.pk).update(status="SUPERSEDED")
    newer = make_version(document, user, version_no=2, status="ACTIVE", activated_at=timezone.now(), storage_key=v1.storage_key, sha256=v1.sha256, byte_size=v1.byte_size)

    response = do_save(client, org, document, opened)

    assert response.status_code == 409 and body(response)["code"] == "VERSION_CONFLICT"
    assert DocumentVersion.objects.filter(document=document).count() == 2 and newer.version_no == 2
    assert EditorDraft.objects.get(document=document, user=user).content == "내 수정"


def test_the_comparison_uses_the_latest_version_even_while_it_is_still_indexing(org, boss):
    client, user = boss
    document, v1, job1 = make_text_document(org, user)
    opened = open_and_edit(client, org, document, "v1 기준 수정")
    # 다른 사람이 v2를 저장했고 아직 색인 중이다(활성 버전은 v1). 최신은 v2다.
    v2 = make_version(document, user, version_no=2, status="VALIDATED", storage_key=v1.storage_key, sha256=v1.sha256, byte_size=v1.byte_size)
    job2 = make_job(v2, kind="REPLACE", status="QUEUED")
    Document.objects.filter(pk=document.pk).update(target_index_job_id=job2.id)

    response = do_save(client, org, document, opened)

    assert response.status_code == 409 and body(response)["code"] == "VERSION_CONFLICT"
    assert Document.objects.get(pk=document.pk).active_version_id == v1.id


def test_a_draft_based_on_the_still_indexing_latest_version_can_be_saved(org, boss):
    client, user = boss
    document, v1, _ = make_text_document(org, user)
    v2 = make_version(document, user, version_no=2, status="VALIDATED", storage_key=v1.storage_key, sha256=v1.sha256, byte_size=v1.byte_size)
    job2 = make_job(v2, kind="REPLACE", status="QUEUED")
    Document.objects.filter(pk=document.pk).update(target_index_job_id=job2.id)
    opened = open_and_edit(client, org, document, "v2 기준 수정")
    assert opened["draft"]["base_version_id"] == str(v2.id)

    response = do_save(client, org, document, opened)

    assert response.status_code == 202
    assert body(response)["version"]["version_no"] == 3


def test_a_stale_draft_id_or_a_missing_draft_is_a_version_conflict(org, boss):
    client, user = boss
    document, _, _ = make_text_document(org, user)
    opened = open_and_edit(client, org, document)

    stale = save(client, org, document, draft_id=uuid.uuid4(), lease_token=opened["lease"]["token"])
    EditorDraft.objects.filter(document=document).delete()
    missing = do_save(client, org, document, opened)

    assert stale.status_code == 409 and body(stale)["code"] == "VERSION_CONFLICT"
    assert missing.status_code == 409 and body(missing)["code"] == "VERSION_CONFLICT"
    assert DocumentVersion.objects.filter(document=document).count() == 1


def test_a_conflicting_save_leaves_no_new_original_file_behind(org, boss):
    client, user = boss
    document, v1, _ = make_text_document(org, user)
    opened = open_and_edit(client, org, document, "충돌로 버려질 내용")
    DocumentVersion.objects.filter(pk=v1.pk).update(status="SUPERSEDED")
    make_version(document, user, version_no=2, status="ACTIVE", activated_at=timezone.now(), storage_key=v1.storage_key, sha256=v1.sha256, byte_size=v1.byte_size)
    wanted = hashlib.sha256("충돌로 버려질 내용".encode()).hexdigest()

    do_save(client, org, document, opened)

    assert not storage.exists(storage.storage_key(org.id, wanted))


def test_a_save_that_fails_after_writing_the_original_removes_the_new_file(org, boss, monkeypatch):
    client, user = boss
    document, _, _ = make_text_document(org, user)
    opened = open_and_edit(client, org, document, "쓴 뒤에 실패할 내용")
    wanted = storage.storage_key(org.id, hashlib.sha256("쓴 뒤에 실패할 내용".encode()).hexdigest())

    def fail(*args, **kwargs):
        assert storage.exists(wanted)  # 파일은 접수 직전에 이미 써 있다
        raise ProblemError("DOCUMENT_STATE_CONFLICT")

    monkeypatch.setattr(document_services, "add_editor_version", fail)
    response = do_save(client, org, document, opened)

    assert response.status_code == 409
    assert not storage.exists(wanted)
    assert DocumentVersion.objects.filter(document=document).count() == 1


# --- 임대 ---


def test_a_save_without_the_current_lease_is_edit_lease_lost(org, boss, second):
    client, user = boss
    other_client, other = second
    document, _, _ = make_text_document(org, user)
    opened = open_and_edit(client, org, document, "임대를 잃은 내용")
    expire_lease(document)
    start_editing(other_client, org, document)

    response = do_save(client, org, document, opened)

    assert response.status_code == 409 and body(response)["code"] == "EDIT_LEASE_LOST"
    assert DocumentVersion.objects.filter(document=document).count() == 1
    assert EditLease.objects.get(document=document).user_id == other.id


def test_a_save_with_a_wrong_token_while_the_lease_is_live_is_edit_lease_lost(org, boss):
    client, user = boss
    document, _, _ = make_text_document(org, user)
    opened = open_and_edit(client, org, document, "내 탭이 아니다")
    holder = EditLease.objects.get(document=document)

    wrong = save(client, org, document, draft_id=opened["draft"]["id"], lease_token=uuid.uuid4())

    assert wrong.status_code == 409 and body(wrong)["code"] == "EDIT_LEASE_LOST"
    assert EditLease.objects.get(document=document).token == holder.token
    assert DocumentVersion.objects.filter(document=document).count() == 1


def test_a_save_with_no_lease_row_is_allowed_and_installs_my_lease(org, boss):
    client, user = boss
    document, _, _ = make_text_document(org, user)
    opened = open_and_edit(client, org, document, "임대 행이 없어졌다")
    EditLease.objects.filter(document=document).delete()

    response = do_save(client, org, document, opened)

    assert response.status_code == 202
    lease = EditLease.objects.get(document=document)
    assert str(lease.token) == opened["lease"]["token"] and lease.user_id == user.id
    assert lease.expires_at > timezone.now() + timedelta(minutes=9)


def test_a_save_over_an_expired_lease_of_someone_else_is_allowed_and_takes_it_back(org, boss, second):
    client, user = boss
    other_client, other = second
    document, _, _ = make_text_document(org, user)
    opened = open_and_edit(client, org, document, "남의 임대가 만료됐다")
    expire_lease(document)
    start_editing(other_client, org, document)  # 남이 임대를 가져갔다
    expire_lease(document)  # 그리고 그것도 만료됐다

    response = do_save(client, org, document, opened)

    assert response.status_code == 202
    lease = EditLease.objects.get(document=document)
    assert str(lease.token) == opened["lease"]["token"] and lease.user_id == user.id
    # 이어서 같은 토큰으로 편집을 계속할 수 있다.
    follow = put_draft(
        client, org, document, draft_id=body(response)["draft"]["id"], base_version_id=body(response)["draft"]["base_version_id"],
        lease_token=opened["lease"]["token"], content="이어서",
    )
    assert follow.status_code == 200


def test_an_expired_lease_that_is_still_mine_can_save(org, boss):
    client, user = boss
    document, _, _ = make_text_document(org, user)
    opened = open_and_edit(client, org, document, "만료 뒤에도 내 임대")
    expire_lease(document)

    assert do_save(client, org, document, opened).status_code == 202


# --- 첫 저장: scope 필수 ---


def test_a_first_save_without_scope_is_a_400_and_changes_nothing(org, boss):
    client, user = boss
    document = make_new_document(org, user)
    opened = open_and_edit(client, org, document, "# 처음\n")

    response = do_save(client, org, document, opened)

    assert response.status_code == 400 and body(response)["code"] == "INVALID_INPUT"
    assert body(response)["errors"][0]["field"] == "/scope"
    document.refresh_from_db()
    assert document.lifecycle == "DRAFT"
    assert not DocumentVersion.objects.filter(document=document).exists() and not IndexJob.objects.filter(document=document).exists()


def test_a_first_save_applies_the_scope_the_first_version_and_the_job_together(org, boss):
    client, user = boss
    hr = make_department(org, "가상 인사팀")
    document = make_new_document(org, user)
    opened = open_and_edit(client, org, document, "# 처음 쓴 글\n")

    response = do_save(client, org, document, opened, scope={"visibility": "DEPARTMENTS", "department_ids": [str(hr.id)]})

    assert response.status_code == 202
    data = body(response)
    document.refresh_from_db()
    version = DocumentVersion.objects.get(document=document)
    job = IndexJob.objects.get(document=document)
    assert (document.lifecycle, document.visibility, document.target_index_job_id) == ("READY", "DEPARTMENTS", job.id)
    assert set(DocumentDepartment.objects.filter(document=document).values_list("department_id", flat=True)) == {hr.id}
    assert (version.version_no, version.source, job.kind, job.status) == (1, "EDITOR", "INITIAL", "QUEUED")
    assert data["job"]["kind"] == "INITIAL" and data["version"]["version_no"] == 1 and data["lifecycle"] == "READY"
    assert file_bytes(version) == "# 처음 쓴 글\n".encode()
    assert EditorDraft.objects.get(document=document, user=user).base_version_id == version.id


def test_a_first_save_with_org_scope_replaces_the_temporary_department_scope(org, boss):
    client, user = boss
    hr = make_department(org, "가상 인사팀")
    DepartmentMembership.objects.create(org=org, user=user, department=hr)
    document = make_new_document(org, user, visibility="DEPARTMENTS", departments=[hr])
    opened = open_and_edit(client, org, document, "# 공개 글\n")

    do_save(client, org, document, opened, scope={"visibility": "ORG", "department_ids": []})

    document.refresh_from_db()
    assert document.visibility == "ORG" and not DocumentDepartment.objects.filter(document=document).exists()


def test_a_department_admin_cannot_save_into_a_scope_outside_their_management(org):
    sales = make_department(org, "가상 영업팀")
    hr = make_department(org, "가상 인사팀")
    client, membership = admin_client(org, "sales_admin", sales)
    user = membership.user
    DepartmentMembership.objects.create(org=org, user=user, department=sales)
    document = make_new_document(org, user, visibility="DEPARTMENTS", departments=[sales])
    opened = open_and_edit(client, org, document, "# 영업 글\n")

    for bad in (
        {"visibility": "ORG", "department_ids": []},
        {"visibility": "DEPARTMENTS", "department_ids": [str(hr.id)]},
        {"visibility": "DEPARTMENTS", "department_ids": [str(sales.id), str(hr.id)]},
    ):
        response = do_save(client, org, document, opened, scope=bad)
        assert response.status_code == 403 and body(response)["code"] == "SCOPE_NOT_ALLOWED", bad

    document.refresh_from_db()
    assert document.lifecycle == "DRAFT" and not DocumentVersion.objects.filter(document=document).exists()
    assert set(DocumentDepartment.objects.filter(document=document).values_list("department_id", flat=True)) == {sales.id}

    ok = do_save(client, org, document, opened, scope={"visibility": "DEPARTMENTS", "department_ids": [str(sales.id)]})
    assert ok.status_code == 202


@pytest.mark.parametrize(
    "scope",
    [
        {"visibility": "ORG", "department_ids": [str(uuid.uuid4())]},
        {"visibility": "DEPARTMENTS", "department_ids": []},
        {"visibility": "OTHER", "department_ids": []},
        {"visibility": "DEPARTMENTS", "department_ids": ["nope"]},
        {"department_ids": []},
        "ORG",
    ],
)
def test_a_malformed_scope_is_a_400(org, boss, scope):
    client, user = boss
    document = make_new_document(org, user)
    opened = open_and_edit(client, org, document, "# 글\n")

    response = do_save(client, org, document, opened, scope=scope)

    assert response.status_code == 400 and body(response)["code"] == "INVALID_INPUT"
    assert Document.objects.get(pk=document.pk).lifecycle == "DRAFT"


def test_a_scope_naming_a_department_of_another_organization_is_rejected(org, boss):
    client, user = boss
    foreign = make_department(make_org("다른 가상조직"), "가상 타 부서")
    document = make_new_document(org, user)
    opened = open_and_edit(client, org, document, "# 글\n")

    response = do_save(client, org, document, opened, scope={"visibility": "DEPARTMENTS", "department_ids": [str(foreign.id)]})

    assert response.status_code == 400
    assert Document.objects.get(pk=document.pk).lifecycle == "DRAFT"


def test_saving_an_empty_first_document_is_a_400(org, boss):
    client, user = boss
    document = make_new_document(org, user)
    opened = open_and_edit(client, org, document)

    response = do_save(client, org, document, opened, scope={"visibility": "ORG", "department_ids": []})

    assert response.status_code == 400 and body(response)["code"] == "INVALID_INPUT"
    assert Document.objects.get(pk=document.pk).lifecycle == "DRAFT"


def test_a_later_save_ignores_scope_and_keeps_the_document_scope(org, boss):
    client, user = boss
    hr = make_department(org, "가상 인사팀")
    DepartmentMembership.objects.create(org=org, user=user, department=hr)
    document, _, _ = make_text_document(org, user, visibility="DEPARTMENTS", departments=[hr])
    opened = open_and_edit(client, org, document, "범위는 그대로")

    response = do_save(client, org, document, opened, scope={"visibility": "ORG", "department_ids": []})

    assert response.status_code == 202
    document.refresh_from_db()
    assert document.visibility == "DEPARTMENTS"


# --- 접근 ---


def test_a_save_right_after_the_read_acl_is_withdrawn_is_a_404_and_creates_nothing(org, boss):
    client, user = boss
    hr = make_department(org, "가상 인사팀")
    membership = DepartmentMembership.objects.create(org=org, user=user, department=hr)
    document, _, _ = make_text_document(org, user, visibility="DEPARTMENTS", departments=[hr])
    opened = open_and_edit(client, org, document, "철회 전 내용")

    membership.delete()
    response = do_save(client, org, document, opened)

    assert response.status_code == 404 and body(response)["code"] == "NOT_FOUND"
    assert DocumentVersion.objects.filter(document=document).count() == 1
    assert IndexJob.objects.filter(document=document).count() == 1


def test_a_save_after_the_membership_is_revoked_is_a_404(org, boss):
    client, user = boss
    document, _, _ = make_text_document(org, user)
    opened = open_and_edit(client, org, document, "철회 전 내용")
    Membership.objects.filter(org=org, user=user).update(revoked_at=timezone.now())

    assert do_save(client, org, document, opened).status_code == 404
    assert DocumentVersion.objects.filter(document=document).count() == 1


def test_a_save_to_a_deleted_document_is_a_404(org, boss):
    client, user = boss
    document, _, _ = make_text_document(org, user)
    opened = open_and_edit(client, org, document, "삭제 전 내용")
    Document.objects.filter(pk=document.pk).update(deleted_at=timezone.now())

    assert do_save(client, org, document, opened).status_code == 404
    assert DocumentVersion.objects.filter(document=document).count() == 1


def test_a_member_cannot_save_and_the_key_is_required(org, boss):
    client, user = boss
    document, _, _ = make_text_document(org, user)
    opened = open_and_edit(client, org, document)
    reader = make_user("reader")
    make_membership(org, reader, Role.MEMBER)

    assert do_save(logged_in_client("reader"), org, document, opened).status_code == 403
    assert do_save(client, org, document, opened, key=None).status_code == 400


def test_the_body_shape_is_validated(org, boss):
    client, user = boss
    document, _, _ = make_text_document(org, user)
    opened = open_and_edit(client, org, document)
    for bad in (
        {"lease_token": opened["lease"]["token"]},
        {"draft_id": opened["draft"]["id"]},
        {"draft_id": "nope", "lease_token": opened["lease"]["token"]},
        {"draft_id": opened["draft"]["id"], "lease_token": opened["lease"]["token"], "content": "몰래"},
    ):
        response = send(client, "post", doc_path(org, document, "save/"), bad)
        assert response.status_code == 400 and body(response)["code"] == "INVALID_INPUT", bad


def test_an_org_all_admin_outside_the_department_can_create_edit_and_first_save_a_document_in_that_departments_folder(org):
    from library.folders.models import FolderDepartment
    from tests.document_api import api_url

    hr = make_department(org, "가상 인사팀")
    folder = make_folder(org, name="가상 인사 폴더", visibility="DEPARTMENTS")
    FolderDepartment.objects.create(org=org, folder=folder, department=hr)
    client, membership = admin_client(org, "outsider")  # ORG_ALL이지만 인사팀 소속이 아니다
    other_client, _ = admin_client(org, "other_boss")

    created = send(client, "post", api_url(org, f"folders/{folder.id}/documents/"), {"title": "가상 인사 메모.md", "format": "md"})
    assert created.status_code == 201
    document = Document.objects.get(pk=body(created)["id"])
    assert document.visibility == "DEPARTMENTS"

    opened = open_and_edit(client, org, document, "# 인사 메모\n")  # 편집 시작과 자동 저장
    saved = do_save(client, org, document, opened, scope={"visibility": "DEPARTMENTS", "department_ids": [str(hr.id)]})

    assert saved.status_code == 202 and body(saved)["lifecycle"] == "READY"
    # 다른 관리자에게는 저장 전에도 저장 뒤에도 열려 있지 않다.
    assert start_editing(other_client, org, document).status_code == 404
    # 저장한 뒤에는 일반 규칙이다: 부서 소속이 아닌 만든 사람도 이제 편집기가 404다.
    assert start_editing(client, org, document).status_code == 404


def api_url_of(org, folder):
    from tests.document_api import api_url

    return api_url(org, f"folders/{folder.id}/documents/")


def test_the_exemption_does_not_open_someone_elses_unsaved_document(org):
    hr = make_department(org, "가상 인사팀")
    client, _ = admin_client(org, "creator")
    other_client, _ = admin_client(org, "other_boss")
    folder = make_folder(org, visibility="DEPARTMENTS")
    from library.folders.models import FolderDepartment

    FolderDepartment.objects.create(org=org, folder=folder, department=hr)
    created = send(client, "post", api_url_of(org, folder), {"title": "가상 비밀.md", "format": "md"})
    document = Document.objects.get(pk=body(created)["id"])

    assert start_editing(other_client, org, document).status_code == 404
