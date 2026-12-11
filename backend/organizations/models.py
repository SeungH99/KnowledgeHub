"""조직, 부서, 멤버십, 관리 범위, 시연 방문 세션(ERD 2.1). SmartFlow ERP의 organizations/models.py를 바탕으로 했다(D1-AUTH).

조직 격리 복합 FK는 ORM이 만들지 못해 마이그레이션의 RunSQL이 만든다(ERD 3.1). 여기의 단일 열 FK는 그 위에 더한 이중 장치다.
"""

import uuid

from django.contrib.auth.models import AbstractUser
from django.db import models
from django.db.models.functions import Now


class User(AbstractUser):
    id = models.BigAutoField(primary_key=True)


class Organization(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=200)


class Department(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    org = models.ForeignKey(Organization, on_delete=models.PROTECT)
    name = models.CharField(max_length=200)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["org", "name"], name="department_org_name_uniq"),
            # (org_id, id)는 복합 FK가 가리키는 유일 키다(ERD 3.1).
            models.UniqueConstraint(fields=["org", "id"], name="department_org_id_uniq"),
        ]


class Role(models.TextChoices):
    ADMIN = "ADMIN"
    MEMBER = "MEMBER"
    DEMO = "DEMO"  # 이름은 후보(OPEN-20)


class Membership(models.Model):
    pk = models.CompositePrimaryKey("org_id", "user_id")
    org = models.ForeignKey(Organization, on_delete=models.PROTECT)
    user = models.ForeignKey(User, on_delete=models.PROTECT)
    role = models.CharField(max_length=16, choices=Role.choices)
    # 쓰는 열은 revoked_at뿐이다. 철회는 시각을 채워 표시하고 행은 보존한다(D21).
    revoked_at = models.DateTimeField(null=True, blank=True)
    # 직접 쓰지 못하는 생성 열. 읽기(filter(is_active=True), ACL SQL, 색인)는 이 열을 쓴다.
    is_active = models.GeneratedField(
        expression=models.ExpressionWrapper(models.Q(revoked_at__isnull=True), output_field=models.BooleanField()),
        output_field=models.BooleanField(),
        db_persist=True,
    )
    created_at = models.DateTimeField(db_default=Now())

    class Meta:
        constraints = [
            models.CheckConstraint(condition=models.Q(role__in=Role.values), name="valid_membership_role")
        ]
        # 철회 30일 대화 정리(D21, 매일 정리 명령)가 쓴다.
        indexes = [
            models.Index(
                fields=["revoked_at"], condition=models.Q(revoked_at__isnull=False), name="membership_revoked_at_idx"
            )
        ]


class DepartmentMembership(models.Model):
    pk = models.CompositePrimaryKey("org_id", "department_id", "user_id")
    org = models.ForeignKey(Organization, on_delete=models.PROTECT)
    department = models.ForeignKey(Department, on_delete=models.PROTECT)
    user = models.ForeignKey(User, on_delete=models.PROTECT)


class ScopeType(models.TextChoices):
    ORG_ALL = "ORG_ALL"
    DEPARTMENT = "DEPARTMENT"


class AdminScope(models.Model):
    """ADMIN에게 명시적으로 허용한 관리 범위(KH-F02). ORG_ALL은 조직 전체, DEPARTMENT는 그 부서 문서."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    org = models.ForeignKey(Organization, on_delete=models.PROTECT)
    user = models.ForeignKey(User, on_delete=models.PROTECT)
    scope_type = models.CharField(max_length=16, choices=ScopeType.choices)
    department = models.ForeignKey(Department, null=True, blank=True, on_delete=models.PROTECT)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(scope_type=ScopeType.ORG_ALL, department__isnull=True)
                    | models.Q(scope_type=ScopeType.DEPARTMENT, department__isnull=False)
                ),
                name="admin_scope_type_department",
            )
        ]


class DemoVisit(models.Model):
    """시연 로그인 때 만드는 방문 세션(D7, D16). 서버 세션의 demo_visit_id가 이 행을 가리킨다."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    org = models.ForeignKey(Organization, on_delete=models.PROTECT)
    user = models.ForeignKey(User, on_delete=models.PROTECT)
    created_at = models.DateTimeField(db_default=Now())
    last_active_at = models.DateTimeField(db_default=Now())

    class Meta:
        constraints = [
            # (org_id, id)는 이후 Conversation과 InProgressQuery의 복합 FK가 가리키는 유일 키다(ERD 3.1).
            models.UniqueConstraint(fields=["org", "id"], name="demovisit_org_id_uniq"),
        ]
        # 시연 방문 24시간 정리(D16)가 쓴다.
        indexes = [models.Index(fields=["last_active_at"], name="demovisit_last_active_idx")]
