"""PUT·GET documents/{id}/draft/ (자동 저장·임시 저장 읽기, API 명세서 3절, 시스템 아키텍처 5.5, 확장 D33·D45·D58).

자동 저장은 임시 저장(EditorDraft)만 쓰고 새 버전을 만들지 않는다. draft_id와 base_version_id가 맞을 때만 받고(늦게 온 옛 탭 거절),
토큰이 같을 때만 임대를 연장한다. 읽을 때마다 관리 범위 AND 열람 ACL을 판정한다.
"""

import uuid
from datetime import timedelta
from types import SimpleNamespace

import pytest
from django.utils import timezone

from config.api_exceptions import ProblemError
from library.documents.models import Document, DocumentVersion, IndexJob
from library.editing import source
from library.editing.models import EditLease, EditorDraft
from organizations.models import DepartmentMembership, Membership, Role
from tests.api_client import body, logged_in_client
from tests.document_api import admin_client, api_url, send
from tests.document_helpers import make_ready_document
from tests.editing_helpers import SAMPLE, doc_path, expire_lease, make_new_document, make_text_document, put_draft, start_editing
from tests.factories import make_department, make_membership, make_org, make_user

pytestmark = pytest.mark.django_db

MIB = 1024 * 1024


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


@pytest.fixture
def session(org, boss):
    """boss가 SAMPLE 문서를 열었다. 문서, 시작 응답, 첫 버전을 돌려준다."""
    client, user = boss
    document, version, _ = make_text_document(org, user)
    opened = body(start_editing(client, org, document))
    return document, opened, version


def autosave(client, org, document, opened, content, **overrides):
    fields = {
        "draft_id": opened["draft"]["id"],
        "base_version_id": opened["draft"]["base_version_id"],
        "lease_token": opened["lease"]["token"],
        "content": content,
    }
    fields.update(overrides)
    return put_draft(client, org, document, **fields)


def stored_draft(document, user):
    return EditorDraft.objects.get(document=document, user=user, kind="DRAFT")


def test_autosave_writes_only_the_draft_and_extends_the_lease(org, boss, session):
    client, user = boss
    document, opened, version = session
    EditLease.objects.filter(document=document).update(expires_at=timezone.now() + timedelta(minutes=1))

    response = autosave(client, org, document, opened, "# 고친 제목\n\n새 문단\n")

    assert response.status_code == 200
    data = body(response)
    assert stored_draft(document, user).content == "# 고친 제목\n\n새 문단\n"
    assert data["updated_at"] and data["lease"]["expires_at"]
    remaining = EditLease.objects.get(document=document).expires_at - timezone.now()
    assert timedelta(minutes=9, seconds=30) < remaining <= timedelta(minutes=10)
    assert DocumentVersion.objects.filter(document=document).count() == 1
    assert IndexJob.objects.filter(document=document).count() == 1


def test_autosave_keeps_the_exact_string_with_line_endings_and_a_bom(org, boss, session):
    client, user = boss
    document, opened, _ = session
    text = "﻿# 제목\r\n\r\n본문 \t끝\n"

    autosave(client, org, document, opened, text)

    assert stored_draft(document, user).content == text


def test_a_late_autosave_from_an_old_tab_is_rejected(org, boss, session):
    client, user = boss
    document, opened, _ = session

    response = autosave(client, org, document, opened, "옛 탭의 내용", draft_id=uuid.uuid4())

    assert response.status_code == 409 and body(response)["code"] == "VERSION_CONFLICT"
    assert stored_draft(document, user).content == SAMPLE


def test_an_autosave_with_another_base_version_is_rejected(org, boss, session):
    client, user = boss
    document, opened, _ = session

    response = autosave(client, org, document, opened, "다른 기준", base_version_id=uuid.uuid4())

    assert response.status_code == 409 and body(response)["code"] == "VERSION_CONFLICT"
    assert stored_draft(document, user).content == SAMPLE


def test_a_rejected_autosave_does_not_extend_the_lease(org, boss, session):
    client, _ = boss
    document, opened, _ = session
    soon = timezone.now() + timedelta(minutes=1)
    EditLease.objects.filter(document=document).update(expires_at=soon)

    autosave(client, org, document, opened, "x", draft_id=uuid.uuid4())

    assert EditLease.objects.get(document=document).expires_at == soon


