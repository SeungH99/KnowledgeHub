"""매일 정리의 멱등 기록 몫(이슈 10이 이 이슈로 미룬 정리, 보존 기간은 잠정 7일): 보존 기간이 지난 `IdempotencyRecord`를 지운다."""

import threading
import time
import uuid
from datetime import timedelta

import pytest
from django.db import connections, transaction
from django.utils import timezone

from idempotency import cleanup
from idempotency.models import IdempotencyRecord
from tests.document_helpers import make_member_user
from tests.factories import make_org

pytestmark = pytest.mark.django_db

WAIT = 0.8


def record(org, user, days):
    made = IdempotencyRecord.objects.create(
        org=org, user=user, operation="documents.autosave", target_key=str(uuid.uuid4()), key=uuid.uuid4(),
        request_hash="0" * 64, response_status=200, response_body={"ok": True},
    )
    IdempotencyRecord.objects.filter(pk=made.pk).update(created_at=timezone.now() - timedelta(days=days))
    return made


@pytest.fixture
def org():
    return make_org("정리 조직")


@pytest.fixture
def user(org):
    return make_member_user(org)


def test_a_record_older_than_8_days_is_deleted_and_one_of_6_days_stays(org, user):
    old, recent = record(org, user, 8), record(org, user, 6)

    assert cleanup.purge_expired_records() == 1
    assert list(IdempotencyRecord.objects.values_list("pk", flat=True)) == [recent.pk]
    assert not IdempotencyRecord.objects.filter(pk=old.pk).exists()


def test_records_are_purged_in_batches_and_a_second_run_changes_nothing(org, user, settings):
    settings.CLEANUP_BATCH_SIZE = 2
    for _ in range(5):
        record(org, user, 30)
    kept = record(org, user, 1)

    assert cleanup.purge_expired_records() == 5
    assert cleanup.purge_expired_records() == 0
    assert list(IdempotencyRecord.objects.values_list("pk", flat=True)) == [kept.pk]


@pytest.mark.django_db(transaction=True)
def test_a_record_that_a_request_is_replaying_is_skipped_without_waiting():
    org = make_org("재생 경합")
    user = make_member_user(org)
    busy, idle = record(org, user, 30), record(org, user, 30)
    results = []

    def runner():
        try:
            results.append(("ok", cleanup.purge_expired_records()))
        except BaseException as exc:
            results.append(("crash", exc))
        finally:
            connections.close_all()

    with transaction.atomic():
        IdempotencyRecord.objects.select_for_update().get(pk=busy.pk)  # 같은 키의 요청이 이 행을 잡고 재생하는 중이다
        thread = threading.Thread(target=runner)
        thread.start()
        thread.join(timeout=30)

    assert results == [("ok", 1)]  # 기다리지 않고 건너뛴다. 정리가 요청을 막지 않는다
    assert IdempotencyRecord.objects.filter(pk=busy.pk).exists()
    assert not IdempotencyRecord.objects.filter(pk=idle.pk).exists()
