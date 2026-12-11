"""저장 전 문서 버리기, 삭제 때 편집 상태 지우기, 저장 전 문서의 이름 노출, 이름 바꾸기의 확장자 변경 규칙
(API 명세서 3절, 시스템 아키텍처 5.5, ERD 4절, 확장 D26·D51·D63).
"""

import uuid

import pytest
from django.utils import timezone

from library.documents.models import Document, DocumentDepartment
from library.editing.models import DraftKind, EditLease, EditorDraft
from organizations.models import DepartmentMembership, Role
from tests.api_client import body, logged_in_client
from tests.document_api import admin_client, api_url, send
from tests.document_helpers import make_document
from tests.editing_helpers import discard, doc_path, make_new_document, make_text_document, start_editing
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


def seed_editing_rows(document, user):
    """문서에 임대, 일반 임시 저장, 충돌 사본을 직접 만든다."""
    from datetime import timedelta

    EditLease.objects.create(org=document.org, document=document, user=user, token=uuid.uuid4(), expires_at=timezone.now() + timedelta(minutes=5))
    for kind in (DraftKind.DRAFT, DraftKind.CONFLICT_COPY):
        EditorDraft.objects.create(org=document.org, document=document, user=user, kind=kind, content="내용", schema_version=1)


# --- 저장 전 문서 버리기 ---


def test_the_creator_discards_an_unsaved_document_and_everything_under_it(org, boss):
    client, user = boss
    hr = make_department(org, "가상 인사팀")
    document = make_new_document(org, user, visibility="DEPARTMENTS", departments=[hr])
    seed_editing_rows(document, user)

    response = discard(client, org, document)

    assert response.status_code == 200
    data = body(response)
    assert data["id"] == str(document.id) and data["discarded_at"]
    assert not Document.objects.filter(pk=document.pk).exists()
    assert not EditLease.objects.exists() and not EditorDraft.objects.exists() and not DocumentDepartment.objects.exists()


def test_an_org_all_admin_discards_someone_elses_unsaved_document_including_its_copies(org, boss, second):
    client, _ = boss
    _, other = second
    document = make_new_document(org, other)
    seed_editing_rows(document, other)

    response = discard(client, org, document)

    assert response.status_code == 200
    assert not Document.objects.filter(pk=document.pk).exists()
    assert not EditLease.objects.exists() and not EditorDraft.objects.exists()


def test_the_discard_response_never_carries_the_content_or_the_creator(org, boss, second):
    client, _ = boss
    _, other = second
    document = make_new_document(org, other, title="가상 비밀 제목.md")
    EditorDraft.objects.create(org=org, document=document, user=other, content="가상 비밀 본문", schema_version=1)

    response = discard(client, org, document)

    assert "가상 비밀 본문" not in response.content.decode() and other.username not in response.content.decode()


def test_a_department_admin_who_did_not_create_it_gets_a_404_and_the_document_stays(org):
    sales = make_department(org, "가상 영업팀")
    first_client, first = admin_client(org, "sales_a", sales)
    other_client, other = admin_client(org, "sales_b", sales)
    document = make_new_document(org, first.user, visibility="DEPARTMENTS", departments=[sales])

    response = discard(other_client, org, document)

    assert response.status_code == 404 and body(response)["code"] == "NOT_FOUND"
    assert Document.objects.filter(pk=document.pk).exists()
    assert discard(first_client, org, document).status_code == 200


def test_only_unsaved_documents_can_be_discarded(org, boss):
    client, user = boss
    ready, _, _ = make_text_document(org, user)
    pending = make_document(org, user=user, format="md", lifecycle="UPLOAD_PENDING")

    for document in (ready, pending):
        response = discard(client, org, document)
        assert response.status_code == 409 and body(response)["code"] == "DOCUMENT_STATE_CONFLICT"
        assert Document.objects.filter(pk=document.pk).exists()


def test_discard_is_idempotent_for_the_same_key_and_a_new_key_is_a_404(org, boss):
    client, user = boss
    document = make_new_document(org, user)
    key = uuid.uuid4()

    first = discard(client, org, document, key=key)
    again = discard(client, org, document, key=key)
    fresh = discard(client, org, document)

    assert (first.status_code, again.status_code, fresh.status_code) == (200, 200, 404)
    assert body(first) == body(again)