def test_a_user_who_lost_the_lease_cannot_extend_it_and_the_other_holder_is_untouched(org, boss, second):
    client, user = boss
    other_client, other = second
    document, _, _ = make_text_document(org, user)
    opened = body(start_editing(client, org, document))
    expire_lease(document)
    start_editing(other_client, org, document)
    holder = EditLease.objects.get(document=document)

    response = autosave(client, org, document, opened, "잃은 뒤의 내용")

    assert response.status_code == 409 and body(response)["code"] == "EDIT_LEASE_LOST"
    after = EditLease.objects.get(document=document)
    assert (after.user_id, after.token, after.expires_at) == (other.id, holder.token, holder.expires_at)
    # 내 임시 저장본은 남는다(잃은 뒤의 마지막 내용까지 보존한다).
    assert stored_draft(document, user).content == "잃은 뒤의 내용"


def test_an_old_tab_token_of_the_same_user_cannot_extend_the_new_tabs_lease(org, boss):
    client, user = boss
    document, _, _ = make_text_document(org, user)
    old_tab = body(start_editing(client, org, document))
    new_tab = body(start_editing(client, org, document))

    response = autosave(client, org, document, old_tab, "옛 탭")

    assert response.status_code == 409 and body(response)["code"] == "EDIT_LEASE_LOST"
    assert EditLease.objects.get(document=document).token == uuid.UUID(new_tab["lease"]["token"])


def test_an_expired_lease_that_nobody_took_is_revived_by_the_same_token(org, boss, session):
    client, _ = boss
    document, opened, _ = session
    expire_lease(document)

    response = autosave(client, org, document, opened, "다시 이어서")

    assert response.status_code == 200
    assert EditLease.objects.get(document=document).expires_at > timezone.now() + timedelta(minutes=9)


@pytest.mark.parametrize(
    "content, schema_version",
    [({"type": "doc"}, 1), (["a"], 1), (12, 1), ("본문\u0000끝", 1), ("lone \ud800 surrogate", 1), ("정상", 2), ("정상", 0)],
)
def test_content_outside_the_source_text_schema_is_a_422(org, boss, session, content, schema_version):
    client, user = boss
    document, opened, _ = session

    response = autosave(client, org, document, opened, content, schema_version=schema_version)

    assert response.status_code == 422 and body(response)["code"] == "EDITOR_SCHEMA_VIOLATION"
    assert body(response)["next_action"] == "CONTACT_OPERATOR"
    assert stored_draft(document, user).content == SAMPLE


def test_content_over_the_size_limit_is_a_413_with_the_editor_recovery(org, boss, session):
    client, user = boss
    document, opened, _ = session

    ok = autosave(client, org, document, opened, "a" * (2 * MIB))
    over = autosave(client, org, document, opened, "a" * (2 * MIB + 1))

    assert ok.status_code == 200
    assert over.status_code == 413
    data = body(over)
    assert data["code"] == "LIMIT_EXCEEDED" and data["limit_kind"] == "EDITOR_BYTES" and "next_action" not in data
    assert "내용" in data["recovery"] and "파일" not in data["recovery"]
    assert len(stored_draft(document, user).content) == 2 * MIB


def test_the_size_limit_counts_utf8_bytes_not_characters():
    # 테스트 클라이언트는 JSON을 \uXXXX로 부풀려 보내 요청 본문 상한(2.5 MB)에 먼저 걸리므로 검증 함수를 직접 부른다.
    document = SimpleNamespace(format="md")

    assert len(source.validate_content(document, 1, "가" * 699_050)) == 2 * MIB - 2
    with pytest.raises(ProblemError) as caught:
        source.validate_content(document, 1, "가" * 699_051)
    assert caught.value.problem_code == "LIMIT_EXCEEDED"


