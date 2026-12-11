"""RFC 9457 문제 응답과 모든 응답의 공통 헤더(API 명세서 1절, 9절)."""

import json

import pytest
from django.test import Client, RequestFactory

from config import problems


def make_request():
    request = RequestFactory().get("/api/v1/anything/")
    request.request_id = "req-example-1"
    return request


def body_of(response):
    return json.loads(response.content)


def test_problem_response_has_the_rfc_9457_fields_and_media_type():
    response = problems.problem_response(make_request(), "NOT_FOUND")

    assert response.status_code == 404
    assert response["Content-Type"] == "application/problem+json"
    body = body_of(response)
    assert body["type"] == "urn:knowledgehub:problem:not-found"
    assert body["status"] == 404
    assert body["code"] == "NOT_FOUND"
    assert body["request_id"] == "req-example-1"
    assert body["title"] and body["detail"] and body["recovery"]


def test_auth_required_is_401_with_a_www_authenticate_header():
    # 세션 없음은 ERP의 403이 아니라 401이다(API 명세서 9절 주석, KH-F01 3항). 401은 WWW-Authenticate가 있어야 한다.
    response = problems.problem_response(make_request(), "AUTH_REQUIRED")

    assert response.status_code == 401
    assert response["WWW-Authenticate"] == "Session"


def test_field_errors_and_extra_fields_are_added_to_the_body():
    response = problems.problem_response(
        make_request(),
        "INVALID_INPUT",
        errors=[{"field": "/page", "message": "1 이상의 정수를 입력하세요."}],
        extra={"next_action": "RETRY"},
    )

    body = body_of(response)
    assert body["errors"] == [{"field": "/page", "message": "1 이상의 정수를 입력하세요."}]
    assert body["next_action"] == "RETRY"


def test_extra_fields_cannot_overwrite_base_fields():
    with pytest.raises(ValueError):
        problems.problem_response(make_request(), "NOT_FOUND", extra={"code": "OTHER"})


@pytest.mark.parametrize(
    "code, status",
    [
        ("INVALID_INPUT", 400),
        ("AUTH_REQUIRED", 401),
        ("CSRF_FAILED", 403),
        ("ROLE_REQUIRED", 403),
        ("NOT_FOUND", 404),
        ("METHOD_NOT_ALLOWED", 405),
        ("NOT_ACCEPTABLE", 406),
        ("UNSUPPORTED_MEDIA_TYPE", 415),
        ("IDEMPOTENCY_KEY_CONFLICT", 409),
        ("STORAGE_BUSY", 503),
        ("INTERNAL_ERROR", 500),
        ("SCOPE_NOT_ALLOWED", 403),
        ("FOLDER_NAME_CONFLICT", 409),
        ("FOLDER_NOT_EMPTY", 409),
        ("FILE_UNSUPPORTED_TYPE", 415),
        ("PDF_UNSUPPORTED_TYPE", 415),
        # 이슈 5: 문서·업로드 거절 코드(API 명세서 9절 표). FORMAT_MISMATCH는 422다(시스템 아키텍처 5.2의 409가 아니라 API 명세서를 따른다).
        ("LIMIT_EXCEEDED", 413),
        ("FILE_TOO_LARGE", 413),
        ("PDF_TOO_LARGE", 413),
        ("PDF_ENCRYPTED", 422),
        ("FORMAT_MISMATCH", 422),
        ("DOCUMENT_STATE_CONFLICT", 409),
        ("JOB_NOT_RETRYABLE", 409),
        # 이슈 10: 편집 거절 코드(API 명세서 9절 표)
        ("VERSION_CONFLICT", 409),
        ("EDIT_LEASE_LOST", 409),
        ("EDITOR_SCHEMA_VIOLATION", 422),
    ],
)
def test_problem_codes_use_the_status_from_the_api_spec(code, status):
    assert problems.PROBLEMS[code][0] == status


def test_erp_only_problem_codes_are_not_copied():
    assert "INSUFFICIENT_STOCK" not in problems.PROBLEMS
    assert "ORDER_STATE_CONFLICT" not in problems.PROBLEMS


def test_every_response_has_a_request_id_and_no_store():
    response = Client().get("/api/v1/health/live/")

    assert response["X-Request-ID"]
    assert response["Cache-Control"] == "no-store"


def test_unknown_path_is_a_problem_json_404_with_the_same_request_id_in_the_header():
    response = Client().get("/api/v1/nope/")

    assert response.status_code == 404
    assert response["Content-Type"] == "application/problem+json"
    body = body_of(response)
    assert body["code"] == "NOT_FOUND"
    assert body["request_id"] == response["X-Request-ID"]


def test_disallowed_host_is_a_problem_json_400():
    response = Client().get("/api/v1/health/live/", HTTP_HOST="evil.example")

    assert response.status_code == 400
    assert response["Content-Type"] == "application/problem+json"
    assert body_of(response)["code"] == "INVALID_INPUT"


UPLOAD_REJECTION_CODES = (
    "LIMIT_EXCEEDED",
    "FILE_TOO_LARGE",
    "PDF_TOO_LARGE",
    "PDF_ENCRYPTED",
    "FORMAT_MISMATCH",
    "VERSION_CONFLICT",
    "EDIT_LEASE_LOST",
    "EDITOR_SCHEMA_VIOLATION",
)


@pytest.mark.parametrize("code", UPLOAD_REJECTION_CODES)
def test_upload_rejections_have_korean_text_and_a_recovery(code):
    status, title, detail, recovery = problems.PROBLEMS[code]

    assert title and detail and recovery
    assert any("\uac00" <= char <= "\ud7a3" for char in title)
