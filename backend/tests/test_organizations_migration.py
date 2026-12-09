"""조직 격리 복합 FK는 ORM 밖(RunSQL)이라 DB 카탈로그와 순방향·역방향 마이그레이션을 직접 확인한다(ERD 3.1)."""

import pytest
from django.db import connection
from django.db.migrations.executor import MigrationExecutor

COMPOSITE_FKS = {
    "deptmembership_org_user_membership_fk",
    "deptmembership_org_department_fk",
    "adminscope_org_user_membership_fk",
    "adminscope_org_department_fk",
    "demovisit_org_user_membership_fk",
    "idempotency_org_user_membership_fk",
}
TARGET_KEYS = {"department_org_id_uniq", "demovisit_org_id_uniq"}


def constraints(kind):
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT conname, confdeltype FROM pg_constraint WHERE contype = %s AND conname LIKE ANY(%s)",
            [kind, ["%_fk", "%_uniq"]],
        )
        return dict(cursor.fetchall())


@pytest.mark.django_db
def test_composite_foreign_keys_exist_with_no_action_on_delete():
    found = constraints("f")

    assert COMPOSITE_FKS <= found.keys()
    assert {found[name] for name in COMPOSITE_FKS} == {"a"}  # 'a' = NO ACTION


@pytest.mark.django_db
def test_referenced_composite_unique_keys_exist():
    assert TARGET_KEYS <= constraints("u").keys()


@pytest.mark.django_db(transaction=True)
def test_organizations_migration_reverses_and_reapplies():
    executor = MigrationExecutor(connection)
    executor.migrate([("organizations", None)])
    assert not COMPOSITE_FKS & constraints("f").keys()

    executor = MigrationExecutor(connection)
    executor.migrate(executor.loader.graph.leaf_nodes())

    assert COMPOSITE_FKS <= constraints("f").keys()