def test_discard_needs_a_key_and_an_admin(org, boss):
    client, user = boss
    document = make_new_document(org, user)
    reader = make_user("reader")
    make_membership(org, reader, Role.MEMBER)

    assert discard(client, org, document, key=None).status_code == 400
    assert discard(logged_in_client("reader"), org, document).status_code == 403
    assert Document.objects.filter(pk=document.pk).exists()


def test_a_discarded_folder_can_be_deleted_afterwards(org, boss):
    client, user = boss
    folder = make_folder(org, name="가상 빈 폴더")
    document = make_new_document(org, user)
    Document.objects.filter(pk=document.pk).update(folder=folder)

    assert send(client, "delete", api_url(org, f"folders/{folder.id}/"), None).status_code == 409
    discard(client, org, document)
    assert send(client, "delete", api_url(org, f"folders/{folder.id}/"), None).status_code == 200


# --- 남의 저장 전 문서의 이름 노출 0회(확장 D63) ---


def test_someone_elses_unsaved_document_name_never_reaches_a_department_admin(org):
    sales = make_department(org, "가상 영업팀")
    creator_client, creator = admin_client(org, "sales_a", sales)
    other_client, other = admin_client(org, "sales_b", sales)
    DepartmentMembership.objects.create(org=org, user=other.user, department=sales)
    title = "가상 구조조정 대상 목록.md"
    document = make_new_document(org, creator.user, title=title, visibility="DEPARTMENTS", departments=[sales])
    responses = [
        other_client.get(api_url(org, "documents/")),
        other_client.get(api_url(org, f"documents/?folder_id={document.folder_id}")),
        other_client.get(api_url(org, f"documents/{document.id}/")),
        other_client.get(doc_path(org, document, "draft/")),
        other_client.get(doc_path(org, document, "conflict-copy/")),
        start_editing(other_client, org, document),
        discard(other_client, org, document),
        send(other_client, "patch", api_url(org, f"documents/{document.id}/"), {"title": "새 이름.md"}),
        send(other_client, "delete", api_url(org, f"documents/{document.id}/"), None),
    ]

    for response in responses:
        assert title not in response.content.decode()
    listing = body(responses[0])
    assert listing["count"] == 0
    assert [r.status_code for r in responses[2:]] == [404] * 7
    assert Document.objects.get(pk=document.pk).title == title

    # 만든 사람은 자기 문서를 본다.
    assert body(creator_client.get(api_url(org, f"documents/{document.id}/")))["title"] == title


def test_an_org_all_admin_sees_the_creator_and_the_last_saved_time_of_someone_elses_unsaved_document(org, boss, second):
    from datetime import timedelta

    from config.timeformat import iso

    client, _ = boss
    _, other = second
    other.first_name = "박가상"
    other.save()
    document = make_new_document(org, other, title="가상 작성 중.md")
    saved_at = timezone.now() - timedelta(hours=3)
    EditorDraft.objects.create(org=org, document=document, user=other, content="가상 본문", schema_version=1, updated_at=saved_at)
    ready, _, _ = make_text_document(org, other)

    listing = {item["id"]: item for item in body(client.get(api_url(org, "documents/")))["results"]}

    item = listing[str(document.id)]
    assert item["created_by"] == {"display_name": "박가상"} and item["last_saved_at"] == iso(saved_at)
    assert "가상 본문" not in str(item)
    assert "created_by" not in listing[str(ready.id)] and "last_saved_at" not in listing[str(ready.id)]
    detail = body(client.get(api_url(org, f"documents/{document.id}/")))
    assert detail["created_by"] == {"display_name": "박가상"}


def test_an_unsaved_document_without_any_draft_reports_its_creation_time_as_the_last_saved_time(org, boss):
    from config.timeformat import iso

    client, user = boss
    document = make_new_document(org, user)

    item = body(client.get(api_url(org, f"documents/{document.id}/")))

    assert item["last_saved_at"] == iso(Document.objects.get(pk=document.pk).created_at)


# --- 삭제할 때 임대와 임시 저장(충돌 사본 포함)을 같은 트랜잭션에서 지운다 ---


