"""작업 가져오기 경합(완료 조건 "워커 2개 동시 가져가기에서 사용자별 상한 초과 0"). 실제 PostgreSQL 트랜잭션과 연결 여러 개로 확인한다(모의 없음)."""

import threading

import pytest
from django.db import connection, connections, transaction

from library.documents.models import IndexJob
from library.indexing import queue
from tests.factories import make_org
from tests.index_helpers import queued_job, requester, running_job

pytestmark = pytest.mark.django_db(transaction=True)

ROUNDS = 30


@pytest.fixture
def org():
    return make_org("가상조직 경합")


def run_together(calls):
    barrier = threading.Barrier(len(calls))
    results = [None] * len(calls)

    def runner(index, call):
        try:
            barrier.wait()
            results[index] = call()
        except BaseException as exc:  # noqa: BLE001
            results[index] = exc
        finally:
            connections.close_all()

    threads = [threading.Thread(target=runner, args=(index, call)) for index, call in enumerate(calls)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    for result in results:
        if isinstance(result, BaseException):
            raise result
    return results


class OtherTransaction:
    """다른 연결에서 트랜잭션을 열어 둔 채 SQL 하나를 실행하고, 풀어 줄 때까지 커밋하지 않는다."""

    def __init__(self, sql, params=()):
        self.sql, self.params = sql, params
        self.locked, self.release = threading.Event(), threading.Event()
        self.thread = threading.Thread(target=self._run)

    def _run(self):
        try:
            with transaction.atomic(), connection.cursor() as cursor:
                cursor.execute(self.sql, self.params)
                self.locked.set()
                self.release.wait(timeout=30)
        finally:
            self.locked.set()
            connections.close_all()

    def __enter__(self):
        self.thread.start()
        assert self.locked.wait(timeout=10)
        return self

    def __exit__(self, *exc_info):
        self.release.set()
        self.thread.join(timeout=10)


def test_a_row_another_worker_holds_is_skipped_not_waited_for(org):
    user = requester(org)
    held = queued_job(org, user, minute=0)
    free = queued_job(org, requester(org), minute=1)

    with OtherTransaction("SELECT id FROM library_indexjob WHERE id = %s FOR UPDATE", [held.id]):
        claim = queue.claim_next("워커-1")

    assert claim.job_id == free.id


def test_a_user_whose_advisory_lock_another_worker_holds_is_skipped(org):
    busy_user = requester(org)
    other_user = requester(org)
    queued_job(org, busy_user, minute=0)
    others_job = queued_job(org, other_user, minute=1)

    with OtherTransaction("SELECT pg_advisory_xact_lock(hashtext(%s::text))", [busy_user.id]):
        claim = queue.claim_next("워커-1")
        nothing = queue.claim_next("워커-1")

    assert claim.job_id == others_job.id
    assert nothing is None
    assert queue.claim_next("워커-1") is not None  # 잠금이 풀리면 그 사용자의 작업도 가져간다


def test_two_workers_draining_the_queue_never_take_the_same_job(org):
    users = [requester(org) for _ in range(10)]
    for number, user in enumerate(users):
        queued_job(org, user, minute=number)
        queued_job(org, user, minute=100 + number)

    def drain(owner):
        def call():
            taken = []
            while (claim := queue.claim_next(owner)) is not None:
                taken.append(claim.job_id)
            return taken

        return call

    first, second = run_together([drain("워커-1"), drain("워커-2")])

    assert len(first) + len(second) == 20
    assert set(first).isdisjoint(second)
    assert set(IndexJob.objects.filter(status="RUNNING").values_list("attempt", flat=True)) == {1}


def test_two_workers_racing_for_the_last_slot_never_exceed_the_per_user_cap(org, settings):
    cap = settings.INDEX_JOBS_PER_USER_CONCURRENT
    for round_number in range(ROUNDS):
        user = requester(org)
        for number in range(cap - 1):
            running_job(org, user, expires_in=300, minute=number)
        queued_job(org, user, minute=50)
        queued_job(org, user, minute=51)

        results = run_together([lambda: queue.claim_next("워커-1"), lambda: queue.claim_next("워커-2")])

        running = IndexJob.objects.filter(requested_by_user=user, status="RUNNING").count()
        assert running == cap, f"라운드 {round_number}: 실행 중 {running}개(상한 {cap}), 가져간 작업 {[r and r.job_id for r in results]}"
        assert sum(result is not None for result in results) == 1


def test_a_stale_cap_check_is_repeated_after_the_users_lock_is_taken(org, settings):
    # 두 워커가 같은 사용자의 마지막 자리를 노릴 때, 한 워커가 후보를 읽은 뒤 다른 워커가 가져가기를 커밋하고 끝나는 순서를 그대로 만든다.
    # 후보를 읽을 때의 NOT EXISTS는 그 전 값이라 통과하고, 사용자 잠금을 잡은 뒤의 재검사만 이 가져가기를 막는다.
    cap = settings.INDEX_JOBS_PER_USER_CONCURRENT
    user = requester(org)
    for number in range(cap - 1):
        running_job(org, user, expires_in=300, minute=number)
    queued_job(org, user, minute=50)
    queued_job(org, user, minute=51)
    rival = []

    def other_worker_claims_in_between():
        thread = threading.Thread(target=lambda: (rival.append(queue.claim_next("워커-2")), connections.close_all()))
        thread.start()
        thread.join(timeout=30)

    mine = queue.claim_next("워커-1", _between_select_and_lock=other_worker_claims_in_between)

    assert rival[0] is not None
    assert mine is None
    assert IndexJob.objects.filter(requested_by_user=user, status="RUNNING").count() == cap
