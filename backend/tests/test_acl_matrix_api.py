"""역할 4종 x 문서 상태 x 열람 범위 행렬이 트리·목록·뷰어·청크에서 일치한다(KH01, T3·T10·T21). 부서 밖 ORG_ALL 관리자는 내용 동작 거절, 이름 바꾸기·지우기·새 버전 성공."""

import itertools

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile

from library.folders.models import Folder
from organizations.models import DepartmentMembership, Role
from tests.api_client import body, logged_in_client
from tests.document_api import api_url, send
from tests.factories import make_admin, make_department, make_folder, make_membership, make_org, make_user
from tests.search_helpers import make_state_document
from tests.viewer_helpers import make_stored_document, reader_client

pytestmark = pytest.mark.django_db

STATES = ["DRAFT", "UPLOAD_PENDING", "READY", "READY_NO_ACTIVE", "DELETED"]
SCOPES = ["ORG", "DEPT_IN", "DEPT_OUT"]
ROLES = ["ADMIN_ORG_ALL", "ADMIN_DEPARTMENT", "MEMBER", "DEMO"]


def readable_by(role, state, scope):
    """기대값: 열람할 수 있는 문서는 활성 READY이고 ORG이거나 사용자 부서(구매팀)가 열람 부서인 문서다. ORG_ALL 관리자는 부서가 없다."""
    if state != "READY":
        return False
    if scope == "ORG":
        return True
    return scope == "DEPT_IN" and role != "ADMIN_ORG_ALL"


@pytest.fixture
def world():
    org = make_org("가상조직")
    purchasing, sales = make_department(org, "구매팀"), make_department(org, "영업팀")
    visibility = {"ORG": ("ORG", []), "DEPT_IN": ("DEPARTMENTS", [purchasing]), "DEPT_OUT": ("DEPARTMENTS", [sales])}

    documents = {}
    for state, scope in itertools.product(STATES, SCOPES):
        folder = make_folder(org, name=f"{state}-{scope}")
        kind, departments = visibility[scope]
        if state == "READY":
            document, _, _, chunks = make_stored_document(org, folder, format="md", visibility=kind, departments=departments)
            chunk = chunks[0]
        else:
            document, chunk = make_state_document(org, state, folder, format="md", visibility=kind, departments=departments)
        documents[state, scope] = (document, chunk, folder)

    clients = {}
    boss = make_admin(org, username="admin-all")
    clients["ADMIN_ORG_ALL"] = logged_in_client("admin-all")
    dept_admin = make_admin(org, purchasing, username="admin-purchasing")
    DepartmentMembership.objects.create(org=org, department=purchasing, user=dept_admin.user)
    clients["ADMIN_DEPARTMENT"] = logged_in_client("admin-purchasing")
    clients["MEMBER"], _ = reader_client(org, "member", Role.MEMBER, [purchasing])
    clients["DEMO"], _ = reader_client(org, "demo", Role.DEMO, [purchasing])
    return {"org": org, "documents": documents, "clients": clients, "boss": boss}


def status(client, org, path):
    return client.get(api_url(org, path)).status_code


def test_viewer_and_chunk_paths_agree_with_the_acl_matrix_for_every_role_state_and_scope(world):
    org, mismatches = world["org"], []
    for role, client in world["clients"].items():
        for (state, scope), (document, chunk, _) in world["documents"].items():
            expected = 200 if readable_by(role, state, scope) else 404
            paths = {"view": f"documents/{document.id}/view/", "content": f"documents/{document.id}/view/content/"}
            if chunk is not None:
                paths["chunk"] = f"chunks/{chunk.id}/"
            if state == "READY":
                paths["file"] = f"documents/{document.id}/versions/{document.active_version_id}/file/"
            for surface, path in paths.items():
                got = status(client, org, path)
                if got != expected:
                    mismatches.append((role, state, scope, surface, got, expected))

    assert mismatches == []


