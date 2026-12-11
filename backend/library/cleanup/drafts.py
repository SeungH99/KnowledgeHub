"""저장 전 문서 30일(확장 D26), 충돌 사본 30일(확장 D58·D64), 파일 대기 24시간(확장 D31) 정리(시스템 아키텍처 5.7·8.1).

모든 삭제는 자격 조건을 두 번 본다. 후보를 읽는 문장은 오래된 행을 고를 뿐이고, 지우기 전에 잠금 순서(6.1절 4 `Document` -> 5 `EditLease` -> 6 `EditorDraft`)대로
행을 잠근 뒤 새 문장으로 조건을 다시 읽는다(READ COMMITTED의 새 문장은 잠금을 기다린 사이 커밋된 변경을 본다).
- 저장 전 문서: 첫 저장([저장])은 `Document`를 잠그고, 자동 저장은 `Document`를 잠그지 않고 `EditLease`와 `EditorDraft`만 잠근다. 그래서 셋을 모두 잡은 뒤 확인해야
  자동 저장이 끼어들 수 없다. 활동 시각은 문서 행의 `updated_at`과 그 문서의 임시 저장 `updated_at` 중 늦은 쪽이다.
- 충돌 사본: 충돌 사본 전환은 `Document`를 잠그고 사본 행을 같은 id로 바꾸므로(`updated_at` 갱신), `Document`를 잠근 뒤 `kind`와 `updated_at`을 DELETE 문 안에서 다시 확인한다.
- 파일 대기: 파일 도착(`attach_file`)은 `Document`를 잠그고 `READY`로 바꾼다. `Document`를 잠근 뒤 `lifecycle`을 다시 읽는다.
"""

from datetime import timedelta

from django.conf import settings
from django.db import connection, transaction
from django.utils import timezone

from library.documents.models import DocumentDepartment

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
SELECT d.id
  FROM library_document d
 WHERE d.lifecycle = 'DRAFT' AND d.deleted_at IS NULL AND d.updated_at < %(cutoff)s
   AND d.id <> ALL(%(skip)s::uuid[])
 ORDER BY d.updated_at, d.id
 LIMIT %(limit)s
"""

_OLD_CONFLICT_COPIES_SQL = """
SELECT e.id, e.document_id
  FROM library_editordraft e
 WHERE e.kind = 'CONFLICT_COPY' AND e.updated_at < %(cutoff)s
   AND e.id <> ALL(%(skip)s::uuid[])
 ORDER BY e.updated_at, e.id
 LIMIT %(limit)s
"""

_DELETE_CONFLICT_COPY_SQL = """
DELETE FROM library_editordraft e
 WHERE e.id = %(id)s AND e.kind = 'CONFLICT_COPY' AND e.updated_at < %(cutoff)s
"""

_UNFILLED_WAITING_SQL = """
SELECT d.id
  FROM library_document d
 WHERE d.lifecycle = 'UPLOAD_PENDING' AND d.created_at < %(cutoff)s
   AND d.id <> ALL(%(skip)s::uuid[])
 ORDER BY d.created_at, d.id
 LIMIT %(limit)s
