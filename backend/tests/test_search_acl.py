"""열람 ACL 집합 SQL의 조건 6개(시스템 아키텍처 3.2). `allowed_documents`와 `allowed_chunks`가 같은 집합을 낸다."""

import uuid

import pytest
from django.utils import timezone

from library.documents.models import Document, DocumentVersion
from organizations.models import DepartmentMembership, Membership, Role
from search.api import allowed_chunks, allowed_documents
from search.scope import AccessScope
from tests.document_helpers import make_document
from tests.factories import make_department, make_folder, make_membership, make_org, make_user
from tests.search_helpers import make_indexed_document, make_state_document

pytestmark = pytest.mark.django_db


@pytest.fixture
def org():
    return make_org("가상조직")


@pytest.fixture
def reader(org):
    user = make_user("reader")
    make_membership(org, user, Role.MEMBER)
    return user


def scope_of(org, user, folder=None):
    return AccessScope(org_id=org.id, user_id=user.id, folder_id=folder.id if folder else None)


def doc_ids(org, user, ids=None, folder=None):
    return {document.id for document in allowed_documents(scope_of(org, user, folder), ids)}


def chunk_ids(org, user, ids, folder=None):
    return {chunk.id for chunk in allowed_chunks(scope_of(org, user, folder), ids)}


def test_an_org_visible_ready_document_with_an_active_index_is_allowed_with_its_chunks(org, reader):
    document, _, _, chunks = make_indexed_document(org, text="가상 구매 규정")

    assert doc_ids(org, reader) == {document.id}
    assert chunk_ids(org, reader, [chunks[0].id]) == {chunks[0].id}


def test_condition_1_no_membership_or_a_revoked_membership_allows_nothing(org):
    document, _, _, chunks = make_indexed_document(org)
    stranger = make_user("stranger")
    revoked = make_user("revoked")
    make_membership(org, revoked, Role.MEMBER, revoked=True)

    for user in (stranger, revoked):
        assert doc_ids(org, user) == set()
        assert chunk_ids(org, user, [chunks[0].id]) == set()


def test_condition_1_revocation_applies_to_the_very_next_call(org, reader):
    document, _, _, chunks = make_indexed_document(org)
    assert doc_ids(org, reader) == {document.id}

    Membership.objects.filter(org=org, user=reader).update(revoked_at=timezone.now())

    assert doc_ids(org, reader) == set()
    assert chunk_ids(org, reader, [chunks[0].id]) == set()


def test_condition_2_another_organization_and_deleted_documents_are_excluded(org, reader):
    other_org = make_org("다른 조직")
    foreign, _, _, foreign_chunks = make_indexed_document(other_org)
    deleted, deleted_chunk = make_state_document(org, "DELETED")
    # 같은 사용자가 다른 조직의 멤버이기도 해도 org_id가 다르면 이 조직 범위에서는 나오지 않는다.
    make_membership(other_org, reader, Role.MEMBER)

    assert doc_ids(org, reader) == set()
    assert doc_ids(org, reader, [foreign.id, deleted.id]) == set()
    assert chunk_ids(org, reader, [foreign_chunks[0].id, deleted_chunk.id]) == set()
    assert doc_ids(other_org, reader) == {foreign.id}


@pytest.mark.parametrize("state", ["DRAFT", "UPLOAD_PENDING", "READY_NO_ACTIVE"])
def test_condition_3_only_ready_documents_with_an_active_index_are_allowed(org, reader, state):
    document, chunk = make_state_document(org, state)

    assert doc_ids(org, reader) == set()
    assert doc_ids(org, reader, [document.id]) == set()
    if chunk is not None:
        assert chunk_ids(org, reader, [chunk.id]) == set()


def test_condition_4_a_department_document_needs_a_listed_department(org, reader):
    purchasing, sales = make_department(org, "구매팀"), make_department(org, "영업팀")
    for_purchasing, _, _, purchasing_chunks = make_indexed_document(org, visibility="DEPARTMENTS", departments=[purchasing])
    for_sales, _, _, _ = make_indexed_document(org, visibility="DEPARTMENTS", departments=[sales])
    for_nobody, _, _, _ = make_indexed_document(org, visibility="DEPARTMENTS")
    DepartmentMembership.objects.create(org=org, department=purchasing, user=reader)

    assert doc_ids(org, reader) == {for_purchasing.id}
    assert chunk_ids(org, reader, [purchasing_chunks[0].id]) == {purchasing_chunks[0].id}
    assert for_sales.id not in doc_ids(org, reader, [for_sales.id]) and for_nobody.id not in doc_ids(org, reader, [for_nobody.id])


