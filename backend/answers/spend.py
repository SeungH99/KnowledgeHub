"""지출 예약·정산·회수(시스템 아키텍처 4.3·6절, ERD 2.3·4절, eng 3회차 D19, OP01).

예약은 당일 `DailySpend` 행을 FOR UPDATE로 잠근 안에서 `예약 합 + 정산 합 + 이번 예약 <= 상한`을 확인하고 `SpendReservation` 행을 더한다. 상한을 넘으면
예약이 거절되고 호출하는 쪽은 Claude를 부르지 않는다(상한 도달 뒤 송신 0회). 정산(응답 커밋 앞 별도 트랜잭션)과 회수 명령은 `SpendReservation` ->
`DailySpend` 순서로 잠가 겹쳐도 예약이 두 번 풀리지 않는다. 응답 커밋은 이 두 표를 건드리지 않는다. 금액은 마이크로 달러 정수다.

예약액은 요청 1회의 최악 비용이다: 입력은 실제로 조립한 요청의 글자 수 x 토큰 상한 배수 + 블록 구조 토큰, 출력은 고정 `max_tokens`다.
"""

import math
from dataclasses import dataclass
from datetime import date, timedelta, timezone as dt_timezone
from uuid import UUID, uuid4

from django.conf import settings
from django.db import transaction
from django.db.models import F
from django.utils import timezone

from answers.models import DailySpend, SpendReservation

MICRO = 1_000_000


@dataclass(frozen=True)
class Reservation:
    process_key: UUID
    usage_date: date
    amount: int


def cost_micro_usd(usage):
    """사용량의 비용(마이크로 달러, 올림). 입력·출력·캐시 읽기·캐시 쓰기(5분) 토큰의 합이다."""
    prices = settings.GENERATION_PRICE_MICRO_USD_PER_MTOK
    total = (
        usage.input_tokens * prices["input"]
        + usage.output_tokens * prices["output"]
        + usage.cache_read_input_tokens * prices["cache_read"]
        + usage.cache_creation_input_tokens * prices["cache_write"]
    )
    return math.ceil(total / MICRO)


def estimate_worst_case(request, max_tokens):
    """요청 1회의 최악 비용. 글자마다 토큰 상한 배수(한 글자를 두 토큰으로 쳐도 넘지 않는 값), 블록마다 구조 토큰을 더한다."""
    from answers.providers.base import Usage

    chars = len(request.system) + len(request.question)
    chars += sum(len(question) for question in request.prior_questions)
    blocks = len(request.results) + 1 + (1 if request.prior_questions else 0)
    for result in request.results:
        chars += len(result.title) + sum(len(paragraph) for paragraph in result.paragraphs)
    input_tokens = chars * settings.GENERATION_TOKENS_PER_CHAR_UPPER + blocks * settings.GENERATION_PROMPT_OVERHEAD_TOKENS
    return cost_micro_usd(Usage(input_tokens=input_tokens, output_tokens=max_tokens))


def reserve(amount, *, now=None):
    """당일 상한 안이면 예약하고 Reservation을, 넘으면 None을 돌려준다."""
    usage_date = (now or timezone.now()).astimezone(dt_timezone.utc).date()
    with transaction.atomic():
        DailySpend.objects.bulk_create([DailySpend(usage_date=usage_date)], ignore_conflicts=True)
        day = DailySpend.objects.select_for_update().get(pk=usage_date)
        if day.reserved_amount + day.settled_amount + amount > settings.GENERATION_DAILY_CAP_MICRO_USD:
            return None
        DailySpend.objects.filter(pk=usage_date).update(reserved_amount=F("reserved_amount") + amount)
        process_key = uuid4()
        SpendReservation.objects.create(usage_date=day, amount=amount, process_key=process_key)
    return Reservation(process_key, usage_date, amount)


def settle(reservation, actual_cost):
    """예약을 실제 비용으로 바꾼다(응답 커밋 앞 별도 트랜잭션, D19). 예약이 이미 회수됐으면 실제 비용만 더하고 예약 해제는 하지 않는다."""
    with transaction.atomic():
        row = SpendReservation.objects.select_for_update().filter(process_key=reservation.process_key).first()
        DailySpend.objects.select_for_update().get(pk=reservation.usage_date)  # 잠금 순서: SpendReservation -> DailySpend
        released = 0
        if row is not None:
            released = row.amount
            row.delete()
        DailySpend.objects.filter(pk=reservation.usage_date).update(
            reserved_amount=F("reserved_amount") - released, settled_amount=F("settled_amount") + actual_cost
        )


def reclaim_expired(*, now=None):
    """만료된 예약(호출 중 프로세스가 죽어 정산되지 않은 것)을 풀고 개수를 돌려준다. 정산과 같은 순서로 잠근다."""
    cutoff = (now or timezone.now()) - timedelta(seconds=settings.SPEND_RESERVATION_EXPIRY_SECONDS)
    reclaimed = 0
    for process_key in list(SpendReservation.objects.filter(reserved_at__lt=cutoff).values_list("process_key", flat=True)):
        with transaction.atomic():
            row = SpendReservation.objects.select_for_update().filter(process_key=process_key).first()
            if row is None:
                continue  # 그 사이 정산됐다
            DailySpend.objects.select_for_update().get(pk=row.usage_date_id)
            DailySpend.objects.filter(pk=row.usage_date_id).update(reserved_amount=F("reserved_amount") - row.amount)
            row.delete()
            reclaimed += 1
    return reclaimed
