"""폴더 만들기와 열람 범위 규칙(시스템 아키텍처 5.6, API 명세서 3절 ADMIN 폴더 권한, 확장 D30, D52)."""

import pytest
from rest_framework.exceptions import NotFound, PermissionDenied

from config.api_exceptions import InvalidInput, ProblemError
from library.folders.authority import admin_authority
from library.folders.models import Folder, FolderDepartment, Visibility
from library.folders.paths import label_of
from library.folders.scope import Scope, effective_default_scope
from library.folders.services import create_folder
from organizations.models import Membership, Role
from tests.factories import make_admin, make_department, make_folder, make_membership, make_org, make_user

pytestmark = pytest.mark.django_db


@pytest.fixture
def org():
    return make_org("가상조직")


@pytest.fixture
def root(org):
    return Folder.objects.get(org=org, parent__isnull=True)


def authority_of(membership):
    return admin_authority(Membership.objects.get(org=membership.org, user=membership.user))


def departments_of(folder):
    return set(FolderDepartment.objects.filter(folder=folder).values_list("department_id", flat=True))


# --- 권한 판정(AdminScope) ---


def test_an_org_all_admin_has_org_wide_authority(org):
    authority = authority_of(make_admin(org))

    assert authority.org_all is True
    assert authority.can_manage is True


def test_a_department_admin_has_authority_over_the_departments_of_its_scopes(org):
    first, second = make_department(org), make_department(org)
    authority = authority_of(make_admin(org, first, second))

    assert authority.org_all is False
    assert authority.department_ids == {first.id, second.id}
    assert authority.can_manage is True


def test_an_admin_without_any_scope_cannot_manage_anything(org):
    membership = make_membership(org, make_user(), Role.ADMIN)

    authority = authority_of(membership)

    assert authority.can_manage is False


# --- 만들기 ---


def test_a_created_folder_hangs_under_its_parent_with_the_parent_path_plus_its_own_hex_label(org, root):
    admin = authority_of(make_admin(org))

    folder = create_folder(admin, root.id, "구매 규정")

    folder.refresh_from_db()
    assert (folder.parent_id, folder.org_id, folder.name) == (root.id, org.id, "구매 규정")
    assert folder.path == f"{root.path}.{label_of(folder.id)}"
    assert folder.created_by_user_id == admin.membership.user_id
    assert folder.deleted_at is None


def test_the_scope_defaults_to_the_effective_default_scope_of_the_parent(org, root):
    admin = authority_of(make_admin(org))
    sales = make_department(org)
    parent = create_folder(admin, root.id, "영업", Scope(Visibility.DEPARTMENTS, frozenset({sales.id})))

    child = create_folder(admin, parent.id, "하위")

    assert (child.visibility, departments_of(child)) == (Visibility.DEPARTMENTS, {sales.id})


def test_an_explicit_scope_is_stored_with_its_departments(org, root):
    admin = authority_of(make_admin(org))
    purchasing, sales = make_department(org), make_department(org)

    folder = create_folder(admin, root.id, "공동", Scope(Visibility.DEPARTMENTS, frozenset({purchasing.id, sales.id})))

    assert (folder.visibility, departments_of(folder)) == (Visibility.DEPARTMENTS, {purchasing.id, sales.id})


def test_the_same_name_under_the_same_parent_conflicts(org, root):
    admin = authority_of(make_admin(org))
    create_folder(admin, root.id, "구매 규정")

    with pytest.raises(ProblemError) as caught:
        create_folder(admin, root.id, "구매 규정")

    assert caught.value.problem_code == "FOLDER_NAME_CONFLICT"
    assert Folder.objects.filter(org=org, name="구매 규정").count() == 1


def test_the_same_name_is_fine_under_another_parent(org, root):
    admin = authority_of(make_admin(org))
    first = create_folder(admin, root.id, "첫째")
    second = create_folder(admin, root.id, "둘째")

    create_folder(admin, first.id, "공통 이름")
    create_folder(admin, second.id, "공통 이름")


def test_a_missing_parent_is_not_found(org):
    import uuid

    with pytest.raises(NotFound):
        create_folder(authority_of(make_admin(org)), uuid.uuid4(), "어디에도 없음")


def test_a_parent_in_another_organization_is_not_found(org):
    other_root = Folder.objects.get(org=make_org(), parent__isnull=True)

    with pytest.raises(NotFound):
        create_folder(authority_of(make_admin(org)), other_root.id, "남의 조직 아래")
    assert not Folder.objects.filter(name="남의 조직 아래").exists()


def test_a_soft_deleted_parent_is_not_found(org, root):
    from django.utils import timezone

    parent = make_folder(org, name="지운 폴더")
    Folder.objects.filter(id=parent.id).update(deleted_at=timezone.now())

    with pytest.raises(NotFound):
        create_folder(authority_of(make_admin(org)), parent.id, "지운 폴더 아래")


