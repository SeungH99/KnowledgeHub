"""시연 로그인(API 명세서 2절, 시스템 아키텍처 2절, D7, D16): 켜진 배포에서만 있고 꺼진 배포는 404다."""

import runpy
from io import StringIO
from pathlib import Path

import pytest
from django.conf import settings
from django.contrib.sessions.models import Session
from django.core.management import call_command
from django.utils import timezone

from organizations import views
from organizations.models import DemoVisit, Membership, Role
from tests.api_client import body, csrf_token, login, new_client, post, session_key
from tests.factories import make_membership, make_org, make_user

pytestmark = pytest.mark.django_db

URL = "/api/v1/auth/demo-login/"


def demo_login(client, account, token="auto"):
    if token == "auto":
        token = csrf_token(client)
    return post(client, URL, {"account": account}, token)


def comparable(response):
    data = body(response)
    data.pop("request_id")
    return response.status_code, response["Content-Type"], data


@pytest.fixture
def demo_account():
    org = make_org("새봄유통")
    user = make_user("demo-purchasing", first_name="체험 구매팀")
    user.set_unusable_password()
    user.save()
    make_membership(org, user, Role.DEMO)
    return org, user


def test_demo_login_is_off_by_default():
    assert settings.DEMO_LOGIN_ENABLED is False


@pytest.mark.parametrize(
    "value, expected", [(None, False), ("", False), ("0", False), ("true", False), ("yes", False), ("1", True)]
)
def test_settings_turn_demo_login_on_only_for_the_value_1(monkeypatch, value, expected):
    import config

    monkeypatch.delenv("KH_DEMO_LOGIN_ENABLED", raising=False)
    if value is not None:
        monkeypatch.setenv("KH_DEMO_LOGIN_ENABLED", value)

    loaded = runpy.run_path(str(Path(config.__file__).parent / "settings.py"))

    assert loaded["DEMO_LOGIN_ENABLED"] is expected


def test_when_off_the_endpoint_is_a_plain_404_that_looks_like_any_unknown_path(demo_account):
    client = new_client()

    disabled = demo_login(client, "demo-purchasing", token=csrf_token(client))
    unknown = client.post("/api/v1/auth/no-such-route/", {}, content_type="application/json")

    assert disabled.status_code == 404
    assert body(disabled)["code"] == "NOT_FOUND"
    assert comparable(disabled) == comparable(unknown)
    assert DemoVisit.objects.count() == 0
    assert settings.SESSION_COOKIE_NAME not in disabled.cookies


def test_when_off_the_answer_is_404_even_without_a_csrf_token_and_for_any_method(demo_account):
    client = new_client()

    assert demo_login(client, "demo-purchasing", token=None).status_code == 404
    assert client.get(URL).status_code == 404


