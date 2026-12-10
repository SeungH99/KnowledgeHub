"""임대 연장 박동(시스템 아키텍처 5.3 "처리 중 임대를 주기적으로 연장"): 연장 주기가 지났을 때만 DB를 건드리고, 임대를 잃었으면 처리를 멈추게 한다."""

import pytest

from library.indexing import queue
from library.indexing.errors import LeaseLost
from library.indexing.heartbeat import Heartbeat
from tests.factories import make_org
from tests.index_helpers import queued_job, requester

pytestmark = pytest.mark.django_db


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


@pytest.fixture
def claim():
    org = make_org("가상조직 박동")
    queued_job(org, requester(org))
    return queue.claim_next("워커-1")


def test_a_beat_before_the_renewal_interval_does_not_touch_the_database(claim, monkeypatch):
    calls = []
    monkeypatch.setattr(queue, "extend_lease", lambda job_id, token: calls.append(job_id) or True)
    clock = Clock()
    beat = Heartbeat(claim, renew_seconds=30, clock=clock)

    clock.now += 29
    beat()

    assert calls == []


def test_a_beat_after_the_interval_extends_the_lease_and_restarts_the_interval(claim, monkeypatch):
    calls = []
    monkeypatch.setattr(queue, "extend_lease", lambda job_id, token: calls.append(job_id) or True)
    clock = Clock()
    beat = Heartbeat(claim, renew_seconds=30, clock=clock)

    clock.now += 31
    beat()
    clock.now += 10
    beat()
    clock.now += 21
    beat()

    assert calls == [claim.job_id, claim.job_id]


def test_a_refused_extension_stops_the_work_with_lease_lost(claim, monkeypatch):
    monkeypatch.setattr(queue, "extend_lease", lambda job_id, token: False)
    clock = Clock()
    beat = Heartbeat(claim, renew_seconds=30, clock=clock)

    clock.now += 31
    with pytest.raises(LeaseLost):
        beat()


def test_every_beat_that_extends_also_tells_the_liveness_hook(claim):
    clock, seen = Clock(), []
    beat = Heartbeat(claim, renew_seconds=30, clock=clock, on_beat=lambda: seen.append(1))

    clock.now += 31
    beat()

    assert seen == [1]


def test_the_real_extension_runs_against_the_database(claim, settings):
    from django.utils import timezone
    import datetime

    from library.documents.models import IndexJob

    IndexJob.objects.filter(pk=claim.job_id).update(lease_expires_at=timezone.now() + datetime.timedelta(seconds=1))
    clock = Clock()
    beat = Heartbeat(claim, renew_seconds=30, clock=clock)

    clock.now += 31
    beat()

    assert IndexJob.objects.get(pk=claim.job_id).lease_expires_at > timezone.now() + datetime.timedelta(seconds=settings.INDEX_LEASE_SECONDS - 5)
