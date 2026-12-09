"""로그인과 시연 로그인의 IP당 요청 제한(API 명세서 9절 429 RATE_LIMITED, Retry-After)."""

import pytest
from django.contrib.sessions.models import Session

from organizations.models import DemoVisit, Role
from tests.api_client import body, csrf_token, login, new_client, post
from tests.factories import make_membership, make_org, make_user

pytestmark = pytest.mark.django_db

DEMO_URL = "/api/v1/auth/demo-login/"


@pytest.fixture(autouse=True)
def small_limits(settings):
    settings.THROTTLE_RATES = {"login": "3/min", "demo_login": "3/min"}


@pytest.fixture
def demo_account(settings):
    settings.DEMO_LOGIN_ENABLED = True
    user = make_user("demo-purchasing")
    user.set_unusable_password()
    user.save()
    make_membership(make_org("새봄유통"), user, Role.DEMO)
    return user


def demo_login(client, REMOTE_ADDR="127.0.0.1", **extra):
    return post(client, DEMO_URL, {"account": "demo-purchasing"}, csrf_token(client), REMOTE_ADDR=REMOTE_ADDR, **extra)


def attempt_login(client, REMOTE_ADDR="127.0.0.1", **extra):
    token = csrf_token(client)
    return post(
        client, "/api/v1/auth/login/", {"username": "hana", "password": "wrong"}, token, REMOTE_ADDR=REMOTE_ADDR, **extra
    )


def test_login_over_the_limit_is_a_429_problem_with_retry_after():
    client = new_client()
    assert [attempt_login(client).status_code for _ in range(3)] == [401, 401, 401]

    response = attempt_login(client)

    assert response.status_code == 429
    assert response["Content-Type"] == "application/problem+json"
    data = body(response)
    assert (data["status"], data["code"]) == (429, "RATE_LIMITED")
    assert data["type"] == "urn:knowledgehub:problem:rate-limited"
    assert data["request_id"] == response["X-Request-ID"]
    assert 1 <= int(response["Retry-After"]) <= 60


def test_the_right_password_is_also_refused_once_over_the_limit():
    make_membership(make_org(), make_user("hana"))
    client = new_client()
    for _ in range(3):
        attempt_login(client)

    assert login(client, "hana").status_code == 429


def test_login_limit_is_per_ip():
    client = new_client()
    for _ in range(4):
        attempt_login(client)

    assert attempt_login(client, REMOTE_ADDR="10.0.0.2").status_code == 401


def test_a_forged_forwarded_for_header_does_not_dodge_the_limit():
    client = new_client()
    for number in range(3):
        attempt_login(client, HTTP_X_FORWARDED_FOR=f"203.0.113.{number}")

    assert attempt_login(client, HTTP_X_FORWARDED_FOR="203.0.113.99").status_code == 429


def test_demo_login_over_the_limit_creates_no_more_visits_or_sessions(demo_account):
    client = new_client()
    assert [demo_login(client).status_code for _ in range(3)] == [200, 200, 200]
    sessions = Session.objects.count()

    response = demo_login(client)

    assert response.status_code == 429
    assert body(response)["code"] == "RATE_LIMITED"
    assert int(response["Retry-After"]) >= 1
    assert DemoVisit.objects.count() == 3
    assert Session.objects.count() == sessions


def test_demo_login_limit_is_per_ip(demo_account):
    client = new_client()
    for _ in range(4):
        demo_login(client)

    assert demo_login(client, REMOTE_ADDR="10.0.0.2").status_code == 200


def test_login_and_demo_login_count_separately(demo_account):
    client = new_client()
    for _ in range(3):
        attempt_login(client)

    assert demo_login(client).status_code == 200


def test_a_switched_off_demo_login_stays_404_however_often_it_is_called(settings):
    settings.DEMO_LOGIN_ENABLED = False
    client = new_client()

    assert {demo_login(client).status_code for _ in range(5)} == {404}
