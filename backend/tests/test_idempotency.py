"""멱등 요청 서비스: 202 응답 저장과 재생, 같은 키 다른 요청 409(KH02 일부, API 명세서 8절, ERD 2.4)."""

import threading
import uuid

import pytest
from django.db import IntegrityError, connections, transaction

from idempotency.models import IdempotencyRecord
from idempotency.service import canonical_request_hash
from organizations.models import Department, Role
from tests import scoped_urls
from tests.api_client import body, csrf_token, logged_in_client, post
from tests.factories import make_membership, make_org, make_user

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.scoped_urls")]


@pytest.fixture(autouse=True)
def clear_work_log():
    scoped_urls.WORK_LOG.clear()
    scoped_urls.LOCK_TIMEOUTS.clear()


@pytest.fixture
def admin():
    org = make_org()
    user = make_user("boss")
    make_membership(org, user, Role.ADMIN)
    return org, user, logged_in_client("boss")


def accept(client, org, key, name="첫째", **headers):
    extra = {f"HTTP_{k.upper().replace('-', '_')}": v for k, v in headers.items()}
    if key is not None:
        extra["HTTP_IDEMPOTENCY_KEY"] = str(key)
    return post(client, f"/api/v1/organizations/{org.id}/accept/", {"name": name}, csrf_token(client), **extra)


def test_first_request_runs_the_work_and_stores_the_202_response(admin):
    org, user, client = admin
    key = uuid.uuid4()

    response = accept(client, org, key)

    assert response.status_code == 202
    assert body(response) == {"accepted": 1}
    record = IdempotencyRecord.objects.get(org=org, user=user, key=key)
    assert (record.response_status, record.response_body) == (202, {"accepted": 1})
    assert (record.operation, record.target_key) == ("things.create", "collection")


def test_same_key_and_same_request_replays_the_202_without_running_the_work_again(admin):
    org, _, client = admin
    key = uuid.uuid4()
    first = accept(client, org, key)

    second = accept(client, org, key)

    assert second.status_code == 202
    assert body(second) == body(first)
    assert len(scoped_urls.WORK_LOG) == 1
    assert Department.objects.filter(org=org).count() == 1
    assert IdempotencyRecord.objects.filter(key=key).count() == 1


def test_json_key_order_does_not_change_the_request_hash():
    one = canonical_request_hash("POST", "op", "collection", {"a": 1, "b": [1, 2]})
    two = canonical_request_hash("POST", "op", "collection", {"b": [1, 2], "a": 1})

    assert one == two


@pytest.mark.parametrize(
    "other",
    [
        ("PUT", "op", "collection", {"a": 1}),
        ("POST", "other-op", "collection", {"a": 1}),
        ("POST", "op", "other-target", {"a": 1}),
        ("POST", "op", "collection", {"a": 2}),
    ],
)
def test_method_operation_target_and_content_all_change_the_request_hash(other):
    assert canonical_request_hash("POST", "op", "collection", {"a": 1}) != canonical_request_hash(*other)


def test_same_key_with_a_different_request_is_409_and_keeps_the_original(admin):
    org, user, client = admin
    key = uuid.uuid4()
    original = accept(client, org, key, name="첫째")

    conflict = accept(client, org, key, name="다른 내용")

    assert conflict.status_code == 409
    assert conflict["Content-Type"] == "application/problem+json"
    assert body(conflict)["code"] == "IDEMPOTENCY_KEY_CONFLICT"
    assert len(scoped_urls.WORK_LOG) == 1
    record = IdempotencyRecord.objects.get(key=key)
    assert (record.response_status, record.response_body) == (202, body(original))
    assert body(accept(client, org, key, name="첫째")) == body(original)


def test_the_conflict_response_does_not_echo_the_key(admin):
    org, _, client = admin
    key = uuid.uuid4()
    accept(client, org, key)

    conflict = accept(client, org, key, name="다른 내용")

    assert str(key) not in conflict.content.decode()


def test_same_key_for_another_target_is_a_new_request(admin):
    org, _, client = admin
    key = uuid.uuid4()
    accept(client, org, key, **{"X-Target": "folder-a"})

    second = accept(client, org, key, **{"X-Target": "folder-b"})

    assert second.status_code == 202
    assert len(scoped_urls.WORK_LOG) == 2


def test_same_key_from_another_user_or_organization_is_independent(admin):
    org, _, client = admin
    key = uuid.uuid4()
    accept(client, org, key)
    other_org, other_user = make_org(), make_user("second")
    make_membership(other_org, other_user, Role.ADMIN)
    make_membership(org, other_user, Role.ADMIN)

    by_other_user = accept(logged_in_client("second"), org, key)
    in_other_org = accept(logged_in_client("second"), other_org, key)

    assert by_other_user.status_code == in_other_org.status_code == 202
    assert len(scoped_urls.WORK_LOG) == 3


# 버전 1 UUID는 고정값으로 둔다. 시험 이름(매개변수)이 수집 때마다 달라지면 pytest-xdist 작업자끼리 수집 목록이 달라 실행이 멈춘다.
V1_UUID = "6ba7b810-9dad-11d1-80b4-00c04fd430c8"


@pytest.mark.parametrize("key", [None, "not-a-uuid", V1_UUID, "0" * 32])
def test_missing_or_non_v4_key_is_400_invalid_input(admin, key):
    org, _, client = admin

    response = accept(client, org, key)

    assert response.status_code == 400
    assert body(response)["code"] == "INVALID_INPUT"
    assert body(response)["errors"][0]["field"] == "Idempotency-Key"
    assert not scoped_urls.WORK_LOG


