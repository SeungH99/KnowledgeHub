"""폴더 지우기(소프트 삭제)와 매일 정리의 폴더 쪽 규칙(시스템 아키텍처 5.6, API 명세서 3절 DELETE, 확장 D26)."""

import uuid

import pytest
from django.utils import timezone
from rest_framework.exceptions import NotFound, PermissionDenied

from config.api_exceptions import InvalidInput, ProblemError
from library.folders import occupancy
from library.folders.authority import admin_authority
from library.folders.models import Folder, FolderDepartment, Visibility
from library.folders.scope import Scope
from library.folders.services import create_folder, delete_folder, purge_deleted_folders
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


@pytest.fixture
def admin(org):
    return authority_of(make_admin(org))


def test_an_empty_folder_is_soft_deleted(org, root, admin):
    folder = create_folder(admin, root.id, "빈 폴더")

    deleted = delete_folder(admin, folder.id)

    folder.refresh_from_db()
    assert deleted.deleted_at is not None
    assert folder.deleted_at == deleted.deleted_at
    assert Folder.objects.filter(id=folder.id).exists()  # 행은 남는다(소프트 삭제)


def test_the_same_name_can_be_created_again_after_a_soft_delete(org, root, admin):
    folder = create_folder(admin, root.id, "다시 만들 이름")
    delete_folder(admin, folder.id)

    again = create_folder(admin, root.id, "다시 만들 이름")

    assert again.id != folder.id
    assert Folder.objects.filter(org=org, name="다시 만들 이름").count() == 2
    assert Folder.objects.filter(org=org, name="다시 만들 이름", deleted_at__isnull=True).count() == 1


def test_a_folder_with_live_subfolders_is_not_empty_and_reports_the_counts(org, root, admin):
    folder = create_folder(admin, root.id, "내용 있음")
    create_folder(admin, folder.id, "하나")
    create_folder(admin, folder.id, "둘")
    gone = create_folder(admin, folder.id, "지운 하위")
    delete_folder(admin, gone.id)

    with pytest.raises(ProblemError) as caught:
        delete_folder(admin, folder.id)

    assert caught.value.problem_code == "FOLDER_NOT_EMPTY"
    assert caught.value.extra == {"child_folder_count": 2, "document_count": 0}
    folder.refresh_from_db()
    assert folder.deleted_at is None


def test_documents_make_a_folder_not_empty_too(org, root, admin, monkeypatch):
    # Document 모델은 이후 이슈에서 생긴다. 여기서는 폴더 쪽이 occupancy를 부르고 그 수를 알리는 연결만 확인한다.
    folder = create_folder(admin, root.id, "문서 있음")
    monkeypatch.setattr(occupancy, "count_documents", lambda org_id, folder_id: 3 if folder_id == folder.id else 0)

    with pytest.raises(ProblemError) as caught:
        delete_folder(admin, folder.id)

    assert caught.value.extra == {"child_folder_count": 0, "document_count": 3}


def test_the_root_folder_cannot_be_deleted(org, root, admin):
    with pytest.raises(InvalidInput):
        delete_folder(admin, root.id)


def test_missing_foreign_or_already_deleted_folders_are_not_found(org, root, admin):
    foreign = make_folder(make_org(), name="남의 폴더")
    deleted = create_folder(admin, root.id, "이미 지움")
    delete_folder(admin, deleted.id)

    for folder_id in (uuid.uuid4(), foreign.id, deleted.id):
        with pytest.raises(NotFound):
            delete_folder(admin, folder_id)


def test_only_an_org_all_admin_can_delete(org, root, admin):
    department = make_department(org)
    department_admin = authority_of(make_admin(org, department))
    folder = create_folder(department_admin, root.id, "내 폴더", Scope(Visibility.DEPARTMENTS, frozenset({department.id})))

    with pytest.raises(PermissionDenied):
        delete_folder(department_admin, folder.id)
    folder.refresh_from_db()
    assert folder.deleted_at is None


# --- 매일 정리의 폴더 쪽 규칙: 소프트 삭제 폴더는 문서가 모두 물리 정리된 뒤, 하위부터 물리 삭제한다 ---


def test_purge_removes_soft_deleted_folders_but_keeps_live_ones(org, root, admin):
    live = create_folder(admin, root.id, "살아 있음")
    dead = create_folder(admin, root.id, "지움")
    delete_folder(admin, dead.id)

    assert purge_deleted_folders(org.id) == 1

    assert Folder.objects.filter(id=live.id).exists()
    assert not Folder.objects.filter(id=dead.id).exists()


def test_purge_removes_a_deleted_chain_from_the_bottom_up(org, root, admin):
    parent = create_folder(admin, root.id, "위")
    child = create_folder(admin, parent.id, "아래")
    grandchild = create_folder(admin, child.id, "더 아래")
    for folder in (grandchild, child, parent):
        delete_folder(admin, folder.id)

    assert purge_deleted_folders(org.id) == 3
    assert not Folder.objects.filter(id__in=[parent.id, child.id, grandchild.id]).exists()


