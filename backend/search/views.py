"""접근 판정 확인 API (API 명세서 6절, KH-F09). ADMIN만(DEMO 막음)이고 읽기 요청이라 키와 CSRF가 필요 없다.

대상은 현재 조직의 유효 멤버와 이 ADMIN의 관리 범위 안(이름이 보이는) 문서다. 범위 밖 사용자·문서 ID는 존재를 드러내지 않는 같은 404다.
판정은 쌍별 설명 함수 `explain_access`이고 기록을 남기지 않는다.
"""

from django.utils import timezone
from rest_framework.exceptions import NotFound
from rest_framework.response import Response
from rest_framework.views import APIView

from config.api_exceptions import InvalidInput
from config.pagination import PagePagination
from config.query_params import parse_uuid
from config.timeformat import iso
from library.documents import access
from library.folders.authority import admin_authority
from organizations.access import OrganizationScopedMixin
from organizations.models import Membership, Role
from search.api import explain_access
from search.scope import AccessScope


class AccessCheckView(OrganizationScopedMixin, APIView):
    allowed_roles = (Role.ADMIN,)


def display_name(user):
    return user.get_full_name() or user.username


class AccessCheckUsers(AccessCheckView):
    def get(self, request, org_id):
        members = Membership.objects.filter(org_id=self.organization_id, is_active=True).select_related("user")
        query = request.query_params.get("q")
        if query:
            members = members.filter(user__username__icontains=query) | members.filter(user__first_name__icontains=query)
        paginator = PagePagination()
        page = paginator.paginate_queryset(members.order_by("user__username", "user_id"), request, view=self)
        return paginator.get_paginated_response(
            [{"id": str(item.user_id), "display_name": display_name(item.user), "role": item.role} for item in page]
        )


class AccessCheckDocuments(AccessCheckView):
    def get(self, request, org_id):
        documents = access.visible_documents(admin_authority(self.membership))
        query = request.query_params.get("q")
        if query:
            documents = documents.filter(title__icontains=query)
        paginator = PagePagination()
        page = paginator.paginate_queryset(documents.order_by("title", "id"), request, view=self)
        return paginator.get_paginated_response([{"id": str(item.id), "title": item.title} for item in page])


class AccessCheck(AccessCheckView):
    def get(self, request, org_id):
        raw_user, raw_document = request.query_params.get("user_id"), request.query_params.get("document_id")
        errors = []
        if raw_user is None or not raw_user.isascii() or not raw_user.isdigit() or len(raw_user) > 18:
            errors.append({"field": "/user_id", "message": "사용자 ID를 숫자로 보내세요."})
        document_id = parse_uuid(raw_document) if raw_document is not None else None
        if document_id is None:
            errors.append({"field": "/document_id", "message": "UUID 형식이어야 합니다."})
        if errors:
            raise InvalidInput(errors)
        document = access.get_visible_document(admin_authority(self.membership), document_id)
        target = Membership.objects.filter(org_id=self.organization_id, user_id=int(raw_user), is_active=True).select_related("user").first()
        if target is None:
            raise NotFound()
        explanation = explain_access(AccessScope(org_id=self.organization_id, user_id=target.user_id), document.id)
        return Response(
            {
                "user": {"id": str(target.user_id), "display_name": display_name(target.user)},
                "document": {"id": str(document.id), "title": document.title},
                "allowed": explanation.allowed,
                "reasons": [{"code": code, "passed": passed} for code, passed in explanation.reasons],
                "decided_at": iso(timezone.now()),
            }
        )
