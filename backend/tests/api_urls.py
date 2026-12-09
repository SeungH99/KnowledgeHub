"""시험 전용 URLconf. 공통 오류 처리(config.api_exceptions)와 DRF 뷰를 거치는 경로를 만든다."""

from django.db import OperationalError
from django.urls import path
from rest_framework import exceptions, serializers
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from config.api_exceptions import CsrfFailed, InvalidInput
from config.pagination import PagePagination


class Payload(serializers.Serializer):
    name = serializers.CharField(max_length=5)


@api_view(["GET", "POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def validate(request):
    serializer = Payload(data=request.data)
    serializer.is_valid(raise_exception=True)
    return Response(serializer.data)


@api_view(["GET"])
@authentication_classes([])
@permission_classes([AllowAny])
def invalid_input(request):
    raise InvalidInput([{"field": "/page", "message": "1 이상의 정수를 입력하세요."}])


@api_view(["GET"])
@authentication_classes([])
@permission_classes([AllowAny])
def csrf_failed(request):
    raise CsrfFailed()


@api_view(["GET"])
@authentication_classes([])
@permission_classes([AllowAny])
def not_authenticated(request):
    raise exceptions.NotAuthenticated()


@api_view(["GET"])
@authentication_classes([])
@permission_classes([AllowAny])
def forbidden(request):
    raise exceptions.PermissionDenied()


@api_view(["GET"])
@authentication_classes([])
@permission_classes([AllowAny])
def lock_timeout(request):
    raise OperationalError("canceling statement due to lock timeout")


@api_view(["GET"])
@authentication_classes([])
@permission_classes([AllowAny])
def boom(request):
    raise RuntimeError("secret internal detail")


class Gone(exceptions.APIException):
    status_code = 410
    default_detail = "secret internal detail"


@api_view(["GET"])
@authentication_classes([])
@permission_classes([AllowAny])
def gone(request):
    raise Gone()


@api_view(["GET"])
@authentication_classes([])
@permission_classes([AllowAny])
def throttled(request):
    raise exceptions.Throttled(wait=30)


@api_view(["GET"])
def needs_login(request):
    return Response({"ok": True})


ITEMS = list(range(1, 121))


@api_view(["GET"])
@authentication_classes([])
@permission_classes([AllowAny])
def items(request):
    paginator = PagePagination()
    page = paginator.paginate_queryset(ITEMS, request)
    return paginator.get_paginated_response(page)


@api_view(["GET"])
@authentication_classes([])
@permission_classes([AllowAny])
def no_items(request):
    paginator = PagePagination()
    page = paginator.paginate_queryset([], request)
    return paginator.get_paginated_response(page)


urlpatterns = [
    path("items/", items),
    path("no-items/", no_items),
    path("validate/", validate),
    path("invalid-input/", invalid_input),
    path("csrf-failed/", csrf_failed),
    path("not-authenticated/", not_authenticated),
    path("forbidden/", forbidden),
    path("lock-timeout/", lock_timeout),
    path("boom/", boom),
    path("gone/", gone),
    path("throttled/", throttled),
    path("needs-login/", needs_login),
]

handler400 = "config.problems.bad_request"
handler404 = "config.problems.not_found"
handler500 = "config.problems.server_error"
