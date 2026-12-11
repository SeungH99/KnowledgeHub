"""업무 규칙 위반을 문제 코드로 내는 예외(ProblemError)와 폴더 문제 코드(API 명세서 9절)."""

import json

import pytest
from django.test import RequestFactory
from rest_framework.exceptions import APIException

from config.api_exceptions import ProblemError, handle_exception


def handle_response(exc):
    request = RequestFactory().get("/api/v1/anything/")
    request.request_id = "req-example-2"
    return handle_exception(exc, {"request": request})


def handle(exc):
    response = handle_response(exc)
    return response.status_code, json.loads(response.content), response["Content-Type"]


def test_a_problem_error_becomes_the_problem_response_of_its_code():
    status, body, content_type = handle(ProblemError("FOLDER_NAME_CONFLICT"))

    assert status == 409
    assert content_type == "application/problem+json"
    assert body["code"] == "FOLDER_NAME_CONFLICT"
    assert body["type"] == "urn:knowledgehub:problem:folder-name-conflict"
    assert body["request_id"] == "req-example-2"


def test_extra_fields_of_a_problem_error_are_added_to_the_body():
    status, body, _ = handle(ProblemError("FOLDER_NOT_EMPTY", extra={"child_folder_count": 2, "document_count": 5}))

    assert status == 409
    assert (body["child_folder_count"], body["document_count"]) == (2, 5)


def test_headers_of_a_problem_error_are_added_to_the_response():
    response = handle_response(ProblemError("RATE_LIMITED", extra={"reason": "GENERATION_IN_PROGRESS"}, headers={"Retry-After": "10"}))

    assert response.status_code == 429
    assert response["Retry-After"] == "10"
    assert json.loads(response.content)["reason"] == "GENERATION_IN_PROGRESS"


def test_a_problem_error_is_an_api_exception():
    assert issubclass(ProblemError, APIException)


def test_unknown_codes_are_refused_at_construction():
    with pytest.raises(KeyError):
        ProblemError("NO_SUCH_CODE")
