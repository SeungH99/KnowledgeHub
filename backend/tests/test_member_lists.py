"""MEMBER·DEMO의 GET folders/ 와 GET documents/, ADMIN 목록의 열람 가능 READY 합집합(이슈 3·5의 잠정 제한 해제, 시스템 아키텍처 3.2·3.3).

가시성은 `search.visible_folders`·`search.allowed_documents` 한 곳이다.
"""

import pytest

from library.documents.models import Document
from library.folders.models import Folder
from organizations.models import DepartmentMembership, Role
from tests.api_client import body, logged_in_client
from tests.document_api import admin_client, api_url
from tests.document_helpers import make_document, make_job, make_version
from tests.factories import make_admin, make_department, make_folder, make_membership, make_org, make_user
from tests.search_helpers import make_indexed_document, make_state_document
from tests.viewer_helpers import neutral, reader_client

pytestmark = pytest.mark.django_db


@pytest.fixture
def org():
    return make_org("가상조직")


@pytest.fixture
def root(org):
    return Folder.objects.get(org=org, parent__isnull=True)


def folders(client, org, query=""):
    return client.get(api_url(org, f"folders/{query}"))


def documents(client, org, query=""):
    return client.get(api_url(org, f"documents/{query}"))


def names(response):
    return [item["name"] for item in body(response)["results"]]


def titles(response):
    return [item["title"] for item in body(response)["results"]]


@pytest.mark.parametrize("role", [Role.MEMBER, Role.DEMO])
def test_a_reader_sees_only_folders_with_readable_documents_and_the_minimal_fields(org, root, role):
    purchasing, sales = make_department(org, "구매팀"), make_department(org, "영업팀")
    open_folder = make_folder(org, name="공개 규정")
    sales_only = make_folder(org, name="영업 전용")
    draft_only = make_folder(org, name="저장 전만")
    empty = make_folder(org, name="빈 폴더")
    make_indexed_document(org, open_folder)
    make_indexed_document(org, sales_only, visibility="DEPARTMENTS", departments=[sales])
    make_state_document(org, "DRAFT", draft_only)
    client, _ = reader_client(org, f"reader-{role}", role, [purchasing])

    root_level = folders(client, org)
    children = folders(client, org, f"?parent_id={root.id}")

    assert [item["name"] for item in body(root_level)["results"]] == [org.name]
    assert names(children) == ["공개 규정"]
    assert set(body(children)["results"][0]) == {"id", "parent_id", "name", "has_children"}
    assert body(children)["count"] == 1
    assert empty.name not in names(children) and sales_only.name not in names(children) and draft_only.name not in names(children)


def test_has_children_counts_only_children_the_reader_can_see(org, root):
    sales = make_department(org, "영업팀")
    parent = make_folder(org, name="상위")
    hidden_child = make_folder(org, parent=parent, name="숨은 하위")
    make_indexed_document(org, hidden_child, visibility="DEPARTMENTS", departments=[sales])
    make_indexed_document(org, parent)
    client, _ = reader_client(org, "reader")
    admin, _ = admin_client(org, "boss")

    reader_item = next(item for item in body(folders(client, org, f"?parent_id={root.id}"))["results"] if item["name"] == "상위")
    admin_item = next(item for item in body(folders(admin, org, f"?parent_id={root.id}"))["results"] if item["name"] == "상위")

    assert reader_item["has_children"] is False
    assert admin_item["has_children"] is True


def test_a_hidden_nonexistent_or_foreign_parent_id_gives_the_same_empty_page(org):
    sales = make_department(org, "영업팀")
    hidden = make_folder(org, name="영업 전용")
    make_indexed_document(org, hidden, visibility="DEPARTMENTS", departments=[sales])
    foreign = make_folder(make_org("다른 조직"))
    client, _ = reader_client(org, "reader")

    responses = [
        folders(client, org, f"?parent_id={hidden.id}"),
        folders(client, org, "?parent_id=00000000-0000-4000-8000-000000000000"),
        folders(client, org, f"?parent_id={foreign.id}"),
    ]

    assert {response.status_code for response in responses} == {200}
    assert len({neutral(response) for response in responses}) == 1
    assert body(responses[0])["count"] == 0


