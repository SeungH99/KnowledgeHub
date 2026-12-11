"""POST documents/{id}/draft/conflict-copy/ 와 GET conflict-copy/ (충돌 사본, 확장 D58·D64, API 명세서 3절).

[내 내용 복사하고 최신 버전 열기]는 한 트랜잭션에서 내 임시 저장을 CONFLICT_COPY로 보존하고 최신 버전 기준의 새 임시 저장을 만든다.
이전 충돌 사본이 있으면 사용자가 덮기를 확인한(replace_existing) 요청에서만 덮는다. 남이 임대를 쥐고 있으면 사본만 보존하고 최신 버전을 읽기 전용으로 연다.
"""

import uuid
from datetime import timedelta

import pytest
from django.utils import timezone

from library.documents.models import DocumentVersion
from library.editing import services as editing_services
from library.editing.models import EditLease, EditorDraft
from organizations.models import DepartmentMembership, Role
from tests.api_client import body, logged_in_client
from tests.document_api import admin_client, api_url, send
from tests.document_helpers import make_ready_document
from tests.editing_helpers import (
    conflict_copy,
    doc_path,
    expire_lease,
    make_new_document,
    make_text_document,
    put_draft,
    save,
    start_editing,
    store_text,
)
from tests.factories import make_department, make_membership, make_org, make_user

pytestmark = pytest.mark.django_db

NEWER = "# 다른 사람이 먼저 저장한 글\n"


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


def edit_with(client, org, document, content):
    opened = body(start_editing(client, org, document))
    response = put_draft(
        client, org, document, draft_id=opened["draft"]["id"], base_version_id=opened["draft"]["base_version_id"],
        lease_token=opened["lease"]["token"], content=content,
    )
    assert response.status_code == 200
    return opened


def someone_saves_a_newer_version(document, user, text=NEWER, version_no=2):
    """내가 편집하는 동안 다른 사람이 저장해 최신 버전이 바뀐 상황."""
    stored = store_text(document.org, text)
    DocumentVersion.objects.filter(document=document, status="ACTIVE").update(status="SUPERSEDED")
    from tests.document_helpers import make_version

    return make_version(
        document, user, version_no=version_no, status="ACTIVE", activated_at=timezone.now(),
        storage_key=stored.key, sha256=stored.sha256, byte_size=stored.byte_size,
    )


@pytest.fixture
def conflicted(org, boss):
    """boss가 v1 기준으로 내용을 고치는 사이 v2가 저장됐다. (문서, v2, 시작 응답)을 돌려준다."""
    client, user = boss
    document, v1, _ = make_text_document(org, user)
    opened = edit_with(client, org, document, "# 내 수정\n")
    v2 = someone_saves_a_newer_version(document, user)
    return document, v2, opened


def rows(document, user):
    return {draft.kind: draft for draft in EditorDraft.objects.filter(document=document, user=user)}


def test_the_conflict_save_is_what_leads_to_the_copy(org, boss, conflicted):
    client, _ = boss
    document, _, opened = conflicted

    response = save(client, org, document, draft_id=opened["draft"]["id"], lease_token=opened["lease"]["token"])

    assert response.status_code == 409 and body(response)["code"] == "VERSION_CONFLICT"


def test_the_conversion_keeps_my_content_as_a_copy_and_opens_a_new_draft_on_the_latest_version(org, boss, conflicted):
    client, user = boss
    document, v2, opened = conflicted

    response = conflict_copy(client, org, document, draft_id=opened["draft"]["id"])

    assert response.status_code == 200
    data = body(response)
    stored = rows(document, user)
    assert set(stored) == {"DRAFT", "CONFLICT_COPY"}
    assert stored["CONFLICT_COPY"].content == "# 내 수정\n" and str(stored["CONFLICT_COPY"].id) == opened["draft"]["id"]
    assert str(stored["CONFLICT_COPY"].base_version_id) != str(v2.id)  # 사본은 내가 고치던 기준(v1)을 기억한다
    assert stored["DRAFT"].content == NEWER and stored["DRAFT"].base_version_id == v2.id
    assert data["conflict_copy"]["id"] == opened["draft"]["id"] and data["conflict_copy"]["updated_at"]
    assert data["read_only"] is False and data["draft"]["id"] == str(stored["DRAFT"].id) and data["draft"]["base_version_id"] == str(v2.id)
    assert data["draft"]["content"] == NEWER and data["source_content"] == NEWER
    assert data["latest_version"] == {"id": str(v2.id), "version_no": 2}
    assert data["lease"]["token"] == str(EditLease.objects.get(document=document).token)


