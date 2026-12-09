"""시험용 가상 데이터 도우미. 이름과 주소는 모두 가상이다(example.test)."""

import itertools

from django.utils import timezone

from organizations.models import Department, Membership, Organization, Role, User

_counter = itertools.count(1)


def make_org(name=None):
    return Organization.objects.create(name=name or f"가상조직{next(_counter)}")


def make_department(org, name=None):
    return Department.objects.create(org=org, name=name or f"가상부서{next(_counter)}")


def make_user(username=None, password="local-test-password-1", **extra):
    username = username or f"user{next(_counter)}"
    extra.setdefault("email", f"{username}@example.test")
    return User.objects.create_user(username=username, password=password, **extra)


def make_membership(org, user, role=Role.MEMBER, revoked=False):
    return Membership.objects.create(org=org, user=user, role=role, revoked_at=timezone.now() if revoked else None)
