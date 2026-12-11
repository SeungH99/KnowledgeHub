"""매일 정리의 대화 몫(시스템 아키텍처 8.1 (2)·(3), eng 3회차 D16·D21): 시연 방문 24시간, 철회 30일.

경계는 잠들지 않고 과거로 돌린 행으로 확인한다(23시간 대 25시간, 29일 대 31일). 삭제 문 안의 재확인과 잠금은 실제 PostgreSQL 연결 둘로 확인한다.
"""

import threading
import time
from datetime import timedelta

import pytest
from django.db import connections, transaction
from django.utils import timezone

from answers.models import QueryRecord
from conversations import cleanup
from conversations.models import Conversation, Turn, TurnScope
from organizations.models import DemoVisit, Membership, Role
from tests.answers_helpers import make_in_progress, make_query_record
from tests.conversation_helpers import make_conversation, make_member, make_turn, make_turn_scope, make_visit
from tests.factories import make_org

pytestmark = pytest.mark.django_db

WAIT = 0.8


@pytest.fixture
def org():
    return make_org("정리 조직")


def idle_visit(org, hours):
    """마지막 활동이 `hours`시간 전인 체험 방문과 그 방문의 대화(턴 둘, 범위 하나)."""
    user, _ = make_member(org, Role.DEMO)
    visit = make_visit(org, user)
    DemoVisit.objects.filter(pk=visit.pk).update(last_active_at=timezone.now() - timedelta(hours=hours))
    conversation = make_conversation(org, user, visit)
    turn = make_turn(conversation)
    make_turn(conversation)
    make_turn_scope(turn, org.id)
    return visit, user, conversation


def revoked_member(org, days):
    """철회한 지 `days`일이 된 멤버와 그 대화(턴 하나, 범위 하나)."""
    user, _ = make_member(org)
    Membership.objects.filter(org=org, user=user).update(revoked_at=timezone.now() - timedelta(days=days))
    conversation = make_conversation(org, user)
    make_turn_scope(make_turn(conversation), org.id)
    return user, conversation


# --- 시연 방문 24시간(D16) ---


def test_a_visit_idle_for_25_hours_goes_with_its_conversations_and_one_idle_for_23_hours_stays(org):
    old, _, old_conversation = idle_visit(org, 25)
    recent, _, recent_conversation = idle_visit(org, 23)

    deleted = cleanup.purge_idle_demo_visits()

    assert deleted == 1
    assert not DemoVisit.objects.filter(pk=old.pk).exists()
    assert not Conversation.unscoped.filter(pk=old_conversation.pk).exists()
    assert Turn.objects.filter(conversation_id=old_conversation.pk).count() == 0
    assert TurnScope.objects.filter(turn__conversation_id=old_conversation.pk).count() == 0
    assert DemoVisit.objects.filter(pk=recent.pk).exists()
    assert Turn.objects.filter(conversation_id=recent_conversation.pk).count() == 2


def test_a_visit_with_a_generation_in_progress_stays_however_idle_it_is(org):
    visit, user, conversation = idle_visit(org, 48)
    make_in_progress(org, user, visit, client_ip="203.0.113.5")

    assert cleanup.purge_idle_demo_visits() == 0
    assert DemoVisit.objects.filter(pk=visit.pk).exists()
    assert Conversation.unscoped.filter(pk=conversation.pk).exists()


def test_the_query_record_of_a_purged_visit_stays(org):
    _, user, _ = idle_visit(org, 30)
    record = make_query_record(org, user)

    cleanup.purge_idle_demo_visits()

    assert QueryRecord.objects.filter(pk=record.pk).exists()


def test_a_visit_that_became_active_after_it_was_selected_stays(org, monkeypatch):
    visit, _, conversation = idle_visit(org, 25)
    selections = iter([[(visit.id, timezone.now())], []])
    monkeypatch.setattr(cleanup, "_idle_visit_rows", lambda *args, **kwargs: next(selections))
    DemoVisit.objects.filter(pk=visit.pk).update(last_active_at=timezone.now())  # 선택 뒤 방문자가 돌아왔다

    assert cleanup.purge_idle_demo_visits() == 0
    assert Conversation.unscoped.filter(pk=conversation.pk).exists()


def test_a_visit_that_started_a_generation_after_it_was_selected_stays(org, monkeypatch):
    visit, user, conversation = idle_visit(org, 25)
    selections = iter([[(visit.id, timezone.now())], []])
    monkeypatch.setattr(cleanup, "_idle_visit_rows", lambda *args, **kwargs: next(selections))
    make_in_progress(org, user, visit, client_ip="203.0.113.6")  # 선택 뒤 진행 중 표시가 생겼다

    assert cleanup.purge_idle_demo_visits() == 0
    assert Conversation.unscoped.filter(pk=conversation.pk).exists()