"""

_WAITING_ELIGIBLE_SQL = "SELECT org_id FROM library_document WHERE id = %(id)s AND lifecycle = 'UPLOAD_PENDING' AND created_at < %(cutoff)s"


def _rows(sql, params):
    with connection.cursor() as cursor:
        cursor.execute(sql, params)
        return cursor.fetchall()


def _stale_unsaved_ids(cutoff, skip, limit):
    return [row[0] for row in _rows(_STALE_UNSAVED_SQL, {"cutoff": cutoff, "skip": skip, "limit": limit})]


def _old_conflict_copy_keys(cutoff, skip, limit):
    return [(row[0], row[1]) for row in _rows(_OLD_CONFLICT_COPIES_SQL, {"cutoff": cutoff, "skip": skip, "limit": limit})]


def _unfilled_waiting_ids(cutoff, skip, limit):
    return [row[0] for row in _rows(_UNFILLED_WAITING_SQL, {"cutoff": cutoff, "skip": skip, "limit": limit})]


def _paged(select, cutoff):
    """후보를 `CLEANUP_BATCH_SIZE`개씩 읽어 하나씩 내보낸다. 이미 본 후보는 다시 고르지 않아 지우지 못한 행에서 맴돌지 않는다."""
    seen = []
    while True:
        batch = select(cutoff, seen, settings.CLEANUP_BATCH_SIZE)
        if not batch:
            return
        seen.extend(item[0] if isinstance(item, tuple) else item for item in batch)
        yield from batch


def purge_stale_unsaved_documents(*, now=None):
    """30일 동안 저장·자동 저장이 없는 저장 전(DRAFT) 문서를 지우고 지운 문서 수를 돌려준다. 임시 저장·임대·열람 부서도 함께 지운다."""
    now = now or timezone.now()
    cutoff = now - timedelta(days=settings.CLEANUP_DRAFT_DOCUMENT_DAYS)
    deleted = 0
    for document_id in _paged(_stale_unsaved_ids, cutoff):
        params = {"id": document_id, "cutoff": cutoff, "now": now}
        with transaction.atomic(), connection.cursor() as cursor:
            cursor.execute(_LOCK_DOCUMENT_SQL, [document_id])
            if cursor.fetchone() is None:
                continue
            cursor.execute(_LOCK_LEASE_SQL, [document_id])
            cursor.execute(_LOCK_DRAFTS_SQL, [document_id])
            cursor.execute(f"SELECT 1 FROM library_document d WHERE {_UNSAVED_ELIGIBLE}", params)
            if cursor.fetchone() is None:
                continue  # 그 사이 저장됐거나 자동 저장·임대가 있었다
            DocumentDepartment.objects.filter(document_id=document_id).delete()  # ACL 조각의 표 이름은 search/acl.py 밖에 SQL로 쓰지 않는다
            # 임대와 임시 저장은 문서 삭제의 ON DELETE CASCADE가 지운다.
            cursor.execute("DELETE FROM library_document WHERE id = %s", [document_id])
            deleted += cursor.rowcount
    return deleted


def purge_old_conflict_copies(*, now=None):
    """만든 지 30일이 지난 충돌 사본을 지우고 지운 수를 돌려준다."""
    cutoff = (now or timezone.now()) - timedelta(days=settings.CLEANUP_CONFLICT_COPY_DAYS)
    deleted = 0
    for draft_id, document_id in _paged(_old_conflict_copy_keys, cutoff):
        with transaction.atomic(), connection.cursor() as cursor:
            cursor.execute(_LOCK_DOCUMENT_SQL, [document_id])  # 충돌 사본 전환과 같은 순서(Document 먼저)
            if cursor.fetchone() is None:
                continue
            cursor.execute(_DELETE_CONFLICT_COPY_SQL, {"id": draft_id, "cutoff": cutoff})
            deleted += cursor.rowcount
    return deleted


def purge_unfilled_waiting_documents(*, now=None):
    """24시간 안에 파일이 안 온 파일 대기(UPLOAD_PENDING) 문서를 지우고 지운 수를 돌려준다. 그 문서를 대상으로 가진 멱등 기록도 지운다(묶음 취소와 같다)."""
    cutoff = (now or timezone.now()) - timedelta(hours=settings.CLEANUP_UPLOAD_PENDING_HOURS)
    deleted = 0
    for document_id in _paged(_unfilled_waiting_ids, cutoff):
        params = {"id": document_id, "cutoff": cutoff}
        with transaction.atomic(), connection.cursor() as cursor:
            cursor.execute(_LOCK_DOCUMENT_SQL, [document_id])
            if cursor.fetchone() is None:
                continue
            cursor.execute(_WAITING_ELIGIBLE_SQL, params)
            row = cursor.fetchone()
            if row is None:
                continue  # 그 사이 파일이 도착해 READY가 됐다
            org_id = row[0]
            DocumentDepartment.objects.filter(document_id=document_id).delete()
            cursor.execute(
                "DELETE FROM idempotency_idempotencyrecord WHERE org_id = %s AND target_key = %s", [org_id, str(document_id)]
            )
            cursor.execute("DELETE FROM library_document WHERE id = %s", [document_id])
            deleted += cursor.rowcount
    return deleted
