"""시험 전용 URLconf. 조직 범위 접근 장치(organizations.access)를 거치는 경로를 만든다."""

from django.urls import include, path
from rest_framework.response import Response
from rest_framework.views import APIView

from organizations.access import ANY_ROLE, OrganizationScopedMixin
from organizations.models import Role


class Ping(OrganizationScopedMixin, APIView):
    allowed_roles = ANY_ROLE

    def get(self, request, org_id):
        return Response({"org_id": str(self.organization_id), "role": self.membership.role})


class AdminPing(OrganizationScopedMixin, APIView):
    allowed_roles = (Role.ADMIN,)

    def get(self, request, org_id):
        return Response({"ok": True})


class Mixed(OrganizationScopedMixin, APIView):
    allowed_roles = ANY_ROLE
    method_roles = {"POST": (Role.ADMIN,)}

    def get(self, request, org_id):
        return Response({"ok": True})

    def post(self, request, org_id):
        return Response({"ok": True})


class Undeclared(OrganizationScopedMixin, APIView):
    def get(self, request, org_id):
        return Response({"ok": True})


urlpatterns = [
    path("api/v1/auth/", include("organizations.urls")),
    path("api/v1/organizations/<org_id>/ping/", Ping.as_view()),
    path("api/v1/organizations/<org_id>/admin-ping/", AdminPing.as_view()),
    path("api/v1/organizations/<org_id>/mixed/", Mixed.as_view()),
    path("api/v1/organizations/<org_id>/undeclared/", Undeclared.as_view()),
]

handler400 = "config.problems.bad_request"
handler404 = "config.problems.not_found"
handler500 = "config.problems.server_error"
