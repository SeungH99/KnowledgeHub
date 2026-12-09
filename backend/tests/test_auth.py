"""로그인, 세션, 로그아웃, CSRF(API 명세서 2절, KH-F01)."""

import json

import pytest
from django.conf import settings
from django.contrib.sessions.models import Session
from django.test import Client
from django.utils import timezone

from organizations.models import Membership, Role
from tests.factories import make_membership, make_org, make_user

pytestmark = pytest.mark.django_db

PASSWORD = "local-test-password-1"


def new_client():
    return Client(enforce_csrf_checks=True)


def csrf_token(client):
    response = client.get("/api/v1/auth/csrf/")
    assert response.status_code == 200
    return json.loads(response.content)["csrf_token"]


def post(client, path, data=None, token=None):
    headers = {"HTTP_X_CSRFTOKEN": token} if token else {}
    return client.post(path, data=data, content_type="application/json", **headers)


def login(client, username, password=PASSWORD, token=None):
    token = token or csrf_token(client)
    return post(client, "/api/v1/auth/login/", {"username": username, "password": password}, token)


def body(response):
    return json.loads(response.content)


def session_key(client):
    return client.cookies[settings.SESSION_COOKIE_NAME].value


def test_csrf_endpoint_returns_a_token_and_sets_the_csrf_cookie():
    client = new_client()

    response = client.get("/api/v1/auth/csrf/")

    assert response.status_code == 200
    assert body(response)["csrf_token"]
    assert settings.CSRF_COOKIE_NAME in response.cookies


def test_login_without_a_csrf_token_is_rejected_even_for_anonymous_requests():
    make_membership(make_org(), make_user("hana"))

    response = post(new_client(), "/api/v1/auth/login/", {"username": "hana", "password": PASSWORD})

    assert response.status_code == 403
    assert body(response)["code"] == "CSRF_FAILED"


@pytest.mark.parametrize("role", [Role.ADMIN, Role.MEMBER, Role.DEMO])
def test_each_role_can_log_in_and_sees_its_organization_with_the_role(role):
    org = make_org("새봄유통")
    user = make_user("person", first_name="가상이름")
    make_membership(org, user, role)

    response = login(new_client(), "person")

    assert response.status_code == 200
    assert body(response) == {
        "user_id": str(user.id),
        "user": {"display_name": "가상이름"},
        "organizations": [{"id": str(org.id), "name": "새봄유통", "role": role}],
    }


def test_display_name_falls_back_to_the_username():
    make_membership(make_org(), make_user("nameless"))

    assert body(login(new_client(), "nameless"))["user"]["display_name"] == "nameless"


def test_login_replaces_the_session_id_and_drops_the_old_session():
    make_membership(make_org(), make_user("hana"))
    client = new_client()
    client.get("/api/v1/auth/csrf/")
    anonymous = client.session
    anonymous["seen"] = True  # 로그인 전에 이미 세션이 있는 상태(세션 고정 공격 상황)
    anonymous.save()
    before = anonymous.session_key
    client.cookies[settings.SESSION_COOKIE_NAME] = before

    assert login(client, "hana").status_code == 200

    after = session_key(client)
    assert after != before
    assert not Session.objects.filter(session_key=before).exists()
    assert Session.objects.filter(session_key=after).exists()


def test_login_issues_a_new_csrf_token():
    make_membership(make_org(), make_user("hana"))
    client = new_client()
    before = csrf_token(client)

    login(client, "hana", token=before)

    assert csrf_token(client) != before


def test_session_cookie_is_http_only_and_same_site_lax():
    make_membership(make_org(), make_user("hana"))

    response = login(new_client(), "hana")

    cookie = response.cookies[settings.SESSION_COOKIE_NAME]
    assert cookie["httponly"]
    assert cookie["samesite"] == "Lax"
    assert response.cookies[settings.CSRF_COOKIE_NAME]["httponly"]


