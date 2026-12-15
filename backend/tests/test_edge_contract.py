"""앞단 게이트웨이가 기대는 KH 값의 계약.

ERP 저장소의 게이트웨이(nginx 템플릿과 배포 문서)가 이 값을 옮겨 쓴다. 이 시험이 깨지면 그쪽도 함께 바꾼다.

게이트웨이는 본문 한도, 읽기 시간, 요청 제한을 아래 숫자에서 정하고, nginx가 직접 내는 413 FILE_TOO_LARGE와
429 RATE_LIMITED 응답에 KH의 문제 응답 문구와 필드를 그대로 옮겨 쓴다. 값을 바꾸는 것이 잘못은 아니지만, 바꾼 사람이 게이트웨이도 바꿔야 한다는 것을 알게 하는 시험이다.
"""

import importlib.util
from pathlib import Path
from types import SimpleNamespace

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile

from config import limits
from config.api_exceptions import ProblemError
from config.problems import problem_body
from library.documents import intake

MIB = 1024 * 1024
BODY_FIELDS = {"type", "title", "status", "detail", "code", "request_id", "recovery"}
REQUEST = SimpleNamespace(request_id="0123456789abcdef0123456789abcdef")


def test_file_too_large_problem_matches_the_gateway_copy():
    status, body = problem_body(REQUEST, "FILE_TOO_LARGE", extra={"next_action": "REPLACE_FILE"})

    assert status == 413
    assert body == {
        "type": "urn:knowledgehub:problem:file-too-large",
        "title": "파일이 너무 큽니다",
        "status": 413,
        "detail": "파일 하나의 크기가 이 형식의 상한을 넘었습니다.",
        "code": "FILE_TOO_LARGE",
        "request_id": REQUEST.request_id,
        "recovery": "파일을 줄이거나 나누어 다시 올리세요.",
        "next_action": "REPLACE_FILE",
    }


def test_rate_limited_problem_matches_the_gateway_copy():
    status, body = problem_body(REQUEST, "RATE_LIMITED")

    assert status == 429
    assert body == {
        "type": "urn:knowledgehub:problem:rate-limited",
        "title": "요청이 너무 많습니다",
        "status": 429,
        "detail": "짧은 시간에 요청이 너무 많아 잠시 제한했습니다.",
        "code": "RATE_LIMITED",
        "request_id": REQUEST.request_id,
        "recovery": "잠시 뒤 다시 시도하세요.",
    }


def test_the_two_problem_bodies_have_exactly_the_fields_the_gateway_writes():
    _, too_large = problem_body(REQUEST, "FILE_TOO_LARGE")
    _, limited = problem_body(REQUEST, "RATE_LIMITED")

    assert set(too_large) == BODY_FIELDS
    assert set(limited) == BODY_FIELDS


def test_an_oversized_upload_is_refused_with_file_too_large_and_replace_file():
    limit = limits.UPLOAD_MAX_BYTES["txt"]
    oversized = SimpleUploadedFile("big.txt", b"a" * (limit + 1), content_type="text/plain")

    with pytest.raises(ProblemError) as raised:
        intake.validate_upload(oversized)

    assert raised.value.problem_code == "FILE_TOO_LARGE"
    assert raised.value.extra == {"next_action": "REPLACE_FILE"}


def test_the_largest_single_file_limit_is_25_mib():
    # 게이트웨이의 /api/v1/ 본문 한도는 이 값에 multipart 여유를 더해 정한다.
    assert max(limits.UPLOAD_MAX_BYTES.values()) == 25 * MIB


def test_a_batch_holds_at_most_50_files():
    assert limits.UPLOAD_BATCH_MAX_FILES == 50


def test_gunicorn_waits_240_seconds():
    # 게이트웨이의 읽기 시간은 이 값(과 그 안의 질의 마감)보다 길게 정한다.
    assert limits.GUNICORN_TIMEOUT_SECONDS == 240


def test_the_429_retry_after_is_10_seconds():
    assert limits.QUERY_RETRY_AFTER_SECONDS == 10


def test_login_and_demo_login_default_to_10_per_minute(monkeypatch):
    # 환경 변수로 바뀐 실행에서도 코드의 기본값을 보도록, 두 변수를 지운 채 settings를 따로 불러온다(실행 중인 설정은 건드리지 않는다).
    monkeypatch.delenv("KH_LOGIN_RATE", raising=False)
    monkeypatch.delenv("KH_DEMO_LOGIN_RATE", raising=False)
    path = Path(__file__).resolve().parent.parent / "config" / "settings.py"
    spec = importlib.util.spec_from_file_location("edge_contract_default_settings", path)
    defaults = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(defaults)

    assert defaults.THROTTLE_RATES == {"login": "10/min", "demo_login": "10/min"}
