"""Folder, FolderDepartment 모델과 DB 제약(ERD 1절 폴더 경로 불변식, 3.1~3.3, 시스템 아키텍처 5.6)."""

import uuid

import pytest
from django.db import IntegrityError, connection, transaction
from django.db.migrations.executor import MigrationExecutor

from library.folders.models import Folder, FolderDepartment, Visibility
from library.folders.paths import child_path, label_of
from tests.factories import make_department, make_folder, make_membership, make_org, make_user

pytestmark = pytest.mark.django_db


def insert_folder(org, parent, name, folder_id=None, path=None, **extra):
    folder_id = folder_id or uuid.uuid4()
    return Folder.objects.create(
        id=folder_id,
        org=org,
        parent=parent,
        name=name,
        path=path or child_path(parent.path if parent else None, folder_id),
        **extra,
    )


def test_label_is_the_uuid_hex_with_32_lowercase_hex_digits_and_no_hyphens():
    folder_id = uuid.UUID("12345678-1234-4234-8234-1234567890AB")

    assert label_of(folder_id) == "123456781234423482341234567890ab"
    assert child_path(None, folder_id) == "123456781234423482341234567890ab"
    assert child_path("aaa.bbb", folder_id) == "aaa.bbb.123456781234423482341234567890ab"


def test_creating_an_organization_creates_its_root_folder():
    org = make_org("가상조직 루트")

    root = Folder.objects.get(org=org, parent__isnull=True)

    assert root.name == "가상조직 루트"
    assert root.visibility == Visibility.ORG
    assert root.path == label_of(root.id)
    assert root.created_by_user_id is None
    assert root.deleted_at is None


def test_an_organization_has_only_one_root_folder():
    org = make_org()

    with pytest.raises(IntegrityError), transaction.atomic():
        insert_folder(org, None, "두 번째 루트")


def test_the_path_must_end_with_the_folders_own_id_label():
    org = make_org()
    root = Folder.objects.get(org=org, parent__isnull=True)

    with pytest.raises(IntegrityError), transaction.atomic():
        insert_folder(org, root, "틀린 경로", path=f"{root.path}.{label_of(uuid.uuid4())}")


def test_a_child_path_must_extend_the_parent_path_by_one_label():
    org = make_org()
    root = Folder.objects.get(org=org, parent__isnull=True)
    folder_id = uuid.uuid4()

    with pytest.raises(IntegrityError), transaction.atomic():
        # 부모 경로를 건너뛴 경로(라벨은 자기 id지만 부모 아래가 아니다).
        insert_folder(org, root, "건너뜀", folder_id=folder_id, path=label_of(folder_id))


def test_names_are_unique_under_one_parent_among_live_folders():
    org = make_org()
    root = Folder.objects.get(org=org, parent__isnull=True)
    first = insert_folder(org, root, "구매 규정")
    insert_folder(org, first, "구매 규정")  # 다른 부모 아래는 같은 이름이어도 된다.

    with pytest.raises(IntegrityError), transaction.atomic():
        insert_folder(org, root, "구매 규정")


def test_a_soft_deleted_folder_frees_its_name():
    from django.utils import timezone

    org = make_org()
    root = Folder.objects.get(org=org, parent__isnull=True)
    old = insert_folder(org, root, "임시")
    Folder.objects.filter(id=old.id).update(deleted_at=timezone.now())

    again = insert_folder(org, root, "임시")

    assert again.id != old.id


def test_a_parent_must_belong_to_the_same_organization():
    org, other = make_org(), make_org()
    other_root = Folder.objects.get(org=other, parent__isnull=True)

    with pytest.raises(IntegrityError), transaction.atomic():
        insert_folder(org, other_root, "남의 조직 아래")


def test_the_creator_must_be_a_member_of_the_same_organization():
    org, other = make_org(), make_org()
    root = Folder.objects.get(org=org, parent__isnull=True)
    outsider = make_user()
    make_membership(other, outsider)
    member = make_user()
    make_membership(org, member)

    with pytest.raises(IntegrityError), transaction.atomic():
        insert_folder(org, root, "외부인이 만듦", created_by_user=outsider)
    assert insert_folder(org, root, "구성원이 만듦", created_by_user=member).created_by_user_id == member.id


def test_visibility_accepts_only_org_or_departments():
    org = make_org()
    root = Folder.objects.get(org=org, parent__isnull=True)

    with pytest.raises(IntegrityError), transaction.atomic():
        insert_folder(org, root, "이상한 범위", visibility="PUBLIC")


def test_a_folder_department_must_use_a_department_of_the_same_organization():
    org, other = make_org(), make_org()
    folder = make_folder(org, name="범위 폴더", visibility=Visibility.DEPARTMENTS)
    own = make_department(org)
    foreign = make_department(other)

    FolderDepartment.objects.create(org=org, folder=folder, department=own)
    with pytest.raises(IntegrityError), transaction.atomic():
        FolderDepartment.objects.create(org=org, folder=folder, department=foreign)


def test_a_folder_department_must_use_a_folder_of_the_same_organization():
    org, other = make_org(), make_org()
    foreign_folder = make_folder(other, name="남의 폴더", visibility=Visibility.DEPARTMENTS)
    department = make_department(org)

    with pytest.raises(IntegrityError), transaction.atomic():
        FolderDepartment.objects.create(org=org, folder=foreign_folder, department=department)


def test_the_descendant_lookup_finds_a_whole_subtree_through_the_ltree_operator():
    org = make_org()
    top = make_folder(org, name="위")
    child = make_folder(org, parent=top, name="아래")
    grandchild = make_folder(org, parent=child, name="더 아래")
    sibling = make_folder(org, name="옆")

    found = set(Folder.objects.filter(org=org, path__descendant_of=top.path).values_list("id", flat=True))

    assert found == {top.id, child.id, grandchild.id}
    assert sibling.id not in found


def test_the_path_column_has_a_gist_index():
    with connection.cursor() as cursor:
        cursor.execute("SELECT indexdef FROM pg_indexes WHERE tablename = 'library_folder'")
        definitions = [row[0] for row in cursor.fetchall()]

    assert any("USING gist" in d and "(path)" in d for d in definitions)


@pytest.mark.django_db(transaction=True)
def test_library_folder_migration_reverses_and_reapplies_and_backfills_roots():
    from organizations.models import Organization

    org = make_org("되돌리기 조직")
    executor = MigrationExecutor(connection)
    executor.migrate([("library", "0001_extensions")])
    with connection.cursor() as cursor:
        cursor.execute("SELECT to_regclass('library_folder')")
        assert cursor.fetchone()[0] is None

    executor = MigrationExecutor(connection)
    executor.migrate(executor.loader.graph.leaf_nodes())

    assert Folder.objects.filter(org_id=org.id, parent__isnull=True).count() == 1
    assert Organization.objects.filter(id=org.id).exists()
