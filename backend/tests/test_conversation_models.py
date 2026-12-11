"""대화·턴·질문별 범위 모델과 DB 제약(ERD 2.5, 3.1, 3.2, 3.3). 복합 FK와 연쇄 삭제는 실제 DB에서 확인한다."""

import uuid

import pytest
from django.db import IntegrityError, connection, transaction

from conversations.models import Conversation, Turn, TurnScope
from organizations.models import DemoVisit, Role
from tests.conversation_helpers import make_conversation, make_member, make_turn, make_turn_scope, make_visit
from tests.factories import make_membership, make_org

pytestmark = pytest.mark.django_db


@pytest.fixture
def org():
    return make_org("가상조직")


def test_ids_are_uuids_and_a_conversation_without_a_visit_is_allowed(org):
    user, _ = make_member(org)

    conversation = make_conversation(org, user)

    assert isinstance(conversation.id, uuid.UUID)
    assert conversation.demo_visit_id is None
    assert conversation.created_at is not None and conversation.updated_at is not None


def test_a_conversation_needs_a_membership_in_the_same_organization(org):
    other = make_org("다른조직")
    user, _ = make_member(other)

    with pytest.raises(IntegrityError):
        make_conversation(org, user)


def test_a_conversation_cannot_point_at_a_visit_of_another_organization(org):
    other = make_org("다른조직")
    user, _ = make_member(org, Role.DEMO)
    make_membership(other, user, Role.DEMO)
    foreign_visit = make_visit(other, user)

    with pytest.raises(IntegrityError):
        make_conversation(org, user, foreign_visit)


def test_a_turn_cannot_point_at_a_conversation_of_another_organization(org):
    other = make_org("다른조직")
    user, _ = make_member(org)
    conversation = make_conversation(org, user)

    with pytest.raises(IntegrityError):
        Turn.objects.create(org=other, conversation=conversation, position=0, question="가상 질문", status="pending")


def test_a_turn_scope_cannot_point_at_a_turn_of_another_organization(org):
    other = make_org("다른조직")
    user, _ = make_member(org)
    turn = make_turn(make_conversation(org, user))

    with pytest.raises(IntegrityError):
        TurnScope.objects.create(org=other, turn=turn, folder_id=uuid.uuid4())


def test_turn_positions_are_unique_inside_a_conversation_only(org):
    user, _ = make_member(org)
    first, second = make_conversation(org, user), make_conversation(org, user)
    make_turn(first, position=0)
    make_turn(second, position=0)

    with pytest.raises(IntegrityError), transaction.atomic():
        make_turn(first, position=0)


def test_turn_check_constraints_reject_bad_rows(org):
    user, _ = make_member(org)
    conversation = make_conversation(org, user)
    bad_rows = [
        {"status": "queued"},
        {"position": -1},
        {"question": ""},
        {"status": "done", "result_status": None},
        {"status": "done", "result_status": "unknown"},
    ]
    for index, changes in enumerate(bad_rows):
        fields = {"org": org, "conversation": conversation, "position": index, "question": "가상 질문", "status": "pending"}
        fields.update(changes)
        with pytest.raises(IntegrityError), transaction.atomic():
            Turn.objects.create(**fields)


def test_a_pending_or_failed_turn_needs_no_result(org):
    user, _ = make_member(org)
    conversation = make_conversation(org, user)

    pending = make_turn(conversation, status="pending")
    failed = make_turn(conversation, status="failed")

    assert pending.result_status is None and failed.result_status is None
    assert pending.cited_chunk_ids == [] and pending.citation_snapshots == []


def test_the_turn_scope_folder_id_has_no_foreign_key(org):
    user, _ = make_member(org)
    turn = make_turn(make_conversation(org, user))

    scope = make_turn_scope(turn, uuid.uuid4())

    assert TurnScope.objects.get(pk=turn.pk).folder_id == scope.folder_id


def test_a_turn_has_at_most_one_scope_row(org):
    user, _ = make_member(org)
    turn = make_turn(make_conversation(org, user))
    make_turn_scope(turn, uuid.uuid4())

    with pytest.raises(IntegrityError):
        make_turn_scope(turn, uuid.uuid4())


def test_deleting_a_conversation_in_sql_deletes_its_turns_and_scopes(org):
    user, _ = make_member(org)
    conversation, kept = make_conversation(org, user), make_conversation(org, user)
    make_turn_scope(make_turn(conversation), uuid.uuid4())
    make_turn(conversation)
    make_turn(kept)

    with connection.cursor() as cursor:
        cursor.execute("DELETE FROM conversations_conversation WHERE id = %s", [conversation.id])

    assert Turn.objects.filter(conversation_id=conversation.id).count() == 0
    assert TurnScope.objects.count() == 0
    assert Turn.objects.filter(conversation=kept).count() == 1


def test_deleting_a_visit_in_sql_deletes_its_conversations_but_not_others(org):
    user, _ = make_member(org, Role.DEMO)
    visit, other_visit = make_visit(org, user), make_visit(org, user)
    make_turn(make_conversation(org, user, visit))
    kept = make_conversation(org, user, other_visit)
    regular, _ = make_member(org)
    plain = make_conversation(org, regular)

    with connection.cursor() as cursor:
        cursor.execute("DELETE FROM organizations_demovisit WHERE id = %s", [visit.id])

    assert Turn.objects.count() == 0
    assert set(Conversation.unscoped.values_list("id", flat=True)) == {kept.id, plain.id}
    assert DemoVisit.objects.filter(id=other_visit.id).exists()


def test_deleting_a_conversation_through_the_orm_also_deletes_its_turns(org):
    user, _ = make_member(org)
    conversation = make_conversation(org, user)
    make_turn_scope(make_turn(conversation), uuid.uuid4())

    Conversation.unscoped.filter(pk=conversation.pk).delete()

    assert Turn.objects.count() == 0 and TurnScope.objects.count() == 0


def test_a_membership_with_conversations_cannot_be_deleted(org):
    user, membership = make_member(org)
    make_conversation(org, user)

    with pytest.raises(IntegrityError):
        type(membership).objects.filter(org=org, user=user).delete()