def test_the_copy_can_be_read_back_later_and_the_new_draft_is_editable(org, boss, conflicted):
    client, user = boss
    document, v2, opened = conflicted
    data = body(conflict_copy(client, org, document, draft_id=opened["draft"]["id"]))

    copy = client.get(doc_path(org, document, "conflict-copy/"))

    assert copy.status_code == 200
    assert body(copy)["kind"] == "CONFLICT_COPY" and body(copy)["content"] == "# 내 수정\n" and body(copy)["id"] == opened["draft"]["id"]
    follow = put_draft(
        client, org, document, draft_id=data["draft"]["id"], base_version_id=data["draft"]["base_version_id"],
        lease_token=data["lease"]["token"], content="# 최신 위에서 다시\n",
    )
    assert follow.status_code == 200
    saved = save(client, org, document, draft_id=data["draft"]["id"], lease_token=data["lease"]["token"])
    assert saved.status_code == 202 and body(saved)["version"]["version_no"] == 3


def test_a_late_autosave_from_the_old_tab_after_the_conversion_is_rejected(org, boss, conflicted):
    client, user = boss
    document, _, opened = conflicted
    data = body(conflict_copy(client, org, document, draft_id=opened["draft"]["id"]))

    late = put_draft(
        client, org, document, draft_id=opened["draft"]["id"], base_version_id=opened["draft"]["base_version_id"],
        lease_token=data["lease"]["token"], content="옛 탭이 사본을 덮으려 한다",
    )

    assert late.status_code == 409 and body(late)["code"] == "VERSION_CONFLICT"
    assert rows(document, user)["CONFLICT_COPY"].content == "# 내 수정\n"


def test_the_copys_age_starts_when_it_is_made(org, boss, conflicted):
    client, user = boss
    document, _, opened = conflicted
    EditorDraft.objects.filter(pk=opened["draft"]["id"]).update(updated_at=timezone.now() - timedelta(days=40))

    conflict_copy(client, org, document, draft_id=opened["draft"]["id"])

    assert rows(document, user)["CONFLICT_COPY"].updated_at > timezone.now() - timedelta(minutes=1)


# --- 두 번째 충돌: 덮기 전 확인 ---


def second_conflict(client, org, document, user, *, replace_existing=None):
    """첫 충돌 사본이 있는 상태에서 다시 고치고 또 충돌한다. 두 번째 충돌 사본 요청의 응답을 돌려준다."""
    opened = body(start_editing(client, org, document))
    put_draft(
        client, org, document, draft_id=opened["draft"]["id"], base_version_id=opened["draft"]["base_version_id"],
        lease_token=opened["lease"]["token"], content="# 두 번째 내 수정\n",
    )
    someone_saves_a_newer_version(document, user, "# 또 다른 최신\n", version_no=3)
    return opened, conflict_copy(client, org, document, draft_id=opened["draft"]["id"], replace_existing=replace_existing)


def test_a_second_conflict_does_not_overwrite_the_first_copy_without_confirmation(org, boss, conflicted):
    client, user = boss
    document, _, opened = conflicted
    conflict_copy(client, org, document, draft_id=opened["draft"]["id"])
    first_copy = rows(document, user)["CONFLICT_COPY"]

    second_opened, response = second_conflict(client, org, document, user)

    assert response.status_code == 409
    data = body(response)
    assert data["code"] == "DOCUMENT_STATE_CONFLICT"
    assert data["existing_conflict_copy"]["id"] == str(first_copy.id) and data["existing_conflict_copy"]["updated_at"]
    after = rows(document, user)
    assert after["CONFLICT_COPY"].content == "# 내 수정\n" and after["CONFLICT_COPY"].id == first_copy.id
    assert after["DRAFT"].content == "# 두 번째 내 수정\n" and str(after["DRAFT"].id) == second_opened["draft"]["id"]  # 확인 전에는 아무것도 바뀌지 않는다