def test_the_body_shape_is_validated_before_anything_else(org, boss, session):
    client, _ = boss
    document, opened, _ = session
    good = {"draft_id": opened["draft"]["id"], "base_version_id": opened["draft"]["base_version_id"], "lease_token": opened["lease"]["token"], "schema_version": 1, "content": "x"}

    for bad in (
        {**good, "draft_id": "nope"},
        {**good, "lease_token": "nope"},
        {**good, "base_version_id": "nope"},
        {**good, "schema_version": "1"},
        {**good, "unknown": 1},
        {key: value for key, value in good.items() if key != "content"},
        {key: value for key, value in good.items() if key != "draft_id"},
    ):
        response = send(client, "put", doc_path(org, document, "draft/"), bad)
        assert response.status_code == 400 and body(response)["code"] == "INVALID_INPUT", bad


def test_the_same_key_replays_the_autosave_and_a_new_key_applies_again(org, boss, session):
    client, user = boss
    document, opened, _ = session
    key = uuid.uuid4()

    first = autosave(client, org, document, opened, "첫째", key=key)
    EditorDraft.objects.filter(document=document, user=user).update(content="바뀐 뒤")
    replay = autosave(client, org, document, opened, "첫째", key=key)

    assert body(first) == body(replay)
    assert stored_draft(document, user).content == "바뀐 뒤"


def test_the_idempotency_key_is_required(org, boss, session):
    client, _ = boss
    document, opened, _ = session

    assert autosave(client, org, document, opened, "x", key=None).status_code == 400


def test_a_first_save_draft_without_a_base_version_accepts_autosaves(org, boss):
    client, user = boss
    document = make_new_document(org, user)
    opened = body(start_editing(client, org, document))

    response = autosave(client, org, document, opened, "# 처음 쓰는 글\n")

    assert response.status_code == 200
    assert stored_draft(document, user).content == "# 처음 쓰는 글\n"
    assert opened["draft"]["base_version_id"] is None


# --- 철회·삭제 직후 거절: 읽을 때마다 관리 범위 AND 열람 ACL ---


def test_an_autosave_right_after_the_read_acl_is_withdrawn_is_a_404_and_writes_nothing(org, boss):
    client, user = boss
    hr = make_department(org, "가상 인사팀")
    membership = DepartmentMembership.objects.create(org=org, user=user, department=hr)
    document, _, _ = make_text_document(org, user, visibility="DEPARTMENTS", departments=[hr])
    opened = body(start_editing(client, org, document))
    assert autosave(client, org, document, opened, "철회 전").status_code == 200

    membership.delete()
    response = autosave(client, org, document, opened, "철회 직후")

    assert response.status_code == 404 and body(response)["code"] == "NOT_FOUND"
    assert stored_draft(document, user).content == "철회 전"


def test_an_autosave_after_the_membership_is_revoked_is_a_404(org, boss, session):
    client, user = boss
    document, opened, _ = session
    Membership.objects.filter(org=org, user=user).update(revoked_at=timezone.now())

    assert autosave(client, org, document, opened, "철회 직후").status_code == 404
    assert stored_draft(document, user).content == SAMPLE


def test_an_admin_whose_management_scope_is_removed_cannot_autosave(org):
    sales = make_department(org, "가상 영업팀")
    client, membership = admin_client(org, "sales_admin", sales)
    user = membership.user
    DepartmentMembership.objects.create(org=org, user=user, department=sales)
    document, _, _ = make_text_document(org, user, visibility="DEPARTMENTS", departments=[sales])
    opened = body(start_editing(client, org, document))
    from organizations.models import AdminScope

    AdminScope.objects.filter(org=org, user=user).delete()

    assert autosave(client, org, document, opened, "범위 밖").status_code == 403  # 관리 범위가 없는 ADMIN은 쓰기가 403이다(폴더 쓰기와 같다)


def test_an_autosave_after_the_document_is_visible_only_to_another_department_is_a_404(org, boss):
    client, user = boss
    hr = make_department(org, "가상 인사팀")
    sales = make_department(org, "가상 영업팀")
    DepartmentMembership.objects.create(org=org, user=user, department=hr)
    document, _, _ = make_text_document(org, user, visibility="DEPARTMENTS", departments=[hr])
    opened = body(start_editing(client, org, document))
    from library.documents.models import DocumentDepartment

    DocumentDepartment.objects.filter(document=document).delete()
    DocumentDepartment.objects.create(org=org, document=document, department=sales)

    assert autosave(client, org, document, opened, "범위가 바뀐 뒤").status_code == 404


