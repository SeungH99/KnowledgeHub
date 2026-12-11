"""진행 중 턴의 시작과 완료(시스템 아키텍처 4.1 ①, 4.3, ERD 2.5, eng 2회차 D10·D12).

`start_turn`은 질문을 받을 때 대화(첫 질문이면)와 `pending` 턴을 만들고, `settle_turn`은 응답 커밋이 그 턴을 `done`이나 `failed`로 바꾼다.
둘 다 턴 쓰기의 유일한 경로 `append_turn`과 같은 잠금 규칙(`Conversation` 행 FOR UPDATE)을 따른다.
"""

import threading
import time
import uuid

import pytest
from django.db import connections, transaction

from conversations.models import Conversation, Turn, TurnScope
from conversations.services import TurnResult, delete_conversation, lock_conversation, settle_turn, start_turn
from conversations.subject import Subject
from tests.answers_helpers import make_query_record
from tests.conversation_helpers import make_conversation, make_member
from tests.factories import make_org

pytestmark = pytest.mark.django_db


@pytest.fixture
def org():
    return make_org("가상조직")


@pytest.fixture
def subject(org):
    user, _ = make_member(org)
    return Subject(org.id, user.id, None)


def answer(**extra):
    return TurnResult(question="무시되는 값", status="done", result_status="withheld", reason="NO_ALLOWED_EVIDENCE", **extra)


def test_the_first_question_creates_the_conversation_and_a_pending_turn(subject):
    turn = start_turn(subject, None, "발주 승인은 누가 하나요?")

    conversation = Conversation.objects.for_subject(subject).get(pk=turn.conversation_id)
    assert conversation.title == "발주 승인은 누가 하나요?"
    assert (turn.position, turn.status, turn.question) == (0, "pending", "발주 승인은 누가 하나요?")
    assert turn.result_status is None and turn.query_record_id is None
    assert not TurnScope.objects.filter(turn=turn).exists()


def test_a_follow_up_gets_the_next_position_and_bumps_the_conversation(org, subject):
    first = start_turn(subject, None, "첫 질문")
    conversation = Conversation.objects.for_subject(subject).get(pk=first.conversation_id)
    before = conversation.updated_at

    second = start_turn(subject, conversation, "다음 질문")

    assert (second.conversation_id, second.position) == (conversation.id, 1)
    assert Conversation.objects.for_subject(subject).get(pk=conversation.id).updated_at >= before


def test_the_scope_folder_is_stored_with_the_pending_turn(subject):
    folder_id = uuid.uuid4()

    turn = start_turn(subject, None, "범위 질문", scope_folder_id=folder_id)

    assert TurnScope.objects.get(turn=turn).folder_id == folder_id


def test_starting_a_turn_in_a_conversation_that_is_gone_writes_nothing(org, subject):
    other, _ = make_member(org)
    foreign = make_conversation(org, other)

    assert start_turn(subject, foreign, "남의 대화") is None
    assert Turn.objects.count() == 0


def test_settling_turns_a_pending_turn_into_a_done_turn_with_the_result(org, subject):
    turn = start_turn(subject, None, "질문")
    record = make_query_record(org, subject_user(subject))
    chunk = uuid.uuid4()

    done = settle_turn(
        subject,
        turn.id,
        TurnResult(
            question="질문",
            result_status="withheld",
            reason="NO_ALLOWED_EVIDENCE",
            message="고정 문구",
            used_chunk_ids=[chunk],
            query_record_id=record.id,
        ),
    )

    done.refresh_from_db()
    assert (done.status, done.result_status, done.reason, done.message) == ("done", "withheld", "NO_ALLOWED_EVIDENCE", "고정 문구")
    assert done.used_chunk_ids == [chunk] and done.query_record_id == record.id
    assert done.position == 0 and done.question == "질문"
    assert Turn.objects.count() == 1


def test_settling_with_failed_keeps_the_question_and_has_no_result(subject):
    turn = start_turn(subject, None, "질문")

    failed = settle_turn(subject, turn.id, TurnResult(question="질문", status="failed", reason="INTERNAL_ERROR"))

    failed.refresh_from_db()
    assert (failed.status, failed.question, failed.result_status, failed.reason) == ("failed", "질문", None, "INTERNAL_ERROR")


def test_only_a_pending_turn_can_be_settled(subject):
    turn = start_turn(subject, None, "질문")
    settle_turn(subject, turn.id, answer())

    with pytest.raises(ValueError):
        settle_turn(subject, turn.id, answer())


def test_a_settled_result_is_validated_like_an_appended_one(subject):
    turn = start_turn(subject, None, "질문")

    with pytest.raises(ValueError):
        settle_turn(subject, turn.id, TurnResult(question="질문", status="done"))  # 완료한 턴은 result_status가 있어야 한다
    with pytest.raises(ValueError):
        settle_turn(subject, turn.id, TurnResult(question="질문", status="pending"))


def test_settling_a_turn_of_someone_elses_conversation_writes_nothing(org, subject):
    other, _ = make_member(org)
    foreign_turn = start_turn(Subject(org.id, other.id, None), None, "남의 질문")

    assert settle_turn(subject, foreign_turn.id, answer()) is None
    foreign_turn.refresh_from_db()
    assert foreign_turn.status == "pending"


def test_settling_after_the_conversation_was_deleted_returns_none(subject):
    turn = start_turn(subject, None, "질문")
    assert delete_conversation(subject, turn.conversation_id)

    assert settle_turn(subject, turn.id, answer()) is None
    assert Turn.objects.count() == 0


def test_lock_conversation_returns_the_subjects_conversation_or_none(org, subject):
    turn = start_turn(subject, None, "질문")
    other, _ = make_member(org)

    with transaction.atomic():
        assert lock_conversation(subject, turn.conversation_id).id == turn.conversation_id
        assert lock_conversation(Subject(org.id, other.id, None), turn.conversation_id) is None
        assert lock_conversation(subject, uuid.uuid4()) is None


def subject_user(subject):
    from organizations.models import User

    return User.objects.get(pk=subject.user_id)


@pytest.mark.django_db(transaction=True)
def test_a_settle_waits_for_a_delete_in_flight_and_then_writes_nothing(org):
    user, _ = make_member(org)
    subject = Subject(org.id, user.id, None)
    turn = start_turn(subject, None, "질문")
    results = []

    def runner():
        try:
            results.append(settle_turn(subject, turn.id, answer()))
        finally:
            connections.close_all()

    with transaction.atomic():
        assert delete_conversation(subject, turn.conversation_id) is True
        thread = threading.Thread(target=runner)
        thread.start()
        time.sleep(0.8)
        assert results == []  # 삭제가 커밋되기 전에는 기다린다
    thread.join(5)

    assert results == [None]
    assert Turn.objects.count() == 0
