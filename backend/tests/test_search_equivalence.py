"""집합 SQL과 쌍별 설명 함수의 동치(E2, KH-F09 "의도적으로 따로 구현"). 모든 사용자 x 문서 x 상태 조합에서 같은 허용·거절을 낸다.

`explain_access`는 행을 하나씩 읽어 사유를 계산하고(search/explain.py), `allowed_documents`·`allowed_chunks`·`visible_folders`는 집합 SQL 한 곳(search/acl.py)이다.
"""

import itertools

import pytest
from django.utils import timezone

from library.folders.models import Folder
from organizations.models import DepartmentMembership, Role
from search.api import allowed_chunks, allowed_documents, explain_access, visible_folders
from search.scope import AccessScope
from tests.factories import make_department, make_folder, make_membership, make_org, make_user
from tests.search_helpers import make_state_document

pytestmark = pytest.mark.django_db

STATES = ["DRAFT", "UPLOAD_PENDING", "READY", "READY_NO_ACTIVE", "DELETED"]


@pytest.fixture
def world():
    org = make_org("가상조직")
    other_org = make_org("다른 조직")
    purchasing, sales = make_department(org, "구매팀"), make_department(org, "영업팀")
    root = Folder.objects.get(org=org, parent__isnull=True)
    top_a = make_folder(org, name="구매 규정")
    child_a = make_folder(org, parent=top_a, name="출장")
    top_b = make_folder(org, name="영업 자료")
    empty = make_folder(org, name="빈 폴더")
    gone = make_folder(org, name="지운 폴더")
    Folder.objects.filter(pk=gone.pk).update(deleted_at=timezone.now())
    gone.refresh_from_db()
    folders = [root, top_a, child_a, top_b, empty, gone]

    users = {}

    def add(name, role=Role.MEMBER, departments=(), revoked=False, org_for=org):
        user = make_user(name)
        make_membership(org_for, user, role, revoked=revoked)
        for department in departments:
            DepartmentMembership.objects.create(org=org_for, department=department, user=user)
        users[name] = user

    add("admin", Role.ADMIN)
    add("admin-purchasing", Role.ADMIN, [purchasing])
    add("member-none")
    add("member-purchasing", departments=[purchasing])
    add("member-sales", departments=[sales])
    add("member-both", departments=[purchasing, sales])
    add("demo-purchasing", Role.DEMO, [purchasing])
    add("revoked-purchasing", departments=[purchasing], revoked=True)
    users["stranger"] = make_user("stranger")
    foreign = make_user("foreign-member")
    make_membership(other_org, foreign, Role.MEMBER)
    users["foreign-member"] = foreign

    visibilities = [("ORG", []), ("DEPARTMENTS", [purchasing]), ("DEPARTMENTS", [sales]), ("DEPARTMENTS", [purchasing, sales]), ("DEPARTMENTS", [])]
    documents = []
    placements = itertools.cycle([root, top_a, child_a, top_b, top_a, child_a])
    for state, (visibility, departments) in itertools.product(STATES, visibilities):
        folder = next(placements)
        document, chunk = make_state_document(org, state, folder, visibility=visibility, departments=departments)
        documents.append((document, chunk))
    foreign_document, foreign_chunk = make_state_document(other_org, "READY")
    documents.append((foreign_document, foreign_chunk))
    return {"org": org, "users": users, "documents": documents, "folders": folders}


def scope_for(world, user, folder=None):
    return AccessScope(org_id=world["org"].id, user_id=user.id, folder_id=folder.id if folder else None)


def test_explain_access_matches_the_set_queries_for_every_user_and_document(world):
    mismatches = []
    for name, user in world["users"].items():
        scope = scope_for(world, user)
        allowed_doc_ids = {document.id for document in allowed_documents(scope)}
        chunk_ids = [chunk.id for _, chunk in world["documents"] if chunk is not None]
        allowed_chunk_ids = {chunk.id for chunk in allowed_chunks(scope, chunk_ids)}
        for document, chunk in world["documents"]:
            explained = explain_access(scope, document.id).allowed
            if explained != (document.id in allowed_doc_ids):
                mismatches.append((name, document.title, "document", explained))
            if chunk is not None and explained != (chunk.id in allowed_chunk_ids):
                mismatches.append((name, document.title, "chunk", explained))

    assert mismatches == []
    assert len(world["users"]) * len(world["documents"]) >= 250


def test_the_matrix_actually_covers_allowed_and_denied_outcomes(world):
    outcomes = {
        explain_access(scope_for(world, user), document.id).allowed
        for user in world["users"].values()
        for document, _ in world["documents"]
    }

    assert outcomes == {True, False}


def test_the_folder_scope_condition_matches_between_the_set_query_and_explain_access(world):
    mismatches = []
    for folder in world["folders"]:
        for name, user in world["users"].items():
            scope = scope_for(world, user, folder)
            allowed_doc_ids = {document.id for document in allowed_documents(scope)}
            for document, _ in world["documents"]:
                explained = explain_access(scope, document.id).allowed
                if explained != (document.id in allowed_doc_ids):
                    mismatches.append((folder.name, name, document.title, explained))

    assert mismatches == []


def expected_visible_folder_ids(world, user):
    """설명 함수만으로 계산한 폴더 가시성: 관리자는 지우지 않은 모든 폴더, 그 밖은 열람할 수 있는 문서가 하위에 있는 폴더."""
    from organizations.models import Membership

    scope = scope_for(world, user)
    membership = Membership.objects.filter(org=world["org"], user=user, is_active=True).first()
    live = [folder for folder in world["folders"] if folder.deleted_at is None]
    if membership is not None and membership.role == Role.ADMIN:
        return {folder.id for folder in live}
    readable_paths = [
        document.folder.path for document, _ in world["documents"] if document.org_id == world["org"].id and explain_access(scope, document.id).allowed
    ]
    return {
        folder.id
        for folder in live
        if any(path == folder.path or path.startswith(folder.path + ".") for path in readable_paths)
    }


def test_visible_folders_matches_the_explain_based_expectation_for_every_user(world):
    for name, user in world["users"].items():
        actual = {folder.id for folder in visible_folders(scope_for(world, user))}

        assert actual == expected_visible_folder_ids(world, user), name


def test_visible_folders_shows_an_admin_every_live_folder_and_a_member_only_folders_with_readable_documents(world):
    admin = {folder.name for folder in visible_folders(scope_for(world, world["users"]["admin"]))}
    nobody = {folder.name for folder in visible_folders(scope_for(world, world["users"]["stranger"]))}
    member = {folder.name for folder in visible_folders(scope_for(world, world["users"]["member-none"]))}

    assert admin == {world["org"].name, "구매 규정", "출장", "영업 자료", "빈 폴더"}
    assert nobody == set()
    assert "빈 폴더" not in member and "지운 폴더" not in member