def test_purge_keeps_a_deleted_folder_while_documents_still_reference_it(org, root, admin, monkeypatch):
    kept = create_folder(admin, root.id, "문서가 남음")
    freed = create_folder(admin, root.id, "문서 없음")
    delete_folder(admin, kept.id)
    delete_folder(admin, freed.id)
    monkeypatch.setattr(occupancy, "folder_ids_with_documents", lambda org_id: {kept.id})

    assert purge_deleted_folders(org.id) == 1

    assert Folder.objects.filter(id=kept.id).exists()
    assert not Folder.objects.filter(id=freed.id).exists()


def test_purge_keeps_the_parent_of_a_kept_folder(org, root, admin, monkeypatch):
    parent = create_folder(admin, root.id, "위")
    child = create_folder(admin, parent.id, "문서가 남은 아래")
    delete_folder(admin, child.id)
    delete_folder(admin, parent.id)
    monkeypatch.setattr(occupancy, "folder_ids_with_documents", lambda org_id: {child.id})

    assert purge_deleted_folders(org.id) == 0

    assert Folder.objects.filter(id__in=[parent.id, child.id]).count() == 2


def test_purge_removes_the_default_scope_rows_of_a_purged_folder(org, root, admin):
    department = make_department(org)
    folder = create_folder(admin, root.id, "범위 폴더", Scope(Visibility.DEPARTMENTS, frozenset({department.id})))
    delete_folder(admin, folder.id)

    purge_deleted_folders(org.id)

    assert not FolderDepartment.objects.filter(folder_id=folder.id).exists()


def test_purge_only_touches_the_given_organization(org, root, admin):
    other_org = make_org()
    other = make_folder(other_org, name="남의 지운 폴더")
    Folder.objects.filter(id=other.id).update(deleted_at=timezone.now())
    mine = create_folder(admin, root.id, "내 지운 폴더")
    delete_folder(admin, mine.id)

    purge_deleted_folders(org.id)

    assert Folder.objects.filter(id=other.id).exists()


# --- 문서가 생긴 뒤(이슈 5): occupancy가 실제 Document 행을 센다 ---


def test_count_documents_counts_drafts_and_pending_files_but_not_deleted_ones(org, root):
    from tests.document_helpers import make_document

    folder = make_folder(org)
    child = make_folder(org, parent=folder)
    make_document(org, folder, lifecycle="DRAFT")
    make_document(org, folder, lifecycle="UPLOAD_PENDING")
    make_document(org, folder, lifecycle="READY")
    make_document(org, folder, lifecycle="READY", deleted_at=timezone.now())
    make_document(org, child)

    assert occupancy.count_documents(org.id, folder.id) == 3  # 바로 아래만, 지운 문서 제외
    assert occupancy.count_documents(org.id, child.id) == 1
    assert occupancy.count_documents(org.id, root.id) == 0


def test_count_documents_ignores_other_organizations(org):
    from tests.document_helpers import make_document

    folder = make_folder(org)
    make_document(org, folder)

    assert occupancy.count_documents(make_org().id, folder.id) == 0


def test_folder_ids_with_documents_include_folders_that_only_hold_deleted_documents(org):
    from tests.document_helpers import make_document

    live, soft_deleted, empty = make_folder(org), make_folder(org), make_folder(org)
    make_document(org, live)
    make_document(org, soft_deleted, deleted_at=timezone.now())

    assert occupancy.folder_ids_with_documents(org.id) == {live.id, soft_deleted.id}
    assert empty.id not in occupancy.folder_ids_with_documents(org.id)
    assert occupancy.folder_ids_with_documents(make_org().id) == set()


def test_a_folder_holding_only_a_draft_or_a_pending_file_cannot_be_deleted(org, root, admin):
    from tests.document_helpers import make_document

    folder = create_folder(admin, root.id, "저장 전과 파일 대기만")
    make_document(org, folder, lifecycle="DRAFT")
    make_document(org, folder, lifecycle="UPLOAD_PENDING")

    with pytest.raises(ProblemError) as caught:
        delete_folder(admin, folder.id)

    assert caught.value.problem_code == "FOLDER_NOT_EMPTY"
    assert caught.value.extra == {"child_folder_count": 0, "document_count": 2}


def test_purge_keeps_a_deleted_folder_that_still_holds_a_soft_deleted_document(org, root, admin):
    from tests.document_helpers import make_document

    kept = create_folder(admin, root.id, "지운 문서가 남음")
    freed = create_folder(admin, root.id, "문서 없음")
    make_document(org, kept, deleted_at=timezone.now())
    delete_folder(admin, freed.id)
    Folder.objects.filter(id=kept.id).update(deleted_at=timezone.now())

    assert purge_deleted_folders(org.id) == 1

    assert Folder.objects.filter(id=kept.id).exists()
    assert not Folder.objects.filter(id=freed.id).exists()