@pytest.mark.parametrize("status", [200, 201, 202])
def test_success_statuses_are_stored_and_replayed(admin, status):
    org, _, client = admin
    key = uuid.uuid4()
    first = accept(client, org, key, **{"X-Work-Status": str(status)})

    second = accept(client, org, key, **{"X-Work-Status": str(status)})

    assert first.status_code == second.status_code == status
    assert len(scoped_urls.WORK_LOG) == 1


def test_rejected_work_stores_nothing_and_the_key_can_be_used_again(admin):
    org, _, client = admin
    key = uuid.uuid4()

    rejected = accept(client, org, key, **{"X-Work-Fail": "invalid"})
    retry = accept(client, org, key)

    assert rejected.status_code == 400
    assert retry.status_code == 202
    assert IdempotencyRecord.objects.filter(key=key).count() == 1
    assert Department.objects.filter(org=org).count() == 1  # 거절된 시도의 부수 효과는 되돌려졌다


def test_a_business_409_is_stored_and_replayed_without_running_the_work_again(admin):
    org, _, client = admin
    key = uuid.uuid4()

    first = accept(client, org, key, **{"X-Work-Fail": "conflict"})
    # 같은 키로 다시 보내면 일이 이제 성공할 수 있어도 저장된 409를 그대로 재생한다.
    second = accept(client, org, key)

    assert first.status_code == second.status_code == 409
    assert first["Content-Type"] == second["Content-Type"] == "application/problem+json"
    assert body(first)["code"] == body(second)["code"] == "FOLDER_NAME_CONFLICT"
    assert len(scoped_urls.WORK_LOG) == 1
    assert Department.objects.filter(org=org).count() == 0  # 거절된 시도의 부수 효과는 되돌려졌다
    record = IdempotencyRecord.objects.get(key=key)
    assert (record.response_status, record.response_body["code"]) == (409, "FOLDER_NAME_CONFLICT")


def test_a_replayed_409_carries_the_current_request_id(admin):
    org, _, client = admin
    key = uuid.uuid4()
    first = accept(client, org, key, **{"X-Work-Fail": "conflict"})

    second = accept(client, org, key)

    assert body(first)["request_id"] == first["X-Request-ID"]
    assert body(second)["request_id"] == second["X-Request-ID"] != first["X-Request-ID"]


def test_a_stored_409_replays_only_for_the_same_request(admin):
    org, _, client = admin
    key = uuid.uuid4()
    accept(client, org, key, **{"X-Work-Fail": "conflict"}, name="첫째")

    other = accept(client, org, key, name="다른 내용")

    assert other.status_code == 409
    assert body(other)["code"] == "IDEMPOTENCY_KEY_CONFLICT"


def test_other_business_errors_are_still_not_stored(admin):
    org, _, client = admin
    key = uuid.uuid4()

    rejected = accept(client, org, key, **{"X-Work-Fail": "forbidden"})
    retry = accept(client, org, key)

    assert rejected.status_code == 403
    assert retry.status_code == 202
    assert IdempotencyRecord.objects.filter(key=key).count() == 1


def test_a_replay_after_the_membership_is_revoked_is_not_served(admin):
    from django.utils import timezone

    from organizations.models import Membership

    org, user, client = admin
    key = uuid.uuid4()
    accept(client, org, key)

    Membership.objects.filter(org=org, user=user).update(revoked_at=timezone.now())

    replay = accept(client, org, key)
    assert replay.status_code == 404
    assert body(replay)["code"] == "NOT_FOUND"


def test_the_work_runs_with_a_lock_timeout(admin, settings):
    org, _, client = admin

    accept(client, org, uuid.uuid4())

    assert scoped_urls.LOCK_TIMEOUTS == [settings.WRITE_LOCK_TIMEOUT]


def test_the_database_accepts_202_and_rejects_other_statuses():
    org, user = make_org(), make_user()
    make_membership(org, user, Role.ADMIN)

    def create(status, response_body):
        return IdempotencyRecord.objects.create(
            org=org,
            user=user,
            operation="op",
            target_key="collection",
            key=uuid.uuid4(),
            request_hash="0" * 64,
            response_status=status,
            response_body=response_body,
        )

    for status in (200, 201, 202, 409):
        create(status, {"ok": True})
    for status, response_body in ((400, {"x": 1}), (500, {"x": 1}), (202, None), (None, {"x": 1})):
        with pytest.raises(IntegrityError), transaction.atomic():
            create(status, response_body)


def test_a_record_needs_a_membership_of_the_same_organization():
    org, other = make_org(), make_org()
    user = make_user()
    make_membership(other, user, Role.ADMIN)

    with pytest.raises(IntegrityError):
        IdempotencyRecord.objects.create(
            org=org, user=user, operation="op", target_key="collection", key=uuid.uuid4(), request_hash="0" * 64
        )


@pytest.mark.django_db(transaction=True)
def test_two_simultaneous_requests_with_the_same_key_run_the_work_once():
    org, user = make_org(), make_user("boss")
    make_membership(org, user, Role.ADMIN)
    clients = [logged_in_client("boss"), logged_in_client("boss")]
    tokens = [csrf_token(c) for c in clients]
    key = uuid.uuid4()
    responses = []

    def send(client, token):
        try:
            responses.append(
                post(
                    client,
                    f"/api/v1/organizations/{org.id}/accept/",
                    {"name": "동시"},
                    token,
                    HTTP_IDEMPOTENCY_KEY=str(key),
                    HTTP_X_WORK_DELAY="0.5",
                )
            )
        finally:
            connections.close_all()

    threads = [threading.Thread(target=send, args=(c, t)) for c, t in zip(clients, tokens)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert [r.status_code for r in responses] == [202, 202]
    assert body(responses[0]) == body(responses[1])
    assert len(scoped_urls.WORK_LOG) == 1
    assert IdempotencyRecord.objects.filter(key=key).count() == 1