def test_the_member_tree_and_list_agree_with_the_acl_matrix(world):
    org, mismatches = world["org"], []
    for role in ("MEMBER", "DEMO"):
        client = world["clients"][role]
        listed = {item["id"] for item in body(client.get(api_url(org, "documents/?page_size=100")))["results"]}
        for (state, scope), (document, _, folder) in world["documents"].items():
            expected = readable_by(role, state, scope)
            if (str(document.id) in listed) != expected:
                mismatches.append((role, "list", state, scope))
            in_tree = str(folder.id) in _tree_ids(client, org)
            if in_tree != expected:
                mismatches.append((role, "tree", state, scope))

    assert mismatches == []


def _tree_ids(client, org):
    root = Folder.objects.get(org=org, parent__isnull=True)
    results = body(client.get(api_url(org, f"folders/?parent_id={root.id}&page_size=100")))["results"]
    return {folder["id"] for folder in results}


def test_admins_see_every_folder_and_the_list_is_their_managed_names_plus_readable_ready_documents(world):
    org, mismatches = world["org"], []
    tree_names = {folder.name for _, _, folder in world["documents"].values()}
    for role in ("ADMIN_ORG_ALL", "ADMIN_DEPARTMENT"):
        client = world["clients"][role]
        root = Folder.objects.get(org=org, parent__isnull=True)
        folders = {item["name"] for item in body(client.get(api_url(org, f"folders/?parent_id={root.id}&page_size=100")))["results"]}
        listed = {item["id"] for item in body(client.get(api_url(org, "documents/?page_size=100")))["results"]}
        if folders != tree_names:
            mismatches.append((role, "tree"))
        for (state, scope), (document, _, _) in world["documents"].items():
            if role == "ADMIN_ORG_ALL":
                managed = state != "DELETED"
            else:
                managed = scope == "DEPT_IN" and state in ("READY", "READY_NO_ACTIVE")
            expected = managed or readable_by(role, state, scope)
            if (str(document.id) in listed) != expected:
                mismatches.append((role, "list", state, scope))

    assert mismatches == []


def test_an_org_all_admin_outside_the_department_is_refused_content_but_may_rename_delete_and_replace(world):
    org = world["org"]
    boss = world["clients"]["ADMIN_ORG_ALL"]
    document, chunk, _ = world["documents"]["READY", "DEPT_IN"]
    # 내용을 읽는 동작은 거절한다(부서 밖).
    for path in (
        f"documents/{document.id}/view/",
        f"documents/{document.id}/view/content/",
        f"documents/{document.id}/versions/{document.active_version_id}/file/",
        f"chunks/{chunk.id}/",
    ):
        assert status(boss, org, path) == 404, path
    # 내용을 읽지 않는 동작은 관리 범위만 보므로 성공한다.
    renamed = send(boss, "patch", api_url(org, f"documents/{document.id}/"), {"title": "바뀐 이름.md"})
    replaced = send(
        boss, "post", api_url(org, f"documents/{document.id}/versions/"), {"file": SimpleUploadedFile("새.md", "# 새 버전\n\n본문".encode())}, multipart=True
    )
    removed = send(boss, "delete", api_url(org, f"documents/{document.id}/"))

    assert (renamed.status_code, replaced.status_code, removed.status_code) == (200, 202, 200)
    assert body(renamed)["title"] == "바뀐 이름.md"
    assert status(boss, org, f"documents/{document.id}/view/") == 404


def test_revocation_gives_zero_exposure_on_the_first_request_after_it_on_every_read_path(world):
    org = world["org"]
    document, chunk, folder = world["documents"]["READY", "DEPT_IN"]
    client = world["clients"]["MEMBER"]
    paths = [
        f"documents/{document.id}/view/",
        f"documents/{document.id}/view/content/",
        f"documents/{document.id}/versions/{document.active_version_id}/file/",
        f"chunks/{chunk.id}/",
    ]
    assert [status(client, org, path) for path in paths] == [200, 200, 200, 200]
    assert str(document.id) in {item["id"] for item in body(client.get(api_url(org, "documents/?page_size=100")))["results"]}

    DepartmentMembership.objects.filter(org=org, user__username="member").delete()

    assert [status(client, org, path) for path in paths] == [404, 404, 404, 404]
    assert str(document.id) not in {item["id"] for item in body(client.get(api_url(org, "documents/?page_size=100")))["results"]}
    assert str(folder.id) not in _tree_ids(client, org)