def test_many_visits_are_purged_in_batches(org, settings):
    settings.CLEANUP_BATCH_SIZE = 2
    for _ in range(5):
        idle_visit(org, 30)

    assert cleanup.purge_idle_demo_visits() == 5
    assert DemoVisit.objects.count() == 0


def test_running_the_visit_purge_twice_changes_nothing_the_second_time(org):
    idle_visit(org, 30)

    assert cleanup.purge_idle_demo_visits() == 1
    assert cleanup.purge_idle_demo_visits() == 0


# --- 철회 30일(D21) ---


def test_conversations_of_a_member_revoked_31_days_ago_go_and_those_revoked_29_days_ago_stay(org):
    _, old_conversation = revoked_member(org, 31)
    _, recent_conversation = revoked_member(org, 29)

    deleted = cleanup.purge_revoked_conversations()

    assert deleted == 1
    assert not Conversation.unscoped.filter(pk=old_conversation.pk).exists()
    assert Turn.objects.filter(conversation_id=old_conversation.pk).count() == 0
    assert TurnScope.objects.filter(turn__conversation_id=old_conversation.pk).count() == 0
    assert Conversation.unscoped.filter(pk=recent_conversation.pk).exists()
    assert Turn.objects.filter(conversation_id=recent_conversation.pk).count() == 1


def test_an_active_member_and_a_member_of_another_org_keep_their_conversations(org):
    other = make_org("다른 조직")
    user, _ = make_member(org)
    kept = make_conversation(org, user)
    other_user, _ = make_member(other)
    Membership.objects.filter(org=other, user=other_user).update(revoked_at=timezone.now() - timedelta(days=60))
    revoked_in_other = make_conversation(other, other_user)
    # 같은 사용자가 이 조직에서는 철회됐고 다른 조직에서는 유효하다. 철회는 (조직, 사용자) 단위다.
    both, _ = make_member(org)
    Membership.objects.filter(org=org, user=both).update(revoked_at=timezone.now() - timedelta(days=60))
    from tests.factories import make_membership

    make_membership(other, both)
    gone = make_conversation(org, both)
    survives = make_conversation(other, both)

    cleanup.purge_revoked_conversations()

    assert Conversation.unscoped.filter(pk__in=[kept.pk, survives.pk]).count() == 2
    assert not Conversation.unscoped.filter(pk__in=[revoked_in_other.pk, gone.pk]).exists()


def test_the_query_record_of_a_revoked_member_stays(org):
    user, _ = revoked_member(org, 40)
    record = make_query_record(org, user)

    cleanup.purge_revoked_conversations()

    assert QueryRecord.objects.filter(pk=record.pk).exists()


def test_a_member_who_rejoined_after_being_selected_keeps_the_conversations(org, monkeypatch):
    user, conversation = revoked_member(org, 31)
    pairs = iter([[(org.id, user.id)], []])
    monkeypatch.setattr(cleanup, "_revoked_member_keys", lambda *args, **kwargs: next(pairs))
    Membership.objects.filter(org=org, user=user).update(revoked_at=None)  # 선택 뒤 재가입했다

    assert cleanup.purge_revoked_conversations() == 0
    assert Conversation.unscoped.filter(pk=conversation.pk).exists()


def test_conversations_of_one_member_are_purged_in_batches(org, settings):
    settings.CLEANUP_BATCH_SIZE = 2
    user, _ = revoked_member(org, 31)
    for _ in range(4):
        make_conversation(org, user)

    assert cleanup.purge_revoked_conversations() == 5
    assert Conversation.unscoped.filter(user=user).count() == 0


def test_running_the_revoked_purge_twice_changes_nothing_the_second_time(org):
    revoked_member(org, 31)

    assert cleanup.purge_revoked_conversations() == 1
    assert cleanup.purge_revoked_conversations() == 0


# --- 정리와 겹치는 쓰기(실제 연결 둘) ---


def _run_in_thread(call, results):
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


@pytest.mark.django_db(transaction=True)
def test_a_rejoin_that_is_still_open_when_the_purge_runs_keeps_the_conversations():
    org = make_org("재가입 경합")
    user, conversation = revoked_member(org, 31)
    results = []

    with transaction.atomic():
        Membership.objects.filter(org=org, user=user).update(revoked_at=None)  # 재가입 트랜잭션이 열려 있다(아직 커밋 전)
        thread = _run_in_thread(cleanup.purge_revoked_conversations, results)
        time.sleep(WAIT)
        assert thread.is_alive(), "정리가 멤버십 행을 기다리지 않았다"
    thread.join(timeout=30)

    assert results == [("ok", 0)]
    assert Conversation.unscoped.filter(pk=conversation.pk).exists()


