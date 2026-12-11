"""POST folders/{id}/documents/ (새 문서 만들기, API 명세서 3절, 확장 D59·D60·D63). 이름 확정 때 한 번 부르고 같은 키 두 번에 문서는 하나다."""

import uuid

import pytest

from library.documents.models import Document, DocumentDepartment, DocumentVersion
from library.folders.models import Folder
from tests.api_client import body, logged_in_client
from tests.document_api import admin_client, api_url, send
from tests.factories import make_department, make_folder, make_membership, make_org, make_user

pytestmark = pytest.mark.django_db


@pytest.fixture
def org():
    return make_org("가상조직")


@pytest.fixture
def boss(org):
    client, membership = admin_client(org, "boss")
    return client, membership.user


def create(client, org, folder, data, **kwargs):
    return send(client, "post", api_url(org, f"folders/{folder.id}/documents/"), data, **kwargs)


def test_creating_a_markdown_document_makes_a_draft_without_versions(org, boss):
    client, user = boss
    folder = make_folder(org, name="가상 구매 규정")

    response = create(client, org, folder, {"title": "가상 업무 규칙.md", "format": "md"})

    assert response.status_code == 201
    data = body(response)
    assert data["title"] == "가상 업무 규칙.md" and data["format"] == "md"
    assert data["lifecycle"] == "DRAFT"
    assert data["active_version"] is None and data["target_job"] is None
    assert data["folder"] == {"id": str(folder.id), "name": "가상 구매 규정"}
    document = Document.objects.get(pk=data["id"])
    assert (document.created_by_user_id, document.folder_id, document.lifecycle) == (user.id, folder.id, "DRAFT")
    assert not DocumentVersion.objects.filter(document=document).exists()


def test_the_title_is_trimmed_and_the_extension_is_matched_case_insensitively(org, boss):
    client, _ = boss
    folder = make_folder(org)

    response = create(client, org, folder, {"title": "  가상 메모.TXT  ", "format": "txt"})

    assert response.status_code == 201
    assert body(response)["title"] == "가상 메모.TXT"


def test_the_same_key_twice_makes_one_document_and_replays_the_response(org, boss):
    client, _ = boss
    folder = make_folder(org)
    key = uuid.uuid4()

    first = create(client, org, folder, {"title": "가상 하나.md", "format": "md"}, key=key)
    second = create(client, org, folder, {"title": "가상 하나.md", "format": "md"}, key=key)

    assert (first.status_code, second.status_code) == (201, 201)
    assert body(first) == body(second)
    assert Document.objects.filter(folder=folder).count() == 1


def test_the_same_key_with_a_different_title_is_an_idempotency_conflict(org, boss):
    client, _ = boss
    folder = make_folder(org)
    key = uuid.uuid4()
    create(client, org, folder, {"title": "가상 하나.md", "format": "md"}, key=key)

    response = create(client, org, folder, {"title": "가상 둘.md", "format": "md"}, key=key)

    assert response.status_code == 409 and body(response)["code"] == "IDEMPOTENCY_KEY_CONFLICT"
    assert Document.objects.filter(folder=folder).count() == 1


def test_two_new_keys_make_two_documents_even_with_the_same_title(org, boss):
    client, _ = boss
    folder = make_folder(org)

    create(client, org, folder, {"title": "가상 같은 이름.md", "format": "md"})
    create(client, org, folder, {"title": "가상 같은 이름.md", "format": "md"})

    assert Document.objects.filter(folder=folder, title="가상 같은 이름.md").count() == 2


@pytest.mark.parametrize(
    "data",
    [
        {"title": "가상 문서.md", "format": "txt"},  # 확장자와 format이 다르다
        {"title": "가상 문서.xyz", "format": "md"},  # 모르는 확장자
        {"title": "가상 문서", "format": "md"},  # 확장자 없음
        {"title": "가상 문서.pdf", "format": "pdf"},  # 켜진 형식이지만 편집기로 만들 수 없다
        {"title": "가상 문서.docx", "format": "docx"},  # 이 배포에 켜지지 않은 형식
        {"title": "가상 문서.md", "format": "nope"},
        {"title": "가상/문서.md", "format": "md"},
        {"title": "   ", "format": "md"},
        {"title": "가상 문서.md"},
        {"format": "md"},
        {"title": "가상 문서.md", "format": "md", "folder_id": str(uuid.uuid4())},
    ],
)
def test_a_bad_title_or_format_is_a_400_and_makes_nothing(org, boss, data):
    client, _ = boss
    folder = make_folder(org)

    response = create(client, org, folder, data)

    assert response.status_code == 400 and body(response)["code"] == "INVALID_INPUT"
    assert Document.objects.filter(folder=folder).count() == 0


