"""폴더 옮기기(시스템 아키텍처 5.6, API 명세서 3절 move, 확장 D41). 동시성은 test_folder_concurrency에서 본다."""

import uuid

import pytest
from django.utils import timezone
from rest_framework.exceptions import NotFound, PermissionDenied

from config.api_exceptions import InvalidInput, ProblemError
from library.folders.authority import admin_authority
from library.folders.models import Folder
from library.folders.paths import label_of
from library.folders.services import create_folder, move_folder
from organizations.models import Membership
from tests.factories import make_admin, make_department, make_folder, make_org
from tests.folder_helpers import path_violations

pytestmark = pytest.mark.django_db


def authority_of(membership):
    return admin_authority(Membership.objects.get(org=membership.org, user=membership.user))


@pytest.fixture
def org():
    return make_org("가상조직")


@pytest.fixture
def root(org):
    return Folder.objects.get(org=org, parent__isnull=True)


@pytest.fixture
def admin(org):
    return authority_of(make_admin(org))


def test_moving_a_folder_updates_the_whole_subtree_in_one_go(org, root, admin):
    source = create_folder(admin, root.id, "원본")
    child = create_folder(admin, source.id, "아래")
    grandchild = create_folder(admin, child.id, "더 아래")
    target = create_folder(admin, root.id, "대상")
    unrelated = create_folder(admin, root.id, "무관")
    unrelated_path = unrelated.path

    moved = move_folder(admin, source.id, target.id)

    for folder in (source, child, grandchild, unrelated):
        folder.refresh_from_db()
    assert moved.parent_id == target.id
    assert source.parent_id == target.id
    assert source.path == f"{target.path}.{label_of(source.id)}"
    assert child.path == f"{source.path}.{label_of(child.id)}"
    assert grandchild.path == f"{child.path}.{label_of(grandchild.id)}"
    assert unrelated.path == unrelated_path
    assert path_violations(org.id) == (0, 0, 0)


def test_the_name_and_the_creator_survive_a_move(org, root, admin):
    source = create_folder(admin, root.id, "원본")
    target = create_folder(admin, root.id, "대상")

    move_folder(admin, source.id, target.id)

    source.refresh_from_db()
    assert source.name == "원본"
    assert source.created_by_user_id == admin.user_id


def test_soft_deleted_descendants_move_with_the_subtree(org, root, admin):
    source = create_folder(admin, root.id, "원본")
    gone = create_folder(admin, source.id, "지운 하위")
    Folder.objects.filter(id=gone.id).update(deleted_at=timezone.now())
    target = create_folder(admin, root.id, "대상")

    move_folder(admin, source.id, target.id)

    gone.refresh_from_db()
    assert gone.path.startswith(f"{target.path}.{label_of(source.id)}.")
    assert path_violations(org.id) == (0, 0, 0)


def test_moving_to_the_current_parent_changes_nothing(org, root, admin):
    source = create_folder(admin, root.id, "원본")
    before = source.path

    assert move_folder(admin, source.id, root.id).parent_id == root.id
    source.refresh_from_db()
    assert source.path == before


def test_a_folder_cannot_move_into_itself_or_its_own_descendants(org, root, admin):
    source = create_folder(admin, root.id, "원본")
    child = create_folder(admin, source.id, "아래")
    grandchild = create_folder(admin, child.id, "더 아래")

    for target in (source, child, grandchild):
        with pytest.raises(InvalidInput):
            move_folder(admin, source.id, target.id)
    assert path_violations(org.id) == (0, 0, 0)


def test_the_root_folder_cannot_be_moved(org, root, admin):
    other = create_folder(admin, root.id, "다른 폴더")

    with pytest.raises(InvalidInput):
        move_folder(admin, root.id, other.id)


def test_a_same_name_under_the_target_conflicts_and_nothing_changes(org, root, admin):
    source = create_folder(admin, root.id, "중복")
    target = create_folder(admin, root.id, "대상")
    create_folder(admin, target.id, "중복")

    with pytest.raises(ProblemError) as caught:
        move_folder(admin, source.id, target.id)

    assert caught.value.problem_code == "FOLDER_NAME_CONFLICT"
    source.refresh_from_db()
    assert source.parent_id == root.id
    assert path_violations(org.id) == (0, 0, 0)


def test_a_soft_deleted_namesake_under_the_target_does_not_conflict(org, root, admin):
    source = create_folder(admin, root.id, "중복")
    target = create_folder(admin, root.id, "대상")
    old = create_folder(admin, target.id, "중복")
    Folder.objects.filter(id=old.id).update(deleted_at=timezone.now())

    move_folder(admin, source.id, target.id)

    source.refresh_from_db()
    assert source.parent_id == target.id


def test_missing_foreign_or_deleted_source_or_target_is_not_found(org, root, admin):
    foreign = make_folder(make_org(), name="남의 폴더")
    deleted = create_folder(admin, root.id, "지운 폴더")
    Folder.objects.filter(id=deleted.id).update(deleted_at=timezone.now())
    source = create_folder(admin, root.id, "원본")

    for bad in (uuid.uuid4(), foreign.id, deleted.id):
        with pytest.raises(NotFound):
            move_folder(admin, bad, root.id)
        with pytest.raises(NotFound):
            move_folder(admin, source.id, bad)


def test_only_an_org_all_admin_can_move(org, root, admin):
    source = create_folder(admin, root.id, "원본")
    target = create_folder(admin, root.id, "대상")
    department_admin = authority_of(make_admin(org, make_department(org)))

    with pytest.raises(PermissionDenied):
        move_folder(department_admin, source.id, target.id)
    source.refresh_from_db()
    assert source.parent_id == root.id
