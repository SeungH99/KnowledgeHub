"""Folder, FolderDepartment(ERD 2절, 3절). 모든 폴더 행은 조직 격리 복합 FK로 같은 조직의 행만 가리킨다(마이그레이션의 RunSQL).

`path`는 ltree이고 라벨은 부모 경로 + 자기 id의 uuid.hex다(paths.py). 하위 트리 조회와 이동은 `<@`와 GiST 인덱스를 쓴다.
"""

import uuid

from django.contrib.postgres.indexes import GistIndex
from django.db import models
from django.db.models.functions import Now

from organizations.models import Department, Organization, User


class LtreeField(models.Field):
    """PostgreSQL ltree 열. 파이썬 값은 점으로 이은 문자열이다."""

    description = "PostgreSQL ltree path"

    def db_type(self, connection):
        return "ltree"

    def get_prep_value(self, value):
        return None if value is None else str(value)

    def from_db_value(self, value, expression, connection):
        return value


@LtreeField.register_lookup
class DescendantOf(models.Lookup):
    """`path__descendant_of=값`: 열이 값의 하위(자기 자신 포함)다. ltree `<@`."""

    lookup_name = "descendant_of"

    def as_sql(self, compiler, connection):
        lhs, lhs_params = self.process_lhs(compiler, connection)
        rhs, rhs_params = self.process_rhs(compiler, connection)
        return f"{lhs} <@ ({rhs})::ltree", [*lhs_params, *rhs_params]


class Visibility(models.TextChoices):
    ORG = "ORG"
    DEPARTMENTS = "DEPARTMENTS"


class Folder(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    org = models.ForeignKey(Organization, on_delete=models.PROTECT)
    # 루트만 부모가 없다. (org_id, parent_id) -> (org_id, id) 복합 FK가 다른 조직 폴더를 막는다.
    parent = models.ForeignKey("self", null=True, blank=True, on_delete=models.PROTECT, related_name="children")
    path = LtreeField()
    name = models.CharField(max_length=200)
    # 폴더의 기본 열람 범위. 이미 있는 문서의 범위는 바뀌지 않는다(ERD 1절).
    visibility = models.CharField(max_length=16, choices=Visibility.choices, default=Visibility.ORG)
    # 루트는 시스템이 만들므로 비어 있다. (org_id, created_by_user_id) -> Membership 복합 FK(ERD 3.1 행위자).
    created_by_user = models.ForeignKey(User, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(db_default=Now())
    deleted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            # (org_id, id)는 복합 FK가 가리키는 유일 키다(ERD 3.1).
            models.UniqueConstraint(fields=["org", "id"], name="folder_org_id_uniq"),
            # 같은 부모 아래 이름은 지우지 않은 폴더끼리만 유일하다(ERD 3.2). 소프트 삭제 뒤 같은 이름을 다시 만들 수 있다.
            models.UniqueConstraint(
                fields=["org", "parent", "name"],
                condition=models.Q(deleted_at__isnull=True),
                name="folder_org_parent_name_uniq",
            ),
            # 조직마다 루트 하나(ERD 3.2).
            models.UniqueConstraint(
                fields=["org"], condition=models.Q(parent__isnull=True), name="folder_org_root_uniq"
            ),
            models.CheckConstraint(condition=models.Q(visibility__in=Visibility.values), name="folder_visibility_valid"),
        ]
        indexes = [GistIndex(fields=["path"], name="folder_path_gist")]


class FolderDepartment(models.Model):
    """폴더 기본 열람 범위의 부서 목록(`visibility = DEPARTMENTS`일 때). DocumentDepartment와 같은 모양이다."""

    pk = models.CompositePrimaryKey("org_id", "folder_id", "department_id")
    org = models.ForeignKey(Organization, on_delete=models.PROTECT)
    folder = models.ForeignKey(Folder, on_delete=models.PROTECT)
    department = models.ForeignKey(Department, on_delete=models.PROTECT)