def test_the_temporary_scope_is_the_folder_default_scope(org, boss):
    client, _ = boss
    hr = make_department(org, "가상 인사팀")
    folder = make_folder(org, visibility="DEPARTMENTS")
    from library.folders.models import FolderDepartment

    FolderDepartment.objects.create(org=org, folder=folder, department=hr)

    response = create(client, org, folder, {"title": "가상 인사 메모.md", "format": "md"})

    assert response.status_code == 201
    document = Document.objects.get(pk=body(response)["id"])
    assert document.visibility == "DEPARTMENTS"
    assert set(DocumentDepartment.objects.filter(document=document).values_list("department_id", flat=True)) == {hr.id}
    assert body(response)["visibility"]["departments"] == [{"id": str(hr.id), "name": "가상 인사팀"}]


def test_a_department_admin_creating_in_an_org_folder_gets_their_own_department_scope(org):
    sales = make_department(org, "가상 영업팀")
    client, _ = admin_client(org, "sales_admin", sales)
    folder = make_folder(org, visibility="ORG")

    response = create(client, org, folder, {"title": "가상 영업 메모.md", "format": "md"})

    assert response.status_code == 201
    document = Document.objects.get(pk=body(response)["id"])
    assert document.visibility == "DEPARTMENTS"
    assert set(DocumentDepartment.objects.filter(document=document).values_list("department_id", flat=True)) == {sales.id}


def test_an_org_all_admin_creating_in_an_org_folder_keeps_org_scope(org, boss):
    client, _ = boss
    folder = make_folder(org, visibility="ORG")

    response = create(client, org, folder, {"title": "가상 공지.md", "format": "md"})

    assert Document.objects.get(pk=body(response)["id"]).visibility == "ORG"
    assert not DocumentDepartment.objects.filter(document_id=body(response)["id"]).exists()


def test_a_member_cannot_create_a_document(org):
    user = make_user("member1")
    make_membership(org, user)
    folder = make_folder(org)

    response = create(logged_in_client("member1"), org, folder, {"title": "가상.md", "format": "md"})

    assert response.status_code == 403 and body(response)["code"] == "ROLE_REQUIRED"


def test_an_admin_without_a_management_scope_cannot_create(org):
    from organizations.models import Role

    user = make_user("scopeless")
    make_membership(org, user, Role.ADMIN)
    folder = make_folder(org)

    response = create(logged_in_client("scopeless"), org, folder, {"title": "가상.md", "format": "md"})

    assert response.status_code == 403


def test_the_idempotency_key_is_required(org, boss):
    client, _ = boss
    folder = make_folder(org)

    response = create(client, org, folder, {"title": "가상.md", "format": "md"}, key=None)

    assert response.status_code == 400 and body(response)["code"] == "INVALID_INPUT"


@pytest.mark.parametrize("which", ["missing", "malformed", "other_org", "deleted"])
def test_an_unusable_folder_is_a_404(org, boss, which):
    from django.utils import timezone

    client, _ = boss
    other_org = make_org("다른 가상조직")
    target = {
        "missing": str(uuid.uuid4()),
        "malformed": "not-a-uuid",
        "other_org": str(Folder.objects.get(org=other_org, parent__isnull=True).id) if Folder.objects.filter(org=other_org).exists() else str(uuid.uuid4()),
        "deleted": None,
    }[which]
    if which == "deleted":
        folder = make_folder(org)
        Folder.objects.filter(pk=folder.pk).update(deleted_at=timezone.now())
        target = str(folder.id)

    response = send(client, "post", api_url(org, f"folders/{target}/documents/"), {"title": "가상.md", "format": "md"})

    assert response.status_code == 404 and body(response)["code"] == "NOT_FOUND"
