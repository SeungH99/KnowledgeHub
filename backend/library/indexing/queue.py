"""작업 가져오기와 임대 연장(시스템 아키텍처 5.3 "가져오기", 6절, ERD 4절 "작업 가져오기", OPEN-07·12, 확장 D27·D48).

`IndexJob` 행이 곧 큐다. 가져오기 트랜잭션 하나가 다음을 한다.
1. `QUEUED` 이거나 임대가 만료된 `RUNNING`인 행 하나를 `FOR UPDATE SKIP LOCKED`로 잡는다(오래된 순). 다른 워커가 잡은 행은 건너뛴다.
   WHERE의 `NOT EXISTS`가 "같은 사용자의 임대 안 지난 RUNNING 수 >= 사용자별 상한"인 사용자를 뺀다(상한이 찬 사용자의 작업이 200개 쌓여도
   뒤의 다른 관리자 작업이 다음 차례가 된다).
2. `attempt`가 최대 시도 횟수에 닿은 행은 다시 가져가지 않고 `FAILED`(`WORKER_LOST`, `CONTACT_OPERATOR`)로 닫고 다음 행으로 간다.
3. 그 사용자의 `pg_try_advisory_xact_lock(hashtext(user_id::text))`를 잡는다. 못 잡으면(다른 워커가 같은 사용자의 행을 가져가는 중) 이 행을 건너뛴다.
4. 잠금을 쥔 채 그 사용자의 실행 수를 새 문장으로 다시 센다. READ COMMITTED라 새 문장은 앞선 워커가 방금 커밋한 가져가기를 본다.
   1의 NOT EXISTS는 잠금 전에 읽은 값이라 두 워커가 동시에 통과할 수 있고, 이 재검사가 상한 초과를 막는다.
5. `RUNNING`, 새 임대 토큰, 임대 만료 시각, `attempt + 1`을 쓰고 버전을 `INDEXING`으로 바꾼다. 트랜잭션이 끝나면 잠금이 풀린다.
잠금은 `IndexJob` 행과 사용자 advisory lock뿐이다. try 잠금이라 기다리지 않으므로 교착하지 않는다. 활성 전환은 `Document -> IndexJob` 순서로 잠근다(6.1절).
이 트랜잭션은 Document 행을 잠그지 않는다(순서를 거꾸로 잡지 않으려는 것이다).
"""

import uuid
from dataclasses import dataclass

from django.conf import settings
from django.db import connection, transaction

from library.documents import failures
from library.documents.models import Document
from library.indexing import finalize

_CANDIDATE_SQL = """
SELECT j.id, j.requested_by_user_id, j.attempt
  FROM library_indexjob j
 WHERE (j.status = 'QUEUED' OR (j.status = 'RUNNING' AND j.lease_expires_at < now()))
   AND j.id <> ALL(%(skip)s)
   AND NOT EXISTS (
         SELECT 1 FROM library_indexjob r
          WHERE r.requested_by_user_id = j.requested_by_user_id
            AND r.status = 'RUNNING' AND r.lease_expires_at >= now()
         HAVING count(*) >= %(cap)s)
 ORDER BY j.queued_at, j.id
 LIMIT 1
   FOR UPDATE OF j SKIP LOCKED
"""

_USER_RUNNING_SQL = """
SELECT count(*) FROM library_indexjob
 WHERE requested_by_user_id = %s AND status = 'RUNNING' AND lease_expires_at >= now()
"""

_LEASE_SQL = """
UPDATE library_indexjob
   SET status = 'RUNNING', lease_token = %(token)s, lease_owner = %(owner)s,
       lease_expires_at = now() + make_interval(secs => %(lease)s),
       attempt = attempt + 1, started_at = COALESCE(started_at, now())
 WHERE id = %(id)s
RETURNING org_id, document_id, version_id, requested_by_user_id, kind, attempt
"""

_EXTEND_SQL = """
UPDATE library_indexjob
   SET lease_expires_at = now() + make_interval(secs => %s)
 WHERE id = %s AND lease_token = %s AND status = 'RUNNING'
"""

_WORKER_LOST_SQL = """
UPDATE library_indexjob
   SET status = 'FAILED', failure_code = %(code)s, next_action = %(next_action)s, finished_at = now(),
       lease_token = NULL, lease_owner = NULL, lease_expires_at = NULL
 WHERE id = %(id)s
RETURNING document_id, version_id
"""