def test_admins_still_see_every_folder_with_scope_and_creator_fields(org, root):
    make_folder(org, name="아무도 못 보는 빈 폴더")
    admin, _ = admin_client(org, "boss")

    response = folders(admin, org, f"?parent_id={root.id}")

    assert names(response) == ["아무도 못 보는 빈 폴더"]
    assert {"default_scope", "created_by_user_id"} <= set(body(response)["results"][0])


def test_a_reader_without_any_readable_document_sees_an_empty_tree(org):
    make_folder(org, name="빈 폴더")
    client, _ = reader_client(org, "reader")

    assert body(folders(client, org))["count"] == 0


@pytest.mark.parametrize("role", [Role.MEMBER, Role.DEMO])
def test_a_reader_lists_only_readable_ready_documents_with_the_minimal_fields(org, role):
    purchasing, sales = make_department(org, "구매팀"), make_department(org, "영업팀")
    visible, _, _, _ = make_indexed_document(org, title="공개.pdf")
    own_department, _, _, _ = make_indexed_document(org, title="구매팀용.pdf", visibility="DEPARTMENTS", departments=[purchasing])
    make_indexed_document(org, title="영업팀용.pdf", visibility="DEPARTMENTS", departments=[sales])
    for state in ("DRAFT", "UPLOAD_PENDING", "READY_NO_ACTIVE", "DELETED"):
        make_state_document(org, state, title=f"{state}.pdf")
    make_indexed_document(make_org("다른 조직"), title="남의 문서.pdf")
    client, _ = reader_client(org, f"reader-{role}", role, [purchasing])

    response = documents(client, org)

    assert sorted(titles(response)) == ["공개.pdf", "구매팀용.pdf"]
    assert body(response)["count"] == 2
    assert set(body(response)["results"][0]) == {"id", "title", "format", "folder_id", "updated_at"}
    assert {item["id"] for item in body(response)["results"]} == {str(visible.id), str(own_department.id)}


def test_a_reader_list_follows_the_folder_filter_and_hides_unreadable_folders_like_missing_ones(org):
    sales = make_department(org, "영업팀")
    open_folder, hidden_folder = make_folder(org, name="공개"), make_folder(org, name="영업 전용")
    make_indexed_document(org, open_folder, title="공개.pdf")
    make_indexed_document(org, hidden_folder, visibility="DEPARTMENTS", departments=[sales], title="영업.pdf")
    client, _ = reader_client(org, "reader")

    inside = documents(client, org, f"?folder_id={open_folder.id}")
    hidden = documents(client, org, f"?folder_id={hidden_folder.id}")
    missing = documents(client, org, "?folder_id=00000000-0000-4000-8000-000000000000")

    assert titles(inside) == ["공개.pdf"]
    assert neutral(hidden) == neutral(missing)
    assert body(hidden)["count"] == 0


def test_a_reader_cannot_use_the_admin_only_job_status_filter(org):
    client, _ = reader_client(org, "reader")

    response = documents(client, org, "?job_status=FAILED")

    assert (response.status_code, body(response)["code"]) == (403, "ROLE_REQUIRED")


def test_the_reader_list_reflects_a_revocation_on_the_next_request(org):
    purchasing = make_department(org, "구매팀")
    make_indexed_document(org, title="구매팀용.pdf", visibility="DEPARTMENTS", departments=[purchasing])
    client, user = reader_client(org, "reader", departments=[purchasing])
    assert titles(documents(client, org)) == ["구매팀용.pdf"]

    DepartmentMembership.objects.filter(org=org, user=user).delete()

    assert body(documents(client, org))["count"] == 0
    assert body(folders(client, org))["count"] == 0