def test_an_admin_without_any_scope_cannot_create(org, root):
    authority = authority_of(make_membership(org, make_user(), Role.ADMIN))

    with pytest.raises(PermissionDenied):
        create_folder(authority, root.id, "권한 없음")


# --- 열람 범위 선택(SCOPE_NOT_ALLOWED) ---


def test_a_department_admin_can_create_a_folder_for_its_own_department(org, root):
    own = make_department(org)
    admin = authority_of(make_admin(org, own))

    folder = create_folder(admin, root.id, "우리 부서", Scope(Visibility.DEPARTMENTS, frozenset({own.id})))

    assert departments_of(folder) == {own.id}


def test_a_department_admin_cannot_pick_the_whole_organization(org, root):
    admin = authority_of(make_admin(org, make_department(org)))

    with pytest.raises(ProblemError) as caught:
        create_folder(admin, root.id, "전체 공개", Scope(Visibility.ORG, frozenset()))

    assert caught.value.problem_code == "SCOPE_NOT_ALLOWED"
    assert not Folder.objects.filter(name="전체 공개").exists()


def test_a_department_admin_cannot_pick_another_department(org, root):
    admin = authority_of(make_admin(org, make_department(org)))
    other = make_department(org)

    with pytest.raises(ProblemError) as caught:
        create_folder(admin, root.id, "남의 부서", Scope(Visibility.DEPARTMENTS, frozenset({other.id})))

    assert caught.value.problem_code == "SCOPE_NOT_ALLOWED"


def test_a_department_admin_cannot_add_a_department_of_another_organization_either(org, root):
    admin = authority_of(make_admin(org, make_department(org)))
    foreign = make_department(make_org())

    with pytest.raises(ProblemError) as caught:
        create_folder(admin, root.id, "남의 조직 부서", Scope(Visibility.DEPARTMENTS, frozenset({foreign.id})))

    assert caught.value.problem_code == "SCOPE_NOT_ALLOWED"


def test_an_org_all_admin_naming_a_department_of_another_organization_is_invalid_input(org, root):
    admin = authority_of(make_admin(org))
    foreign = make_department(make_org())

    with pytest.raises(InvalidInput):
        create_folder(admin, root.id, "없는 부서", Scope(Visibility.DEPARTMENTS, frozenset({foreign.id})))


@pytest.mark.parametrize(
    "scope",
    [Scope(Visibility.DEPARTMENTS, frozenset()), "with-departments"],
)
def test_a_scope_must_match_its_visibility(org, root, scope):
    admin = authority_of(make_admin(org))
    if scope == "with-departments":
        scope = Scope(Visibility.ORG, frozenset({make_department(org).id}))

    with pytest.raises(InvalidInput):
        create_folder(admin, root.id, "모양이 틀림", scope)


# --- effective_default_scope ---


def test_the_effective_default_scope_is_the_folder_default_when_the_admin_can_pick_it(org, root):
    sales = make_department(org)
    folder = make_folder(org, name="영업 문서", visibility=Visibility.DEPARTMENTS)
    FolderDepartment.objects.create(org=org, folder=folder, department=sales)
    admin = authority_of(make_admin(org))

    assert effective_default_scope(admin, folder) == Scope(Visibility.DEPARTMENTS, frozenset({sales.id}))
    assert effective_default_scope(admin, root) == Scope(Visibility.ORG, frozenset())


def test_the_effective_default_scope_falls_back_to_the_own_department_when_the_folder_default_is_out_of_reach(org, root):
    own, other = make_department(org), make_department(org)
    admin = authority_of(make_admin(org, own))
    shared = make_folder(org, name="공동", visibility=Visibility.DEPARTMENTS)
    FolderDepartment.objects.create(org=org, folder=shared, department=own)
    FolderDepartment.objects.create(org=org, folder=shared, department=other)

    assert effective_default_scope(admin, root) == Scope(Visibility.DEPARTMENTS, frozenset({own.id}))
    assert effective_default_scope(admin, shared) == Scope(Visibility.DEPARTMENTS, frozenset({own.id}))


def test_the_effective_default_scope_keeps_the_folder_default_when_it_fits_inside_the_own_departments(org):
    own, second = make_department(org), make_department(org)
    admin = authority_of(make_admin(org, own, second))
    folder = make_folder(org, name="우리 부서", visibility=Visibility.DEPARTMENTS)
    FolderDepartment.objects.create(org=org, folder=folder, department=own)

    assert effective_default_scope(admin, folder) == Scope(Visibility.DEPARTMENTS, frozenset({own.id}))
