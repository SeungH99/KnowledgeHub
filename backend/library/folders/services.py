"""폴더 서비스(시스템 아키텍처 5.6, 6.1). 잠금 순서: 조직 advisory lock(옮기기·지우기) -> 부모 Folder 행.

서비스는 호출하는 쪽의 트랜잭션 안에서 돈다(멱등 서비스가 연 트랜잭션 또는 자기 트랜잭션).
권한 판정 중 역할(ORG_ALL, DEPARTMENT)은 AdminAuthority로, 열람 범위는 scope.py로 한다.
"""

import uuid

from django.conf import settings
from django.db import IntegrityError, connection, transaction
from django.db.models import Exists, OuterRef
from django.utils import timezone
from rest_framework.exceptions import NotFound, PermissionDenied

from config.api_exceptions import InvalidInput, ProblemError
from library.folders import occupancy
from library.folders.models import Folder, FolderDepartment, Visibility
from library.folders.names import root_folder_name
from library.folders.paths import child_path
from library.folders.scope import check_selectable, effective_default_scope

NAME_CONSTRAINT = "folder_org_parent_name_uniq"


def ensure_root_folder(org):
    """조직의 루트 폴더를 돌려준다. 없으면 만든다(이름은 조직 이름을 폴더 이름 규칙에 맞춘 것, 범위는 ORG, 만든 사람 없음).

    루트 이름은 만들 때 한 번 정해지고 조직 이름을 바꿔도 따라가지 않는다(루트는 이름 바꾸기가 막혀 있다).
    """
    root = Folder.objects.filter(org=org, parent__isnull=True).first()
    if root is None:
        folder_id = uuid.uuid4()
        root = Folder.objects.create(
            id=folder_id,
            org=org,
            parent=None,
            path=child_path(None, folder_id),
            name=root_folder_name(org.name),
            visibility=Visibility.ORG,
        )
    return root


def require_manage(authority):
    if not authority.can_manage:
        raise PermissionDenied()


def lock_live_folder(org_id, folder_id):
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
    require_manage(authority)
    parent = lock_live_folder(authority.org_id, parent_id)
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
        # 옮기기는 대상 부모 행을 FOR UPDATE로 잠그므로 만들기와 서로 기다린다. 부모 행을 잠그지 않고 같은 부모 아래에
        # 같은 이름을 만들 수 있는 것은 이름 바꾸기뿐이다. 그 경합은 부분 유일 제약이 마지막 방어선이다.
        if _name_conflict(exc):
            raise ProblemError("FOLDER_NAME_CONFLICT") from exc
        raise
    _set_departments(folder, scope)
    return folder


def _set_departments(folder, scope):
    FolderDepartment.objects.filter(org_id=folder.org_id, folder_id=folder.id).delete()
    for department_id in sorted(scope.department_ids, key=str):
        FolderDepartment.objects.create(org_id=folder.org_id, folder_id=folder.id, department_id=department_id)


def require_org_all(authority):
    if not authority.org_all:
        raise PermissionDenied()


def _refuse_root(folder, field):
    """루트는 이름·범위·위치·삭제를 바꿀 수 없다. field는 JSON Pointer이고, 요청 본문의 한 필드 탓이 아니면 빈 문자열(객체 수준)이다."""
    if folder.parent_id is None:
        raise InvalidInput([{"field": field, "message": "조직 루트 폴더는 바꿀 수 없습니다."}])


@transaction.atomic
def rename_folder(authority, folder_id, name):
    """이름만 바꾼다. 경로는 라벨이 id라서 그대로다. DEPARTMENT 관리자는 자기가 만든 폴더만 바꾼다(확장 D52)."""
    require_manage(authority)
    folder = lock_live_folder(authority.org_id, folder_id)
    _refuse_root(folder, "/name")
    if not authority.org_all and folder.created_by_user_id != authority.user_id:
        raise PermissionDenied()
    if folder.name == name:
        return folder
    if _same_name_exists(folder.org_id, folder.parent_id, name, excluding=folder.id):
        raise ProblemError("FOLDER_NAME_CONFLICT")
    try:
        with transaction.atomic():
            folder.name = name
            folder.save(update_fields=["name"])
    except IntegrityError as exc:
        if _name_conflict(exc):
            raise ProblemError("FOLDER_NAME_CONFLICT") from exc
        raise
    return folder


