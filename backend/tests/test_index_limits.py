"""색인 워커 값 사이의 관계(OPEN-12 "관계 불변식을 시험"). 값 자체는 잠정이고 README에 측정 기록이 있다."""

from django.conf import settings

# 임베딩 요청 하나가 임대 연장 사이에 쓸 수 있는 최악 시간: (재시도 + 1)번의 요청 시간 상한과 재시도 대기(최대 2초 + 1초 + ...)
BACKOFF_SLACK_SECONDS = 10


def embedding_call_worst_case():
    return (settings.EMBEDDING_MAX_RETRIES + 1) * settings.EMBEDDING_REQUEST_TIMEOUT_SECONDS + BACKOFF_SLACK_SECONDS


def test_the_lease_is_longer_than_the_renewal_interval_with_room_for_a_missed_renewal():
    assert settings.INDEX_LEASE_SECONDS >= 2 * settings.INDEX_LEASE_RENEW_SECONDS


def test_the_lease_outlasts_the_parse_wall_clock_even_without_renewal():
    assert settings.INDEX_LEASE_SECONDS > settings.PARSE_WALL_CLOCK_SECONDS


def test_the_lease_outlasts_the_slowest_stretch_between_two_renewals():
    # 연장은 배치를 보내기 전과 파싱 대기 중에 일어난다. 가장 긴 구간은 임베딩 요청 하나다.
    assert settings.INDEX_LEASE_SECONDS > settings.INDEX_LEASE_RENEW_SECONDS + embedding_call_worst_case()


def test_the_worker_gives_up_only_after_more_than_one_attempt():
    assert settings.INDEX_MAX_ATTEMPTS >= 2


def test_one_parse_at_a_time_per_worker_and_two_jobs_per_user():
    assert settings.PARSE_CONCURRENCY_PER_WORKER == 1
    assert settings.INDEX_JOBS_PER_USER_CONCURRENT == 2


def test_the_polling_interval_is_shorter_than_the_renewal_interval():
    assert settings.INDEX_POLL_SECONDS < settings.INDEX_LEASE_RENEW_SECONDS