def test_the_second_copy_replaces_the_first_only_when_the_user_confirmed(org, boss, conflicted):
    client, user = boss
    document, _, opened = conflicted
    conflict_copy(client, org, document, draft_id=opened["draft"]["id"])

    second_opened, response = second_conflict(client, org, document, user, replace_existing=True)

    assert response.status_code == 200
    after = rows(document, user)
    assert EditorDraft.objects.filter(document=document, user=user, kind="CONFLICT_COPY").count() == 1
    assert after["CONFLICT_COPY"].content == "# 두 번째 내 수정\n" and str(after["CONFLICT_COPY"].id) == second_opened["draft"]["id"]
    assert after["DRAFT"].content == "# 또 다른 최신\n"
    assert body(response)["conflict_copy"]["id"] == second_opened["draft"]["id"]


def test_a_confirmation_without_an_existing_copy_just_converts(org, boss, conflicted):
    client, user = boss
    document, _, opened = conflicted

    response = conflict_copy(client, org, document, draft_id=opened["draft"]["id"], replace_existing=True)

    assert response.status_code == 200 and "CONFLICT_COPY" in rows(document, user)


# --- 남이 임대를 쥐고 있을 때 ---


def test_when_someone_else_holds_the_lease_only_the_copy_is_kept_and_the_latest_opens_read_only(org, boss, second, conflicted):
    client, user = boss
    other_client, other = second
    other.first_name = "박가상"
    other.save()
    document, v2, opened = conflicted
    expire_lease(document)
    start_editing(other_client, org, document)
    holder = EditLease.objects.get(document=document)

    response = conflict_copy(client, org, document, draft_id=opened["draft"]["id"])

    assert response.status_code == 200
    data = body(response)
    assert data["read_only"] is True and data["draft"] is None and data["lease"] is None
    assert data["locked_by"] == {"display_name": "박가상"}
    assert data["latest_version"]["id"] == str(v2.id) and data["source_content"] == NEWER
    assert set(rows(document, user)) == {"CONFLICT_COPY"} and rows(document, user)["CONFLICT_COPY"].content == "# 내 수정\n"
    after = EditLease.objects.get(document=document)
    assert (after.user_id, after.token, after.expires_at) == (other.id, holder.token, holder.expires_at)


def test_an_expired_lease_of_mine_is_taken_again_for_the_new_draft(org, boss, conflicted):
    client, user = boss
    document, _, opened = conflicted
    expire_lease(document)

    data = body(conflict_copy(client, org, document, draft_id=opened["draft"]["id"]))

    assert data["read_only"] is False
    assert EditLease.objects.get(document=document).token == uuid.UUID(data["lease"]["token"])
    assert data["lease"]["token"] != opened["lease"]["token"]


# --- 한 트랜잭션 ---


def test_a_failure_while_making_the_new_draft_leaves_my_draft_untouched(org, boss, conflicted, monkeypatch):
    client, user = boss
    document, _, opened = conflicted
    before = rows(document, user)["DRAFT"]

    def fail(*args, **kwargs):
        raise RuntimeError("새 임시 저장을 만들다 실패")

    monkeypatch.setattr(editing_services, "new_draft", fail)
    with pytest.raises(RuntimeError):
        conflict_copy(client, org, document, draft_id=opened["draft"]["id"])

    after = rows(document, user)
    assert set(after) == {"DRAFT"}
    assert (after["DRAFT"].id, after["DRAFT"].content, after["DRAFT"].kind) == (before.id, "# 내 수정\n", "DRAFT")


def test_the_same_key_replays_the_conversion_once(org, boss, conflicted):
    client, user = boss
    document, _, opened = conflicted
    key = uuid.uuid4()

    first = conflict_copy(client, org, document, draft_id=opened["draft"]["id"], key=key)
    again = conflict_copy(client, org, document, draft_id=opened["draft"]["id"], key=key)

    assert (first.status_code, again.status_code) == (200, 200)
    assert body(first) == body(again)
    assert EditorDraft.objects.filter(document=document, user=user).count() == 2


# --- 거절 ---


