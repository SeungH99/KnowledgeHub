"""작업 가져오기와 임대(시스템 아키텍처 5.3, ERD 4절 "작업 가져오기", OPEN-07·12, 확장 D27·D48)."""

import datetime
import uuid

import pytest
from django.utils import timezone

from library.documents.models import DocumentVersion, IndexJob
from library.indexing import queue
from tests.document_helpers import make_document, make_version
from tests.factories import make_org
from tests.index_helpers import queued_job, requester, running_job

pytestmark = pytest.mark.django_db


@pytest.fixture
def org():
    return make_org("가상조직 큐")


@pytest.fixture
def user(org):
    return requester(org)


def test_an_empty_queue_gives_nothing(org):
    assert queue.claim_next("워커-1") is None


def test_the_oldest_queued_job_is_claimed_first(org, user):
    later = queued_job(org, user, minute=5)
    earlier = queued_job(org, user, minute=1)

    claim = queue.claim_next("워커-1")

    assert claim.job_id == earlier.id
    assert IndexJob.objects.get(pk=later.id).status == "QUEUED"


def test_claiming_leases_the_job_and_counts_the_attempt(org, user, settings):
    job = queued_job(org, user)
    before = timezone.now()

    claim = queue.claim_next("워커-1")

    job.refresh_from_db()
    assert (job.status, job.attempt, job.lease_owner) == ("RUNNING", 1, "워커-1")
    assert job.lease_token == claim.token
    assert before + datetime.timedelta(seconds=settings.INDEX_LEASE_SECONDS - 5) < job.lease_expires_at
    assert job.lease_expires_at < timezone.now() + datetime.timedelta(seconds=settings.INDEX_LEASE_SECONDS + 5)
    assert job.started_at is not None
    assert (claim.org_id, claim.document_id, claim.version_id, claim.user_id, claim.kind, claim.attempt) == (
        job.org_id,
        job.document_id,
        job.version_id,
        job.requested_by_user_id,
        "INITIAL",
        1,
    )


def test_claiming_moves_a_validated_version_to_indexing_but_leaves_an_active_one(org, user):
    fresh = queued_job(org, user)
    active_document = make_document(org, user=user)
    active_version = make_version(active_document, user, status="ACTIVE", activated_at=timezone.now())
    from tests.document_helpers import make_job

    reindex = make_job(active_version, user, kind="REINDEX")

    queue.claim_next("워커-1")
    queue.claim_next("워커-1")

    assert DocumentVersion.objects.get(pk=fresh.version_id).status == "INDEXING"
    assert DocumentVersion.objects.get(pk=active_version.id).status == "ACTIVE"
    assert IndexJob.objects.get(pk=reindex.id).status == "RUNNING"


@pytest.mark.parametrize("status", ["READY", "FAILED"])
def test_finished_jobs_are_never_claimed(org, user, status):
    job = queued_job(org, user)
    IndexJob.objects.filter(pk=job.id).update(status=status, finished_at=timezone.now(), failure_code="INTERNAL_ERROR" if status == "FAILED" else None)

    assert queue.claim_next("워커-1") is None


# --- 임대 만료와 최대 시도 ---


def test_a_running_job_with_a_live_lease_is_left_alone(org, user):
    running_job(org, user, expires_in=60)

    assert queue.claim_next("워커-1") is None


def test_an_expired_lease_is_taken_over_with_a_new_token_and_one_more_attempt(org, user):
    job = running_job(org, user, expires_in=-5, attempt=1)
    old_token = job.lease_token

    claim = queue.claim_next("워커-2")

    job.refresh_from_db()
    assert claim.job_id == job.id
    assert job.lease_token == claim.token != old_token
    assert (job.attempt, job.lease_owner, job.status) == (2, "워커-2", "RUNNING")


def test_a_job_that_reached_the_maximum_attempts_is_closed_as_worker_lost(org, user, settings):
    job = running_job(org, user, expires_in=-5, attempt=settings.INDEX_MAX_ATTEMPTS)
    DocumentVersion.objects.filter(pk=job.version_id).update(status="INDEXING")

    claim = queue.claim_next("워커-1")

    job.refresh_from_db()
    assert claim is None
    assert (job.status, job.failure_code, job.next_action) == ("FAILED", "WORKER_LOST", "CONTACT_OPERATOR")
    assert job.finished_at is not None
    version = DocumentVersion.objects.get(pk=job.version_id)
    assert (version.status, version.failure_code) == ("FAILED", "WORKER_LOST")


def test_closing_a_lost_job_goes_on_to_the_next_job_in_the_same_call(org, user, settings):
    lost = running_job(org, user, expires_in=-5, attempt=settings.INDEX_MAX_ATTEMPTS, minute=0)
    healthy = queued_job(org, user, minute=1)

    claim = queue.claim_next("워커-1")

    assert claim.job_id == healthy.id
    assert IndexJob.objects.get(pk=lost.id).failure_code == "WORKER_LOST"


def test_a_lost_reindex_job_does_not_fail_the_version_that_is_still_active(org, user, settings):
    document = make_document(org, user=user)
    version = make_version(document, user, status="ACTIVE", activated_at=timezone.now())
    from tests.document_helpers import make_job

    job = make_job(version, user, kind="REINDEX", status="RUNNING", attempt=settings.INDEX_MAX_ATTEMPTS)
    IndexJob.objects.filter(pk=job.pk).update(lease_expires_at=timezone.now() - datetime.timedelta(seconds=5))

    queue.claim_next("워커-1")

    assert IndexJob.objects.get(pk=job.pk).failure_code == "WORKER_LOST"
    assert DocumentVersion.objects.get(pk=version.id).status == "ACTIVE"


