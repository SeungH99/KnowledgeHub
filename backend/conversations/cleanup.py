"""매일 정리 명령의 대화 몫(시스템 아키텍처 8.1 (2)·(3), eng 3회차 D16·D21, ERD 4절 "대화 삭제·정리").

- `purge_idle_demo_visits`(D16): 마지막 활동 뒤 `CLEANUP_DEMO_VISIT_IDLE_HOURS`가 지났고 진행 중 표시(`InProgressQuery`)가 없는 방문을 방문마다 별도 트랜잭션에서
  `DemoVisit` 행 FOR UPDATE 뒤 지운다. 24시간 경계와 진행 중 행 없음은 DELETE 문 안에서 다시 확인한다. 방문을 지우면 대화·턴·질문별 범위는 DB의
  `ON DELETE CASCADE`가 함께 지운다. 질의 시작(`answers.service.start_query`)은 트랜잭션 첫 단계에서 같은 방문 행을 FOR NO KEY UPDATE로 잠그고 있는지 확인하므로
  이 정리와 줄을 선다: 질의 시작이 먼저면 정리가 기다렸다가 새 활동과 진행 중 표시를 보고 지우지 않고, 정리가 먼저 지웠으면 질의 시작은 방문이 없어 401(만료된 시연 세션과 같다)이다.
  이 확인이 없으면 진행 중 표시 삽입이 잠금을 기다리다 방문이 사라진 뒤 외래 키 위반으로 실패한다.
- `purge_revoked_conversations`(D21): `revoked_at`이 `CLEANUP_REVOKED_CONVERSATION_DAYS`보다 오래된 (조직, 사용자)의 대화를 지운다. `Membership` 행을
  FOR NO KEY UPDATE로 잡고 철회 조건을 다시 읽은 뒤(재가입은 이 행을 UPDATE하므로 줄을 선다) DELETE 문 안에서도 같은 조건을 다시 확인한다. 그래서 선택과 삭제 사이에
  재가입한 사용자의 대화는 남는다. 대화는 `Conversation` 행을 잠그고 지운다(D10).

잠금 순서는 문서의 6.1절 대로 `Conversation`이 폴더·문서 줄과 따로다. 이 모듈은 `DemoVisit` 또는 `Membership` 한 행을 잡은 뒤 `Conversation`을 잡는다.
삭제는 `CLEANUP_BATCH_SIZE`개 단위로 끊어 트랜잭션 하나가 오래 잠금을 쥐지 않는다. 방문·멤버 하나의 DB 오류는 그 항목만 건너뛰고 세어 둔다(`config.cleanup.Tally`).
"""

import logging
from datetime import timedelta

from django.conf import settings
from django.db import connection, transaction
from django.utils import timezone

from config.cleanup import Tally, after_clause, keyset

logger = logging.getLogger("kh.cleanup")

_IDLE_VISITS_SQL = """
SELECT v.id, v.last_active_at
  FROM organizations_demovisit v
 WHERE v.last_active_at < %(cutoff)s
   AND NOT EXISTS (SELECT 1 FROM answers_inprogressquery q WHERE q.demo_visit_id = v.id)
   {after}
 ORDER BY v.last_active_at, v.id
 LIMIT %(limit)s
"""

_LOCK_VISIT_SQL = "SELECT 1 FROM organizations_demovisit WHERE id = %s FOR UPDATE"

# 조건(24시간 경계, 진행 중 행 없음)을 DELETE 문 안에서 다시 확인한다.
_DELETE_VISIT_SQL = """
DELETE FROM organizations_demovisit v
 WHERE v.id = %(id)s
   AND v.last_active_at < %(cutoff)s
   AND NOT EXISTS (SELECT 1 FROM answers_inprogressquery q WHERE q.demo_visit_id = v.id)
"""

_REVOKED_MEMBERS_SQL = """
SELECT m.org_id, m.user_id
  FROM organizations_membership m
 WHERE m.revoked_at < %(cutoff)s
   AND EXISTS (SELECT 1 FROM conversations_conversation c WHERE c.org_id = m.org_id AND c.user_id = m.user_id)
 ORDER BY m.revoked_at, m.org_id, m.user_id
"""

