"""시드 데이터(가상 새봄유통 구매팀·영업팀, 한빛유통, 역할 ADMIN 둘·MEMBER·DEMO)와 역할 4종 로그인."""

from io import StringIO
from uuid import UUID

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from django.utils import timezone

from organizations.models import (
    AdminScope,
    Department,
    DepartmentMembership,
    DemoVisit,
    Membership,
    Organization,
    User,
)
from tests.api_client import body, login, new_client, post, csrf_token

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.scoped_urls")]

PASSWORD = "local-seed-test-password"
SAEBOM = UUID("a1000000-0000-4000-8000-000000000001")
HANBIT = UUID("b1000000-0000-4000-8000-000000000002")


@pytest.fixture(autouse=True)
def demo_password(monkeypatch):
    monkeypatch.setenv("DEMO_PASSWORD", PASSWORD)


def seed():
    out = StringIO()
    call_command("seed_demo", stdout=out)
    return out.getvalue()


def test_seed_requires_a_demo_password_and_creates_nothing_without_it(monkeypatch):
    monkeypatch.setenv("DEMO_PASSWORD", "  ")

    with pytest.raises(CommandError, match="DEMO_PASSWORD"):
        seed()

    assert Organization.objects.count() == 0 and User.objects.count() == 0


def test_seed_creates_the_fictional_organizations_and_departments():
    seed()

    assert dict(Organization.objects.values_list("id", "name")) == {SAEBOM: "새봄유통", HANBIT: "한빛유통"}
    assert set(Department.objects.filter(org_id=SAEBOM).values_list("name", flat=True)) == {"구매팀", "영업팀"}
    assert Department.objects.filter(org_id=HANBIT).count() >= 1


def test_seed_creates_two_admins_one_member_and_the_demo_accounts():
    seed()

    roles = list(Membership.objects.filter(is_active=True).values_list("role", flat=True))
    assert sorted(roles) == ["ADMIN", "ADMIN", "DEMO", "DEMO", "DEMO", "MEMBER"]


def test_the_admins_have_an_org_wide_and_a_department_scope():
    seed()

    scopes = {
        (scope.user.username, scope.scope_type, scope.department.name if scope.department else None)
        for scope in AdminScope.objects.select_related("user", "department")
    }
    assert scopes == {("admin-all", "ORG_ALL", None), ("admin-purchasing", "DEPARTMENT", "구매팀")}


def test_demo_accounts_cover_purchasing_sales_and_the_other_company():
    seed()

    placed = {
        (row.user.username, row.org_id, row.department.name)
        for row in DepartmentMembership.objects.select_related("user", "department").filter(
            user__username__startswith="demo-"
        )
    }
    assert placed == {
        ("demo-purchasing", SAEBOM, "구매팀"),
        ("demo-sales", SAEBOM, "영업팀"),
        ("demo-hanbit", HANBIT, "운영팀"),
    }


def test_everything_seeded_is_fictional():
    seed()

    assert not User.objects.exclude(email__endswith="@example.test").exists()
    assert not User.objects.filter(first_name="").exists()


def test_seeding_again_changes_nothing():
    seed()
    counts = (Organization.objects.count(), Department.objects.count(), User.objects.count(),
              Membership.objects.count(), AdminScope.objects.count(), DepartmentMembership.objects.count())

    output = seed()

    assert counts == (Organization.objects.count(), Department.objects.count(), User.objects.count(),
                      Membership.objects.count(), AdminScope.objects.count(), DepartmentMembership.objects.count())
    assert "0 created" in output


def test_seeding_again_does_not_undo_a_revocation_or_a_password_change():
    seed()
    Membership.objects.filter(user__username="member-purchasing").update(revoked_at=timezone.now())
    changed = User.objects.get(username="admin-all")
    changed.set_password("changed-by-someone-1")
    changed.save()

    seed()

    assert Membership.objects.get(user__username="member-purchasing").is_active is False
    assert User.objects.get(username="admin-all").check_password("changed-by-someone-1")


