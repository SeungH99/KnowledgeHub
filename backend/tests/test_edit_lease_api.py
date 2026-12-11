"""POST documents/{id}/edit-lease/ (편집 시작, API 명세서 3절, 시스템 아키텍처 5.5, 확장 D33·D45·D63).

임대는 문서당 하나이고 10분이다. 편집 시작에는 관리 범위와 열람 ACL이 모두 필요하고 실패는 없는 문서와 같은 404다.
"""

import uuid
from datetime import timedelta

import pytest
from django.utils import timezone

from library.documents.models import Document
from library.editing.models import DraftKind, EditLease, EditorDraft
from organizations.models import DepartmentMembership, Role
from tests.api_client import body, logged_in_client
from tests.document_api import admin_client, api_url, send
from tests.document_helpers import make_document, make_ready_document
from tests.editing_helpers import SAMPLE, expire_lease, make_new_document, make_text_document, start_editing
from tests.factories import make_department, make_membership, make_org, make_user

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


def test_starting_to_edit_takes_a_ten_minute_lease_and_opens_my_draft_from_the_latest_version(org, boss):
    client, user = boss
    document, version, _ = make_text_document(org, user)

    response = start_editing(client, org, document)

    assert response.status_code == 200
    data = body(response)
    assert data["read_only"] is False and data["locked_by"] is None
    lease = EditLease.objects.get(document=document)
    assert data["lease"]["token"] == str(lease.token) and lease.user_id == user.id
    remaining = lease.expires_at - timezone.now()
    assert timedelta(minutes=9, seconds=30) < remaining <= timedelta(minutes=10)
    assert data["latest_version"] == {"id": str(version.id), "version_no": 1}
    assert data["source_content"] == SAMPLE
    draft = EditorDraft.objects.get(document=document, user=user)
    assert (draft.kind, draft.base_version_id, draft.content, draft.schema_version) == (DraftKind.DRAFT, version.id, SAMPLE, 1)
    assert data["draft"]["id"] == str(draft.id)
    assert data["draft"]["base_version_id"] == str(version.id)
    assert data["draft"]["content"] == SAMPLE and data["draft"]["kind"] == "DRAFT" and data["draft"]["schema_version"] == 1


def test_a_brand_new_document_opens_empty_with_no_base_version(org, boss):
    client, user = boss
    document = make_new_document(org, user)

    data = body(start_editing(client, org, document))

    assert data["latest_version"] is None and data["source_content"] == ""
    assert data["draft"]["base_version_id"] is None and data["draft"]["content"] == ""


def test_a_ready_document_whose_first_version_is_not_indexed_yet_can_be_edited(org, boss):
    client, user = boss
    document, version, _ = make_text_document(org, user, indexed=False)
    assert document.active_version_id is None

    response = start_editing(client, org, document)

    assert response.status_code == 200
    assert body(response)["latest_version"]["id"] == str(version.id)


def test_starting_again_issues_a_new_token_and_keeps_my_draft(org, boss):
    client, user = boss
    document, _, _ = make_text_document(org, user)
    first = body(start_editing(client, org, document))
    EditorDraft.objects.filter(document=document, user=user).update(content="내가 고친 내용")

    second_open = body(start_editing(client, org, document))

    assert second_open["lease"]["token"] != first["lease"]["token"]
    assert EditLease.objects.get(document=document).token == uuid.UUID(second_open["lease"]["token"])
    assert second_open["draft"]["id"] == first["draft"]["id"]
    assert second_open["draft"]["content"] == "내가 고친 내용"
    assert EditorDraft.objects.filter(document=document, user=user).count() == 1


def test_a_live_lease_held_by_someone_else_opens_read_only_without_a_draft(org, boss, second):
    client, user = boss
    other_client, other = second
    user.first_name = "김하늘"
    user.save()
    document, version, _ = make_text_document(org, other)
    start_editing(other_client, org, document)
    holder_token = EditLease.objects.get(document=document).token
    other.first_name = "박가상"
    other.save()

    response = start_editing(client, org, document)

    assert response.status_code == 200
    data = body(response)
    assert data["read_only"] is True and data["lease"] is None
    assert data["locked_by"] == {"display_name": "박가상"}
    assert data["draft"] is None
    assert data["source_content"] == SAMPLE and data["latest_version"]["id"] == str(version.id)
    assert EditLease.objects.get(document=document).token == holder_token
    assert not EditorDraft.objects.filter(document=document, user=user).exists()


