"""보존 기간이 지난 멱등 기록 정리(매일 정리 명령, 시스템 아키텍처 8.1, 이슈 10이 이 이슈로 미룬 정리).

보존 기간 `IDEMPOTENCY_RECORD_RETENTION_DAYS`는 문서가 TBD로 둔 값이라 이 이슈가 정한 잠정 값이다(7일). 기록은 같은 키 재전송을 재생하려는 것이라
응답을 잃은 클라이언트의 재시도(분 단위)가 지나면 쓸모가 없다. 자동 저장마다 한 건씩 쌓이므로 정리하지 않으면 표가 무제한 자란다.
`CLEANUP_BATCH_SIZE`개씩 `FOR UPDATE SKIP LOCKED`로 잡아 지운다. 지금 재생 중인 요청이 잡은 행은 건너뛰고(요청을 막지 않는다) 다음 실행이 본다.
"""

from datetime import timedelta

from django.conf import settings
from django.db import connection, transaction
from django.utils import timezone

_DELETE_BATCH_SQL = """
DELETE FROM idempotency_idempotencyrecord r
 WHERE r.id IN (SELECT id FROM idempotency_idempotencyrecord
                 WHERE created_at < %(cutoff)s
                 ORDER BY created_at, id LIMIT %(limit)s FOR UPDATE SKIP LOCKED)
   AND r.created_at < %(cutoff)s
"""


def purge_expired_records(*, now=None):
    """보존 기간이 지난 멱등 기록을 지우고 지운 수를 돌려준다."""
    cutoff = (now or timezone.now()) - timedelta(days=settings.IDEMPOTENCY_RECORD_RETENTION_DAYS)
    limit = settings.CLEANUP_BATCH_SIZE
    deleted = 0
    while True:
        with transaction.atomic(), connection.cursor() as cursor:
            cursor.execute(_DELETE_BATCH_SQL, {"cutoff": cutoff, "limit": limit})
            batch = cursor.rowcount
        deleted += batch
        if batch < limit:
            return deleted
