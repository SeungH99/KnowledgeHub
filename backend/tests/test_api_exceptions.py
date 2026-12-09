"""DRF 예외를 RFC 9457 문제 응답으로 바꾸는 공통 처리(API 명세서 9절)."""

import json

import pytest
from django.test import Client, override_settings

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.urls("tests.api_urls"),
]


def get(path, **kwargs):
    response = Client(raise_request_exception=False).get(path, **kwargs)
    return response, json.loads(response.content)


def assert_problem(response, body, code, status):
    assert response.status_code == status
    assert response["Content-Type"] == "application/problem+json"
    assert body["code"] == code
    assert body["status"] == status
    assert body["request_id"] == response["X-Request-ID"]


def test_invalid_input_lists_the_fields():
    response, body = get("/invalid-input/")

    assert_problem(response, body, "INVALID_INPUT", 400)
    assert body["errors"] == [{"field": "/page", "message": "1 이상의 정수를 입력하세요."}]


def test_serializer_validation_error_names_the_field_with_a_json_pointer():
    response = Client().post("/validate/", data={"name": "너무 긴 이름입니다"}, content_type="application/json")
    body = json.loads(response.content)

    assert_problem(response, body, "INVALID_INPUT", 400)
    assert [error["field"] for error in body["errors"]] == ["/name"]
    assert body["errors"][0]["message"]


def test_missing_field_message_is_korean():
    response = Client().post("/validate/", data={}, content_type="application/json")
    body = json.loads(response.content)

    assert body["errors"] == [{"field": "/name", "message": "이 필드는 필수 항목입니다."}]


def test_malformed_json_is_invalid_input():
    response = Client().post("/validate/", data="{", content_type="application/json")
    body = json.loads(response.content)

    assert_problem(response, body, "INVALID_INPUT", 400)
    assert body["errors"] == [{"field": "", "message": "올바른 JSON을 입력하세요."}]


def test_csrf_failure_inside_a_view_is_csrf_failed():
    response, body = get("/csrf-failed/")

    assert_problem(response, body, "CSRF_FAILED", 403)


def test_not_authenticated_is_401_auth_required_with_a_challenge_header():
    response, body = get("/not-authenticated/")

    assert_problem(response, body, "AUTH_REQUIRED", 401)
    assert response["WWW-Authenticate"] == "Session"


def test_anonymous_request_to_a_protected_view_is_401_auth_required():
    response, body = get("/needs-login/")

    assert_problem(response, body, "AUTH_REQUIRED", 401)


def test_permission_denied_is_403_role_required():
    response, body = get("/forbidden/")

    assert_problem(response, body, "ROLE_REQUIRED", 403)


def test_method_not_allowed_keeps_the_allow_header():
    response = Client().delete("/invalid-input/")
    body = json.loads(response.content)

    assert_problem(response, body, "METHOD_NOT_ALLOWED", 405)
    assert "GET" in response["Allow"]


def test_unsupported_media_type_is_a_problem():
    response = Client().post("/validate/", data="name=a", content_type="application/x-www-form-urlencoded")
    body = json.loads(response.content)

    assert_problem(response, body, "UNSUPPORTED_MEDIA_TYPE", 415)


def test_database_lock_timeout_is_503_storage_busy():
    response, body = get("/lock-timeout/")

    assert_problem(response, body, "STORAGE_BUSY", 503)
    assert "lock timeout" not in json.dumps(body)


def test_unexpected_error_is_a_generic_500_without_internal_detail():
    response, body = get("/boom/")

    assert_problem(response, body, "INTERNAL_ERROR", 500)
    assert "secret internal detail" not in json.dumps(body)


def test_throttled_is_429_rate_limited_and_keeps_retry_after():
    response, body = get("/throttled/")

    assert_problem(response, body, "RATE_LIMITED", 429)
    assert response["Retry-After"] == "30"


def test_an_unmapped_api_exception_keeps_its_own_status_with_a_generic_code():
    response, body = get("/gone/")

    assert_problem(response, body, "REQUEST_FAILED", 410)
    assert "secret internal detail" not in json.dumps(body)
