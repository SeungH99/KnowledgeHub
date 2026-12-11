"""저장 전 문서 30일(확장 D26), 충돌 사본 30일(확장 D58·D64), 파일 대기 24시간(확장 D31) 정리(시스템 아키텍처 5.7·8.1).

모든 삭제는 자격 조건을 두 번 본다. 후보를 읽는 문장은 오래된 행을 고를 뿐이고, 지우기 전에 잠금 순서(6.1절 4 `Document` -> 5 `EditLease` -> 6 `EditorDraft`)대로
행을 잠근 뒤 새 문장으로 조건을 다시 읽는다(READ COMMITTED의 새 문장은 잠금을 기다린 사이 커밋된 변경을 본다).
- 저장 전 문서: 첫 저장([저장])은 `Document`를 잠그고, 자동 저장은 `Document`를 잠그지 않고 `EditLease`와 `EditorDraft`만 잠근다. 그래서 셋을 모두 잡은 뒤 확인해야
  자동 저장이 끼어들 수 없다. 활동 시각은 문서 행의 `updated_at`과 그 문서의 임시 저장 `updated_at` 중 늦은 쪽이다.
- 충돌 사본: 충돌 사본 전환은 `Document`를 잠그고 사본 행을 같은 id로 바꾸므로(`updated_at` 갱신), `Document`를 잠근 뒤 `kind`와 `updated_at`을 DELETE 문 안에서 다시 확인한다.
- 파일 대기: 파일 도착(`attach_file`)은 `Document`를 잠그고 `READY`로 바꾼다. `Document`를 잠근 뒤 `lifecycle`을 다시 읽는다.
후보는 `(정렬 시각, id)` 키셋으로 읽고(`config.cleanup.keyset`), 항목 하나의 DB 오류는 그 항목만 건너뛰고 세어 둔다(`Tally`).
"""

import logging
from datetime import timedelta

from django.conf import settings
from django.db import connection, transaction
from django.utils import timezone

from config.cleanup import Tally, after_clause, keyset
from library.documents.models import DocumentDepartment

logger = logging.getLogger("kh.cleanup")

_LOCK_DOCUMENT_SQL = "SELECT 1 FROM library_document WHERE id = %s FOR UPDATE"
_LOCK_LEASE_SQL = "SELECT 1 FROM library_editlease WHERE document_id = %s FOR UPDATE"
_LOCK_DRAFTS_SQL = "SELECT 1 FROM library_editordraft WHERE document_id = %s ORDER BY id FOR UPDATE"

# 저장 전 문서의 자격: 아직 저장 전이고, 문서 행과 임시 저장이 모두 기준보다 오래됐고, 살아 있는 임대가 없고, 버전이 없다.
_UNSAVED_ELIGIBLE = """
d.id = %(id)s AND d.lifecycle = 'DRAFT' AND d.deleted_at IS NULL AND d.updated_at < %(cutoff)s
AND NOT EXISTS (SELECT 1 FROM library_editordraft e WHERE e.document_id = d.id AND e.updated_at >= %(cutoff)s)
AND NOT EXISTS (SELECT 1 FROM library_editlease l WHERE l.document_id = d.id AND l.expires_at > %(now)s)
AND NOT EXISTS (SELECT 1 FROM library_documentversion v WHERE v.document_id = d.id)
"""

_STALE_UNSAVED_SQL = """
SELECT d.id, d.updated_at
  FROM library_document d
 WHERE d.lifecycle = 'DRAFT' AND d.deleted_at IS NULL AND d.updated_at < %(cutoff)s
   {after}
 ORDER BY d.updated_at, d.id
 LIMIT %(limit)s
"""

_OLD_CONFLICT_COPIES_SQL = """
SELECT e.id, e.document_id, e.updated_at
  FROM library_editordraft e
 WHERE e.kind = 'CONFLICT_COPY' AND e.updated_at < %(cutoff)s
   {after}
 ORDER BY e.updated_at, e.id
 LIMIT %(limit)s
"""

_DELETE_CONFLICT_COPY_SQL = """
DELETE FROM library_editordraft e
 WHERE e.id = %(id)s AND e.kind = 'CONFLICT_COPY' AND e.updated_at < %(cutoff)s
"""

_UNFILLED_WAITING_SQL = """
SELECT d.id, d.created_at
  FROM library_document d
 WHERE d.lifecycle = 'UPLOAD_PENDING' AND d.created_at < %(cutoff)s
   {after}
 ORDER BY d.created_at, d.id
 LIMIT %(limit)s
"""

_WAITING_ELIGIBLE_SQL = "SELECT org_id FROM library_document WHERE id = %(id)s AND lifecycle = 'UPLOAD_PENDING' AND created_at < %(cutoff)s"


def _page(sql, timestamp_column, id_column, cutoff, after, limit):
    clause, extra = after_clause(after, timestamp_column, id_column)
    with connection.cursor() as cursor:
        cursor.execute(sql.format(after=clause), {"cutoff": cutoff, "limit": limit, **extra})
        return cursor.fetchall()


