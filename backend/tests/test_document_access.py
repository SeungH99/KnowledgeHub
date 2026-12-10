"""문서 관리 범위와 이름 노출(API 명세서 3절 머리 설명, 시스템 아키텍처 3.1·3.3, 확장 D33·D44·D63).

관리 범위 안 문서만 ADMIN에게 보인다. ORG_ALL은 조직 전체, DEPARTMENT는 그 부서(들)에만 열람이 제한된 문서다.
저장 전(DRAFT)·파일 대기(UPLOAD_PENDING) 문서의 이름과 상태는 만든 사람과 ORG_ALL만 본다. 열람 ACL(search.allowed_documents)은 이슈 7이다.
"""

import uuid

import pytest
from django.utils import timezone
from rest_framework.exceptions import NotFound

from library.documents import access
from library.folders.authority import admin_authority
from organizations.models import Membership
from tests.document_helpers import make_document
from tests.factories import make_admin, make_department, make_membership, make_org, make_user

pytestmark = pytest.mark.django_db


def authority_of(membership):
    return admin_authority(Membership.objects.get(org=membership.org, user=membership.user))


@pytest.fixture
def org():
    return make_org("가상조직")


@pytest.fixture
def purchasing(org):
    return make_department(org, "구매팀")


@pytest.fixture
def sales(org):
    return make_department(org, "영업팀")


def ids(queryset):
    return {document.id for document in queryset}


def test_an_org_all_admin_sees_every_live_document_of_the_organization(org, purchasing):
    boss = authority_of(make_admin(org))
    everyone = make_document(org)
    limited = make_document(org, visibility="DEPARTMENTS", departments=[purchasing])
    make_document(org, deleted_at=timezone.now())
    make_document(make_org("남의 조직"))

    assert ids(access.visible_documents(boss)) == {everyone.id, limited.id}


def test_a_department_admin_only_manages_documents_limited_to_their_own_departments(org, purchasing, sales):
    purchasing_admin = authority_of(make_admin(org, purchasing))
    mine = make_document(org, visibility="DEPARTMENTS", departments=[purchasing])
    make_document(org, visibility="ORG")
    make_document(org, visibility="DEPARTMENTS", departments=[sales])
    make_document(org, visibility="DEPARTMENTS", departments=[purchasing, sales])

    assert ids(access.visible_documents(purchasing_admin)) == {mine.id}


def test_a_department_admin_with_two_departments_manages_documents_inside_their_union(org, purchasing, sales):
    both = authority_of(make_admin(org, purchasing, sales))
    spans = make_document(org, visibility="DEPARTMENTS", departments=[purchasing, sales])
    third = make_department(org, "인사팀")
    make_document(org, visibility="DEPARTMENTS", departments=[purchasing, third])

    assert ids(access.visible_documents(both)) == {spans.id}


def test_drafts_and_pending_files_show_their_name_only_to_the_creator_and_org_all(org, purchasing):
    owner_membership = make_admin(org, purchasing, username="owner")
    colleague = authority_of(make_admin(org, purchasing, username="colleague"))
    owner = authority_of(owner_membership)
    boss = authority_of(make_admin(org, username="boss"))
    kwargs = {"visibility": "DEPARTMENTS", "departments": [purchasing]}
    draft = make_document(org, user=owner_membership.user, lifecycle="DRAFT", **kwargs)
    pending = make_document(org, user=owner_membership.user, lifecycle="UPLOAD_PENDING", **kwargs)
    ready = make_document(org, user=owner_membership.user, lifecycle="READY", **kwargs)

    assert ids(access.visible_documents(owner)) == {draft.id, pending.id, ready.id}
    assert ids(access.visible_documents(boss)) == {draft.id, pending.id, ready.id}
    assert ids(access.visible_documents(colleague)) == {ready.id}


def test_an_admin_without_any_admin_scope_manages_nothing(org):
    user = make_user()
    scopeless = authority_of(make_membership(org, user, "ADMIN"))
    make_document(org)

    assert ids(access.visible_documents(scopeless)) == set()


def test_get_visible_document_returns_the_row_or_not_found(org, purchasing, sales):
    purchasing_admin = authority_of(make_admin(org, purchasing))
    mine = make_document(org, visibility="DEPARTMENTS", departments=[purchasing])
    theirs = make_document(org, visibility="DEPARTMENTS", departments=[sales])

    assert access.get_visible_document(purchasing_admin, mine.id).id == mine.id
    for missing in (theirs.id, uuid.uuid4()):
        with pytest.raises(NotFound):
            access.get_visible_document(purchasing_admin, missing)


def test_get_visible_document_can_lock_the_row(org):
    from django.db import transaction

    boss = authority_of(make_admin(org))
    document = make_document(org)

    with transaction.atomic():
        locked = access.get_visible_document(boss, document.id, lock=True)

    assert locked.id == document.id
