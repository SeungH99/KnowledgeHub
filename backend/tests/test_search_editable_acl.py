"""편집기의 열람 ACL(`search.editable_documents`). 조건 1·2·4는 `allowed_documents`와 같고 조건 3(활성 색인)만 느슨하다.

저장 전(DRAFT) 문서와 첫 버전이 아직 색인되지 않은 READY 문서도 편집기는 열어야 하기 때문이다. 나머지는 같은 SQL 한 곳이다(search/acl.py).
"""

import pytest
from django.utils import timezone

from library.documents.models import Document
from organizations.models import DepartmentMembership, Membership, Role
from search.api import allowed_documents, editable_documents
from search.scope import AccessScope
from tests.document_helpers import make_document
from tests.factories import make_department, make_membership, make_org, make_user
from tests.search_helpers import make_indexed_document, make_state_document

pytestmark = pytest.mark.django_db


@pytest.fixture
def org():
    return make_org("가상조직")


@pytest.fixture
def reader(org):
    user = make_user("reader")
    make_membership(org, user, Role.ADMIN)
    return user


def scope_of(org, user):
    return AccessScope(org_id=org.id, user_id=user.id)


def editable_ids(org, user, ids=None):
    return {document.id for document in editable_documents(scope_of(org, user), ids)}


def test_a_draft_document_is_editable_but_not_readable(org, reader):
    document, _ = make_state_document(org, "DRAFT")

    assert editable_ids(org, reader) == {document.id}
    assert not allowed_documents(scope_of(org, reader)).exists()


def test_a_ready_document_without_an_active_index_is_editable(org, reader):
    document, _ = make_state_document(org, "READY_NO_ACTIVE")

    assert editable_ids(org, reader) == {document.id}
    assert not allowed_documents(scope_of(org, reader)).exists()


def test_an_indexed_document_is_editable_like_it_is_readable(org, reader):
    document, _, _, _ = make_indexed_document(org)

    assert editable_ids(org, reader) == {document.id}


@pytest.mark.parametrize("state", ["UPLOAD_PENDING", "DELETED"])
def test_upload_pending_and_deleted_documents_are_never_editable(org, reader, state):
    make_state_document(org, state)

    assert editable_ids(org, reader) == set()


def test_condition_1_a_revoked_membership_allows_nothing(org, reader):
    make_state_document(org, "DRAFT")
    Membership.objects.filter(org=org, user=reader).update(revoked_at=timezone.now())

    assert editable_ids(org, reader) == set()


def test_condition_4_a_department_document_needs_membership_in_one_of_its_departments(org, reader):
    hr = make_department(org, "가상 인사팀")
    sales = make_department(org, "가상 영업팀")
    document = make_document(org, lifecycle="DRAFT", visibility="DEPARTMENTS", departments=[hr])

    assert editable_ids(org, reader) == set()
    DepartmentMembership.objects.create(org=org, user=reader, department=sales)
    assert editable_ids(org, reader) == set()
    DepartmentMembership.objects.create(org=org, user=reader, department=hr)
    assert editable_ids(org, reader) == {document.id}


def test_another_organizations_documents_are_never_editable(org, reader):
    other_org = make_org("다른 가상조직")
    make_document(other_org, lifecycle="DRAFT")

    assert editable_ids(org, reader) == set()


def test_ids_narrow_the_result(org, reader):
    first, _ = make_state_document(org, "DRAFT")
    make_state_document(org, "DRAFT")

    assert editable_ids(org, reader, ids=[first.id]) == {first.id}


def test_the_result_is_a_queryset_of_documents(org, reader):
    make_state_document(org, "DRAFT")

    assert isinstance(editable_documents(scope_of(org, reader)).first(), Document)


# --- 만든 사람의 자기 저장 전 문서는 조건 4(조직 공개 또는 부서 소속)를 면제한다 ---


def test_the_creator_of_an_unsaved_department_document_may_open_it_without_being_in_the_department(org, reader):
    hr = make_department(org, "가상 인사팀")
    mine = make_document(org, lifecycle="DRAFT", user=reader, visibility="DEPARTMENTS", departments=[hr])
    theirs = make_document(org, lifecycle="DRAFT", visibility="DEPARTMENTS", departments=[hr])

    assert editable_ids(org, reader) == {mine.id}
    assert theirs.id not in editable_ids(org, reader)


def test_the_exemption_ends_when_the_document_is_saved(org, reader):
    hr = make_department(org, "가상 인사팀")
    document = make_document(org, lifecycle="DRAFT", user=reader, visibility="DEPARTMENTS", departments=[hr])
    assert editable_ids(org, reader) == {document.id}

    Document.objects.filter(pk=document.pk).update(lifecycle="READY")

    assert editable_ids(org, reader) == set()


def test_the_exemption_keeps_the_other_conditions(org, reader):
    hr = make_department(org, "가상 인사팀")
    mine = make_document(org, lifecycle="DRAFT", user=reader, visibility="DEPARTMENTS", departments=[hr])
    other_org = make_org("다른 가상조직")
    foreign = make_document(other_org, lifecycle="DRAFT", visibility="DEPARTMENTS")
    deleted = make_document(org, lifecycle="DRAFT", user=reader, visibility="DEPARTMENTS", departments=[hr], deleted_at=timezone.now())

    assert editable_ids(org, reader) == {mine.id}
    assert foreign.id not in editable_ids(org, reader) and deleted.id not in editable_ids(org, reader)
    Membership.objects.filter(org=org, user=reader).update(revoked_at=timezone.now())
    assert editable_ids(org, reader) == set()


def test_the_read_acl_for_search_never_gets_the_exemption(org, reader):
    hr = make_department(org, "가상 인사팀")
    document, _, _, _ = make_indexed_document(org, user=reader, visibility="DEPARTMENTS", departments=[hr])
    make_document(org, lifecycle="DRAFT", user=reader, visibility="DEPARTMENTS", departments=[hr])

    assert not allowed_documents(scope_of(org, reader)).exists()
    assert document.id not in editable_ids(org, reader)
