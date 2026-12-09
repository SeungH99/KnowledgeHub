"""ADMIN의 관리 범위(AdminScope)로 계산하는 폴더 권한(API 명세서 3절 "ADMIN 폴더 권한", 확장 D52).

ORG_ALL 범위가 하나라도 있으면 조직 전체다. DEPARTMENT 범위만 있으면 그 부서들이다. 범위 행이 없는 ADMIN은 관리할 수 있는 것이 없다.
뷰가 요청마다 한 번 계산해 서비스에 넘긴다(멱등 재생 전에도 현재 범위로 다시 계산된다, API 명세서 8절 3항).
"""

from dataclasses import dataclass

from organizations.models import AdminScope, ScopeType


@dataclass(frozen=True)
class AdminAuthority:
    membership: object
    org_all: bool
    department_ids: frozenset

    @property
    def org_id(self):
        return self.membership.org_id

    @property
    def user_id(self):
        return self.membership.user_id

    @property
    def can_manage(self):
        return self.org_all or bool(self.department_ids)


def admin_authority(membership):
    scopes = list(AdminScope.objects.filter(org_id=membership.org_id, user_id=membership.user_id))
    return AdminAuthority(
        membership=membership,
        org_all=any(scope.scope_type == ScopeType.ORG_ALL for scope in scopes),
        department_ids=frozenset(
            scope.department_id for scope in scopes if scope.scope_type == ScopeType.DEPARTMENT
        ),
    )
