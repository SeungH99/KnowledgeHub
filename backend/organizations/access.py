"""조직 범위 API 뷰의 공통 접근 장치. SmartFlow ERP의 organizations/access.py를 복사해 KH 역할로 고쳤다(D1-AUTH).

사용법:

    class FolderList(OrganizationScopedMixin, ListAPIView):
        allowed_roles = (Role.ADMIN,)

뷰가 쓸 값은 self.organization_id(UUID)와 self.membership(활성 Membership)이다.
URL 경로의 인자 이름은 org_id여야 한다. 요청마다 DB에서 멤버십을 읽으므로 철회(revoked_at)는 다음 요청부터 반영된다.

같은 경로에 읽기와 쓰기가 함께 있으면 메서드별 역할을 선택 속성 method_roles로 선언한다.

    class DocumentList(OrganizationScopedMixin, ListAPIView):
        allowed_roles = ANY_ROLE
        method_roles = {"POST": (Role.ADMIN,)}

method_roles에 있는 메서드는 그 역할로, 없는 메서드는 allowed_roles로 판정한다(통과하면 DRF가 405를 낸다).
문서·폴더 단위 판정(관리 범위 AdminScope, 열람 ACL)은 이 장치가 아니라 library와 search가 한다.
"""

import uuid

from django.core.exceptions import ImproperlyConfigured
from rest_framework.exceptions import NotFound
from rest_framework.permissions import BasePermission, IsAuthenticated

from organizations.models import Membership, Role

ANY_ROLE = tuple(Role.values)


def parse_org_id(value):
    """경로의 org_id를 UUID로 바꾼다. UUID 형식이 아니면 None."""
    if isinstance(value, uuid.UUID):
        return value
    try:
        parsed = uuid.UUID(str(value))
    except ValueError:
        return None
    # 하이픈 있는 표준 형식만 받는다(중괄호, urn:, 하이픈 없는 형식 제외).
    return parsed if str(parsed) == str(value).lower() else None


class OrganizationAccess(BasePermission):
    """경로의 org_id에 대한 활성 멤버십과 뷰가 선언한 역할을 확인한다.

    조직이 없거나, UUID가 아니거나, 멤버십이 없거나 철회됐으면 모두 같은 404 NOT_FOUND다(존재를 드러내지 않는다).
    같은 조직에서 역할이 부족하면 403 ROLE_REQUIRED다. 로그인 전은 앞선 IsAuthenticated가 401 AUTH_REQUIRED로 막는다.
    """

    def has_permission(self, request, view):
        allowed_roles = getattr(view, "allowed_roles", None)
        method_roles = getattr(view, "method_roles", None) or {}
        # method_roles의 항목이 있으면 그 메서드의 역할을, 없으면 allowed_roles를 쓴다.
        roles = method_roles.get(request.method, allowed_roles)
        if not roles:
            # 역할 선언을 빠뜨린 뷰는 열어 두지 않고 설정 오류로 드러낸다.
            raise ImproperlyConfigured(f"{type(view).__name__}에 allowed_roles를 선언해야 합니다.")

        org_id = parse_org_id(view.kwargs.get("org_id"))
        membership = None
        if org_id is not None:
            membership = Membership.objects.filter(org_id=org_id, user=request.user, is_active=True).first()
        if membership is None:
            raise NotFound()

        view.organization_id = org_id
        view.membership = membership
        return membership.role in roles


class OrganizationScopedMixin:
    """DRF 뷰에 섞어 쓴다. allowed_roles는 뷰마다 선언하고, 메서드별로 다르면 method_roles를 더한다."""

    permission_classes = [IsAuthenticated, OrganizationAccess]
    allowed_roles = ()
    method_roles = None
    organization_id = None
    membership = None