def test_an_expired_lease_can_be_taken_over_by_someone_else(org, boss, second):
    client, user = boss
    other_client, other = second
    document, _, _ = make_text_document(org, user)
    start_editing(client, org, document)
    expire_lease(document)

    data = body(start_editing(other_client, org, document))

    assert data["read_only"] is False
    lease = EditLease.objects.get(document=document)
    assert lease.user_id == other.id and data["lease"]["token"] == str(lease.token)


def test_the_lease_row_is_one_per_document(org, boss, second):
    client, user = boss
    other_client, _ = second
    document, _, _ = make_text_document(org, user)

    start_editing(client, org, document)
    start_editing(other_client, org, document)

    assert EditLease.objects.filter(document=document).count() == 1


def test_the_same_key_replays_the_same_lease(org, boss):
    client, user = boss
    document, _, _ = make_text_document(org, user)
    key = uuid.uuid4()

    first = start_editing(client, org, document, key=key)
    second_call = start_editing(client, org, document, key=key)

    assert body(first) == body(second_call)
    assert EditLease.objects.get(document=document).token == uuid.UUID(body(first)["lease"]["token"])


def test_the_idempotency_key_is_required(org, boss):
    client, user = boss
    document, _, _ = make_text_document(org, user)

    response = start_editing(client, org, document, key=None)

    assert response.status_code == 400 and body(response)["code"] == "INVALID_INPUT"


# --- 편집할 수 없는 문서: 409 ---


def test_an_uploaded_pdf_cannot_be_edited(org, boss):
    client, user = boss
    document, _, _ = make_ready_document(org, user=user, format="pdf")

    response = start_editing(client, org, document)

    assert response.status_code == 409 and body(response)["code"] == "DOCUMENT_STATE_CONFLICT"
    assert not EditLease.objects.exists() and not EditorDraft.objects.exists()


def test_a_waiting_for_file_document_cannot_be_edited(org, boss):
    client, user = boss
    document = make_document(org, user=user, format="md", lifecycle="UPLOAD_PENDING")

    response = start_editing(client, org, document)

    assert response.status_code == 409 and body(response)["code"] == "DOCUMENT_STATE_CONFLICT"


def test_a_format_that_is_not_enabled_cannot_be_edited(org, boss, settings):
    client, user = boss
    document, _, _ = make_text_document(org, user)
    settings.ENABLED_FORMATS = ["pdf", "txt"]

    response = start_editing(client, org, document)

    assert response.status_code == 409 and body(response)["code"] == "DOCUMENT_STATE_CONFLICT"


# --- 404: 관리 범위 AND 열람 ACL ---


def test_another_admins_unsaved_document_is_a_404_even_for_an_org_all_admin(org, boss, second):
    client, _ = boss
    _, other = second
    document = make_new_document(org, other)

    response = start_editing(client, org, document)

    assert response.status_code == 404 and body(response)["code"] == "NOT_FOUND"
    assert not EditLease.objects.exists()


def test_a_document_outside_the_management_scope_is_a_404(org):
    sales = make_department(org, "가상 영업팀")
    hr = make_department(org, "가상 인사팀")
    client, membership = admin_client(org, "sales_admin", sales)
    DepartmentMembership.objects.create(org=org, user=membership.user, department=sales)
    owner = make_user("hr_owner")
    make_membership(org, owner, Role.ADMIN)
    document, _, _ = make_text_document(org, owner, visibility="DEPARTMENTS", departments=[hr])

    response = start_editing(client, org, document)

    assert response.status_code == 404


def test_an_org_all_admin_who_cannot_read_a_department_document_gets_a_404(org, boss):
    client, user = boss
    hr = make_department(org, "가상 인사팀")
    document, _, _ = make_text_document(org, user, visibility="DEPARTMENTS", departments=[hr])

    response = start_editing(client, org, document)

    assert response.status_code == 404 and body(response)["code"] == "NOT_FOUND"

    DepartmentMembership.objects.create(org=org, user=user, department=hr)
    assert start_editing(client, org, document).status_code == 200


def test_losing_department_membership_blocks_the_next_edit_start(org, boss):
    client, user = boss
    hr = make_department(org, "가상 인사팀")
    membership = DepartmentMembership.objects.create(org=org, user=user, department=hr)
    document, _, _ = make_text_document(org, user, visibility="DEPARTMENTS", departments=[hr])
    assert start_editing(client, org, document).status_code == 200

    membership.delete()

    assert start_editing(client, org, document).status_code == 404


def test_a_deleted_document_and_a_missing_one_are_404s(org, boss):
    client, user = boss
    document, _, _ = make_text_document(org, user)
    Document.objects.filter(pk=document.pk).update(deleted_at=timezone.now())

    assert start_editing(client, org, document).status_code == 404
    missing = send(client, "post", api_url(org, f"documents/{uuid.uuid4()}/edit-lease/"), None)
    assert missing.status_code == 404