@pytest.mark.django_db(transaction=True)
def test_a_visit_whose_generation_row_is_being_written_is_not_purged():
    org = make_org("방문 경합")
    visit, user, conversation = idle_visit(org, 25)
    results = []

    with transaction.atomic():
        make_in_progress(org, user, visit, client_ip="203.0.113.7")  # 질의 시작 트랜잭션이 열려 있다(아직 커밋 전)
        thread = _run_in_thread(cleanup.purge_idle_demo_visits, results)
        time.sleep(WAIT)
        assert thread.is_alive(), "정리가 방문 행을 기다리지 않았다"
    thread.join(timeout=30)

    assert results == [("ok", 0)]
    assert DemoVisit.objects.filter(pk=visit.pk).exists()
    assert Conversation.unscoped.filter(pk=conversation.pk).exists()


@pytest.mark.django_db(transaction=True)
def test_a_visit_that_is_touched_while_the_purge_waits_is_kept():
    org = make_org("방문 활동 경합")
    visit, _, conversation = idle_visit(org, 25)
    results = []

    with transaction.atomic():
        DemoVisit.objects.filter(pk=visit.pk).update(last_active_at=timezone.now())  # 질의 시작이 방문 활동 시각을 올렸다
        thread = _run_in_thread(cleanup.purge_idle_demo_visits, results)
        time.sleep(WAIT)
        assert thread.is_alive()
    thread.join(timeout=30)

    assert results == [("ok", 0)]
    assert Conversation.unscoped.filter(pk=conversation.pk).exists()


@pytest.mark.django_db(transaction=True)
def test_a_query_that_starts_while_the_visit_purge_deletes_the_visit_is_refused_as_an_expired_session():
    """방문 정리가 방문 행을 잠그고 지우는 중에 질의 시작이 끼면 FK 위반(500)이 아니라 만료된 시연 세션과 같은 401이다."""
    from rest_framework.exceptions import NotAuthenticated

    from answers.models import InProgressQuery
    from answers.service import start_query
    from conversations.subject import Subject

    org = make_org("질의 시작 경합")
    visit, user, _ = idle_visit(org, 25)
    subject = Subject(org.id, user.id, visit.id)
    results = []

    def runner():
        try:
            start_query(subject, question="가상 질문", conversation=None, scope_folder_id=None, client_ip="203.0.113.9", request_id="req-race")
            results.append(("ok", None))
        except BaseException as exc:
            results.append(("crash", exc))
        finally:
            connections.close_all()

    with transaction.atomic():
        with connections["default"].cursor() as cursor:
            cursor.execute("SELECT 1 FROM organizations_demovisit WHERE id = %s FOR UPDATE", [visit.id])
            cursor.execute("DELETE FROM organizations_demovisit WHERE id = %s", [visit.id])  # 방문 정리가 지우는 중이다(아직 커밋 전)
        thread = threading.Thread(target=runner)
        thread.start()
        time.sleep(WAIT)
        assert thread.is_alive(), "질의 시작이 방문 행을 기다리지 않았다"
    thread.join(timeout=30)

    assert len(results) == 1 and results[0][0] == "crash"
    assert isinstance(results[0][1], NotAuthenticated), repr(results[0][1])
    assert InProgressQuery.objects.count() == 0


# --- 항목별 실패 격리(리뷰 2): 한 방문·멤버의 DB 오류가 단계 전체를 막지 않고, 건너뛴 수가 결과에 드러난다 ---


def test_a_visit_that_fails_is_counted_and_the_other_visits_are_still_purged(org, monkeypatch):
    from django.db import IntegrityError

    first, _, _ = idle_visit(org, 40)
    second, _, _ = idle_visit(org, 30)
    real = cleanup._purge_visit

    def flaky(visit_id, cutoff):
        if visit_id == first.id:
            raise IntegrityError("가상의 예기치 않은 참조")
        return real(visit_id, cutoff)

    monkeypatch.setattr(cleanup, "_purge_visit", flaky)

    result = cleanup.purge_idle_demo_visits()

    assert (result, result.failed) == (1, 1)
    assert DemoVisit.objects.filter(pk=first.pk).exists() and not DemoVisit.objects.filter(pk=second.pk).exists()


def test_a_member_that_fails_is_counted_and_the_other_members_are_still_purged(org, monkeypatch):
    from django.db import OperationalError

    first_user, first = revoked_member(org, 50)
    _, second = revoked_member(org, 40)
    real = cleanup._purge_member

    def flaky(org_id, user_id, cutoff):
        if user_id == first_user.id:
            raise OperationalError("가상의 교착")
        return real(org_id, user_id, cutoff)

    monkeypatch.setattr(cleanup, "_purge_member", flaky)

    result = cleanup.purge_revoked_conversations()

    assert (result, result.failed) == (1, 1)
    assert Conversation.unscoped.filter(pk=first.pk).exists() and not Conversation.unscoped.filter(pk=second.pk).exists()