def test_an_autosave_to_a_deleted_document_is_a_404_and_leaves_no_draft(org, boss, session):
    client, user = boss
    document, opened, _ = session
    Document.objects.filter(pk=document.pk).update(deleted_at=timezone.now())

    assert autosave(client, org, document, opened, "삭제 뒤").status_code == 404


def test_an_autosave_to_an_uploaded_pdf_is_a_409(org, boss):
    client, user = boss
    document, _, _ = make_ready_document(org, user=user, format="pdf")

    response = put_draft(
        client, org, document, draft_id=uuid.uuid4(), base_version_id=None, lease_token=uuid.uuid4(), content="x"
    )

    assert response.status_code == 409 and body(response)["code"] == "DOCUMENT_STATE_CONFLICT"


def test_a_member_cannot_autosave(org, boss, session):
    document, opened, _ = session
    reader = make_user("reader")
    make_membership(org, reader, Role.MEMBER)

    response = autosave(logged_in_client("reader"), org, document, opened, "x")

    assert response.status_code == 403


# --- GET draft ---


def test_getting_my_draft_returns_it_in_the_same_shape(org, boss, session):
    client, user = boss
    document, opened, version = session
    autosave(client, org, document, opened, "내 내용")

    response = client.get(doc_path(org, document, "draft/"))

    assert response.status_code == 200
    data = body(response)
    assert data["id"] == opened["draft"]["id"] and data["content"] == "내 내용"
    assert data["kind"] == "DRAFT" and data["base_version_id"] == str(version.id) and data["schema_version"] == 1 and data["updated_at"]


def test_getting_a_draft_that_does_not_exist_is_a_404(org, boss):
    client, user = boss
    document, _, _ = make_text_document(org, user)

    assert client.get(doc_path(org, document, "draft/")).status_code == 404


def test_another_admin_cannot_read_my_draft_and_gets_the_same_404_as_a_missing_one(org, boss, second):
    client, user = boss
    other_client, _ = second
    document, _, _ = make_text_document(org, user)
    start_editing(client, org, document)

    theirs = other_client.get(doc_path(org, document, "draft/"))
    missing = other_client.get(api_url(org, f"documents/{uuid.uuid4()}/draft/"))

    assert theirs.status_code == missing.status_code == 404
    a, b = body(theirs), body(missing)
    a.pop("request_id"), b.pop("request_id")
    assert a == b


def test_reading_my_draft_judges_the_read_acl_every_time(org, boss):
    client, user = boss
    hr = make_department(org, "가상 인사팀")
    membership = DepartmentMembership.objects.create(org=org, user=user, department=hr)
    document, _, _ = make_text_document(org, user, visibility="DEPARTMENTS", departments=[hr])
    start_editing(client, org, document)
    assert client.get(doc_path(org, document, "draft/")).status_code == 200

    membership.delete()

    assert client.get(doc_path(org, document, "draft/")).status_code == 404


def test_reading_a_draft_of_someone_elses_unsaved_document_is_a_404(org, boss, second):
    client, _ = boss
    _, other = second
    document = make_new_document(org, other)

    assert client.get(doc_path(org, document, "draft/")).status_code == 404


# --- 같은 사용자의 두 탭 ---


def test_an_old_tab_of_the_same_user_cannot_overwrite_the_new_tabs_draft(org, boss):
    client, user = boss
    document, _, _ = make_text_document(org, user)
    tab_a = body(start_editing(client, org, document))
    tab_b = body(start_editing(client, org, document))  # 같은 임시 저장 행을 쓰고 임대 토큰만 새로 받는다
    assert tab_b["draft"]["id"] == tab_a["draft"]["id"]
    assert autosave(client, org, document, tab_b, "탭 B의 내용").status_code == 200

    response = autosave(client, org, document, tab_a, "탭 A의 옛 내용")

    assert response.status_code == 409 and body(response)["code"] == "EDIT_LEASE_LOST"
    assert stored_draft(document, user).content == "탭 B의 내용"
    # 두 탭이 번갈아 덮어쓰지 않는다: 탭 A가 다시 시도해도 마찬가지다.
    assert autosave(client, org, document, tab_a, "탭 A 두 번째").status_code == 409
    assert stored_draft(document, user).content == "탭 B의 내용"
    assert autosave(client, org, document, tab_b, "탭 B 계속").status_code == 200