def test_a_member_cannot_start_editing(org, boss):
    _, user = boss
    document, _, _ = make_text_document(org, user)
    reader = make_user("reader")
    make_membership(org, reader, Role.MEMBER)

    response = start_editing(logged_in_client("reader"), org, document)

    assert response.status_code == 403 and body(response)["code"] == "ROLE_REQUIRED"


def test_the_404_for_an_unreadable_document_equals_the_404_for_a_missing_one(org, boss):
    client, user = boss
    hr = make_department(org, "가상 인사팀")
    document, _, _ = make_text_document(org, user, visibility="DEPARTMENTS", departments=[hr])

    hidden = start_editing(client, org, document)
    missing = send(client, "post", api_url(org, f"documents/{uuid.uuid4()}/edit-lease/"), None)

    assert hidden.status_code == missing.status_code == 404
    hidden_body, missing_body = body(hidden), body(missing)
    hidden_body.pop("request_id")
    missing_body.pop("request_id")
    assert hidden_body == missing_body


# --- 문서 상세의 editing_by ---


def test_the_document_detail_shows_who_holds_a_live_lease(org, boss, second):
    client, user = boss
    other_client, other = second
    other.first_name = "박가상"
    other.save()
    document, _, _ = make_text_document(org, user)
    assert body(client.get(api_url(org, f"documents/{document.id}/")))["editing_by"] is None

    start_editing(other_client, org, document)
    assert body(client.get(api_url(org, f"documents/{document.id}/")))["editing_by"] == {"display_name": "박가상"}

    expire_lease(document)
    assert body(client.get(api_url(org, f"documents/{document.id}/")))["editing_by"] is None


# --- 편집기가 담을 수 없는 원문: 임대나 임시 저장을 쓰기 전에 거절한다 ---

MIB = 1024 * 1024


def test_a_text_file_with_a_nul_past_the_upload_sniff_window_is_refused_without_writing_anything(org, boss):
    # 업로드 감지는 앞 8 KiB만 NUL을 본다. 그 뒤의 NUL은 jsonb가 못 담아 임시 저장을 쓰다 DataError 500이 났다.
    client, user = boss
    raw = b"a" * 10_000 + b"\x00" + b"tail\n"
    document, _, _ = make_text_document(org, user, raw=raw, title="가상 NUL.txt", format="txt")

    response = start_editing(client, org, document)

    assert response.status_code == 422 and body(response)["code"] == "EDITOR_SCHEMA_VIOLATION"
    assert not EditLease.objects.exists() and not EditorDraft.objects.exists()


def test_an_original_that_grows_past_the_editor_limit_in_utf8_is_refused_before_a_lease_is_given(org, boss):
    # CP949 한글은 2바이트라 업로드 상한(2 MiB) 안이지만 UTF-8로 쓰면 3바이트라 편집기 상한을 넘는다.
    client, user = boss
    raw = ("한" * 900_000).encode("cp949")
    assert len(raw) < 2 * MIB < len(("한" * 900_000).encode("utf-8"))
    document, _, _ = make_text_document(org, user, raw=raw, title="가상 큰 파일.txt", format="txt")

    response = start_editing(client, org, document)

    assert response.status_code == 413
    data = body(response)
    assert data["code"] == "LIMIT_EXCEEDED" and data["limit_kind"] == "EDITOR_BYTES" and "next_action" not in data
    assert "새 버전" in data["recovery"]
    assert not EditLease.objects.exists() and not EditorDraft.objects.exists()


def test_an_original_just_inside_the_editor_limit_still_opens(org, boss):
    client, user = boss
    raw = b"a" * (2 * MIB)
    document, _, _ = make_text_document(org, user, raw=raw, title="가상 경계.txt", format="txt")

    assert start_editing(client, org, document).status_code == 200


def test_editing_by_uses_the_database_clock_like_the_lease_does(org, boss, second, monkeypatch):
    # 임대는 DB 시계(clock_timestamp())로 판정한다. 앱 시계가 앞서가도 DB 기준으로 살아 있는 임대는 editing_by에 보여야 한다.
    from datetime import timedelta
    from types import SimpleNamespace

    client, user = boss
    other_client, other = second
    document, _, _ = make_text_document(org, user)
    start_editing(other_client, org, document)
    far = timezone.now() + timedelta(days=1)
    monkeypatch.setattr("library.documents.serializers.timezone", SimpleNamespace(now=lambda: far), raising=False)

    detail = body(client.get(api_url(org, f"documents/{document.id}/")))

    assert detail["editing_by"] is not None
