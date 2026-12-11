"""진행 중 표시와 429 순서(시스템 아키텍처 4.1·4.2, ERD 3.2, eng 2회차 D8·D13, eng 3회차 D23).

삽입 전에 이 사용자·방문의 진행 중 행을 먼저 확인해 있으면 `GENERATION_IN_PROGRESS`, 없을 때만 IP당 1건·시연 전체 상한(advisory lock으로 묶은 확인과
삽입)에 걸리면 `APP_RATE_LIMITED`다. 같은 방문·같은 IP의 두 번째 요청은 늘 `GENERATION_IN_PROGRESS`다.
"""

import threading
from datetime import timedelta

import pytest
from django.db import connections, transaction
from django.utils import timezone

from answers.inprogress import begin, end, reclaim_expired
from answers.models import InProgressQuery
from config.api_exceptions import ProblemError
from conversations.subject import Subject
from organizations.models import Role, User
from tests.answers_helpers import make_in_progress
from tests.conversation_helpers import make_member, make_visit
from tests.factories import make_org

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def demo_limit(settings):
    settings.DEMO_MAX_CONCURRENT_GENERATIONS = 2


@pytest.fixture
def org():
    return make_org("가상조직")


def member_subject(org):
    user, _ = make_member(org)
    return Subject(org.id, user.id, None)


def demo_subject(org, user=None):
    if user is None:
        user, _ = make_member(org, Role.DEMO)
    return Subject(org.id, user.id, make_visit(org, user).id)


def rejected(subject, ip="10.0.0.1"):
    with pytest.raises(ProblemError) as caught:
        with transaction.atomic():
            begin(subject, ip)
    assert caught.value.problem_code == "RATE_LIMITED"
    return caught.value.extra["reason"], caught.value.headers


def test_a_member_gets_one_row_and_a_second_request_is_generation_in_progress(org):
    subject = member_subject(org)

    with transaction.atomic():
        row = begin(subject, "10.0.0.1")

    assert (row.org_id, row.user_id, row.demo_visit_id) == (org.id, subject.user_id, None)
    assert row.expires_at > timezone.now()
    reason, headers = rejected(subject)
    assert reason == "GENERATION_IN_PROGRESS" and int(headers["Retry-After"]) > 0


def test_members_do_not_block_each_other_and_their_ip_is_not_counted(org):
    first, second = member_subject(org), member_subject(org)

    with transaction.atomic():
        begin(first, "10.0.0.1")
        begin(second, "10.0.0.1")

    assert InProgressQuery.objects.count() == 2


def test_ending_the_row_lets_the_same_user_start_again(org):
    subject = member_subject(org)
    with transaction.atomic():
        row = begin(subject, "10.0.0.1")

    end(row.id)

    with transaction.atomic():
        begin(subject, "10.0.0.1")
    assert InProgressQuery.objects.count() == 1


def test_ending_a_row_twice_is_harmless(org):
    subject = member_subject(org)
    with transaction.atomic():
        row = begin(subject, "10.0.0.1")

    end(row.id)
    end(row.id)

    assert not InProgressQuery.objects.exists()


def test_an_expired_row_of_the_same_user_is_replaced_not_blocking(org):
    subject = member_subject(org)
    stale = make_in_progress(org, User.objects.get(pk=subject.user_id), expired=True)

    with transaction.atomic():
        row = begin(subject, "10.0.0.1")

    assert row.id != stale.id
    assert InProgressQuery.objects.count() == 1


def test_a_demo_visit_has_one_row_and_a_second_request_is_generation_in_progress(org):
    subject = demo_subject(org)
    with transaction.atomic():
        begin(subject, "10.0.0.1")

    assert rejected(subject, "10.0.0.2")[0] == "GENERATION_IN_PROGRESS"


def test_the_same_visit_from_the_same_ip_is_still_generation_in_progress_not_app_rate_limited(org):
    # D23: 진행 중 행 확인이 IP당 1건보다 먼저다.
    subject = demo_subject(org)
    with transaction.atomic():
        begin(subject, "10.0.0.1")

    assert rejected(subject, "10.0.0.1")[0] == "GENERATION_IN_PROGRESS"


def test_another_visit_from_the_same_ip_is_app_rate_limited(org):
    first = demo_subject(org)
    with transaction.atomic():
        begin(first, "10.0.0.1")

    reason, headers = rejected(demo_subject(org), "10.0.0.1")

    assert reason == "APP_RATE_LIMITED" and int(headers["Retry-After"]) > 0