def test_deleting_a_document_removes_its_lease_drafts_and_conflict_copies(org, boss, second):
    client, user = boss
    _, other = second
    document, _, _ = make_text_document(org, user)
    seed_editing_rows(document, user)
    EditorDraft.objects.create(org=org, document=document, user=other, content="남의 내용", schema_version=1)
    EditorDraft.objects.create(org=org, document=document, user=other, kind=DraftKind.CONFLICT_COPY, content="남의 사본", schema_version=1)

    response = send(client, "delete", api_url(org, f"documents/{document.id}/"), None)

    assert response.status_code == 200
    assert Document.objects.get(pk=document.pk).deleted_at is not None
    assert not EditLease.objects.filter(document=document).exists()
    assert not EditorDraft.objects.filter(document=document).exists()


def test_a_deleted_documents_copy_cannot_be_read_back(org, boss):
    client, user = boss
    document, _, _ = make_text_document(org, user)
    seed_editing_rows(document, user)
    assert client.get(doc_path(org, document, "conflict-copy/")).status_code == 200

    send(client, "delete", api_url(org, f"documents/{document.id}/"), None)

    assert client.get(doc_path(org, document, "conflict-copy/")).status_code == 404


# --- 이름 바꾸기의 확장자 변경 규칙(DR38) ---


def rename(client, org, document, title):
    return send(client, "patch", api_url(org, f"documents/{document.id}/"), {"title": title})


def test_the_extension_can_change_while_the_unsaved_document_has_no_content(org, boss):
    client, user = boss
    document = make_new_document(org, user, title="가상 메모.md", format="md")

    plain = rename(client, org, document, "가상 메모.txt")
    EditorDraft.objects.create(org=org, document=document, user=user, content="", schema_version=1)
    empty_draft = rename(client, org, document, "가상 메모.md")

    assert plain.status_code == 200 and body(plain)["format"] == "txt"
    assert empty_draft.status_code == 200 and body(empty_draft)["format"] == "md"


def test_the_extension_cannot_change_once_a_draft_has_content(org, boss, second):
    client, user = boss
    _, other = second
    document = make_new_document(org, user, title="가상 메모.md", format="md")
    EditorDraft.objects.create(org=org, document=document, user=user, content="쓰기 시작한 내용", schema_version=1)

    response = rename(client, org, document, "가상 메모.txt")

    assert response.status_code == 409 and body(response)["code"] == "DOCUMENT_STATE_CONFLICT"
    assert Document.objects.get(pk=document.pk).format == "md" and Document.objects.get(pk=document.pk).title == "가상 메모.md"
    # 같은 확장자로의 이름 바꾸기는 언제나 된다.
    assert rename(client, org, document, "가상 새 이름.md").status_code == 200


def test_a_conflict_copy_with_content_also_blocks_the_extension_change(org, boss):
    client, user = boss
    document = make_new_document(org, user, title="가상 메모.md", format="md")
    EditorDraft.objects.create(org=org, document=document, user=user, kind=DraftKind.CONFLICT_COPY, content="사본", schema_version=1)

    assert rename(client, org, document, "가상 메모.txt").status_code == 409


def test_the_extension_cannot_change_once_a_version_exists(org, boss):
    client, user = boss
    document, _, _ = make_text_document(org, user, title="가상 규칙.md")

    response = rename(client, org, document, "가상 규칙.txt")

    assert response.status_code == 409 and body(response)["code"] == "DOCUMENT_STATE_CONFLICT"


def test_an_unsaved_document_cannot_be_renamed_into_a_format_the_editor_cannot_open(org, boss):
    # plan.md(DRAFT)를 plan.pdf로 바꾸면 그 뒤 편집 시작·자동 저장·저장이 모두 409라 문서가 갇힌다.
    client, user = boss
    document = make_new_document(org, user, title="가상 계획.md", format="md")

    response = rename(client, org, document, "가상 계획.pdf")

    assert response.status_code == 400 and body(response)["code"] == "INVALID_INPUT"
    assert body(response)["errors"][0]["field"] == "/title"
    document.refresh_from_db()
    assert (document.title, document.format) == ("가상 계획.md", "md")
    assert rename(client, org, document, "가상 계획.txt").status_code == 200


def test_a_format_that_is_not_enabled_is_also_refused_for_an_unsaved_document(org, boss, settings):
    client, user = boss
    document = make_new_document(org, user, title="가상 계획.md", format="md")
    settings.ENABLED_FORMATS = ["pdf", "md"]

    response = rename(client, org, document, "가상 계획.txt")

    assert response.status_code == 400 and body(response)["errors"][0]["field"] == "/title"
