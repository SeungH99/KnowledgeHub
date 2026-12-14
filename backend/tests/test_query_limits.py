"""질의 처리 값 사이의 관계(OPEN-05·12 "관계 불변식을 시험"). 값 자체는 잠정이고 README와 Docs에 근거를 적었다."""

import re
from pathlib import Path

from django.conf import settings

from answers.providers.base import GenerationRequest, SearchResultInput
from answers.spend import estimate_worst_case

BACKEND = Path(__file__).resolve().parent.parent


def test_the_sdk_timeout_and_retries_are_explicit_and_not_the_sdk_defaults():
    assert settings.GENERATION_REQUEST_TIMEOUT_SECONDS < 600  # SDK 기본은 10분
    assert settings.GENERATION_MAX_RETRIES != 2  # SDK 기본은 2회
    assert settings.GENERATION_MODEL == "claude-sonnet-5-5"


def test_the_generation_wall_clock_covers_every_attempt_and_the_capped_retry_wait():
    attempts = settings.GENERATION_MAX_RETRIES + 1
    worst = attempts * settings.GENERATION_REQUEST_TIMEOUT_SECONDS + settings.GENERATION_MAX_RETRIES * settings.GENERATION_RETRY_AFTER_CAP_SECONDS

    assert settings.GENERATION_WALL_CLOCK_SECONDS == worst


def test_the_processing_deadline_covers_embedding_search_and_generation():
    embedding = (settings.EMBEDDING_MAX_RETRIES + 1) * settings.EMBEDDING_REQUEST_TIMEOUT_SECONDS
    search = settings.SEARCH_STATEMENT_TIMEOUT_MS / 1000

    assert settings.QUERY_DEADLINE_SECONDS > embedding + search + settings.GENERATION_WALL_CLOCK_SECONDS


def test_gunicorn_timeouts_are_longer_than_the_processing_deadline():
    assert settings.GUNICORN_TIMEOUT_SECONDS > settings.QUERY_DEADLINE_SECONDS


def test_the_prod_dockerfile_runs_gthread_with_the_configured_threads_and_timeouts():
    command = (BACKEND / "Dockerfile").read_text(encoding="utf-8").split("FROM base AS prod")[1]
    cmd = re.search(r"^CMD \[(.*)\]$", command, re.MULTILINE).group(1)

    assert '"--worker-class", "gthread"' in cmd
    assert f'"--threads", "{settings.GUNICORN_THREADS}"' in cmd
    assert f'"--timeout", "{settings.GUNICORN_TIMEOUT_SECONDS}"' in cmd
    assert f'"--graceful-timeout", "{settings.GUNICORN_TIMEOUT_SECONDS}"' in cmd


def test_the_in_progress_row_and_the_reservation_outlive_the_processing_deadline():
    assert settings.QUERY_IN_PROGRESS_EXPIRY_SECONDS > settings.QUERY_DEADLINE_SECONDS
    assert settings.SPEND_RESERVATION_EXPIRY_SECONDS > settings.QUERY_DEADLINE_SECONDS


def test_the_heartbeat_is_shorter_than_a_typical_proxy_idle_timeout():
    assert 0 < settings.QUERY_HEARTBEAT_SECONDS <= 15


def test_a_worst_case_request_fits_under_the_daily_cap_several_times():
    # 이전 청크 P개와 새 후보 N개가 모두 가장 큰 청크(표 행 창 4,000자)이고 이전 질문 T개가 모두 한도 길이인 요청.
    paragraph = "가" * settings.ROW_WINDOW_MAX_CHARS
    results = [SearchResultInput(f"kh:chunk:{index}", "문서" * 40, [paragraph]) for index in range(settings.QUERY_PRIOR_CHUNKS + settings.QUERY_NEW_CANDIDATES)]
    question = "나" * settings.QUERY_QUESTION_MAX_CHARS
    request = GenerationRequest("다" * 600, [question] * settings.QUERY_PRIOR_TURNS, question, results)

    cost = estimate_worst_case(request, settings.GENERATION_MAX_TOKENS)

    assert 0 < cost * 3 <= settings.GENERATION_DAILY_CAP_MICRO_USD


def test_the_demo_and_context_limits_are_positive():
    for name in (
        "QUERY_PRIOR_TURNS",
        "QUERY_PRIOR_CHUNKS",
        "QUERY_NEW_CANDIDATES",
        "QUERY_EVIDENCE_MAX",
        "QUERY_PROCESSING_CONCURRENCY",
        "DEMO_SESSION_GENERATION_LIMIT",
        "DEMO_MAX_CONCURRENT_GENERATIONS",
    ):
        assert getattr(settings, name) >= 1, name
    assert settings.QUERY_NEW_CANDIDATES <= settings.SEARCH_RESULT_LIMIT


def test_the_effort_and_thinking_choice_is_one_the_model_accepts_together():
    # `between_tools`는 effort high 이하에서만 받는다(문서 Claude Sonnet 5.5 migration guide, 2026-12-11 확인).
    assert settings.GENERATION_EFFORT in ("low", "medium", "high")


def test_the_daily_cap_and_session_limit_follow_the_2026_12_14_measurement():
    # 예산 $100 - 다른 몫 $20 = $80을 공개 60일로 나누면 하루 약 $1.33이라 상한은 $1.30이다.
    assert settings.GENERATION_DAILY_CAP_MICRO_USD == 1_300_000
    # 하루 10세션이 세션 한도를 다 써도 호출 p95 $0.0170 기준으로 상한 안이어야 한다: 10 x 7 x 0.0170 = $1.19.
    assert settings.DEMO_SESSION_GENERATION_LIMIT == 7
    assert 10 * settings.DEMO_SESSION_GENERATION_LIMIT * 17_000 <= settings.GENERATION_DAILY_CAP_MICRO_USD


def test_the_prior_turns_and_chunks_follow_the_2026_12_14_follow_up_measurement():
    # 이슈 49 확정: 후속 질문 재측정(이름표 반영 뒤, T마다 20건)에서 기계 대용 정확도가 T1 0.70, T2 0.75, T3 0.65, T4 0.75, T5 0.65라 한 건이 5점인 오차 범위였다(추세 없음).
    assert settings.QUERY_PRIOR_TURNS == 2
    # P 4 = 2턴 x 2청크. 평가의 이전 턴은 청크를 하나씩만 인용해 P 2(도구 제안)를 여러 청크 인용 턴으로는 재지 못했다.
    assert settings.QUERY_PRIOR_CHUNKS == 4
    assert settings.QUERY_NEW_CANDIDATES == 8  # N은 그대로다
