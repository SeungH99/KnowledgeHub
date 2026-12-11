"""소프트 삭제 문서의 물리 정리(시스템 아키텍처 5.4·5.6·8.1, ERD 3.1·4절, 확장 D26). 폴더보다 먼저 한다(문서 -> 폴더).

문서를 `CLEANUP_SOFT_DELETED_DOCUMENT_GRACE_HOURS`가 지나도록 소프트 삭제 상태로 두었다가 한 문서마다 별도 트랜잭션에서 지운다.
잠금 순서는 6.1절의 `Document`(4) 뒤 `IndexJob`이다(색인 활성 전환과 같다). 문서 행을 FOR UPDATE로 잡고, 그 문서의 작업 행을 모두 잡은 뒤(워커의 가져오기가
끝나기를 기다린다) 새 문장으로 자격을 다시 읽는다: 아직 소프트 삭제 상태이고 유예가 지났고, 임대가 살아 있는 RUNNING 작업이 없을 것.
임대가 살아 있는 문서는 오늘은 건너뛰고 다음 실행이 다시 본다(워커가 죽었으면 임대가 끝난 뒤 지운다).

지우는 순서는 FK 순서다. `Document`의 활성·목표 포인터(`IndexJob`을 가리키는 NO ACTION 복합 FK)를 먼저 비우고, 임베딩 -> 블록 -> 청크 -> 임시 저장·임대 ->
작업 -> 버전 -> 열람 부서 -> 문서 순으로 지운다. 작업의 `retry_of_job` 자기 참조는 한 DELETE 문 안에서 함께 지워지므로(NO ACTION은 문장 끝에 검사) 순서가 필요 없다.
`QueryRecord.used_chunk_ids`·`Turn.cited_chunk_ids`는 청크를 FK로 묶지 않는 배열이라 남는다(ERD 2절). 원본 파일은 여기서 지우지 않는다.
버전 행이 사라지면 참조가 없어진 파일을 고아 원문 정리(`library.cleanup.originals`)가 같은 실행 안에서 지운다.
"""

import logging
from datetime import timedelta

from django.conf import settings
from django.db import IntegrityError, connection, transaction
from django.utils import timezone

from library.documents.models import DocumentDepartment

logger = logging.getLogger("kh.cleanup")

_SOFT_DELETED_SQL = """
SELECT d.id
  FROM library_document d
 WHERE d.deleted_at IS NOT NULL AND d.deleted_at < %(cutoff)s
   AND d.id <> ALL(%(skip)s::uuid[])
 ORDER BY d.deleted_at, d.id
 LIMIT %(limit)s
"""

_LOCK_DOCUMENT_SQL = "SELECT 1 FROM library_document WHERE id = %s FOR UPDATE"
_LOCK_JOBS_SQL = "SELECT 1 FROM library_indexjob WHERE document_id = %s ORDER BY id FOR UPDATE"

_ELIGIBLE_SQL = """
SELECT 1 FROM library_document d
 WHERE d.id = %(id)s AND d.deleted_at IS NOT NULL AND d.deleted_at < %(cutoff)s
   AND NOT EXISTS (SELECT 1 FROM library_indexjob j
                    WHERE j.document_id = d.id AND j.status = 'RUNNING' AND j.lease_expires_at >= %(now)s)
"""

_CLEAR_POINTERS_SQL = """
UPDATE library_document SET active_version_id = NULL, active_index_job_id = NULL, target_index_job_id = NULL WHERE id = %s
"""

_CHUNKS_OF_DOCUMENT = "(SELECT id FROM library_chunk WHERE document_id = %s)"

# FK 순서. 마지막 문장이 문서 행이다.
_DELETE_ORDER = [
    f"DELETE FROM library_chunkembedding WHERE chunk_id IN {_CHUNKS_OF_DOCUMENT}",
    f"DELETE FROM library_chunkblock WHERE chunk_id IN {_CHUNKS_OF_DOCUMENT}",
    "DELETE FROM library_chunk WHERE document_id = %s",
    "DELETE FROM library_editordraft WHERE document_id = %s",
    "DELETE FROM library_editlease WHERE document_id = %s",
    "DELETE FROM library_indexjob WHERE document_id = %s",
    "DELETE FROM library_documentversion WHERE document_id = %s",
    "DELETE FROM library_document WHERE id = %s",
]


def _soft_deleted_ids(cutoff, skip, limit):
    with connection.cursor() as cursor:
        cursor.execute(_SOFT_DELETED_SQL, {"cutoff": cutoff, "skip": skip, "limit": limit})
        return [row[0] for row in cursor.fetchall()]


def _purge_one(document_id, cutoff, now):
    """문서 하나를 한 트랜잭션에서 지운다. 지웠으면 True, 그 사이 조건이 바뀌었거나 다른 정리가 먼저 지웠으면 False."""
    with transaction.atomic(), connection.cursor() as cursor:
        cursor.execute(_LOCK_DOCUMENT_SQL, [document_id])
        if cursor.fetchone() is None:
            return False
        cursor.execute(_LOCK_JOBS_SQL, [document_id])
        cursor.execute(_ELIGIBLE_SQL, {"id": document_id, "cutoff": cutoff, "now": now})
        if cursor.fetchone() is None:
            return False
        cursor.execute(_CLEAR_POINTERS_SQL, [document_id])
        for statement in _DELETE_ORDER[:-1]:
            cursor.execute(statement, [document_id])
        DocumentDepartment.objects.filter(document_id=document_id).delete()  # ACL 조각의 표 이름은 search/acl.py 밖에 SQL로 쓰지 않는다
        cursor.execute(_DELETE_ORDER[-1], [document_id])
        return True


def purge_soft_deleted_documents(*, now=None):
    """유예가 지난 소프트 삭제 문서를 물리 삭제하고 지운 문서 수를 돌려준다. 한 문서의 오류가 나머지를 막지 않는다."""
    now = now or timezone.now()
    cutoff = now - timedelta(hours=settings.CLEANUP_SOFT_DELETED_DOCUMENT_GRACE_HOURS)
    purged = 0
    seen = []
    while True:
        document_ids = _soft_deleted_ids(cutoff, seen, settings.CLEANUP_BATCH_SIZE)
        if not document_ids:
            return purged
        seen.extend(document_ids)
        for document_id in document_ids:
            try:
                purged += _purge_one(document_id, cutoff, now)
            except IntegrityError:
                logger.exception("document purge skipped: document=%s", document_id)
