"""폴더 서비스(시스템 아키텍처 5.6, 6.1). 잠금 순서: 조직 advisory lock(옮기기·지우기) -> 부모 Folder 행.

서비스는 호출하는 쪽의 트랜잭션 안에서 돈다(멱등 서비스가 연 트랜잭션 또는 자기 트랜잭션).
권한 판정 중 역할(ORG_ALL, DEPARTMENT)은 AdminAuthority로, 열람 범위는 scope.py로 한다.
"""

import uuid

from django.db import IntegrityError, transaction
from rest_framework.exceptions import NotFound, PermissionDenied

from config.api_exceptions import ProblemError
from library.folders.models import Folder, FolderDepartment, Visibility
from library.folders.paths import child_path
from library.folders.scope import check_selectable, effective_default_scope

NAME_CONSTRAINT = "folder_org_parent_name_uniq"


def ensure_root_folder(org):
    """조직의 루트 폴더를 돌려준다. 없으면 만든다(이름은 조직 이름, 범위는 ORG, 만든 사람 없음)."""
    root = Folder.objects.filter(org=org, parent__isnull=True).first()
    if root is None:
        folder_id = uuid.uuid4()
        root = Folder.objects.create(
            id=folder_id,
            org=org,
            parent=None,
            path=child_path(None, folder_id),
            name=org.name,
            visibility=Visibility.ORG,
        )
    return root


def _require_manage(authority):
    if not authority.can_manage:
        raise PermissionDenied()


def _lock_live_folder(org_id, folder_id):
    """지우지 않은 폴더 행을 FOR UPDATE로 잠그고 돌려준다. 없는·지운·다른 조직 폴더는 모두 같은 404다."""
    folder = Folder.objects.select_for_update().filter(org_id=org_id, id=folder_id, deleted_at__isnull=True).first()
    if folder is None:
        raise NotFound()
    return folder


def _name_conflict(exc):
    diag = getattr(exc.__cause__, "diag", None)
    return getattr(diag, "constraint_name", None) == NAME_CONSTRAINT


def _same_name_exists(org_id, parent_id, name, excluding=None):
    siblings = Folder.objects.filter(org_id=org_id, parent_id=parent_id, name=name, deleted_at__isnull=True)
    if excluding is not None:
        siblings = siblings.exclude(id=excluding)
    return siblings.exists()


@transaction.atomic
def create_folder(authority, parent_id, name, scope=None):
    """부모 행 FOR UPDATE 뒤 같은 부모 아래 이름을 확인하고 만든다(확장 D30). scope가 없으면 effective_default_scope다."""
    _require_manage(authority)
    parent = _lock_live_folder(authority.org_id, parent_id)
    if scope is None:
        scope = effective_default_scope(authority, parent)
    else:
        check_selectable(authority, scope)
    if _same_name_exists(authority.org_id, parent.id, name):
        raise ProblemError("FOLDER_NAME_CONFLICT")

    folder_id = uuid.uuid4()
    try:
        with transaction.atomic():
            folder = Folder.objects.create(
                id=folder_id,
                org_id=authority.org_id,
                parent=parent,
                path=child_path(parent.path, folder_id),
                name=name,
                visibility=scope.visibility,
                created_by_user_id=authority.user_id,
            )
    except IntegrityError as exc:
        # 이름 바꾸기·옮기기는 부모 행을 잠그지 않아 같은 이름이 그 사이에 생길 수 있다. 유일 제약이 마지막 방어선이다.
        if _name_conflict(exc):
            raise ProblemError("FOLDER_NAME_CONFLICT") from exc
        raise
    _set_departments(folder, scope)
    return folder


def _set_departments(folder, scope):
    FolderDepartment.objects.filter(org_id=folder.org_id, folder_id=folder.id).delete()
    for department_id in sorted(scope.department_ids, key=str):
        FolderDepartment.objects.create(org_id=folder.org_id, folder_id=folder.id, department_id=department_id)