def _stale_unsaved_rows(cutoff, after, limit):
    return _page(_STALE_UNSAVED_SQL, "d.updated_at", "d.id", cutoff, after, limit)


def _old_conflict_copy_rows(cutoff, after, limit):
    return _page(_OLD_CONFLICT_COPIES_SQL, "e.updated_at", "e.id", cutoff, after, limit)


def _unfilled_waiting_rows(cutoff, after, limit):
    return _page(_UNFILLED_WAITING_SQL, "d.created_at", "d.id", cutoff, after, limit)


def _purge_unsaved(document_id, cutoff, now):
    """저장 전 문서 하나를 한 트랜잭션에서 지운다. 지웠으면 True."""
    params = {"id": document_id, "cutoff": cutoff, "now": now}
    with transaction.atomic(), connection.cursor() as cursor:
        cursor.execute(_LOCK_DOCUMENT_SQL, [document_id])
        if cursor.fetchone() is None:
            return False
        cursor.execute(_LOCK_LEASE_SQL, [document_id])
        cursor.execute(_LOCK_DRAFTS_SQL, [document_id])
        cursor.execute(f"SELECT 1 FROM library_document d WHERE {_UNSAVED_ELIGIBLE}", params)
        if cursor.fetchone() is None:
            return False  # 그 사이 저장됐거나 자동 저장·임대가 있었다
        DocumentDepartment.objects.filter(document_id=document_id).delete()  # ACL 조각의 표 이름은 search/acl.py 밖에 SQL로 쓰지 않는다
        # 임대와 임시 저장은 문서 삭제의 ON DELETE CASCADE가 지운다.
        cursor.execute("DELETE FROM library_document WHERE id = %s", [document_id])
        return cursor.rowcount == 1


def _purge_copy(draft_id, document_id, cutoff):
    """충돌 사본 하나를 지운다. 지웠으면 True."""
    with transaction.atomic(), connection.cursor() as cursor:
        cursor.execute(_LOCK_DOCUMENT_SQL, [document_id])  # 충돌 사본 전환과 같은 순서(Document 먼저)
        if cursor.fetchone() is None:
            return False
        cursor.execute(_DELETE_CONFLICT_COPY_SQL, {"id": draft_id, "cutoff": cutoff})
        return cursor.rowcount == 1


def _purge_waiting(document_id, cutoff):
    """파일 대기 문서 하나를 지운다. 지웠으면 True."""
    with transaction.atomic(), connection.cursor() as cursor:
        cursor.execute(_LOCK_DOCUMENT_SQL, [document_id])
        if cursor.fetchone() is None:
            return False
        cursor.execute(_WAITING_ELIGIBLE_SQL, {"id": document_id, "cutoff": cutoff})
        row = cursor.fetchone()
        if row is None:
            return False  # 그 사이 파일이 도착해 READY가 됐다
        DocumentDepartment.objects.filter(document_id=document_id).delete()
        cursor.execute(
            "DELETE FROM idempotency_idempotencyrecord WHERE org_id = %s AND target_key = %s", [row[0], str(document_id)]
        )
        cursor.execute("DELETE FROM library_document WHERE id = %s", [document_id])
        return cursor.rowcount == 1


def purge_stale_unsaved_documents(*, now=None):
    """30일 동안 저장·자동 저장이 없는 저장 전(DRAFT) 문서를 지우고 지운 문서 수를 돌려준다. 임시 저장·임대·열람 부서도 함께 지운다."""
    now = now or timezone.now()
    cutoff = now - timedelta(days=settings.CLEANUP_DRAFT_DOCUMENT_DAYS)
    tally = Tally(logger)
    for document_id, _ in keyset(lambda after, limit: _stale_unsaved_rows(cutoff, after, limit)):
        with tally.item(f"unsaved document {document_id}"):
            tally.deleted += _purge_unsaved(document_id, cutoff, now)
    return tally.count()


def purge_old_conflict_copies(*, now=None):
    """만든 지 30일이 지난 충돌 사본을 지우고 지운 수를 돌려준다."""
    cutoff = (now or timezone.now()) - timedelta(days=settings.CLEANUP_CONFLICT_COPY_DAYS)
    tally = Tally(logger)
    for draft_id, document_id, _ in keyset(lambda after, limit: _old_conflict_copy_rows(cutoff, after, limit)):
        with tally.item(f"conflict copy {draft_id}"):
            tally.deleted += _purge_copy(draft_id, document_id, cutoff)
    return tally.count()


def purge_unfilled_waiting_documents(*, now=None):
    """24시간 안에 파일이 안 온 파일 대기(UPLOAD_PENDING) 문서를 지우고 지운 수를 돌려준다. 그 문서를 대상으로 가진 멱등 기록도 지운다(묶음 취소와 같다)."""
    cutoff = (now or timezone.now()) - timedelta(hours=settings.CLEANUP_UPLOAD_PENDING_HOURS)
    tally = Tally(logger)
    for document_id, _ in keyset(lambda after, limit: _unfilled_waiting_rows(cutoff, after, limit)):
        with tally.item(f"waiting document {document_id}"):
            tally.deleted += _purge_waiting(document_id, cutoff)
    return tally.count()