class TestWhenOn:
    @pytest.fixture(autouse=True)
    def demo_login_on(self, settings):
        settings.DEMO_LOGIN_ENABLED = True

    def test_a_csrf_token_is_required(self, demo_account):
        response = demo_login(new_client(), "demo-purchasing", token=None)

        assert response.status_code == 403
        assert body(response)["code"] == "CSRF_FAILED"
        assert DemoVisit.objects.count() == 0

    def test_login_returns_the_organizations_of_the_demo_account(self, demo_account):
        org, user = demo_account

        response = demo_login(new_client(), "demo-purchasing")

        assert response.status_code == 200
        assert body(response) == {
            "user_id": str(user.id),
            "user": {"display_name": "체험 구매팀"},
            "organizations": [{"id": str(org.id), "name": "새봄유통", "role": "DEMO", "admin_scope": None}],
        }

    def test_the_session_id_is_replaced_and_the_csrf_token_is_reissued(self, demo_account):
        client = new_client()
        before_csrf = csrf_token(client)
        anonymous = client.session
        anonymous["seen"] = True
        anonymous.save()
        before = anonymous.session_key
        client.cookies[settings.SESSION_COOKIE_NAME] = before

        assert demo_login(client, "demo-purchasing", token=before_csrf).status_code == 200

        assert session_key(client) != before
        assert not Session.objects.filter(session_key=before).exists()
        assert csrf_token(client) != before_csrf

    def test_a_visit_row_is_created_and_its_id_is_kept_in_the_server_session(self, demo_account):
        org, user = demo_account
        client = new_client()

        demo_login(client, "demo-purchasing")

        visit = DemoVisit.objects.get()
        assert (visit.org_id, visit.user_id) == (org.id, user.id)
        stored = Session.objects.get(session_key=session_key(client)).get_decoded()
        assert stored["demo_visit_id"] == str(visit.id)

    def test_the_visit_id_is_not_exposed_in_the_response_or_a_separate_cookie(self, demo_account):
        client = new_client()

        response = demo_login(client, "demo-purchasing")

        visit = DemoVisit.objects.get()
        assert str(visit.id) not in response.content.decode()
        assert set(client.cookies.keys()) == {settings.SESSION_COOKIE_NAME, settings.CSRF_COOKIE_NAME}

    def test_the_session_lasts_24_hours(self, demo_account):
        client = new_client()

        response = demo_login(client, "demo-purchasing")

        assert response.cookies[settings.SESSION_COOKIE_NAME]["max-age"] == 24 * 60 * 60
        session = Session.objects.get(session_key=session_key(client))
        from django.utils import timezone

        remaining = (session.expire_date - timezone.now()).total_seconds()
        assert 24 * 60 * 60 - 60 < remaining <= 24 * 60 * 60

    def test_a_normal_login_keeps_the_default_session_age(self):
        make_membership(make_org(), make_user("hana"))

        response = login(new_client(), "hana")

        assert response.cookies[settings.SESSION_COOKIE_NAME]["max-age"] == settings.SESSION_COOKIE_AGE

    def test_the_same_demo_account_gets_a_separate_visit_for_each_browser(self, demo_account):
        demo_login(new_client(), "demo-purchasing")
        demo_login(new_client(), "demo-purchasing")

        assert DemoVisit.objects.count() == 2

    def test_the_demo_session_reads_as_a_normal_session(self, demo_account):
        client = new_client()
        demo_login(client, "demo-purchasing")

        response = client.get("/api/v1/auth/session/")

        assert response.status_code == 200
        assert body(response)["organizations"][0]["role"] == "DEMO"

    @pytest.mark.parametrize("role", [Role.ADMIN, Role.MEMBER])
    def test_non_demo_accounts_cannot_use_the_demo_endpoint(self, role):
        make_membership(make_org(), make_user("real-person"), role)
        client = new_client()

        refused = demo_login(client, "real-person")
        unknown = demo_login(client, "nobody-here")

        assert refused.status_code == 404
        assert comparable(refused) == comparable(unknown)
        assert DemoVisit.objects.count() == 0
        assert client.get("/api/v1/auth/session/").status_code == 401

    def test_an_account_with_a_demo_and_an_admin_membership_is_refused(self, demo_account):
        _, user = demo_account
        make_membership(make_org(), user, Role.ADMIN)

        assert demo_login(new_client(), "demo-purchasing").status_code == 404

    def test_a_revoked_or_deactivated_demo_account_is_refused(self, demo_account):
        from django.utils import timezone

        org, user = demo_account
        Membership.objects.filter(org=org, user=user).update(revoked_at=timezone.now())
        assert demo_login(new_client(), "demo-purchasing").status_code == 404

        Membership.objects.filter(org=org, user=user).update(revoked_at=None)
        user.is_active = False
        user.save()
        assert demo_login(new_client(), "demo-purchasing").status_code == 404

    def test_a_password_user_left_with_only_a_demo_membership_is_refused(self):
        # 다른 조직의 ADMIN 멤버십이 철회돼 DEMO만 남은 비밀번호 계정은 체험 계정이 아니다.
        admin_org, demo_org = make_org(), make_org()
        user = make_user("former-admin")
        make_membership(admin_org, user, Role.ADMIN, revoked=True)
        make_membership(demo_org, user, Role.DEMO)
        client = new_client()

        response = demo_login(client, "former-admin")

        assert response.status_code == 404
        assert comparable(response) == comparable(demo_login(client, "nobody-here"))
        assert DemoVisit.objects.count() == 0
        assert client.get("/api/v1/auth/session/").status_code == 401

    def test_a_password_user_granted_the_demo_role_by_command_is_refused(self):
        org, user = make_org(), make_user("hana")
        call_command("grant_membership", "--org", str(org.id), "--user", "hana", "--role", "DEMO", stdout=StringIO())

        assert user.has_usable_password()
        assert demo_login(new_client(), "hana").status_code == 404
        assert DemoVisit.objects.count() == 0

    def test_a_membership_revoked_after_the_account_is_found_is_a_404_not_a_500(self, demo_account, monkeypatch):
        org, user = demo_account
        original = views.DemoLogin.find_demo_user

        def find_then_revoke(username):
            found = original(username)
            Membership.objects.filter(org=org, user=user).update(revoked_at=timezone.now())
            return found

        monkeypatch.setattr(views.DemoLogin, "find_demo_user", staticmethod(find_then_revoke))
        client = new_client()

        response = demo_login(client, "demo-purchasing")

        assert response.status_code == 404
        assert body(response)["code"] == "NOT_FOUND"
        assert DemoVisit.objects.count() == 0
        assert client.get("/api/v1/auth/session/").status_code == 401

    @pytest.mark.parametrize("payload", [{}, {"account": 5}, {"account": None}, {"account": ""}])
    def test_a_missing_or_malformed_account_is_invalid_input(self, payload):
        client = new_client()

        response = post(client, URL, payload, csrf_token(client))

        assert response.status_code == 400
        assert body(response)["code"] == "INVALID_INPUT"

    def test_logout_ends_the_demo_session(self, demo_account):
        client = new_client()
        demo_login(client, "demo-purchasing")
        key = session_key(client)

        assert post(client, "/api/v1/auth/logout/", token=csrf_token(client)).status_code == 204
        assert not Session.objects.filter(session_key=key).exists()
