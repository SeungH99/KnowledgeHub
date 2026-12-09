"""멤버십 관리 명령(OPEN-21): 관리 API는 없고 명령으로만 바꾼다."""

import uuid
from io import StringIO

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from django.utils import timezone

from organizations.models import AdminScope, Department, DepartmentMembership, Membership, Role, ScopeType
from tests.api_client import logged_in_client
from tests.factories import make_department, make_membership, make_org, make_user

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.scoped_urls")]


def run(command, *args):
    out = StringIO()
    call_command(command, *args, stdout=out)
    return out.getvalue()


def run_fails(command, *args):
    with pytest.raises(CommandError) as info:
        run(command, *args)
    assert "Unknown command" not in str(info.value)  # 명령이 없어서 나는 오류와 구별한다
    return str(info.value)


def membership(org, user):
    return Membership.objects.get(org=org, user=user)


def test_revoke_membership_fills_revoked_at_and_keeps_the_row():
    org, user = make_org(), make_user("hana")
    make_membership(org, user)

    run("revoke_membership", "--org", str(org.id), "--user", "hana")

    row = membership(org, user)
    assert row.revoked_at is not None
    assert row.is_active is False


def test_revoking_twice_keeps_the_first_revocation_time():
    org, user = make_org(), make_user("hana")
    make_membership(org, user)
    run("revoke_membership", "--org", str(org.id), "--user", "hana")
    first = membership(org, user).revoked_at

    run("revoke_membership", "--org", str(org.id), "--user", "hana")

    assert membership(org, user).revoked_at == first


def test_revoking_one_organization_leaves_the_users_other_memberships_active():
    first, second, user = make_org(), make_org(), make_user("hana")
    make_membership(first, user)
    make_membership(second, user)

    run("revoke_membership", "--org", str(first.id), "--user", "hana")

    assert membership(second, user).is_active is True


def test_a_logged_in_user_loses_access_on_the_next_request_after_the_command():
    org, user = make_org(), make_user("hana")
    make_membership(org, user)
    client = logged_in_client("hana")
    path = f"/api/v1/organizations/{org.id}/ping/"
    assert client.get(path).status_code == 200

    run("revoke_membership", "--org", str(org.id), "--user", "hana")

    assert client.get(path).status_code == 404


@pytest.mark.parametrize(
    "args",
    [
        ["--org", str(uuid.uuid4()), "--user", "hana"],
        ["--org", "not-a-uuid", "--user", "hana"],
        ["--org", "ORG", "--user", "nobody"],
    ],
)
def test_revoking_something_that_does_not_exist_is_a_command_error(args):
    org = make_org()
    user = make_user("hana")
    make_membership(org, user)
    args = [str(org.id) if value == "ORG" else value for value in args]

    run_fails("revoke_membership", *args)

    assert membership(org, user).is_active is True


def test_grant_membership_creates_a_membership_with_the_role():
    org, user = make_org(), make_user("hana")

    run("grant_membership", "--org", str(org.id), "--user", "hana", "--role", "ADMIN")

    row = membership(org, user)
    assert (row.role, row.is_active) == (Role.ADMIN, True)


def test_grant_membership_brings_a_revoked_member_back():
    org, user = make_org(), make_user("hana")
    make_membership(org, user, Role.MEMBER, revoked=True)

    run("grant_membership", "--org", str(org.id), "--user", "hana", "--role", "MEMBER")

    assert membership(org, user).is_active is True


def test_grant_membership_changes_the_role_of_an_existing_member():
    org, user = make_org(), make_user("hana")
    make_membership(org, user, Role.MEMBER)

    run("grant_membership", "--org", str(org.id), "--user", "hana", "--role", "ADMIN")

    assert membership(org, user).role == Role.ADMIN


def test_grant_membership_adds_the_named_departments():
    org, user = make_org(), make_user("hana")
    purchasing, sales = make_department(org, "구매팀"), make_department(org, "영업팀")

    run(
        "grant_membership", "--org", str(org.id), "--user", "hana", "--role", "MEMBER",
        "--department", "구매팀", "--department", "영업팀",
    )

    assert set(DepartmentMembership.objects.filter(org=org, user=user).values_list("department_id", flat=True)) == {
        purchasing.id,
        sales.id,
    }


def test_granting_the_same_department_twice_is_harmless():
    org, user = make_org(), make_user("hana")
    make_department(org, "구매팀")
    args = ["--org", str(org.id), "--user", "hana", "--role", "MEMBER", "--department", "구매팀"]

    run("grant_membership", *args)
    run("grant_membership", *args)

    assert DepartmentMembership.objects.filter(org=org, user=user).count() == 1


