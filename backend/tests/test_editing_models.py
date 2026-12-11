"""EditLease와 EditorDraft 모델과 DB 제약(ERD 2.2, 3.1~3.3, 확장 D45·D58·D64). 어느 제약이 막았는지 이름까지 확인한다."""

import uuid
from contextlib import contextmanager
from datetime import timedelta

import pytest
from django.db import IntegrityError, connection, transaction
from django.utils import timezone

from library.documents.models import Document
from library.editing.models import DraftKind, EditLease, EditorDraft
from tests.document_helpers import make_document, make_member_user, make_ready_document
from tests.factories import make_org

pytestmark = pytest.mark.django_db


@contextmanager
def violates(constraint):
    with pytest.raises(IntegrityError) as caught:
        with transaction.atomic():
            yield
    assert caught.value.__cause__.diag.constraint_name == constraint


@pytest.fixture
def org():
    return make_org("가상조직 편집")


@pytest.fixture
def other_org():
    return make_org("다른 가상조직")


def make_lease(document, user, **extra):
    fields = {"org": document.org, "document": document, "user": user, "token": uuid.uuid4(), "expires_at": timezone.now() + timedelta(minutes=10)}
    fields.update(extra)
    return EditLease.objects.create(**fields)


def make_draft(document, user, *, kind=DraftKind.DRAFT, base_version=None, content="가상 내용", **extra):
    fields = {"org": document.org, "document": document, "user": user, "kind": kind, "base_version": base_version, "content": content, "schema_version": 1}
    fields.update(extra)
    return EditorDraft.objects.create(**fields)


# --- EditLease: 문서당 하나 ---


def test_a_document_has_at_most_one_edit_lease(org):
    document, _, _ = make_ready_document(org, format="md")
    user = document.created_by_user
    make_lease(document, user)

    with pytest.raises(IntegrityError):
        with transaction.atomic():
            make_lease(document, make_member_user(org))


def test_a_lease_holder_must_be_a_member_of_the_same_organization(org, other_org):
    document, _, _ = make_ready_document(org, format="md")
    outsider = make_member_user(other_org)

    with violates("editlease_org_user_membership_fk"):
        make_lease(document, outsider)


def test_a_lease_cannot_point_at_a_document_of_another_organization(org, other_org):
    document, _, _ = make_ready_document(org, format="md")
    user = make_member_user(other_org)

    with violates("editlease_org_document_fk"):
        make_lease(document, user, org=other_org)


# --- EditorDraft: 사용자·문서당 일반 1 + 충돌 사본 1 ---


def test_a_user_has_one_draft_and_one_conflict_copy_per_document(org):
    document, version, _ = make_ready_document(org, format="md")
    user = document.created_by_user
    make_draft(document, user, base_version=version)
    make_draft(document, user, kind=DraftKind.CONFLICT_COPY, base_version=version)

    with violates("editordraft_document_user_kind_uniq"):
        make_draft(document, user, base_version=version)
    with violates("editordraft_document_user_kind_uniq"):
        make_draft(document, user, kind=DraftKind.CONFLICT_COPY, base_version=version)


def test_two_users_each_keep_their_own_draft(org):
    document, version, _ = make_ready_document(org, format="md")
    make_draft(document, document.created_by_user, base_version=version)
    make_draft(document, make_member_user(org), base_version=version)

    assert EditorDraft.objects.filter(document=document).count() == 2


def test_a_draft_kind_must_be_one_of_the_two_values(org):
    document, _, _ = make_ready_document(org, format="md")

    with violates("editordraft_kind_valid"):
        make_draft(document, document.created_by_user, kind="OTHER")


def test_a_draft_schema_version_starts_at_one(org):
    document, _, _ = make_ready_document(org, format="md")

    with violates("editordraft_schema_version_positive"):
        make_draft(document, document.created_by_user, schema_version=0)


def test_a_draft_base_version_must_belong_to_the_same_document(org):
    document, _, _ = make_ready_document(org, format="md")
    _, other_version, _ = make_ready_document(org, format="md")

    with violates("editordraft_org_base_version_fk"):
        make_draft(document, document.created_by_user, base_version=other_version)


def test_a_first_save_draft_may_have_no_base_version(org):
    document = make_document(org, format="md", lifecycle="DRAFT")

    draft = make_draft(document, document.created_by_user, content="")

    assert draft.base_version_id is None
    assert EditorDraft.objects.get(pk=draft.pk).content == ""


def test_a_draft_author_must_be_a_member_of_the_same_organization(org, other_org):
    document, _, _ = make_ready_document(org, format="md")

    with violates("editordraft_org_user_membership_fk"):
        make_draft(document, make_member_user(other_org))


def test_draft_content_keeps_the_exact_string_including_line_endings(org):
    document, _, _ = make_ready_document(org, format="md")
    text = "# 가상 제목\r\n\r\n본문\n﻿끝 "

    draft = make_draft(document, document.created_by_user, content=text)

    assert EditorDraft.objects.get(pk=draft.pk).content == text


# --- 문서가 물리 삭제되면 함께 지운다(ERD 3.1 ON DELETE CASCADE) ---


def test_physically_deleting_a_document_removes_its_lease_and_drafts_in_the_database(org):
    document = make_document(org, format="md", lifecycle="DRAFT")
    user = document.created_by_user
    make_lease(document, user)
    make_draft(document, user, content="")
    make_draft(document, user, kind=DraftKind.CONFLICT_COPY, content="")

    with connection.cursor() as cursor:
        cursor.execute("DELETE FROM library_document WHERE id = %s", [document.id])

    assert EditLease.objects.count() == 0
    assert EditorDraft.objects.count() == 0
    assert not Document.objects.filter(pk=document.pk).exists()
