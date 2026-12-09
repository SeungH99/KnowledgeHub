"""시험용 가상 데이터 도우미. 이름과 주소는 모두 가상이다(example.test)."""

import itertools
import uuid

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


def make_folder(org, parent=None, name=None, visibility="ORG", created_by_user=None):
    """서비스를 거치지 않고 폴더 행을 직접 만든다. 부모를 주지 않으면 조직 루트 아래다."""
    from library.folders.models import Folder
    from library.folders.paths import child_path

    parent = parent or Folder.objects.get(org=org, parent__isnull=True)
    folder_id = uuid.uuid4()
    return Folder.objects.create(
        id=folder_id,
        org=org,
        parent=parent,
        name=name or f"가상폴더{next(_counter)}",
        path=child_path(parent.path, folder_id),
        visibility=visibility,
        created_by_user=created_by_user,
    )


def make_admin(org, department=None, *departments, username=None):
    """ADMIN 멤버십과 관리 범위를 만든다. 부서를 주지 않으면 ORG_ALL, 주면 그 부서들의 DEPARTMENT 범위다."""
    from organizations.models import AdminScope, ScopeType

    user = make_user(username)
    membership = make_membership(org, user, Role.ADMIN)
    if department is None:
        AdminScope.objects.create(org=org, user=user, scope_type=ScopeType.ORG_ALL)
    else:
        for item in (department, *departments):
            AdminScope.objects.create(org=org, user=user, scope_type=ScopeType.DEPARTMENT, department=item)
    return membership