def test_condition_4_belonging_to_two_listed_departments_yields_the_document_once(org, reader):
    first, second = make_department(org, "구매팀"), make_department(org, "영업팀")
    document, _, _, _ = make_indexed_document(org, visibility="DEPARTMENTS", departments=[first, second])
    for department in (first, second):
        DepartmentMembership.objects.create(org=org, department=department, user=reader)

    assert list(allowed_documents(scope_of(org, reader)).values_list("id", flat=True)) == [document.id]


def test_condition_5_chunks_of_a_replaced_index_job_are_not_allowed(org, reader):
    from tests.document_helpers import make_job, make_version
    from tests.search_helpers import add_chunk

    document, old_version, old_job, old_chunks = make_indexed_document(org, text="옛 본문")
    DocumentVersion.objects.filter(pk=old_version.pk).update(status="SUPERSEDED")
    new_version = make_version(document, version_no=2, status="ACTIVE", activated_at=timezone.now())
    new_job = make_job(new_version, status="READY", kind="REPLACE")
    Document.objects.filter(pk=document.pk).update(
        active_version_id=new_version.id, active_index_job_id=new_job.id, target_index_job_id=new_job.id
    )
    new_chunk = add_chunk(document, new_version, new_job, "새 본문")

    assert chunk_ids(org, reader, [old_chunks[0].id, new_chunk.id]) == {new_chunk.id}


def test_condition_6_a_folder_scope_adds_a_condition_and_never_replaces_the_acl(org, reader):
    inside_folder = make_folder(org, name="구매")
    child = make_folder(org, parent=inside_folder, name="하위")
    other_folder = make_folder(org, name="영업")
    root_doc, _, _, _ = make_indexed_document(org)
    inside, _, _, _ = make_indexed_document(org, inside_folder)
    nested, _, _, _ = make_indexed_document(org, child)
    outside, _, _, _ = make_indexed_document(org, other_folder)
    hidden_in_scope = make_document(org, inside_folder, visibility="DEPARTMENTS")

    assert doc_ids(org, reader, folder=inside_folder) == {inside.id, nested.id}
    assert doc_ids(org, reader, folder=child) == {nested.id}
    assert doc_ids(org, reader) == {root_doc.id, inside.id, nested.id, outside.id}
    assert hidden_in_scope.id not in doc_ids(org, reader, [hidden_in_scope.id], folder=inside_folder)


def test_condition_6_a_missing_or_foreign_folder_scope_is_just_an_empty_set(org, reader):
    make_indexed_document(org)
    foreign_folder = make_folder(make_org("다른 조직"))

    missing = AccessScope(org_id=org.id, user_id=reader.id, folder_id=uuid.uuid4())
    foreign = AccessScope(org_id=org.id, user_id=reader.id, folder_id=foreign_folder.id)

    assert list(allowed_documents(missing)) == []
    assert list(allowed_documents(foreign)) == []


def test_ids_narrow_the_set_and_an_empty_id_list_allows_nothing(org, reader):
    first, _, _, first_chunks = make_indexed_document(org)
    second, _, _, _ = make_indexed_document(org)

    assert doc_ids(org, reader, [first.id]) == {first.id}
    assert doc_ids(org, reader, []) == set()
    assert chunk_ids(org, reader, []) == set()
    assert chunk_ids(org, reader, [first_chunks[0].id, uuid.uuid4()]) == {first_chunks[0].id}


def test_condition_5_a_reindex_keeps_the_version_but_the_old_job_chunks_are_not_allowed(org, reader):
    from tests.document_helpers import make_job
    from tests.search_helpers import add_chunk

    document, version, old_job, old_chunks = make_indexed_document(org, text="재색인 전")
    new_job = make_job(version, status="READY", kind="REINDEX")
    Document.objects.filter(pk=document.pk).update(active_index_job_id=new_job.id, target_index_job_id=new_job.id)
    new_chunk = add_chunk(document, version, new_job, "재색인 뒤")

    assert chunk_ids(org, reader, [old_chunks[0].id, new_chunk.id]) == {new_chunk.id}
