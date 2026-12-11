"""지출 예약·정산·회수(시스템 아키텍처 4.3·6절, ERD 4절, eng 3회차 D19, OP01).

예약은 당일 `DailySpend` 행 잠금 안에서 상한과 비교한다. 정산은 `SpendReservation` -> `DailySpend` 순서로 잠그고, 회수 명령도 같다.
상한 도달 뒤에는 예약이 거절돼 Claude 호출이 없다. 금액은 마이크로 달러 정수다.
"""

import threading
from datetime import date, datetime, timedelta, timezone

import pytest
from django.db import connections

from answers.models import DailySpend, SpendReservation
from answers.providers.base import GenerationRequest, SearchResultInput, Usage
from answers.spend import cost_micro_usd, estimate_worst_case, reclaim_expired, reserve, settle

TODAY = datetime(2026, 12, 11, 12, 0, tzinfo=timezone.utc)

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def cap(settings):
    settings.GENERATION_DAILY_CAP_MICRO_USD = 10_000


def test_cost_uses_the_documented_per_token_prices():
    usage = Usage(input_tokens=1_000, output_tokens=1_000, cache_read_input_tokens=1_000, cache_creation_input_tokens=1_000)

    # 입력 $2, 출력 $10, 캐시 읽기 $0.10, 캐시 쓰기(5분) $2.50 per MTok -> 토큰당 2, 10, 0.1, 2.5 마이크로 달러
    assert cost_micro_usd(usage) == 2_000 + 10_000 + 100 + 2_500


def test_cost_rounds_up_to_a_whole_micro_dollar():
    assert cost_micro_usd(Usage(cache_read_input_tokens=1)) == 1
    assert cost_micro_usd(Usage()) == 0


def test_the_worst_case_is_the_input_upper_bound_plus_max_tokens_at_the_output_price(settings):
    settings.GENERATION_TOKENS_PER_CHAR_UPPER = 2
    settings.GENERATION_PROMPT_OVERHEAD_TOKENS = 100
    request = GenerationRequest(
        system="가" * 50,
        prior_questions=["나" * 10],
        question="다" * 20,
        results=[SearchResultInput("kh:chunk:x", "라" * 5, ["마" * 100, "바" * 100])],
    )

    cost = estimate_worst_case(request, max_tokens=1_500)

    chars = 50 + 10 + 20 + 5 + 200
    blocks = 1 + 1 + 1  # search_result, 이전 질문 text, 현재 질문 text
    assert cost == (chars * 2 + blocks * 100) * 2 + 1_500 * 10


def test_a_reservation_adds_to_the_days_reserved_amount():
    reservation = reserve(3_000, now=TODAY)

    assert reservation.amount == 3_000 and reservation.usage_date == date(2026, 12, 11)
    day = DailySpend.objects.get(usage_date=date(2026, 12, 11))
    assert (day.reserved_amount, day.settled_amount) == (3_000, 0)
    assert SpendReservation.objects.get(process_key=reservation.process_key).amount == 3_000


def test_a_reservation_that_would_pass_the_cap_is_refused_and_leaves_no_rows():
    assert reserve(6_000, now=TODAY) is not None

    assert reserve(4_001, now=TODAY) is None
    assert reserve(4_000, now=TODAY) is not None  # 합이 상한과 같으면 허용
    assert SpendReservation.objects.count() == 2
    assert DailySpend.objects.get().reserved_amount == 10_000


def test_settled_spending_also_counts_against_the_cap():
    first = reserve(6_000, now=TODAY)
    settle(first, 6_000)

    assert reserve(4_001, now=TODAY) is None
    assert reserve(4_000, now=TODAY) is not None


def test_settling_swaps_the_reservation_for_the_actual_cost():
    reservation = reserve(6_000, now=TODAY)

    settle(reservation, 1_234)

    day = DailySpend.objects.get()
    assert (day.reserved_amount, day.settled_amount) == (0, 1_234)
    assert not SpendReservation.objects.exists()


