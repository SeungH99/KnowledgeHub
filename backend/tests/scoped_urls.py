"""시험 전용 URLconf. 조직 범위 접근 장치(organizations.access)를 거치는 경로를 만든다."""

import time

from django.db import connection
from django.urls import include, path
from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from config.api_exceptions import InvalidInput, ProblemError
from idempotency.service import read_idempotency_key, run_idempotent
from organizations.access import ANY_ROLE, OrganizationScopedMixin
from organizations.models import Department, Role

# 멱등 서비스 시험용 부수 효과 기록. 시험이 비우고 읽는다.
WORK_LOG = []
LOCK_TIMEOUTS = []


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


class NameBody(serializers.Serializer):
    name = serializers.CharField(max_length=50)


class Accept(OrganizationScopedMixin, APIView):
    """202 접수를 만드는 쓰기. 같은 키 재전송이면 work()를 다시 돌리지 않고 저장된 응답을 재생한다."""

    allowed_roles = (Role.ADMIN,)

    def post(self, request, org_id):
        key = read_idempotency_key(request)
        body = NameBody(data=request.data)
        body.is_valid(raise_exception=True)

        def work():
            WORK_LOG.append(body.validated_data["name"])
            with connection.cursor() as cursor:
                cursor.execute("SHOW lock_timeout")
                LOCK_TIMEOUTS.append(cursor.fetchone()[0])
            time.sleep(float(request.headers.get("X-Work-Delay", "0")))
            Department.objects.create(org_id=self.organization_id, name=f"{body.validated_data['name']}-{len(WORK_LOG)}")
            if request.headers.get("X-Work-Fail") == "invalid":
                raise InvalidInput([{"field": "/name", "message": "거절"}])
            if request.headers.get("X-Work-Fail") == "conflict":
                raise ProblemError("FOLDER_NAME_CONFLICT")
            if request.headers.get("X-Work-Fail") == "forbidden":
                raise ProblemError("SCOPE_NOT_ALLOWED")
            if request.headers.get("X-Work-Fail") == "crash":
                raise RuntimeError("boom")
            return int(request.headers.get("X-Work-Status", "202")), {"accepted": len(WORK_LOG)}

        return run_idempotent(
            request,
            key=key,
            membership=self.membership,
            operation="things.create",
            target_key=request.headers.get("X-Target", "collection"),
            canonical=body.validated_data,
            work=work,
        )


urlpatterns = [
    path("api/v1/organizations/<org_id>/accept/", Accept.as_view()),
    path("api/v1/auth/", include("organizations.urls")),
    path("api/v1/organizations/<org_id>/ping/", Ping.as_view()),
    path("api/v1/organizations/<org_id>/admin-ping/", AdminPing.as_view()),
    path("api/v1/organizations/<org_id>/mixed/", Mixed.as_view()),
    path("api/v1/organizations/<org_id>/undeclared/", Undeclared.as_view()),
]

handler400 = "config.problems.bad_request"
handler404 = "config.problems.not_found"
handler500 = "config.problems.server_error"
