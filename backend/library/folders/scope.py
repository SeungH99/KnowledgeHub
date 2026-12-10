"""폴더·문서의 열람 범위 값과 관리자가 고를 수 있는 범위(시스템 아키텍처 3.1, 5.6, API 명세서 3절).

`effective_default_scope(admin, folder)`가 올리기·새로 만들기·폴더 만들기의 기본 범위를 계산하는 한 곳이고,
`check_selectable`이 서버가 범위 밖 값을 거절하는 한 곳이다.
"""

from dataclasses import dataclass

from rest_framework.exceptions import PermissionDenied

from config.api_exceptions import InvalidInput, ProblemError
from library.folders.models import FolderDepartment, Visibility
from organizations.models import Department


@dataclass(frozen=True)
class Scope:
    visibility: str
    department_ids: frozenset


def folder_scope(folder):
    ids = FolderDepartment.objects.filter(org_id=folder.org_id, folder_id=folder.id).values_list(
        "department_id", flat=True
    )
    return Scope(folder.visibility, frozenset(ids))


def is_selectable(authority, scope):
    """이 관리자가 고를 수 있는 범위인가. ORG_ALL은 전부, DEPARTMENT 관리자는 자기 부서들 안의 부서 범위만이다."""
    if authority.org_all:
        return True
    return scope.visibility == Visibility.DEPARTMENTS and scope.department_ids <= authority.department_ids


def check_selectable(authority, scope, field="/default_scope"):
    """요청 본문의 범위를 검사한다. 모양 오류는 400 INVALID_INPUT, 관리 범위 밖은 403 SCOPE_NOT_ALLOWED다. field는 오류가 가리킬 본문 위치다."""
    if scope.visibility not in Visibility.values:
        raise InvalidInput([{"field": f"{field}/visibility", "message": "ORG 또는 DEPARTMENTS여야 합니다."}])
    if scope.visibility == Visibility.ORG and scope.department_ids:
        raise InvalidInput([{"field": f"{field}/department_ids", "message": "ORG 범위에는 부서를 지정하지 않습니다."}])
    if scope.visibility == Visibility.DEPARTMENTS and not scope.department_ids:
        raise InvalidInput([{"field": f"{field}/department_ids", "message": "부서를 하나 이상 지정하세요."}])
    if not is_selectable(authority, scope):
        raise ProblemError("SCOPE_NOT_ALLOWED")
    # 조직 안에 있는 부서인지는 DEPARTMENT 관리자는 위 비교로 이미 확인됐다(자기 부서뿐). ORG_ALL만 여기서 확인한다.
    if scope.department_ids:
        found = Department.objects.filter(org_id=authority.org_id, id__in=scope.department_ids).count()
        if found != len(scope.department_ids):
            raise InvalidInput([{"field": f"{field}/department_ids", "message": "이 조직에 없는 부서입니다."}])


def effective_default_scope(authority, folder):
    """대상 폴더의 기본 범위. 관리자가 고를 수 없는 값이면 관리자의 자기 부서(들)다."""
    if not authority.can_manage:
        raise PermissionDenied()
    scope = folder_scope(folder)
    if is_selectable(authority, scope):
        return scope
    return Scope(Visibility.DEPARTMENTS, authority.department_ids)