_LOCK_REVOKED_MEMBER_SQL = """
SELECT 1 FROM organizations_membership
 WHERE org_id = %(org_id)s AND user_id = %(user_id)s AND revoked_at < %(cutoff)s
   FOR NO KEY UPDATE
"""

_DELETE_CONVERSATIONS_SQL = """
DELETE FROM conversations_conversation c
 WHERE c.id IN (SELECT id FROM conversations_conversation
                 WHERE org_id = %(org_id)s AND user_id = %(user_id)s
                 ORDER BY id LIMIT %(limit)s FOR UPDATE)
   AND EXISTS (SELECT 1 FROM organizations_membership m
                WHERE m.org_id = c.org_id AND m.user_id = c.user_id AND m.revoked_at < %(cutoff)s)
"""


def _idle_visit_rows(cutoff, after, limit):
    clause, extra = after_clause(after, "v.last_active_at", "v.id")
    with connection.cursor() as cursor:
        cursor.execute(_IDLE_VISITS_SQL.format(after=clause), {"cutoff": cutoff, "limit": limit, **extra})
        return cursor.fetchall()


def _revoked_member_keys(cutoff):
    with connection.cursor() as cursor:
        cursor.execute(_REVOKED_MEMBERS_SQL, {"cutoff": cutoff})
        return [(row[0], row[1]) for row in cursor.fetchall()]


def _purge_visit(visit_id, cutoff):
    """방문 하나를 한 트랜잭션에서 지운다. 지운 방문 수(0 또는 1)를 돌려준다."""
    with transaction.atomic(), connection.cursor() as cursor:
        cursor.execute(_LOCK_VISIT_SQL, [visit_id])
        if cursor.fetchone() is None:
            return 0  # 그 사이 다른 정리가 지웠다
        cursor.execute(_DELETE_VISIT_SQL, {"id": visit_id, "cutoff": cutoff})
        return cursor.rowcount


def _purge_member(org_id, user_id, cutoff):
    """철회 멤버 하나의 대화를 배치로 지운다. 지운 대화 수를 돌려준다."""
    params = {"org_id": org_id, "user_id": user_id, "cutoff": cutoff, "limit": settings.CLEANUP_BATCH_SIZE}
    deleted = 0
    while True:
        with transaction.atomic(), connection.cursor() as cursor:
            cursor.execute(_LOCK_REVOKED_MEMBER_SQL, params)
            if cursor.fetchone() is None:
                return deleted  # 선택 뒤 재가입했다. 이 사용자의 대화는 남긴다
            cursor.execute(_DELETE_CONVERSATIONS_SQL, params)
            batch = cursor.rowcount
        deleted += batch
        if batch < settings.CLEANUP_BATCH_SIZE:
            return deleted


def purge_idle_demo_visits(*, now=None):
    """오래 쉰 시연 방문을 대화·턴째 지우고 지운 방문 수를 돌려준다."""
    cutoff = (now or timezone.now()) - timedelta(hours=settings.CLEANUP_DEMO_VISIT_IDLE_HOURS)
    tally = Tally(logger)
    for visit_id, _ in keyset(lambda after, limit: _idle_visit_rows(cutoff, after, limit)):
        with tally.item(f"demo visit {visit_id}"):
            tally.deleted += _purge_visit(visit_id, cutoff)
    return tally.count()


def purge_revoked_conversations(*, now=None):
    """철회 30일이 지난 (조직, 사용자)의 대화를 턴째 지우고 지운 대화 수를 돌려준다."""
    cutoff = (now or timezone.now()) - timedelta(days=settings.CLEANUP_REVOKED_CONVERSATION_DAYS)
    tally = Tally(logger)
    for org_id, user_id in _revoked_member_keys(cutoff):
        with tally.item(f"revoked member org={org_id} user={user_id}"):
            tally.deleted += _purge_member(org_id, user_id, cutoff)
    return tally.count()