def test_demo_accounts_have_no_usable_password_and_admins_and_members_do():
    seed()

    assert not User.objects.filter(username__startswith="demo-").exclude(password__startswith="!").exists()
    for username in ("admin-all", "admin-purchasing", "member-purchasing"):
        assert User.objects.get(username=username).check_password(PASSWORD)


@pytest.mark.parametrize(
    "username, role, org_id",
    [
        ("admin-all", "ADMIN", SAEBOM),
        ("admin-purchasing", "ADMIN", SAEBOM),
        ("member-purchasing", "MEMBER", SAEBOM),
    ],
)
def test_seeded_admins_and_member_log_in_with_the_demo_password(username, role, org_id):
    seed()

    response = login(new_client(), username, PASSWORD)

    assert response.status_code == 200
    assert [(o["id"], o["role"]) for o in body(response)["organizations"]] == [(str(org_id), role)]


def test_seeded_demo_accounts_cannot_log_in_with_a_password():
    seed()

    assert login(new_client(), "demo-purchasing", PASSWORD).status_code == 401


@pytest.mark.parametrize(
    "account, org_id",
    [("demo-purchasing", SAEBOM), ("demo-sales", SAEBOM), ("demo-hanbit", HANBIT)],
)
def test_seeded_demo_accounts_log_in_through_the_demo_endpoint(settings, account, org_id):
    settings.DEMO_LOGIN_ENABLED = True
    seed()
    client = new_client()

    response = post(client, "/api/v1/auth/demo-login/", {"account": account}, csrf_token(client))

    assert response.status_code == 200
    assert [(o["id"], o["role"]) for o in body(response)["organizations"]] == [(str(org_id), "DEMO")]
    assert DemoVisit.objects.filter(user__username=account, org_id=org_id).count() == 1


def test_seeded_organizations_are_isolated_from_each_other():
    seed()
    client = new_client()
    login(client, "admin-all", PASSWORD)

    assert client.get(f"/api/v1/organizations/{SAEBOM}/ping/").status_code == 200
    assert client.get(f"/api/v1/organizations/{HANBIT}/ping/").status_code == 404



PUBLIC_PLACEHOLDER = "local-knowledgehub-demo-password"


def test_the_public_example_password_is_refused_when_debug_is_off(settings, monkeypatch):
    settings.DEBUG = False
    settings.DEMO_LOGIN_ENABLED = False
    monkeypatch.setenv("DEMO_PASSWORD", PUBLIC_PLACEHOLDER)

    with pytest.raises(CommandError, match="DEMO_PASSWORD"):
        seed()

    assert Organization.objects.count() == 0 and User.objects.count() == 0


def test_the_public_example_password_is_refused_when_demo_login_is_on_even_in_debug(settings, monkeypatch):
    settings.DEBUG = True
    settings.DEMO_LOGIN_ENABLED = True
    monkeypatch.setenv("DEMO_PASSWORD", PUBLIC_PLACEHOLDER)

    with pytest.raises(CommandError, match="DEMO_PASSWORD"):
        seed()

    assert User.objects.count() == 0


def test_the_public_example_password_is_allowed_only_for_local_debug_without_demo_login(settings, monkeypatch):
    settings.DEBUG = True
    settings.DEMO_LOGIN_ENABLED = False
    monkeypatch.setenv("DEMO_PASSWORD", PUBLIC_PLACEHOLDER)

    seed()

    assert User.objects.get(username="admin-all").check_password(PUBLIC_PLACEHOLDER)


def test_any_other_password_is_fine_when_debug_is_off(settings, monkeypatch):
    settings.DEBUG = False
    settings.DEMO_LOGIN_ENABLED = True
    monkeypatch.setenv("DEMO_PASSWORD", "a-password-only-the-operator-knows")

    seed()

    assert User.objects.filter(username="admin-all").exists()
