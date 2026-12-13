"""가상 조직과 계정을 만든다(시드 데이터). 이미 있는 행은 읽기만 하고 바꾸지 않아 몇 번 돌려도 같다.

모든 이름과 주소는 가상이다(회사 새봄유통·한빛유통, 이메일은 example.test). 관리자와 멤버의 비밀번호는 환경 변수
DEMO_PASSWORD에서 받고 저장소에 두지 않는다. 체험(DEMO) 계정은 비밀번호가 없고 시연 로그인으로만 들어온다.
"""

import os
from uuid import UUID

from django.conf import settings
from django.contrib.auth.hashers import make_password
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from organizations.models import (
    AdminScope,
    Department,
    DepartmentMembership,
    Membership,
    Organization,
    Role,
    ScopeType,
    User,
)

# .env.example에 적힌 공개 예제 값. 저장소에 공개돼 있어 시연 배포나 DEBUG가 꺼진 환경의 비밀번호가 되면 안 된다.
PUBLIC_EXAMPLE_PASSWORD = "local-knowledgehub-demo-password"

ORGANIZATIONS = {
    "saebom": (UUID("a1000000-0000-4000-8000-000000000001"), "새봄유통"),
    "hanbit": (UUID("b1000000-0000-4000-8000-000000000002"), "한빛유통"),
}
DEPARTMENTS = {"saebom": ("구매팀", "영업팀"), "hanbit": ("운영팀",)}
# username -> (표시 이름, 조직 키, 역할, 부서, 관리 범위: None | "ORG_ALL" | 부서 이름). 이름은 모두 가상이다.
ACCOUNTS = {
    "admin-all": ("김서연", "saebom", Role.ADMIN, None, "ORG_ALL"),
    "admin-purchasing": ("박도윤", "saebom", Role.ADMIN, "구매팀", "구매팀"),
    "member-purchasing": ("이하준", "saebom", Role.MEMBER, "구매팀", None),
    "demo-purchasing": ("체험 구매팀", "saebom", Role.DEMO, "구매팀", None),
    "demo-sales": ("체험 영업팀", "saebom", Role.DEMO, "영업팀", None),
    "demo-hanbit": ("체험 한빛유통", "hanbit", Role.DEMO, "운영팀", None),
}


@transaction.atomic
def seed_world(password, *, organizations=None, username_prefix=""):
    """가상 조직·부서·계정을 get_or_create로 만든다(이미 있는 행은 바꾸지 않는다). (만든 행 수, 조직, 부서, 사용자) 딕셔너리를 돌려준다.

    `seed_demo` 명령과 평가 도구(evaluation)가 같은 세계를 쓰려고 함수로 뺐다. 체험(DEMO) 계정은 비밀번호가 없고, 나머지는 password를 해시해 쓴다(password가 None이면 모두 쓸 수 없는 비밀번호).
    평가 도구는 개발 DB의 데이터와 섞이지 않게 `organizations`(키 -> (조직 ID, 이름))와 `username_prefix`를 바꿔 따로 만든다. 돌려주는 사용자 딕셔너리의 키는 접두 없는 계정 이름이다.
    """
    created = 0
    specs = organizations or ORGANIZATIONS
    organizations = {}
    for key, (org_id, name) in specs.items():
        organizations[key], was_created = Organization.objects.get_or_create(pk=org_id, defaults={"name": name})
        created += was_created
    departments = {}
    for key, names in DEPARTMENTS.items():
        for name in names:
            departments[key, name], was_created = Department.objects.get_or_create(org=organizations[key], name=name)
            created += was_created

    users = {}
    for username, (display_name, org_key, role, department_name, scope) in ACCOUNTS.items():
        org = organizations[org_key]
        demo = role == Role.DEMO
        users[username], was_created = User.objects.get_or_create(
            username=f"{username_prefix}{username}",
            defaults={
                "first_name": display_name,
                "email": f"{username_prefix}{username}@example.test",
                "password": make_password(None) if demo or password is None else make_password(password),
            },
        )
        user = users[username]
        created += was_created
        # 철회된 멤버십은 되살리지 않는다. 되살리는 일은 grant_membership의 몫이다.
        _, was_created = Membership.objects.get_or_create(org=org, user=user, defaults={"role": role})
        created += was_created
        if department_name:
            _, was_created = DepartmentMembership.objects.get_or_create(
                org=org, department=departments[org_key, department_name], user=user
            )
            created += was_created
        if scope == "ORG_ALL":
            _, was_created = AdminScope.objects.get_or_create(org=org, user=user, scope_type=ScopeType.ORG_ALL, department=None)
            created += was_created
        elif scope:
            _, was_created = AdminScope.objects.get_or_create(
                org=org, user=user, scope_type=ScopeType.DEPARTMENT, department=departments[org_key, scope]
            )
            created += was_created
    return created, organizations, departments, users


class Command(BaseCommand):
    help = "Create the fictional organizations, departments and accounts for the local demo."

    def handle(self, *args, **options):
        password = os.getenv("DEMO_PASSWORD", "")
        if not password.strip():
            raise CommandError("Set DEMO_PASSWORD before running seed_demo.")
        if password == PUBLIC_EXAMPLE_PASSWORD and (settings.DEMO_LOGIN_ENABLED or not settings.DEBUG):
            raise CommandError(
                "DEMO_PASSWORD is the public example value from .env.example. "
                "Choose your own before seeding (the example is only allowed with DJANGO_DEBUG=1 and demo login off)."
            )
        created = seed_world(password)[0]
        self.stdout.write(self.style.SUCCESS("Demo organizations and accounts are ready."))
        self.stdout.write(f"Rows: {created} created.")