_RELEASE_SQL = """
UPDATE library_indexjob
   SET status = 'QUEUED', lease_token = NULL, lease_owner = NULL, lease_expires_at = NULL, started_at = NULL,
       attempt = GREATEST(attempt - 1, 0)
 WHERE id = %s AND lease_token = %s AND status = 'RUNNING'
RETURNING version_id
"""

_VERSION_INDEXING_SQL = "UPDATE library_documentversion SET status = 'INDEXING' WHERE id = %s AND status IN ('UPLOADED', 'VALIDATED')"


@dataclass(frozen=True)
class Claim:
    job_id: uuid.UUID
    token: uuid.UUID
    org_id: uuid.UUID
    document_id: uuid.UUID
    version_id: uuid.UUID
    user_id: int
    kind: str
    attempt: int


def claim_next(owner, *, _between_select_and_lock=None):
    """다음 작업 하나를 임대한다. 가져갈 작업이 없으면 None이다.

    `_between_select_and_lock`은 시험이 "후보를 읽은 뒤 다른 워커가 끼어드는" 순서를 그대로 만들려고 쓰는 자리다(운영 호출은 주지 않는다).
    """
    skipped = []
    with transaction.atomic(), connection.cursor() as cursor:
        while True:
            cursor.execute(_CANDIDATE_SQL, {"skip": skipped, "cap": settings.INDEX_JOBS_PER_USER_CONCURRENT})
            candidate = cursor.fetchone()
            if candidate is None:
                return None
            job_id, user_id, attempt = candidate
            skipped.append(job_id)
            if _between_select_and_lock is not None:
                _between_select_and_lock()
            if attempt >= settings.INDEX_MAX_ATTEMPTS:
                _close_worker_lost(cursor, job_id)
                continue
            cursor.execute("SELECT pg_try_advisory_xact_lock(hashtext(%s::text))", [user_id])
            if not cursor.fetchone()[0]:
                continue
            cursor.execute(_USER_RUNNING_SQL, [user_id])
            if cursor.fetchone()[0] >= settings.INDEX_JOBS_PER_USER_CONCURRENT:
                continue
            return _lease(cursor, job_id, owner)


def _close_worker_lost(cursor, job_id):
    _, next_action = failures.failure_info("WORKER_LOST")  # 공개 문구는 failures.failure_body가 표에서 읽는다
    cursor.execute(_WORKER_LOST_SQL, {"id": job_id, "code": "WORKER_LOST", "next_action": next_action})
    document_id, version_id = cursor.fetchone()
    # 다른 실패 닫기와 같은 버전 처리(finalize.settle_version). Document는 잠그지 않고 읽기만 한다(잠금 순서 Document -> IndexJob을 거꾸로 잡지 않는다).
    finalize.settle_version(Document.objects.get(pk=document_id), job_id, version_id, "WORKER_LOST")


def _lease(cursor, job_id, owner):
    token = uuid.uuid4()
    cursor.execute(_LEASE_SQL, {"id": job_id, "token": token, "owner": owner, "lease": settings.INDEX_LEASE_SECONDS})
    org_id, document_id, version_id, user_id, kind, attempt = cursor.fetchone()
    cursor.execute(_VERSION_INDEXING_SQL, [version_id])
    return Claim(job_id, token, org_id, document_id, version_id, user_id, kind, attempt)


def release_lease(claim):
    """워커가 종료하면서 작업을 큐로 돌려놓는다: QUEUED, 임대 비움, 시도 횟수 되돌림(이 시도는 작업 탓이 아니다), 버전 INDEXING -> VALIDATED.

    임대 토큰이 같고 RUNNING일 때만 한다(이미 다른 워커가 이어받았으면 False). 오래된 작업 순서(queued_at)는 그대로라 다음 워커가 바로 가져간다.
    """
    with transaction.atomic(), connection.cursor() as cursor:
        cursor.execute(_RELEASE_SQL, [claim.job_id, claim.token])
        row = cursor.fetchone()
        if row is None:
            return False
        cursor.execute("UPDATE library_documentversion SET status = 'VALIDATED' WHERE id = %s AND status = 'INDEXING'", [row[0]])
        return True


def extend_lease(job_id, token):
    """임대를 지금부터 임대 길이만큼 늘린다. 토큰이 다르거나 작업이 RUNNING이 아니면(다른 워커가 이어받았거나 이미 끝남) False다."""
    with connection.cursor() as cursor:
        cursor.execute(_EXTEND_SQL, [settings.INDEX_LEASE_SECONDS, job_id, token])
        return cursor.rowcount == 1
