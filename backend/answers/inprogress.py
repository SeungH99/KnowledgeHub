"""진행 중 생성 표시(시스템 아키텍처 4.1·4.2, ERD 3.2, eng 2회차 D8·D13, eng 3회차 D23).

질의 시작 트랜잭션(요청 스레드, 스트림 전)이 `begin`을 부른다. 삽입 전에 이 사용자(체험 계정은 방문 세션)의 진행 중 행을 먼저 확인해 있으면
429 `GENERATION_IN_PROGRESS`다. 없을 때만 시연 IP당 1건과 시연 전체 동시 N건을 보고 걸리면 429 `APP_RATE_LIMITED`다. 시연 전체 확인과 삽입은
advisory lock으로 묶어 동시에 N+1번째가 들어가지 못한다. 그래서 같은 방문·같은 IP의 두 번째 요청은 늘 `GENERATION_IN_PROGRESS`다.
행은 처리 스레드 `finally`가 `end`로 지우고, 죽은 프로세스의 행은 만료로 회수한다(`reclaim_expired`, 매일 정리 명령, 아키텍처 8.1).
"""

from datetime import timedelta

from django.conf import settings
from django.db import IntegrityError, connection, transaction
from django.utils import timezone

from answers.models import InProgressQuery
from config.api_exceptions import ProblemError

IN_PROGRESS = "GENERATION_IN_PROGRESS"
APP_LIMITED = "APP_RATE_LIMITED"


def refuse(reason):
    raise ProblemError(
        "RATE_LIMITED", extra={"reason": reason}, headers={"Retry-After": str(settings.QUERY_RETRY_AFTER_SECONDS)}
    )


def _own_rows(subject):
    if subject.visit_id is None:
        return InProgressQuery.objects.filter(user_id=subject.user_id, demo_visit__isnull=True)
    return InProgressQuery.objects.filter(demo_visit_id=subject.visit_id)


def begin(subject, client_ip, *, now=None, gate=None):
    """진행 중 행을 삽입해 돌려준다. 호출하는 쪽의 트랜잭션 안에서 부른다(턴 만들기와 같은 트랜잭션).

    `gate`는 앱 한도(처리 스레드 자리 같은 것)를 확인하는 함수로, 자기 진행 중 행 확인 뒤에만 부른다(D23). False를 돌려주면 `APP_RATE_LIMITED`다.
    """
    now = now or timezone.now()
    InProgressQuery.objects.filter(expires_at__lte=now).delete()
    if _own_rows(subject).exists():
        refuse(IN_PROGRESS)
    if gate is not None and not gate():
        refuse(APP_LIMITED)
    demo = subject.visit_id is not None
    if demo:
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_xact_lock(hashtext('kh:demo-generation'))")
        # 락을 기다린 사이 같은 방문의 요청이 먼저 들어갔을 수 있다. 같은 방문이면 IP가 같아도 늘 GENERATION_IN_PROGRESS다(D23).
        if _own_rows(subject).exists():
            refuse(IN_PROGRESS)
        demo_rows = InProgressQuery.objects.filter(demo_visit__isnull=False)
        if demo_rows.count() >= settings.DEMO_MAX_CONCURRENT_GENERATIONS or demo_rows.filter(client_ip=client_ip).exists():
            refuse(APP_LIMITED)
    try:
        with transaction.atomic():
            return InProgressQuery.objects.create(
                org_id=subject.org_id,
                user_id=subject.user_id,
                demo_visit_id=subject.visit_id,
                client_ip=client_ip if demo else None,
                started_at=now,
                expires_at=now + timedelta(seconds=settings.QUERY_IN_PROGRESS_EXPIRY_SECONDS),
            )
    except IntegrityError:
        # 같은 순간의 다른 요청이 먼저 삽입했다. 같은 사용자·방문이면 진행 중이고, 아니면 IP당 1건이다.
        refuse(IN_PROGRESS if _own_rows(subject).exists() else APP_LIMITED)


def end(in_progress_id):
    """처리 스레드 finally에서 부른다. 이미 지워졌어도 괜찮다."""
    InProgressQuery.objects.filter(pk=in_progress_id).delete()


def reclaim_expired(*, now=None):
    """만료된 행을 지우고 개수를 돌려준다(죽은 프로세스의 표시 회수)."""
    deleted, _ = InProgressQuery.objects.filter(expires_at__lte=now or timezone.now()).delete()
    return deleted
