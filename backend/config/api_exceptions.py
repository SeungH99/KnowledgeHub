"""DRF 예외를 문제 응답(RFC 9457)으로 바꾼다. SmartFlow ERP의 config/api_exceptions.py를 복사해 고쳤다(D1-AUTH).

ERP와 다른 점: 입력 검증 오류가 DRF가 만든 필드별 문구(한국어)를 그대로 싣고, 거래 계약 위반 예외는 없다.
"""

import logging

from django.db import OperationalError
from rest_framework import exceptions

from config.problems import PROBLEMS, problem_response

logger = logging.getLogger("knowledgehub.storage")


class CsrfFailed(exceptions.PermissionDenied):
    pass


class InvalidInput(exceptions.APIException):
    """쿼리나 본문 검증 실패. errors는 [{field, message}] 목록이다."""

    status_code = 400
    default_code = "invalid_input"

    def __init__(self, errors):
        super().__init__()
        self.errors = errors


class ProblemError(exceptions.APIException):
    """업무 규칙 위반을 문제 코드(API 명세서 9절)로 낸다. 상태는 코드 표의 값이고 extra는 코드별 확장 필드, headers는 응답 헤더(Retry-After 등)다.

    recovery는 표의 복구 안내를 이 오류에서만 바꾼다."""

    def __init__(self, code, extra=None, headers=None, recovery=None):
        super().__init__()
        PROBLEMS[code]  # 표에 없는 코드는 만들 때 KeyError로 드러낸다.
        self.problem_code = code
        self.extra = extra
        self.headers = headers
        self.recovery = recovery


def validation_errors(detail, pointer=""):
    """DRF 검증 오류 구조를 [{field, message}]로 편다. field는 JSON Pointer이고 객체 전체 오류는 빈 문자열이다."""
    if isinstance(detail, dict):
        errors = []
        for name, value in detail.items():
            child = pointer if name == "non_field_errors" else f"{pointer}/{name}"
            errors.extend(validation_errors(value, child))
        return errors
    if isinstance(detail, list):
        errors = []
        for index, item in enumerate(detail):
            child = f"{pointer}/{index}" if isinstance(item, (dict, list)) else pointer
            errors.extend(validation_errors(item, child))
        return errors
    return [{"field": pointer, "message": str(detail)}]


def _forwarded_headers(response):
    return {name: value for name, value in response.headers.items() if name.lower() != "content-type"}


def handle_exception(exc, context):
    from rest_framework.views import exception_handler

    request = context["request"]
    if isinstance(exc, InvalidInput):
        return problem_response(request, "INVALID_INPUT", errors=exc.errors)
    if isinstance(exc, ProblemError):
        return problem_response(request, exc.problem_code, extra=exc.extra, headers=exc.headers, recovery=exc.recovery)
    if isinstance(exc, CsrfFailed):
        return problem_response(request, "CSRF_FAILED")
    if isinstance(exc, (exceptions.NotAuthenticated, exceptions.AuthenticationFailed)):
        return problem_response(request, "AUTH_REQUIRED")
    if isinstance(exc, OperationalError):
        # 잠금 시간 초과(55P03)를 포함한다. 원본 예외 문구는 남기지 않고 SQLSTATE만 남긴다.
        logger.error(
            "저장소 오류로 요청을 되돌렸습니다 request_id=%s sqlstate=%s",
            request.request_id,
            getattr(exc.__cause__, "sqlstate", None),
        )
        return problem_response(request, "STORAGE_BUSY")

    response = exception_handler(exc, context)
    if response is None:
        return None

    if isinstance(exc, exceptions.ValidationError):
        return problem_response(request, "INVALID_INPUT", errors=validation_errors(response.data))

    if isinstance(exc, exceptions.Throttled):
        return problem_response(request, "RATE_LIMITED", headers=_forwarded_headers(response))

    if isinstance(exc, exceptions.ParseError):
        return problem_response(
            request, "INVALID_INPUT", errors=[{"field": "", "message": "올바른 JSON을 입력하세요."}]
        )

    code = {
        403: "ROLE_REQUIRED",
        404: "NOT_FOUND",
        405: "METHOD_NOT_ALLOWED",
        406: "NOT_ACCEPTABLE",
        415: "UNSUPPORTED_MEDIA_TYPE",
    }.get(response.status_code)
    if code is None:
        # 매핑하지 않은 상태는 500으로 바꾸지 않고 원래 상태를 지킨 채 일반 코드로 낸다. 예외의 detail은 싣지 않는다.
        return problem_response(
            request, "REQUEST_FAILED", status=response.status_code, headers=_forwarded_headers(response)
        )
    return problem_response(request, code, headers=_forwarded_headers(response))
