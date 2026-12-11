"""매일 정리 명령의 질의 몫(시스템 아키텍처 8.1 (1)·(4), eng 3회차 D19): 만료된 진행 중 표시와 고아 지출 예약을 회수한다."""

from datetime import timedelta
from io import StringIO

import pytest
from django.core.management import call_command
from django.utils import timezone

from answers.models import DailySpend, InProgressQuery, SpendReservation
from answers.spend import reserve
from tests.answers_helpers import make_in_progress
from tests.conversation_helpers import make_member
from tests.factories import make_org

pytestmark = pytest.mark.django_db


def run():
    out = StringIO()
    call_command("cleanup_answers", stdout=out)
    return out.getvalue()


def test_it_reclaims_expired_in_progress_rows_and_orphan_reservations_and_keeps_live_ones(settings):
    settings.SPEND_RESERVATION_EXPIRY_SECONDS = 600
    org = make_org("가상조직")
    live = make_in_progress(org, make_member(org)[0])
    make_in_progress(org, make_member(org)[0], expired=True)
    old, fresh = reserve(2_000), reserve(3_000)
    SpendReservation.objects.filter(process_key=old.process_key).update(reserved_at=timezone.now() - timedelta(hours=1))

    output = run()

    assert list(InProgressQuery.objects.values_list("id", flat=True)) == [live.id]
    assert list(SpendReservation.objects.values_list("process_key", flat=True)) == [fresh.process_key]
    assert DailySpend.objects.get().reserved_amount == 3_000
    assert "1" in output


def test_running_it_twice_is_harmless():
    run()
    run()
