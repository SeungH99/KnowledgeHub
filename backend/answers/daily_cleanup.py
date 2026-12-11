"""매일 정리(시스템 아키텍처 8.1, 이슈 11): 단계를 문서가 정한 순서로 돌리는 한 곳. 명령은 `manage.py cleanup_daily`다.

순서(eng 3회차 D16·D19·D21, 확장 D26·D31·D58·D64):
(1) 만료된 진행 중 표시 행 -> (2) 시연 방문 24시간 -> (3) 멤버십 철회 30일 대화 -> (4) 고아 지출 예약 ->
(5) 확장분: 저장 전 문서 30일, 충돌 사본 30일, 파일 대기 24시간, 소프트 삭제 문서 물리 정리 -> 소프트 삭제 폴더 물리 삭제(문서 -> 폴더 순서), 고아 원문 ->
(6) 보존 기간이 지난 멱등 기록. (1)·(4)는 `answers`의 `inprogress.reclaim_expired`·`spend.reclaim_expired`를 그대로 부른다. 고아 원문은 문서 정리 뒤라야
방금 참조를 잃은 파일까지 한 번에 지운다. `ViewAsAudit` 365일 정리는 2단계 표가 생길 때 더한다.

모든 단계는 지우는 문 안이나 같은 잠금 아래에서 자격을 다시 확인하고 배치로 끊으므로 두 번 돌려도, 두 실행이 겹쳐도 안전하다. 그래도 겹친 실행이 같은 파일 트리를
두 번 훑지 않도록 세션 advisory lock으로 한 번에 한 실행만 일하게 한다(못 잡으면 아무것도 하지 않고 건너뛴다). 한 단계가 실패해도 뒤 단계는 돌고,
실패한 단계의 이름은 `failed`에 남는다(문서 -> 폴더 같은 순서 의존은 뒤 단계의 자격 확인이 지킨다).
"""

import logging
from dataclasses import dataclass, field

from django.db import connection
from django.utils import timezone

from answers import inprogress, spend
from conversations import cleanup as conversation_cleanup
from idempotency import cleanup as idempotency_cleanup
from library.cleanup import documents, drafts, folders, originals

logger = logging.getLogger("kh.cleanup")

LOCK_KEY = "kh:cleanup-daily"

STEPS = [
    ("in_progress_queries", inprogress.reclaim_expired),
    ("demo_visits", conversation_cleanup.purge_idle_demo_visits),
    ("revoked_conversations", conversation_cleanup.purge_revoked_conversations),
    ("spend_reservations", spend.reclaim_expired),
    ("unsaved_documents", drafts.purge_stale_unsaved_documents),
    ("conflict_copies", drafts.purge_old_conflict_copies),
    ("waiting_documents", drafts.purge_unfilled_waiting_documents),
    ("deleted_documents", documents.purge_soft_deleted_documents),
    ("deleted_folders", folders.purge_soft_deleted_folders),
    ("orphan_originals", originals.purge_orphan_originals),
    ("idempotency_records", idempotency_cleanup.purge_expired_records),
]


@dataclass
class Result:
    steps: list = field(default_factory=list)  # [(단계 이름, 지운 개수)]
    failed: list = field(default_factory=list)  # 실패한 단계 이름(단계가 예외를 냈거나 항목 실패를 하나라도 세었다)
    item_failures: dict = field(default_factory=dict)  # {단계 이름: 항목 하나의 DB 오류로 건너뛴 수}. 지운 개수는 `steps`에 그대로 남는다
    skipped: bool = False  # 다른 실행이 일하는 중이라 아무것도 안 했다


def _try_lock(cursor):
    cursor.execute("SELECT pg_try_advisory_lock(hashtextextended(%s, 0))", [LOCK_KEY])
    return cursor.fetchone()[0]


def _unlock(cursor):
    cursor.execute("SELECT pg_advisory_unlock(hashtextextended(%s, 0))", [LOCK_KEY])


def run(*, now=None):
    """모든 단계를 순서대로 돌리고 단계별 개수를 돌려준다. 모든 단계가 같은 기준 시각을 쓴다."""
    now = now or timezone.now()
    result = Result()
    with connection.cursor() as cursor:
        if not _try_lock(cursor):
            result.skipped = True
            return result
        try:
            for name, step in STEPS:
                try:
                    count = step(now=now)
                except Exception:
                    logger.exception("cleanup step failed: %s", name)
                    result.failed.append(name)
                    continue
                result.steps.append((name, int(count)))
                skipped_items = getattr(count, "failed", 0)
                if skipped_items:
                    logger.error("cleanup step skipped %s item(s): %s", skipped_items, name)
                    result.failed.append(name)
                    result.item_failures[name] = skipped_items
        finally:
            try:
                _unlock(cursor)
            except Exception:
                # 연결이 끊겼다면 세션 잠금은 이미 풀렸다. 풀지 못한 오류가 단계 결과를 지우지 않게 로그만 남긴다.
                logger.exception("cleanup lock release failed")
    return result