def test_a_department_admin_lists_managed_documents_plus_readable_ones_outside_management(org):
    purchasing, sales = make_department(org, "구매팀"), make_department(org, "영업팀")
    membership = make_admin(org, purchasing, username="dept-admin")
    DepartmentMembership.objects.create(org=org, department=purchasing, user=membership.user)
    client = logged_in_client("dept-admin")
    managed, _, _, _ = make_indexed_document(org, title="구매팀 관리.pdf", visibility="DEPARTMENTS", departments=[purchasing])
    org_wide, version, job, _ = make_indexed_document(org, title="전사 공개.pdf")
    failing = make_version(org_wide, version_no=2)
    failed_job = make_job(failing, kind="REPLACE", status="FAILED", failure_code="PDF_PAGE_LIMIT")
    Document.objects.filter(pk=org_wide.pk).update(target_index_job_id=failed_job.id)
    make_indexed_document(org, title="영업팀 문서.pdf", visibility="DEPARTMENTS", departments=[sales])
    own_draft = make_document(org, lifecycle="DRAFT", user=membership.user, title="내 저장 전.md", format="md", visibility="DEPARTMENTS", departments=[purchasing])
    make_document(org, lifecycle="DRAFT", title="남의 저장 전.md", format="md", visibility="DEPARTMENTS", departments=[purchasing])

    response = documents(client, org)

    assert sorted(titles(response)) == ["구매팀 관리.pdf", "내 저장 전.md", "전사 공개.pdf"]
    by_title = {item["title"]: item for item in body(response)["results"]}
    assert by_title["구매팀 관리.pdf"]["target_job"]["status"] == "READY"
    # 관리 범위 밖이지만 열람할 수 있는 문서는 작업 상태 같은 관리 정보를 싣지 않는다.
    assert "target_job" not in by_title["전사 공개.pdf"]
    assert by_title["내 저장 전.md"]["lifecycle"] == "DRAFT"


def test_an_admin_job_status_filter_only_matches_managed_documents(org):
    purchasing = make_department(org, "구매팀")
    membership = make_admin(org, purchasing, username="dept-admin")
    DepartmentMembership.objects.create(org=org, department=purchasing, user=membership.user)
    client = logged_in_client("dept-admin")
    make_indexed_document(org, title="관리 안 하는 전사 공개.pdf")
    managed, _, _, _ = make_indexed_document(org, title="구매팀 관리.pdf", visibility="DEPARTMENTS", departments=[purchasing])

    response = documents(client, org, "?job_status=READY")

    assert titles(response) == ["구매팀 관리.pdf"]


def test_an_org_all_admin_outside_a_department_still_lists_every_document_by_name(org):
    purchasing = make_department(org, "구매팀")
    make_indexed_document(org, title="구매팀용.pdf", visibility="DEPARTMENTS", departments=[purchasing])
    client, _ = admin_client(org, "boss")

    assert titles(documents(client, org)) == ["구매팀용.pdf"]


READ_ONLY_KEYS = {"id", "title", "format", "folder_id", "updated_at", "can_manage"}


def test_a_read_only_document_in_an_admin_list_carries_only_the_reader_fields_and_never_other_departments(org):
    purchasing, sales = make_department(org, "구매팀"), make_department(org, "영업팀")
    membership = make_admin(org, purchasing, username="dept-admin")
    DepartmentMembership.objects.create(org=org, department=purchasing, user=membership.user)
    client = logged_in_client("dept-admin")
    shared, _, _, _ = make_indexed_document(org, title="구매영업 공용.pdf", visibility="DEPARTMENTS", departments=[purchasing, sales])
    managed, _, _, _ = make_indexed_document(org, title="구매팀만.pdf", visibility="DEPARTMENTS", departments=[purchasing])

    response = documents(client, org)

    by_title = {item["title"]: item for item in body(response)["results"]}
    assert set(by_title["구매영업 공용.pdf"]) == READ_ONLY_KEYS
    assert by_title["구매영업 공용.pdf"]["can_manage"] is False
    assert by_title["구매팀만.pdf"]["can_manage"] is True
    assert {"visibility", "lifecycle", "active_version", "target_job"} <= set(by_title["구매팀만.pdf"])
    assert "영업팀" not in response.content.decode().replace("구매영업 공용.pdf", "")
    assert str(sales.id) not in response.content.decode()


def test_can_manage_agrees_with_whether_the_detail_endpoint_opens(org):
    purchasing = make_department(org, "구매팀")
    membership = make_admin(org, purchasing, username="dept-admin")
    DepartmentMembership.objects.create(org=org, department=purchasing, user=membership.user)
    client = logged_in_client("dept-admin")
    make_indexed_document(org, title="전사 공개.pdf")
    make_indexed_document(org, title="구매팀만.pdf", visibility="DEPARTMENTS", departments=[purchasing])

    for item in body(documents(client, org))["results"]:
        opened = client.get(api_url(org, f"documents/{item['id']}/")).status_code == 200
        assert opened == item["can_manage"], item["title"]