@transaction.atomic
def set_default_scope(authority, folder_id, scope):
    """폴더의 기본 열람 범위를 바꾼다(ORG_ALL만). 이미 있는 문서의 범위는 바뀌지 않는다."""
    require_org_all(authority)
    folder = lock_live_folder(authority.org_id, folder_id)
    _refuse_root(folder, "/default_scope")
    check_selectable(authority, scope)
    folder.visibility = scope.visibility
    folder.save(update_fields=["visibility"])
    _set_departments(folder, scope)
    return folder


def lock_organization_tree(org_id):
    """조직의 폴더 트리 구조 변경(옮기기·지우기)을 줄 세우는 트랜잭션 advisory lock(확장 D41). 잠금 순서 1번이다(6.1).

    트랜잭션이 끝나면 저절로 풀린다. 키는 조직 id에서 만든 bigint 하나다.
    """
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", [f"kh:folder-tree:{org_id}"])


def _is_inside(path, ancestor_path):
    """path가 ancestor_path의 하위(자기 자신 포함)인가. ltree `<@`와 같다."""
    return path == ancestor_path or path.startswith(ancestor_path + ".")


_MOVE_SUBTREE_SQL = """
UPDATE library_folder
SET path = %(new_parent)s::ltree || subpath(path, nlevel(%(old)s::ltree) - 1)
WHERE org_id = %(org)s AND path <@ %(old)s::ltree
"""


@transaction.atomic
def move_folder(authority, folder_id, new_parent_id):
    """폴더를 다른 부모 아래로 옮긴다(ORG_ALL만). 하위 경로 갱신은 이 트랜잭션 하나다.

    조직 advisory lock(1번)을 먼저 잡고 원본·대상을 다시 읽어 검사한다(순환 거절은 `NOT 대상.path <@ 원본.path`).
    그 뒤 원본 하위 행을 경로 순서로 잠그고(2번) 경로를 한 번에 바꾼다.
    """
    require_org_all(authority)
    lock_organization_tree(authority.org_id)
    source = lock_live_folder(authority.org_id, folder_id)
    _refuse_root(source, "")
    target = lock_live_folder(authority.org_id, new_parent_id)
    if _is_inside(target.path, source.path):
        raise InvalidInput([{"field": "/new_parent_id", "message": "자기 자신이나 하위 폴더로 옮길 수 없습니다."}])
    if target.id == source.parent_id:
        return source
    if _same_name_exists(source.org_id, target.id, source.name):
        raise ProblemError("FOLDER_NAME_CONFLICT")

    list(
        Folder.objects.select_for_update()
        .filter(org_id=source.org_id, path__descendant_of=source.path)
        .order_by("path")
        .values_list("id", flat=True)
    )
    try:
        with transaction.atomic(), connection.cursor() as cursor:
            cursor.execute(
                _MOVE_SUBTREE_SQL, {"new_parent": target.path, "old": source.path, "org": str(source.org_id)}
            )
            Folder.objects.filter(id=source.id).update(parent_id=target.id)
    except IntegrityError as exc:
        if _name_conflict(exc):
            raise ProblemError("FOLDER_NAME_CONFLICT") from exc
        raise
    source.refresh_from_db()
    return source


@transaction.atomic
def delete_folder(authority, folder_id):
    """빈 폴더만 소프트 삭제한다(ORG_ALL만). 비어 있지 않으면 하위 폴더 수와 문서 수를 알려 주고 거절한다(확장 D26).

    ORG_ALL만 지우므로 수가 숨은 문서를 드러내지 않는다. 폴더 행을 잠근 뒤 센다. 같은 폴더 아래 만들기는 그 행을 잠그므로
    세는 동안 새 하위가 끼어들지 못하고, 이미 끼어든 것은 커밋된 뒤라 세어진다.
    """
    require_org_all(authority)
    lock_organization_tree(authority.org_id)
    folder = lock_live_folder(authority.org_id, folder_id)
    _refuse_root(folder, "")
    child_folder_count = Folder.objects.filter(org_id=folder.org_id, parent_id=folder.id, deleted_at__isnull=True).count()
    document_count = occupancy.count_documents(folder.org_id, folder.id)
    if child_folder_count or document_count:
        raise ProblemError(
            "FOLDER_NOT_EMPTY", extra={"child_folder_count": child_folder_count, "document_count": document_count}
        )
    folder.deleted_at = timezone.now()
    folder.save(update_fields=["deleted_at"])
    return folder