def test_wrong_password_and_unknown_user_look_the_same_and_are_401():
    make_membership(make_org(), make_user("hana"))

    wrong = login(new_client(), "hana", password="wrong-password")
    unknown = login(new_client(), "nobody")

    assert wrong.status_code == unknown.status_code == 401
    wrong_body, unknown_body = body(wrong), body(unknown)
    assert wrong_body["code"] == "AUTH_REQUIRED"
    for key in ("type", "title", "detail", "code", "recovery", "status"):
        assert wrong_body[key] == unknown_body[key]
    assert settings.SESSION_COOKIE_NAME not in wrong.cookies


def test_inactive_user_cannot_log_in():
    make_membership(make_org(), make_user("gone", is_active=False))

    assert login(new_client(), "gone").status_code == 401


@pytest.mark.parametrize(
    "payload",
    [{}, {"username": "hana"}, {"password": PASSWORD}, {"username": 5, "password": PASSWORD}, {"username": "hana", "password": None}],
)
def test_malformed_login_body_is_invalid_input(payload):
    client = new_client()

    response = post(client, "/api/v1/auth/login/", payload, csrf_token(client))

    assert response.status_code == 400
    assert body(response)["code"] == "INVALID_INPUT"


def test_login_without_any_membership_succeeds_with_an_empty_organization_list():
    make_user("lonely")

    assert body(login(new_client(), "lonely"))["organizations"] == []


def test_session_requires_login():
    response = new_client().get("/api/v1/auth/session/")

    assert response.status_code == 401
    assert body(response)["code"] == "AUTH_REQUIRED"


def test_session_lists_only_active_memberships_ordered_by_organization_id():
    user = make_user("multi")
    first, second, revoked = make_org("가"), make_org("나"), make_org("다")
    for org in (first, second):
        make_membership(org, user, Role.MEMBER)
    make_membership(revoked, user, Role.ADMIN, revoked=True)
    client = new_client()
    login(client, "multi")

    response = client.get("/api/v1/auth/session/")

    listed = body(response)["organizations"]
    assert [item["id"] for item in listed] == sorted([str(first.id), str(second.id)])


def test_revoking_a_membership_is_reflected_on_the_next_session_call():
    org, user = make_org(), make_user("hana")
    make_membership(org, user)
    client = new_client()
    login(client, "hana")
    assert len(body(client.get("/api/v1/auth/session/"))["organizations"]) == 1

    Membership.objects.filter(org=org, user=user).update(revoked_at=timezone.now())

    assert body(client.get("/api/v1/auth/session/"))["organizations"] == []


def test_logout_without_a_csrf_token_is_rejected_and_keeps_the_session():
    make_membership(make_org(), make_user("hana"))
    client = new_client()
    login(client, "hana")

    response = post(client, "/api/v1/auth/logout/")

    assert response.status_code == 403
    assert body(response)["code"] == "CSRF_FAILED"
    assert client.get("/api/v1/auth/session/").status_code == 200


def test_logout_ends_the_server_session():
    make_membership(make_org(), make_user("hana"))
    client = new_client()
    login(client, "hana")
    key = session_key(client)

    response = post(client, "/api/v1/auth/logout/", token=csrf_token(client))

    assert response.status_code == 204
    assert not Session.objects.filter(session_key=key).exists()
    assert client.get("/api/v1/auth/session/").status_code == 401


def test_logout_when_not_logged_in_is_401():
    client = new_client()

    assert post(client, "/api/v1/auth/logout/", token=csrf_token(client)).status_code == 401


def test_old_session_cookie_is_useless_after_logout():
    make_membership(make_org(), make_user("hana"))
    client = new_client()
    login(client, "hana")
    stolen = session_key(client)
    post(client, "/api/v1/auth/logout/", token=csrf_token(client))

    replay = new_client()
    replay.cookies[settings.SESSION_COOKIE_NAME] = stolen

    assert replay.get("/api/v1/auth/session/").status_code == 401
