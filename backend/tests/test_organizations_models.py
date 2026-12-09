"""organizations 모델과 DB 제약(ERD 2.1, 3.1, 3.2, 3.3)."""

import uuid

import pytest
from django.conf import settings
from django.db import IntegrityError, connection, transaction
from django.utils import timezone

from organizations.models import (
    AdminScope,
    Department,
    DepartmentMembership,
    DemoVisit,
    Membership,
    Organization,
    Role,
    ScopeType,
    User,
)
from tests.factories import make_department, make_membership, make_org, make_user

pytestmark = pytest.mark.django_db


def test_user_model_lives_in_organizations_with_a_bigint_id():
    assert settings.AUTH_USER_MODEL == "organizations.User"
    assert User._meta.pk.get_internal_type() == "BigAutoField"


def test_organization_id_is_a_uuid():
    assert isinstance(make_org().id, uuid.UUID)


def test_department_names_are_unique_inside_an_organization_only():
    org, other = make_org(), make_org()
    make_department(org, "구매팀")
    make_department(other, "구매팀")

    with pytest.raises(IntegrityError), transaction.atomic():
        make_department(org, "구매팀")


def test_roles_are_admin_member_and_demo():
    assert set(Role.values) == {"ADMIN", "MEMBER", "DEMO"}


def test_unknown_role_is_rejected_by_the_database():
    with pytest.raises(IntegrityError):
        Membership.objects.create(org=make_org(), user=make_user(), role="SALES")


def test_membership_is_active_while_revoked_at_is_empty():
    membership = make_membership(make_org(), make_user())
    membership.refresh_from_db()

    assert membership.revoked_at is None
    assert membership.is_active is True


def test_setting_revoked_at_makes_the_membership_inactive_without_deleting_the_row():
    membership = make_membership(make_org(), make_user())

    membership.revoked_at = timezone.now()
    membership.save(update_fields=["revoked_at"])
    membership.refresh_from_db()

    assert membership.is_active is False
    assert Membership.objects.filter(org=membership.org, user=membership.user).count() == 1


def test_is_active_is_a_generated_column_that_cannot_be_written():
    membership = make_membership(make_org(), make_user())

    with connection.cursor() as cursor, pytest.raises(Exception, match="generated"):
        cursor.execute("UPDATE organizations_membership SET is_active = false WHERE role = %s", [membership.role])


def test_active_filter_reads_the_generated_column():
    org = make_org()
    active = make_membership(org, make_user())
    make_membership(org, make_user(), revoked=True)

    assert list(Membership.objects.filter(org=org, is_active=True)) == [active]


def test_one_membership_per_user_and_organization():
    org, user = make_org(), make_user()
    make_membership(org, user)

    with pytest.raises(IntegrityError), transaction.atomic():
        make_membership(org, user, Role.ADMIN)


def test_a_user_can_belong_to_several_departments_of_one_organization():
    org, user = make_org(), make_user()
    make_membership(org, user)
    first, second = make_department(org), make_department(org)

    DepartmentMembership.objects.create(org=org, department=first, user=user)
    DepartmentMembership.objects.create(org=org, department=second, user=user)

    assert DepartmentMembership.objects.filter(org=org, user=user).count() == 2


def test_department_membership_rejects_a_department_of_another_organization():
    org, other = make_org(), make_org()
    user = make_user()
    make_membership(org, user)
    foreign_department = make_department(other)

    with pytest.raises(IntegrityError):
        DepartmentMembership.objects.create(org=org, department=foreign_department, user=user)


def test_department_membership_requires_a_membership_in_the_same_organization():
    org, other = make_org(), make_org()
    user = make_user()
    make_membership(other, user)

    with pytest.raises(IntegrityError):
        DepartmentMembership.objects.create(org=org, department=make_department(org), user=user)


def test_admin_scope_org_all_has_no_department():
    org, user = make_org(), make_user()
    make_membership(org, user, Role.ADMIN)

    scope = AdminScope.objects.create(org=org, user=user, scope_type=ScopeType.ORG_ALL)

    assert isinstance(scope.id, uuid.UUID)
    assert scope.department is None


def test_admin_scope_org_all_with_a_department_is_rejected():
    org, user = make_org(), make_user()
    make_membership(org, user, Role.ADMIN)

    with pytest.raises(IntegrityError):
        AdminScope.objects.create(
            org=org, user=user, scope_type=ScopeType.ORG_ALL, department=make_department(org)
        )


def test_admin_scope_department_requires_a_department():
    org, user = make_org(), make_user()
    make_membership(org, user, Role.ADMIN)

    with pytest.raises(IntegrityError):
        AdminScope.objects.create(org=org, user=user, scope_type=ScopeType.DEPARTMENT)


def test_admin_scope_unknown_type_is_rejected():
    org, user = make_org(), make_user()
    make_membership(org, user, Role.ADMIN)

    with pytest.raises(IntegrityError):
        AdminScope.objects.create(org=org, user=user, scope_type="SOME")


def test_admin_scope_rejects_a_department_of_another_organization():
    org, other = make_org(), make_org()
    user = make_user()
    make_membership(org, user, Role.ADMIN)

    with pytest.raises(IntegrityError):
        AdminScope.objects.create(
            org=org, user=user, scope_type=ScopeType.DEPARTMENT, department=make_department(other)
        )


def test_admin_scope_requires_a_membership_in_the_same_organization():
    org, other = make_org(), make_org()
    user = make_user()
    make_membership(other, user, Role.ADMIN)

    with pytest.raises(IntegrityError):
        AdminScope.objects.create(org=org, user=user, scope_type=ScopeType.ORG_ALL)


def test_demo_visit_records_creation_and_last_activity():
    org, user = make_org(), make_user()
    make_membership(org, user, Role.DEMO)

    visit = DemoVisit.objects.create(org=org, user=user)
    visit.refresh_from_db()

    assert isinstance(visit.id, uuid.UUID)
    assert visit.created_at is not None and visit.last_active_at is not None


def test_demo_visit_requires_a_membership_in_the_same_organization():
    org, other = make_org(), make_org()
    user = make_user()
    make_membership(other, user, Role.DEMO)

    with pytest.raises(IntegrityError):
        DemoVisit.objects.create(org=org, user=user)


def test_a_membership_row_that_is_referenced_cannot_be_deleted():
    org, user = make_org(), make_user()
    make_membership(org, user)
    DepartmentMembership.objects.create(org=org, department=make_department(org), user=user)

    with pytest.raises(IntegrityError):
        Membership.objects.filter(org=org, user=user).delete()