_DELETE_FOLDERS_SQL = """
WITH doomed AS (
    SELECT f.id
      FROM library_folder f
     WHERE f.org_id = %(org_id)s AND f.id = ANY(%(ids)s::uuid[]) AND f.deleted_at IS NOT NULL
       AND NOT EXISTS (SELECT 1 FROM library_folder c WHERE c.parent_id = f.id)
       AND NOT EXISTS (SELECT 1 FROM library_document d WHERE d.folder_id = f.id)
     ORDER BY f.id
       FOR UPDATE OF f
), gone_scope AS (
    DELETE FROM library_folderdepartment fd USING doomed WHERE fd.folder_id = doomed.id
)
DELETE FROM library_folder f USING doomed WHERE f.id = doomed.id
"""


def _deletable_folder_ids(org_id, limit, after=None):
    """물리 삭제 후보: 소프트 삭제 폴더 중 문서가 하나도 남지 않고(소프트 삭제 문서 포함) 하위 폴더(소프트 삭제 포함)가 없는 것. 읽기만 한다.

    id 순 키셋 페이지다. `after`는 직전 배치의 마지막 id이고 그보다 큰 id만 읽는다.
    """
    kept = occupancy.folder_ids_with_documents(org_id)
    has_child = Folder.objects.filter(parent_id=OuterRef("id"))
    candidates = Folder.objects.filter(org_id=org_id, deleted_at__isnull=False).exclude(id__in=kept).exclude(Exists(has_child))
    if after is not None:
        candidates = candidates.filter(id__gt=after)
    return list(candidates.order_by("id").values_list("id", flat=True)[:limit])


def purge_deleted_folders(org_id):
    """매일 정리의 폴더 쪽 규칙(시스템 아키텍처 5.6, 8.1). 문서의 물리 정리가 끝난 뒤에 부른다. 지운 개수를 돌려준다.

    소프트 삭제 폴더 중 문서가 하나도 남지 않고 하위 행(소프트 삭제 포함)이 없는 것부터 하위에서 위로 물리 삭제한다. 한 번에 `CLEANUP_BATCH_SIZE`개까지 후보로 읽고,
    배치마다 별도 트랜잭션에서 옮기기·지우기와 같은 조직 advisory lock(6.1절 1번)을 잡은 뒤 폴더 행을 FOR UPDATE로 잡는다. 후보를 읽는 일과 지우는 일은 따로이므로
    DELETE 문 안에서 "아직 소프트 삭제 상태이고 하위 폴더와 문서가 없다"를 다시 확인한다(그 사이 생긴 하위는 지우지 않는다). 하위 폴더가 같은 배치에 있으면
    상위는 이번 문장에서 빠지고 다음 배치에서 지워진다.
    """
    total = 0
    while True:
        deleted_in_pass = 0
        after = None
        while True:  # 한 번 훑기: 키셋으로 끝까지. 재확인에서 떨어진 후보는 건너뛰고 뒤의 후보를 계속 본다
            with transaction.atomic():
                lock_organization_tree(org_id)
                ids = _deletable_folder_ids(org_id, settings.CLEANUP_BATCH_SIZE, after)
                if not ids:
                    break
                with connection.cursor() as cursor:
                    cursor.execute(_DELETE_FOLDERS_SQL, {"org_id": org_id, "ids": ids})
                    deleted_in_pass += cursor.rowcount
            after = ids[-1]
        total += deleted_in_pass
        if deleted_in_pass == 0:
            return total  # 한 번 훑어 지운 것이 없으면 끝이다. 지운 것이 있으면 새로 후보가 된 상위 폴더를 위해 다시 훑는다