def test_settling_a_reclaimed_reservation_adds_only_the_actual_cost_and_releases_nothing_twice():
    reservation = reserve(6_000, now=TODAY)
    SpendReservation.objects.filter(process_key=reservation.process_key).update(reserved_at=TODAY - timedelta(days=1))
    assert reclaim_expired(now=TODAY) == 1

    settle(reservation, 500)

    day = DailySpend.objects.get()
    assert (day.reserved_amount, day.settled_amount) == (0, 500)


def test_a_reservation_is_settled_against_the_day_it_was_made():
    reservation = reserve(1_000, now=TODAY)

    settle(reservation, 700)  # 정산 시각이 다음 날이어도 예약한 날 행이다

    assert DailySpend.objects.get(usage_date=date(2026, 12, 11)).settled_amount == 700
    assert DailySpend.objects.count() == 1


def test_each_day_has_its_own_row_and_cap():
    reserve(10_000, now=TODAY)

    assert reserve(10_000, now=TODAY + timedelta(days=1)) is not None
    assert DailySpend.objects.count() == 2


def test_reclaim_removes_only_expired_reservations_and_frees_their_amount(settings):
    settings.SPEND_RESERVATION_EXPIRY_SECONDS = 600
    old = reserve(2_000, now=TODAY)
    fresh = reserve(3_000, now=TODAY)
    SpendReservation.objects.filter(process_key=old.process_key).update(reserved_at=TODAY - timedelta(seconds=601))
    SpendReservation.objects.filter(process_key=fresh.process_key).update(reserved_at=TODAY - timedelta(seconds=599))

    assert reclaim_expired(now=TODAY) == 1

    assert list(SpendReservation.objects.values_list("process_key", flat=True)) == [fresh.process_key]
    assert DailySpend.objects.get().reserved_amount == 3_000
    assert reclaim_expired(now=TODAY) == 0


def test_zero_cost_settlement_just_releases_the_reservation():
    reservation = reserve(2_000, now=TODAY)

    settle(reservation, 0)

    day = DailySpend.objects.get()
    assert (day.reserved_amount, day.settled_amount) == (0, 0)


def run_threads(targets):
    errors = []

    def wrap(target):
        def run():
            try:
                target()
            except BaseException as exc:  # noqa: BLE001 - 시험이 모든 실패를 모은다
                errors.append(exc)
            finally:
                connections.close_all()

        return run

    threads = [threading.Thread(target=wrap(target)) for target in targets]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(20)
    return errors


@pytest.mark.django_db(transaction=True)
def test_concurrent_reservations_never_pass_the_cap():
    granted = []
    lock = threading.Lock()

    def attempt():
        reservation = reserve(3_000, now=TODAY)
        if reservation is not None:
            with lock:
                granted.append(reservation)

    errors = run_threads([attempt] * 8)

    assert errors == []
    assert len(granted) == 3  # 10,000 안에 3,000이 세 번까지
    day = DailySpend.objects.get()
    assert day.reserved_amount == 9_000 and SpendReservation.objects.count() == 3


@pytest.mark.django_db(transaction=True)
def test_a_settlement_racing_a_reclaim_releases_the_reservation_exactly_once(settings):
    settings.SPEND_RESERVATION_EXPIRY_SECONDS = 600
    for _ in range(15):
        SpendReservation.objects.all().delete()
        DailySpend.objects.all().delete()
        reservation = reserve(2_000, now=TODAY)
        SpendReservation.objects.filter(process_key=reservation.process_key).update(reserved_at=TODAY - timedelta(days=1))

        errors = run_threads([lambda: settle(reservation, 300), lambda: reclaim_expired(now=TODAY)])

        assert errors == []
        day = DailySpend.objects.get()
        assert (day.reserved_amount, day.settled_amount) == (0, 300)
        assert not SpendReservation.objects.exists()
