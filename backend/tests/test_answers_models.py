"""질의 기록·생성 호출·지출·진행 중 표시·시드 질문 모델과 DB 제약(ERD 2.3, 3.1, 3.2, 3.3)."""

import uuid
from datetime import date

import pytest
from django.db import IntegrityError, transaction

from answers.models import DailySpend, GenerationCall, InProgressQuery, QueryRecord, SeedQuestion, SpendReservation
from organizations.models import DemoVisit, Role
from tests.answers_helpers import make_generation_call, make_in_progress, make_query_record
from tests.conversation_helpers import make_conversation, make_member, make_turn, make_visit
from tests.factories import make_membership, make_org

pytestmark = pytest.mark.django_db


@pytest.fixture
def org():
    return make_org("가상조직")


def test_a_query_record_needs_a_membership_in_its_organization(org):
    other = make_org("다른조직")
    user, _ = make_member(other)

    with pytest.raises(IntegrityError):
        make_query_record(org, user)


def test_a_query_record_holds_chunk_ids_and_no_question_text(org):
    user, _ = make_member(org)
    chunk_id = uuid.uuid4()

    record = make_query_record(org, user, status="ANSWERED", used_chunk_ids=[chunk_id])

    record.refresh_from_db()
    assert record.used_chunk_ids == [chunk_id]
    assert {field.name for field in QueryRecord._meta.get_fields()} == {
        "id", "org", "user", "request_id", "status", "used_chunk_ids", "decided_at", "retrieval_path", "created_at", "generation_calls",
    }


@pytest.mark.parametrize("status", ["answered", "DONE", ""])
def test_an_unknown_query_status_is_rejected_by_the_database(org, status):
    user, _ = make_member(org)

    with pytest.raises(IntegrityError):
        make_query_record(org, user, status=status)


def test_a_generation_call_cannot_point_at_a_record_of_another_organization(org):
    other = make_org("다른조직")
    user, _ = make_member(org)
    record = make_query_record(org, user)

    with pytest.raises(IntegrityError):
        GenerationCall.objects.create(
            org=other, query_record=record, requested_model="claude-sonnet-5-5", outcome="OK", cost_reserved=1
        )


@pytest.mark.parametrize("outcome", ["ok", "FAILED", ""])
def test_an_unknown_generation_outcome_is_rejected(org, outcome):
    user, _ = make_member(org)

    with pytest.raises(IntegrityError):
        make_generation_call(make_query_record(org, user), outcome=outcome)


@pytest.mark.parametrize("field", ["cost_reserved", "cost_actual", "input_tokens", "output_tokens"])
def test_generation_amounts_and_tokens_cannot_be_negative(org, field):
    user, _ = make_member(org)

    with pytest.raises(IntegrityError):
        make_generation_call(make_query_record(org, user), **{field: -1})


def test_a_turn_can_point_at_a_query_record_of_its_own_organization_only(org):
    other = make_org("다른조직")
    other_user, _ = make_member(other)
    foreign_record = make_query_record(other, other_user)
    user, _ = make_member(org)
    own_record = make_query_record(org, user)
    turn = make_turn(make_conversation(org, user))

    turn.query_record_id = own_record.id
    turn.save(update_fields=["query_record_id"])
    turn.query_record_id = foreign_record.id
    with pytest.raises(IntegrityError):
        turn.save(update_fields=["query_record_id"])


def test_a_query_record_survives_when_its_turn_is_deleted_but_not_the_other_way(org):
    user, _ = make_member(org)
    record = make_query_record(org, user)
    conversation = make_conversation(org, user)
    turn = make_turn(conversation)
    turn.query_record_id = record.id
    turn.save(update_fields=["query_record_id"])

    with pytest.raises(IntegrityError), transaction.atomic():
        QueryRecord.objects.filter(pk=record.pk).delete()

    from conversations.services import delete_conversation
    from conversations.subject import Subject

    assert delete_conversation(Subject(org.id, user.id, None), conversation.id)
    assert QueryRecord.objects.filter(pk=record.pk).exists()


def test_a_user_has_one_in_progress_row(org):
    user, _ = make_member(org)
    make_in_progress(org, user)

    with pytest.raises(IntegrityError):
        make_in_progress(org, user)


def test_two_users_can_each_have_an_in_progress_row(org):
    first, _ = make_member(org)
    second, _ = make_member(org)

    make_in_progress(org, first)
    make_in_progress(org, second)

    assert InProgressQuery.objects.count() == 2


def test_a_demo_visit_has_one_in_progress_row_and_two_visits_of_one_account_do_not_block_each_other(org):
    user, _ = make_member(org, Role.DEMO)
    first, second = make_visit(org, user), make_visit(org, user)

    make_in_progress(org, user, first, client_ip="10.0.0.1")
    make_in_progress(org, user, second, client_ip="10.0.0.2")
    with pytest.raises(IntegrityError), transaction.atomic():
        make_in_progress(org, user, first, client_ip="10.0.0.3")


def test_a_demo_client_ip_has_one_in_progress_row(org):
    user, _ = make_member(org, Role.DEMO)
    first, second = make_visit(org, user), make_visit(org, user)
    make_in_progress(org, user, first, client_ip="10.0.0.1")

    with pytest.raises(IntegrityError):
        make_in_progress(org, user, second, client_ip="10.0.0.1")


def test_an_in_progress_row_blocks_deleting_its_visit(org):
    user, _ = make_member(org, Role.DEMO)
    visit = make_visit(org, user)
    make_in_progress(org, user, visit, client_ip="10.0.0.1")

    with pytest.raises(IntegrityError), transaction.atomic():
        DemoVisit.objects.filter(pk=visit.pk).delete()


def test_an_in_progress_row_needs_a_membership_in_its_organization(org):
    other = make_org("다른조직")
    user, _ = make_member(other)

    with pytest.raises(IntegrityError):
        make_in_progress(org, user)


def test_daily_spend_amounts_cannot_be_negative():
    DailySpend.objects.create(usage_date=date(2026, 12, 11))

    for field in ("reserved_amount", "settled_amount"):
        with pytest.raises(IntegrityError), transaction.atomic():
            DailySpend.objects.filter(usage_date=date(2026, 12, 11)).update(**{field: -1})


def test_a_reservation_belongs_to_a_day_and_has_a_unique_process_key():
    day = DailySpend.objects.create(usage_date=date(2026, 12, 11))
    key = uuid.uuid4()
    SpendReservation.objects.create(usage_date=day, amount=500, process_key=key)

    with pytest.raises(IntegrityError), transaction.atomic():
        SpendReservation.objects.create(usage_date=day, amount=500, process_key=key)
    with pytest.raises(IntegrityError), transaction.atomic():
        SpendReservation.objects.create(usage_date=day, amount=0, process_key=uuid.uuid4())


def test_seed_question_positions_are_unique_inside_an_organization(org):
    other = make_org("다른조직")
    SeedQuestion.objects.create(org=org, text="가상 질문 1", position=0)
    SeedQuestion.objects.create(org=other, text="가상 질문 1", position=0)

    with pytest.raises(IntegrityError):
        SeedQuestion.objects.create(org=org, text="가상 질문 2", position=0)