# --- 사용자별 동시 작업 상한(확장 D27·D48) ---


def test_a_user_at_the_cap_is_skipped_and_the_next_users_job_runs(org, user, settings):
    other = requester(org)
    for number in range(settings.INDEX_JOBS_PER_USER_CONCURRENT):
        running_job(org, user, expires_in=60, minute=number)
    queued_job(org, user, minute=10)
    others_job = queued_job(org, other, minute=20)

    claim = queue.claim_next("워커-1")

    assert claim.job_id == others_job.id


def test_running_jobs_with_expired_leases_do_not_count_toward_the_cap(org, user, settings):
    for number in range(settings.INDEX_JOBS_PER_USER_CONCURRENT):
        running_job(org, user, expires_in=-30, attempt=1, minute=number)
    waiting = queued_job(org, user, minute=10)

    claim = queue.claim_next("워커-1")

    # 만료된 두 작업(더 오래됨)이 먼저 다시 잡히고, 그 둘은 이 사용자의 실행 수에 세지 않는다.
    assert claim is not None
    assert claim.job_id != waiting.id


def test_the_cap_is_per_requesting_user_not_per_organization(org, settings):
    first, second = requester(org), requester(org)
    for number in range(settings.INDEX_JOBS_PER_USER_CONCURRENT):
        running_job(org, first, expires_in=60, minute=number)
    mine = queued_job(org, second, minute=30)

    assert queue.claim_next("워커-1").job_id == mine.id


def test_two_hundred_jobs_of_one_user_do_not_starve_another_admin(org, user, settings):
    # 묶음 상한은 50개라 한 사용자가 묶음 여러 개로 200개를 쌓을 수 있다(묶음 4개).
    for number in range(200):
        queued_job(org, user, minute=number)
    other = requester(org)
    others_job = queued_job(org, other, minute=500)

    claims = [queue.claim_next("워커-1") for _ in range(settings.INDEX_JOBS_PER_USER_CONCURRENT + 1)]

    assert claims[-1].job_id == others_job.id
    assert {claim.user_id for claim in claims[:-1]} == {user.id}
    assert queue.claim_next("워커-1") is None  # 200개를 쌓은 사용자는 상한이 차 있고 다른 관리자 작업은 이미 가져갔다


# --- 임대 연장 ---


def test_extending_moves_the_expiry_when_the_token_matches(org, user, settings):
    queued_job(org, user)
    claim = queue.claim_next("워커-1")
    IndexJob.objects.filter(pk=claim.job_id).update(lease_expires_at=timezone.now() + datetime.timedelta(seconds=1))

    assert queue.extend_lease(claim.job_id, claim.token) is True

    job = IndexJob.objects.get(pk=claim.job_id)
    assert job.lease_expires_at > timezone.now() + datetime.timedelta(seconds=settings.INDEX_LEASE_SECONDS - 5)


def test_extending_with_a_stale_token_is_refused(org, user):
    queued_job(org, user)
    claim = queue.claim_next("워커-1")

    assert queue.extend_lease(claim.job_id, uuid.uuid4()) is False


def test_extending_a_job_another_worker_took_over_is_refused(org, user):
    job = running_job(org, user, expires_in=-5)
    old_token = job.lease_token
    queue.claim_next("워커-2")

    assert queue.extend_lease(job.id, old_token) is False


def test_extending_a_finished_job_is_refused(org, user):
    queued_job(org, user)
    claim = queue.claim_next("워커-1")
    IndexJob.objects.filter(pk=claim.job_id).update(status="READY", finished_at=timezone.now())

    assert queue.extend_lease(claim.job_id, claim.token) is False


# --- 리뷰 지적 4·5: WORKER_LOST로 닫을 때 버전 처리는 다른 실패 닫기와 같다(목표면 FAILED, 밀렸거나 문서가 지워졌으면 DISCARDED) ---


def lost_job_of(org, user, settings, **extra):
    job = running_job(org, user, expires_in=-5, attempt=settings.INDEX_MAX_ATTEMPTS, **extra)
    DocumentVersion.objects.filter(pk=job.version_id).update(status="INDEXING")
    return job


def test_a_lost_job_that_is_no_longer_the_target_discards_its_version_like_every_other_close(org, user, settings):
    from library.documents.models import Document

    job = lost_job_of(org, user, settings)
    Document.objects.filter(pk=job.document_id).update(target_index_job_id=None)

    queue.claim_next("워커-1")

    version = DocumentVersion.objects.get(pk=job.version_id)
    assert (IndexJob.objects.get(pk=job.pk).failure_code, version.status) == ("WORKER_LOST", "DISCARDED")


def test_a_lost_job_of_a_deleted_document_discards_its_version_instead_of_leaving_it_indexing(org, user, settings):
    from library.documents.models import Document

    job = lost_job_of(org, user, settings)
    Document.objects.filter(pk=job.document_id).update(deleted_at=timezone.now(), target_index_job_id=None)

    queue.claim_next("워커-1")

    assert DocumentVersion.objects.get(pk=job.version_id).status == "DISCARDED"


def test_a_lost_job_that_is_still_the_target_fails_its_version(org, user, settings):
    job = lost_job_of(org, user, settings)

    queue.claim_next("워커-1")

    version = DocumentVersion.objects.get(pk=job.version_id)
    assert (version.status, version.failure_code) == ("FAILED", "WORKER_LOST")
