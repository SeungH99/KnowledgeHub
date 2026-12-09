"""폴더 이름 바꾸기와 기본 범위 바꾸기(시스템 아키텍처 5.6, API 명세서 3절 PATCH, 확장 D52)."""

import uuid

import pytest
from rest_framework.exceptions import NotFound, PermissionDenied

from config.api_exceptions import InvalidInput, ProblemError
from library.folders.authority import admin_authority
from library.folders.models import Folder, FolderDepartment, Visibility
from library.folders.scope import Scope
from library.folders.services import create_folder, rename_folder, set_default_scope
from organizations.models import Membership
from tests.factories import make_admin, make_department, make_folder, make_org

pytestmark = pytest.mark.django_db


def authority_of(membership):
    return admin_authority(Membership.objects.get(org=membership.org, user=membership.user))


@pytest.fixture
def org():
    return make_org("가상조직")


@pytest.fixture
def root(org):
    return Folder.objects.get(org=org, parent__isnull=True)


def test_renaming_changes_only_the_name_and_keeps_the_path(org, root):
    admin = authority_of(make_admin(org))
    folder = create_folder(admin, root.id, "옛 이름")
    child = create_folder(admin, folder.id, "아래")
    old_paths = (folder.path, child.path)

    renamed = rename_folder(admin, folder.id, "새 이름")

    folder.refresh_from_db()
    child.refresh_from_db()
    assert renamed.name == folder.name == "새 이름"
    assert (folder.path, child.path) == old_paths


def test_renaming_to_the_same_name_is_a_no_op(org, root):
    admin = authority_of(make_admin(org))
    folder = create_folder(admin, root.id, "그대로")

    assert rename_folder(admin, folder.id, "그대로").name == "그대로"


def test_renaming_to_a_sibling_name_conflicts(org, root):
    admin = authority_of(make_admin(org))
    create_folder(admin, root.id, "이미 있음")
    folder = create_folder(admin, root.id, "바꿀 폴더")

    with pytest.raises(ProblemError) as caught:
        rename_folder(admin, folder.id, "이미 있음")

    assert caught.value.problem_code == "FOLDER_NAME_CONFLICT"
    folder.refresh_from_db()
    assert folder.name == "바꿀 폴더"


def test_the_root_folder_cannot_be_renamed(org, root):
    with pytest.raises(InvalidInput):
        rename_folder(authority_of(make_admin(org)), root.id, "루트 새 이름")


def test_a_missing_or_foreign_or_deleted_folder_is_not_found(org):
    from django.utils import timezone

    admin = authority_of(make_admin(org))
    foreign = make_folder(make_org(), name="남의 폴더")
    deleted = make_folder(org, name="지운 폴더")
    Folder.objects.filter(id=deleted.id).update(deleted_at=timezone.now())

    for folder_id in (uuid.uuid4(), foreign.id, deleted.id):
        with pytest.raises(NotFound):
            rename_folder(admin, folder_id, "아무거나")


def test_a_department_admin_can_rename_a_folder_it_created(org, root):
    admin = authority_of(make_admin(org, make_department(org)))
    own_department = next(iter(admin.department_ids))
    folder = create_folder(admin, root.id, "내 폴더", Scope(Visibility.DEPARTMENTS, frozenset({own_department})))

    assert rename_folder(admin, folder.id, "내 폴더 새 이름").name == "내 폴더 새 이름"


def test_a_department_admin_cannot_rename_a_folder_someone_else_created(org, root):
    boss = authority_of(make_admin(org))
    department = make_department(org)
    other = authority_of(make_admin(org, department))
    folder = create_folder(boss, root.id, "관리자 폴더")

    with pytest.raises(PermissionDenied):
        rename_folder(other, folder.id, "가로채기")
    folder.refresh_from_db()
    assert folder.name == "관리자 폴더"


def test_a_department_admin_cannot_rename_a_system_folder_without_a_creator(org, root):
    admin = authority_of(make_admin(org, make_department(org)))
    system_folder = make_folder(org, name="시스템 폴더", created_by_user=None)

    with pytest.raises(PermissionDenied):
        rename_folder(admin, system_folder.id, "바꾸기")


# --- 기본 범위 바꾸기 ---


def test_an_org_all_admin_replaces_the_default_scope(org, root):
    admin = authority_of(make_admin(org))
    first, second = make_department(org), make_department(org)
    folder = create_folder(admin, root.id, "범위 바꿀 폴더", Scope(Visibility.DEPARTMENTS, frozenset({first.id})))

    updated = set_default_scope(admin, folder.id, Scope(Visibility.DEPARTMENTS, frozenset({second.id})))

    assert updated.visibility == Visibility.DEPARTMENTS
    assert set(FolderDepartment.objects.filter(folder=folder).values_list("department_id", flat=True)) == {second.id}

    set_default_scope(admin, folder.id, Scope(Visibility.ORG, frozenset()))
    folder.refresh_from_db()
    assert folder.visibility == Visibility.ORG
    assert not FolderDepartment.objects.filter(folder=folder).exists()


def test_a_department_admin_cannot_change_a_default_scope_even_for_its_own_folder(org, root):
    department = make_department(org)
    admin = authority_of(make_admin(org, department))
    folder = create_folder(admin, root.id, "내 폴더", Scope(Visibility.DEPARTMENTS, frozenset({department.id})))

    with pytest.raises(PermissionDenied):
        set_default_scope(admin, folder.id, Scope(Visibility.DEPARTMENTS, frozenset({department.id})))


def test_the_root_default_scope_stays_org(org, root):
    admin = authority_of(make_admin(org))
    department = make_department(org)

    with pytest.raises(InvalidInput):
        set_default_scope(admin, root.id, Scope(Visibility.DEPARTMENTS, frozenset({department.id})))
