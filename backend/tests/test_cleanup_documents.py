"""매일 정리의 문서 탐색기 몫 ②(시스템 아키텍처 5.6·8.1, ERD 3.1·4절, 확장 D26): 소프트 삭제 문서의 물리 정리.

문서를 지우면 청크·임베딩·버전·작업을 FK 순서대로 먼저 지우고(`Document`의 활성·목표 포인터는 먼저 비운다) 마지막에 문서 행을 지운다.
삭제 유예(24시간)는 문서가 정한 값이 아니라 이 이슈가 정한 잠정 값이다. 색인 워커가 임대를 쥔 문서는 건너뛴다.
"""

import threading
import time
from datetime import timedelta

import pytest
from django.db import IntegrityError, connections, transaction
from django.utils import timezone

from library.cleanup import documents
from library.documents.models import (
    Chunk,
    ChunkBlock,
    ChunkEmbedding,
    Document,
    DocumentDepartment,
    DocumentVersion,
    IndexJob,
)
from library.editing.models import EditorDraft
from tests.answers_helpers import make_query_record
from tests.conversation_helpers import make_conversation, make_member, make_turn
from tests.document_helpers import make_job, make_member_user, make_version
from tests.factories import make_department, make_org
from tests.search_helpers import make_indexed_document

pytestmark = pytest.mark.django_db

WAIT = 0.8


@pytest.fixture
def org():
    return make_org("정리 조직")


@pytest.fixture
def user(org):
    return make_member_user(org)


def ago(**kwargs):
    return timezone.now() - timedelta(**kwargs)


def deleted_document(org, user, hours=30, *, texts=("첫째 본문", "둘째 본문"), **extra):
    """활성 색인(청크·블록·임베딩)과 옛 버전, 실패한 재시도 작업을 가진 문서를 `hours`시간 전에 소프트 삭제한 상태로 만든다."""
    document, version, job, chunks = make_indexed_document(org, user=user, texts=list(texts), **extra)
    old_version = make_version(document, version_no=2, status="SUPERSEDED", activated_at=ago(days=3))
    make_job(old_version, kind="RETRY", status="FAILED", retry_of_job=job)
    # 서비스의 소프트 삭제(delete_document)는 목표만 비우고 활성 포인터는 둔다.
    Document.objects.filter(pk=document.pk).update(deleted_at=ago(hours=hours), target_index_job_id=None)
    document.refresh_from_db()
    return document, chunks


def rows_of(document):
    return {
        "document": Document.objects.filter(pk=document.pk).count(),
        "versions": DocumentVersion.objects.filter(document_id=document.pk).count(),
        "jobs": IndexJob.objects.filter(document_id=document.pk).count(),
        "chunks": Chunk.objects.filter(document_id=document.pk).count(),
        "blocks": ChunkBlock.objects.filter(chunk__document_id=document.pk).count(),
        "embeddings": ChunkEmbedding.objects.filter(chunk__document_id=document.pk).count(),
        "departments": DocumentDepartment.objects.filter(document_id=document.pk).count(),
    }


def test_a_document_deleted_25_hours_ago_is_purged_with_every_row_and_one_deleted_23_hours_ago_stays(org, user):
    department = make_department(org)
    old, _ = deleted_document(org, user, 25, visibility="DEPARTMENTS", departments=(department,))
    recent, _ = deleted_document(org, user, 23)
    before = rows_of(recent)
    assert before == {"document": 1, "versions": 2, "jobs": 2, "chunks": 2, "blocks": 2, "embeddings": 2, "departments": 0}

    purged = documents.purge_soft_deleted_documents()

    assert purged == 1
    assert rows_of(old) == dict.fromkeys(before, 0)
    assert rows_of(recent) == before


def test_a_live_document_is_never_purged_however_old(org, user):
    document, _ = deleted_document(org, user, 90)
    Document.objects.filter(pk=document.pk).update(deleted_at=None)

    assert documents.purge_soft_deleted_documents() == 0
    assert rows_of(document)["document"] == 1


def test_purging_a_document_leaves_other_documents_and_the_records_that_cite_it(org, user):
    gone, chunks = deleted_document(org, user, 30)
    other, other_version, other_job, other_chunks = make_indexed_document(org, user=user, texts=["다른 문서 본문"])
    member, _ = make_member(org)
    record = make_query_record(org, member, used_chunk_ids=[chunks[0].id])
    turn = make_turn(
        make_conversation(org, member), cited_chunk_ids=[chunks[0].id], used_chunk_ids=[chunks[0].id], query_record_id=record.id
    )

    documents.purge_soft_deleted_documents()

    assert rows_of(other)["chunks"] == 1 and rows_of(other)["embeddings"] == 1
    record.refresh_from_db()
    assert record.used_chunk_ids == [chunks[0].id]  # 기록은 청크를 FK로 묶지 않는 배열이라 남는다
    turn.refresh_from_db()
    assert turn.cited_chunk_ids == [chunks[0].id]


def test_leftover_editing_rows_of_a_deleted_document_go_with_it(org, user):
    document, _ = deleted_document(org, user, 30)
    EditorDraft.objects.create(org=org, document=document, user=user, content="남은 임시 저장", schema_version=1)

    assert documents.purge_soft_deleted_documents() == 1
    assert EditorDraft.objects.filter(document_id=document.pk).count() == 0