@pytest.mark.parametrize(
    "extra",
    [["--role", "SALES"], ["--role", "MEMBER", "--department", "없는팀"]],
)
def test_grant_with_a_bad_role_or_department_changes_nothing(extra):
    org, user = make_org(), make_user("hana")
    other = make_org()
    make_department(other, "다른조직팀")

    run_fails("grant_membership", "--org", str(org.id), "--user", "hana", *extra)

    assert not Membership.objects.filter(org=org, user=user).exists()


def test_a_department_of_another_organization_cannot_be_granted():
    org, other = make_org(), make_org()
    make_user("hana")
    make_department(other, "다른조직팀")

    run_fails("grant_membership", "--org", str(org.id), "--user", "hana", "--role", "MEMBER", "--department", "다른조직팀")

    assert Department.objects.filter(org=org).count() == 0


def test_granting_into_an_organization_that_does_not_exist_is_a_command_error():
    make_user("hana")

    message = run_fails("grant_membership", "--org", str(uuid.uuid4()), "--user", "hana", "--role", "MEMBER")

    assert "organization" in message
    assert Membership.objects.count() == 0


def give_org_wide_scope(org, user):
    return AdminScope.objects.create(org=org, user=user, scope_type=ScopeType.ORG_ALL)


@pytest.mark.parametrize("new_role", ["MEMBER", "DEMO"])
def test_changing_the_role_away_from_admin_removes_the_admin_scopes(new_role):
    org, user = make_org(), make_user("hana")
    make_membership(org, user, Role.ADMIN)
    give_org_wide_scope(org, user)
    make_department(org, "구매팀")
    AdminScope.objects.create(
        org=org, user=user, scope_type=ScopeType.DEPARTMENT, department=Department.objects.get(org=org, name="구매팀")
    )

    run("grant_membership", "--org", str(org.id), "--user", "hana", "--role", new_role)

    assert not AdminScope.objects.filter(org=org, user=user).exists()


def test_promoting_again_after_a_demotion_does_not_bring_the_old_scope_back():
    org, user = make_org(), make_user("hana")
    make_membership(org, user, Role.ADMIN)
    give_org_wide_scope(org, user)
    base = ["--org", str(org.id), "--user", "hana"]

    run("grant_membership", *base, "--role", "MEMBER")
    run("grant_membership", *base, "--role", "ADMIN")

    assert membership(org, user).role == Role.ADMIN
    assert not AdminScope.objects.filter(org=org, user=user).exists()


def test_demotion_only_clears_the_scopes_of_that_user_in_that_organization():
    org, other_org, user, other_user = make_org(), make_org(), make_user("hana"), make_user("jun")
    for scoped_org, scoped_user in [(org, user), (other_org, user), (org, other_user)]:
        make_membership(scoped_org, scoped_user, Role.ADMIN)
        give_org_wide_scope(scoped_org, scoped_user)

    run("grant_membership", "--org", str(org.id), "--user", "hana", "--role", "MEMBER")

    assert set(AdminScope.objects.values_list("org_id", "user_id")) == {
        (other_org.id, user.id),
        (org.id, other_user.id),
    }


def test_granting_admin_again_keeps_the_admin_scopes():
    org, user = make_org(), make_user("hana")
    make_membership(org, user, Role.ADMIN)
    give_org_wide_scope(org, user)

    run("grant_membership", "--org", str(org.id), "--user", "hana", "--role", "ADMIN")

    assert AdminScope.objects.filter(org=org, user=user).count() == 1


def test_revoking_deletes_the_admin_scopes_so_a_later_admin_grant_does_not_restore_them():
    org, user = make_org(), make_user("hana")
    make_membership(org, user, Role.ADMIN)
    give_org_wide_scope(org, user)
    base = ["--org", str(org.id), "--user", "hana"]

    run("revoke_membership", *base)
    assert not AdminScope.objects.filter(org=org, user=user).exists()
    run("grant_membership", *base, "--role", "ADMIN")

    assert membership(org, user).is_active is True
    assert not AdminScope.objects.filter(org=org, user=user).exists()


def test_revoking_keeps_the_admin_scopes_of_other_organizations_and_users():
    org, other_org, user, other_user = make_org(), make_org(), make_user("hana"), make_user("jun")
    for scoped_org, scoped_user in [(org, user), (other_org, user), (org, other_user)]:
        make_membership(scoped_org, scoped_user, Role.ADMIN)
        give_org_wide_scope(scoped_org, scoped_user)

    run("revoke_membership", "--org", str(org.id), "--user", "hana")

    assert set(AdminScope.objects.values_list("org_id", "user_id")) == {
        (other_org.id, user.id),
        (org.id, other_user.id),
    }


def test_revoking_an_already_revoked_membership_still_clears_leftover_admin_scopes():
    org, user = make_org(), make_user("hana")
    make_membership(org, user, Role.ADMIN, revoked=True)
    give_org_wide_scope(org, user)

    run("revoke_membership", "--org", str(org.id), "--user", "hana")

    assert not AdminScope.objects.filter(org=org, user=user).exists()
