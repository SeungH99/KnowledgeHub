"""대화 쓰기 경합(ERD 4절 대화 삭제·정리·응답 커밋, eng 2회차 D10). 실제 PostgreSQL 트랜잭션과 연결 여러 개로 확인한다(모의 없음).

응답 커밋(`append_turn`)과 삭제는 같은 `Conversation` 행을 FOR UPDATE로 잠근다. 삭제가 먼저면 턴은 저장되지 않고, 턴 저장이 먼저면
삭제가 기다렸다 턴까지 지운다. 어느 쪽이어도 남은 턴이 없는 대화나 대화 없는 턴은 생기지 않는다.
"""

import threading
import time

import pytest
from django.db import connections, transaction

from conversations.models import Conversation, Turn
from conversations.services import TurnResult, append_turn, delete_conversation
from conversations.subject import Subject
from tests.conversation_helpers import make_conversation, make_member
from tests.factories import make_org

pytestmark = pytest.mark.django_db(transaction=True)

WAIT = 0.8


@pytest.fixture
def org():
    return make_org("동시성 조직")


@pytest.fixture
def setup(org):
    user, _ = make_member(org)
    return Subject(org.id, user.id, None), make_conversation(org, user)


def answered(question="질문"):
    return TurnResult(question=question, result_status="withheld", reason="NO_ALLOWED_EVIDENCE")


def in_thread(call, results):
    def runner():
        try:
            results.append(("ok", call()))
        except BaseException as exc:
            results.append(("crash", exc))
        finally:
            connections.close_all()

    thread = threading.Thread(target=runner)
    thread.start()
    return thread


def test_an_append_waits_for_a_delete_in_flight_and_then_writes_nothing(setup):
    subject, conversation = setup
    results = []

    with transaction.atomic():
        assert delete_conversation(subject, conversation.id) is True
        thread = in_thread(lambda: append_turn(subject, conversation, answered()), results)
        time.sleep(WAIT)
        still_waiting = thread.is_alive()
    thread.join(timeout=30)

    assert still_waiting, "대화 행 잠금을 기다리지 않고 턴을 썼다"
    assert results == [("ok", None)]
    assert Conversation.unscoped.count() == 0 and Turn.objects.count() == 0


def test_a_delete_waits_for_a_turn_in_flight_and_removes_it_with_the_conversation(setup):
    subject, conversation = setup
    results = []

    with transaction.atomic():
        assert append_turn(subject, conversation, answered()) is not None
        thread = in_thread(lambda: delete_conversation(subject, conversation.id), results)
        time.sleep(WAIT)
        still_waiting = thread.is_alive()
    thread.join(timeout=30)

    assert still_waiting, "대화 행 잠금을 기다리지 않고 지웠다"
    assert results == [("ok", True)]
    assert Conversation.unscoped.count() == 0 and Turn.objects.count() == 0


def test_two_appends_at_once_get_distinct_consecutive_positions(setup):
    subject, conversation = setup
    barrier = threading.Barrier(2)
    results = []

    def call(question):
        barrier.wait()
        return append_turn(subject, conversation, answered(question)).position

    threads = [in_thread(lambda q=question: call(q), results) for question in ("첫째", "둘째")]
    for thread in threads:
        thread.join(timeout=60)
        assert not thread.is_alive(), "스레드가 끝나지 않았다(교착 의심)"

    assert sorted(result for _, result in results) == [0, 1], results
    assert list(Turn.objects.order_by("position").values_list("position", flat=True)) == [0, 1]