def test_a_document_with_a_running_indexing_job_that_holds_a_lease_is_skipped_until_the_lease_ends(org, user):
    document, _ = deleted_document(org, user, 30)
    version = DocumentVersion.objects.filter(document=document).order_by("version_no").first()
    running = make_job(version, status="RUNNING", lease_expires_at=timezone.now() + timedelta(seconds=60))

    assert documents.purge_soft_deleted_documents() == 0
    assert rows_of(document)["document"] == 1

    IndexJob.objects.filter(pk=running.pk).update(lease_expires_at=ago(seconds=1))  # 워커가 죽어 임대가 끝났다
    assert documents.purge_soft_deleted_documents() == 1


def test_a_document_that_is_live_when_the_delete_statement_runs_is_not_deleted(org, user, monkeypatch):
    document, _ = deleted_document(org, user, 30)
    Document.objects.filter(pk=document.pk).update(deleted_at=None)
    selections = iter([[(document.id, timezone.now())], []])
    monkeypatch.setattr(documents, "_soft_deleted_rows", lambda *args, **kwargs: next(selections))

    assert documents.purge_soft_deleted_documents() == 0
    assert rows_of(document)["chunks"] == 2


def test_documents_are_purged_in_batches_and_a_second_run_changes_nothing(org, user, settings):
    settings.CLEANUP_BATCH_SIZE = 2
    for _ in range(5):
        deleted_document(org, user, 30, texts=("본문",))

    assert documents.purge_soft_deleted_documents() == 5
    assert documents.purge_soft_deleted_documents() == 0
    assert Document.objects.count() == 0


def test_one_document_that_cannot_be_purged_does_not_stop_the_others(org, user, monkeypatch):
    first, _ = deleted_document(org, user, 40)
    second, _ = deleted_document(org, user, 30)
    real = documents._purge_one

    def flaky(document_id, cutoff, now):
        if document_id == first.id:
            raise IntegrityError("가상의 예기치 않은 참조")
        return real(document_id, cutoff, now)

    monkeypatch.setattr(documents, "_purge_one", flaky)

    result = documents.purge_soft_deleted_documents()

    assert (result, result.failed) == (1, 1)  # 건너뛴 문서는 조용히 사라지지 않고 결과에 센다
    assert rows_of(first)["document"] == 1
    assert rows_of(second)["document"] == 0


# --- 실제 연결 여러 개 ---


def _run_in_thread(call, results):
    def runner():
        try:
            results.append(("ok", call()))
        except BaseException as exc:
            results.append(("crash", exc))
        finally:
            connections.close_all()

    thread = threading.Thread(target=runner)
    thread.start()
    return thread


@pytest.mark.django_db(transaction=True)
def test_a_worker_claim_that_is_still_open_when_the_purge_runs_keeps_the_document():
    org = make_org("워커 경합")
    user = make_member_user(org)
    document, _ = deleted_document(org, user, 30)
    queued_version = make_version(document, version_no=3, status="VALIDATED")
    queued = make_job(queued_version, status="QUEUED")
    results = []

    with transaction.atomic():
        # 색인 워커의 가져오기 트랜잭션이 작업 행을 잡고 RUNNING으로 바꿨다(아직 커밋 전).
        IndexJob.objects.select_for_update().get(pk=queued.pk)
        IndexJob.objects.filter(pk=queued.pk).update(
            status="RUNNING", lease_token=queued.id, lease_expires_at=timezone.now() + timedelta(seconds=120), started_at=timezone.now()
        )
        thread = _run_in_thread(documents.purge_soft_deleted_documents, results)
        time.sleep(WAIT)
        assert thread.is_alive(), "정리가 작업 행을 기다리지 않았다"
    thread.join(timeout=30)

    assert results == [("ok", 0)]
    assert rows_of(document)["document"] == 1


@pytest.mark.django_db(transaction=True)
def test_two_purges_at_the_same_time_delete_each_document_once_without_errors():
    org = make_org("동시 정리")
    user = make_member_user(org)
    for _ in range(6):
        deleted_document(org, user, 30, texts=("본문",))
    results = []

    threads = [_run_in_thread(documents.purge_soft_deleted_documents, results) for _ in range(2)]
    for thread in threads:
        thread.join(timeout=60)

    assert sorted(kind for kind, _ in results) == ["ok", "ok"], results
    assert sum(count for _, count in results) == 6
    assert Document.objects.count() == 0
    assert Chunk.objects.count() == 0


def test_a_lock_timeout_or_deadlock_on_one_document_is_also_contained(org, user, monkeypatch):
    from django.db import OperationalError

    first, _ = deleted_document(org, user, 40)
    second, _ = deleted_document(org, user, 30)
    real = documents._purge_one

    def flaky(document_id, cutoff, now):
        if document_id == first.id:
            raise OperationalError("가상의 교착")
        return real(document_id, cutoff, now)

    monkeypatch.setattr(documents, "_purge_one", flaky)

    result = documents.purge_soft_deleted_documents()

    assert (result, result.failed) == (1, 1)
    assert rows_of(second)["document"] == 0