def test_two_visits_of_one_demo_account_from_different_ips_run_together(org):
    user, _ = make_member(org, Role.DEMO)
    with transaction.atomic():
        begin(demo_subject(org, user), "10.0.0.1")
        begin(demo_subject(org, user), "10.0.0.2")

    assert InProgressQuery.objects.count() == 2


def test_the_demo_wide_limit_refuses_the_next_visit_as_app_rate_limited(org):
    with transaction.atomic():
        begin(demo_subject(org), "10.0.0.1")
        begin(demo_subject(org), "10.0.0.2")

    assert rejected(demo_subject(org), "10.0.0.3")[0] == "APP_RATE_LIMITED"


def test_member_rows_do_not_count_toward_the_demo_wide_limit(org):
    for _ in range(3):
        with transaction.atomic():
            begin(member_subject(org), "10.0.0.9")

    with transaction.atomic():
        begin(demo_subject(org), "10.0.0.1")


def test_expired_demo_rows_do_not_count_toward_the_limits(org):
    for index in range(2):
        user, _ = make_member(org, Role.DEMO)
        make_in_progress(org, user, make_visit(org, user), client_ip=f"10.0.1.{index}", expired=True)

    with transaction.atomic():
        begin(demo_subject(org), "10.0.1.0")  # 같은 IP의 만료된 행도 걸리지 않는다

    assert InProgressQuery.objects.count() == 1


def test_reclaim_removes_only_expired_rows(org):
    live = make_in_progress(org, make_member(org)[0])
    make_in_progress(org, make_member(org)[0], expired=True)

    assert reclaim_expired() == 1

    assert list(InProgressQuery.objects.values_list("id", flat=True)) == [live.id]


def run_threads(targets):
    outcomes = []

    def wrap(target):
        def run():
            try:
                with transaction.atomic():
                    target()
                outcomes.append("ok")
            except ProblemError as error:
                outcomes.append(error.extra["reason"])
            except BaseException as exc:  # noqa: BLE001
                outcomes.append(repr(exc))
            finally:
                connections.close_all()

        return run

    threads = [threading.Thread(target=wrap(target)) for target in targets]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(20)
    return outcomes


@pytest.mark.django_db(transaction=True)
def test_concurrent_demo_starts_never_pass_the_demo_wide_limit(org):
    subjects = [demo_subject(org) for _ in range(6)]

    outcomes = run_threads([lambda s=s, n=n: begin(s, f"10.0.2.{n}") for n, s in enumerate(subjects)])

    assert sorted(outcomes) == ["APP_RATE_LIMITED"] * 4 + ["ok"] * 2
    assert InProgressQuery.objects.count() == 2


@pytest.mark.django_db(transaction=True)
def test_two_simultaneous_requests_of_one_member_leave_one_row_and_one_generation_in_progress(org):
    subject = member_subject(org)

    outcomes = run_threads([lambda: begin(subject, "10.0.3.1")] * 2)

    assert sorted(outcomes) == ["GENERATION_IN_PROGRESS", "ok"]
    assert InProgressQuery.objects.count() == 1


@pytest.mark.django_db(transaction=True)
def test_two_simultaneous_requests_of_one_demo_visit_leave_one_row_and_one_generation_in_progress(org):
    subject = demo_subject(org)

    outcomes = run_threads([lambda: begin(subject, "10.0.4.1")] * 2)

    assert sorted(outcomes) == ["GENERATION_IN_PROGRESS", "ok"]


def test_an_expired_row_older_than_its_window_is_gone_after_reclaim(org):
    make_in_progress(org, make_member(org)[0], expired=True)
    assert InProgressQuery.objects.filter(expires_at__lt=timezone.now() - timedelta(minutes=30)).count() == 1
    reclaim_expired()
    assert not InProgressQuery.objects.exists()


def test_the_app_limit_gate_runs_only_after_the_own_in_progress_check(org):
    subject = member_subject(org)
    with transaction.atomic():
        begin(subject, "10.0.0.1")
    calls = []

    with pytest.raises(ProblemError) as caught:
        with transaction.atomic():
            begin(subject, "10.0.0.1", gate=lambda: calls.append(1) or False)

    assert caught.value.extra["reason"] == "GENERATION_IN_PROGRESS" and calls == []


def test_a_closed_gate_is_app_rate_limited_and_writes_nothing(org):
    with pytest.raises(ProblemError) as caught:
        with transaction.atomic():
            begin(member_subject(org), "10.0.0.1", gate=lambda: False)

    assert caught.value.extra["reason"] == "APP_RATE_LIMITED"
    assert not InProgressQuery.objects.exists()