def test_a_stale_draft_id_is_a_version_conflict(org, boss, conflicted):
    client, _ = boss
    document, _, _ = conflicted

    response = conflict_copy(client, org, document, draft_id=uuid.uuid4())

    assert response.status_code == 409 and body(response)["code"] == "VERSION_CONFLICT"


def test_a_brand_new_document_has_nothing_to_conflict_with(org, boss):
    client, user = boss
    document = make_new_document(org, user)
    opened = body(start_editing(client, org, document))

    response = conflict_copy(client, org, document, draft_id=opened["draft"]["id"])

    assert response.status_code == 409 and body(response)["code"] == "DOCUMENT_STATE_CONFLICT"


def test_an_uploaded_pdf_cannot_be_converted(org, boss):
    client, user = boss
    document, _, _ = make_ready_document(org, user=user, format="pdf")

    assert conflict_copy(client, org, document, draft_id=uuid.uuid4()).status_code == 409


def test_the_body_shape_is_validated(org, boss, conflicted):
    client, _ = boss
    document, _, opened = conflicted

    for bad in ({}, {"draft_id": "nope"}, {"draft_id": opened["draft"]["id"], "replace_existing": "yes"}, {"draft_id": opened["draft"]["id"], "x": 1}):
        response = send(client, "post", doc_path(org, document, "draft/conflict-copy/"), bad)
        assert response.status_code == 400 and body(response)["code"] == "INVALID_INPUT", bad


def test_the_idempotency_key_is_required_and_a_member_is_refused(org, boss, conflicted):
    client, _ = boss
    document, _, opened = conflicted
    reader = make_user("reader")
    make_membership(org, reader, Role.MEMBER)

    assert conflict_copy(client, org, document, draft_id=opened["draft"]["id"], key=None).status_code == 400
    assert conflict_copy(logged_in_client("reader"), org, document, draft_id=opened["draft"]["id"]).status_code == 403


# --- 읽을 때마다 관리 범위 AND 열람 ACL ---


def test_the_copy_is_judged_against_the_read_acl_on_every_read(org, boss):
    client, user = boss
    hr = make_department(org, "가상 인사팀")
    membership = DepartmentMembership.objects.create(org=org, user=user, department=hr)
    document, _, _ = make_text_document(org, user, visibility="DEPARTMENTS", departments=[hr])
    opened = edit_with(client, org, document, "# 내 수정\n")
    someone_saves_a_newer_version(document, user)
    conflict_copy(client, org, document, draft_id=opened["draft"]["id"])
    assert client.get(doc_path(org, document, "conflict-copy/")).status_code == 200

    membership.delete()

    assert client.get(doc_path(org, document, "conflict-copy/")).status_code == 404
    assert conflict_copy(client, org, document, draft_id=opened["draft"]["id"]).status_code == 404


def test_nobody_else_can_read_my_copy_and_a_missing_copy_is_a_404(org, boss, second, conflicted):
    client, user = boss
    other_client, _ = second
    document, _, opened = conflicted
    assert client.get(doc_path(org, document, "conflict-copy/")).status_code == 404  # 아직 사본이 없다
    conflict_copy(client, org, document, draft_id=opened["draft"]["id"])

    theirs = other_client.get(doc_path(org, document, "conflict-copy/"))
    missing = other_client.get(api_url(org, f"documents/{uuid.uuid4()}/conflict-copy/"))

    assert theirs.status_code == missing.status_code == 404
    a, b = body(theirs), body(missing)
    a.pop("request_id"), b.pop("request_id")
    assert a == b


def test_a_latest_version_the_editor_cannot_hold_is_refused_and_my_draft_stays_untouched(org, boss, conflicted):
    client, user = boss
    document, _, opened = conflicted
    someone_saves_a_newer_version(document, user, "a" * 10_000 + "\x00" + "끝\n", version_no=3)

    response = conflict_copy(client, org, document, draft_id=opened["draft"]["id"])

    assert response.status_code == 422 and body(response)["code"] == "EDITOR_SCHEMA_VIOLATION"
    assert set(rows(document, user)) == {"DRAFT"} and rows(document, user)["DRAFT"].content == "# 내 수정\n"
    assert EditLease.objects.get(document=document).token == uuid.UUID(opened["lease"]["token"])
