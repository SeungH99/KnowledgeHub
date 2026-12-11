"""매일 정리의 문서 탐색기 몫 ①(시스템 아키텍처 8.1 (5), 5.7, 확장 D26·D31·D58·D64): 저장 전 문서 30일, 충돌 사본 30일, 파일 대기 24시간.

경계는 과거로 돌린 행으로 확인한다(29일 대 31일, 23시간 대 25시간). 선택 뒤에 저장·자동 저장·덮어쓰기·파일 도착이 끼어든 경우는 선택 함수를 바꿔 끼워 재확인을
확인하고, 열린 트랜잭션과 겹치는 경우는 실제 연결 둘로 확인한다.
"""

import threading
import time
import uuid
from datetime import timedelta

import pytest
from django.db import connections, transaction
from django.utils import timezone

from idempotency.models import IdempotencyRecord
from library.cleanup import drafts
from library.documents.models import Document, DocumentDepartment, Lifecycle
from library.editing.models import DraftKind, EditLease, EditorDraft
from tests.document_helpers import make_document, make_member_user, make_version
from tests.editing_helpers import make_new_document
from tests.factories import make_department, make_org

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


def unsaved_document(org, user, days, *, department=None):
    """저장 전(DRAFT) 문서. 문서 행의 마지막 변경이 `days`일 전이다."""
    document = make_new_document(org, user, departments=(department,) if department else ())
    Document.objects.filter(pk=document.pk).update(updated_at=ago(days=days))
    return document


def make_draft(org, user, document, days, *, kind=DraftKind.DRAFT):
    draft = EditorDraft.objects.create(org=org, document=document, user=user, content="가상 내용", kind=kind, schema_version=1)
    EditorDraft.objects.filter(pk=draft.pk).update(updated_at=ago(days=days))
    return draft


def make_lease(org, user, document, *, alive):
    expires_at = timezone.now() + timedelta(minutes=5) if alive else ago(days=40)
    return EditLease.objects.create(document=document, org=org, user=user, token=uuid.uuid4(), expires_at=expires_at)


def exists(document):
    return Document.objects.filter(pk=document.pk).exists()


# --- 저장 전 문서 30일(확장 D26) ---


def test_an_unsaved_document_idle_for_31_days_is_deleted_with_its_editing_rows_and_one_idle_for_29_days_stays(org, user):
    department = make_department(org)
    old = unsaved_document(org, user, 31, department=department)
    make_draft(org, user, old, 31)
    make_lease(org, user, old, alive=False)
    recent = unsaved_document(org, user, 29)

    deleted = drafts.purge_stale_unsaved_documents()

    assert deleted == 1
    assert not exists(old)
    assert EditorDraft.objects.filter(document_id=old.pk).count() == 0
    assert EditLease.objects.filter(document_id=old.pk).count() == 0
    assert DocumentDepartment.objects.filter(document_id=old.pk).count() == 0
    assert exists(recent)


def test_an_autosave_within_30_days_keeps_an_unsaved_document_whose_own_row_is_old(org, user):
    document = unsaved_document(org, user, 90)
    make_draft(org, user, document, 29)  # 자동 저장은 임시 저장 행만 고친다. 문서 행의 변경 시각은 그대로다

    assert drafts.purge_stale_unsaved_documents() == 0
    assert exists(document)


def test_an_unsaved_document_with_a_live_edit_lease_stays(org, user):
    document = unsaved_document(org, user, 90)
    make_lease(org, user, document, alive=True)

    assert drafts.purge_stale_unsaved_documents() == 0
    assert exists(document)


def test_saved_and_waiting_documents_are_not_touched_by_the_unsaved_purge(org, user):
    ready = make_document(org, user=user, lifecycle=Lifecycle.READY)
    make_version(ready)
    waiting = make_document(org, user=user, lifecycle=Lifecycle.UPLOAD_PENDING)
    Document.objects.filter(pk__in=[ready.pk, waiting.pk]).update(updated_at=ago(days=90))

    assert drafts.purge_stale_unsaved_documents() == 0
    assert exists(ready) and exists(waiting)


def test_a_document_saved_after_it_was_selected_stays(org, user, monkeypatch):
    document = unsaved_document(org, user, 31)
    selections = iter([[(document.id, timezone.now())], []])
    monkeypatch.setattr(drafts, "_stale_unsaved_rows", lambda *args, **kwargs: next(selections))
    make_version(document)
    Document.objects.filter(pk=document.pk).update(lifecycle=Lifecycle.READY, updated_at=timezone.now())  # 선택 뒤 첫 저장이 커밋됐다

    assert drafts.purge_stale_unsaved_documents() == 0
    assert exists(document)


def test_a_document_autosaved_after_it_was_selected_stays(org, user, monkeypatch):
    document = unsaved_document(org, user, 31)
    draft = make_draft(org, user, document, 31)
    selections = iter([[(document.id, timezone.now())], []])
    monkeypatch.setattr(drafts, "_stale_unsaved_rows", lambda *args, **kwargs: next(selections))
    EditorDraft.objects.filter(pk=draft.pk).update(updated_at=timezone.now())  # 선택 뒤 자동 저장이 커밋됐다

    assert drafts.purge_stale_unsaved_documents() == 0
    assert exists(document)
    assert EditorDraft.objects.filter(pk=draft.pk).exists()


def test_unsaved_documents_are_purged_in_batches_and_a_second_run_changes_nothing(org, user, settings):
    settings.CLEANUP_BATCH_SIZE = 2
    for _ in range(5):
        unsaved_document(org, user, 40)

    assert drafts.purge_stale_unsaved_documents() == 5
    assert drafts.purge_stale_unsaved_documents() == 0


# --- 충돌 사본 30일(확장 D58, D64) ---


def test_a_conflict_copy_made_31_days_ago_is_deleted_and_one_made_29_days_ago_stays(org, user):
    document, _ = make_ready(org, user)
    other = make_member_user(org)
    old = make_draft(org, user, document, 31, kind=DraftKind.CONFLICT_COPY)
    recent = make_draft(org, other, document, 29, kind=DraftKind.CONFLICT_COPY)

    deleted = drafts.purge_old_conflict_copies()

    assert deleted == 1
    assert not EditorDraft.objects.filter(pk=old.pk).exists()
    assert EditorDraft.objects.filter(pk=recent.pk).exists()


def test_an_old_plain_draft_of_a_saved_document_is_not_a_conflict_copy(org, user):
    document, _ = make_ready(org, user)
    plain = make_draft(org, user, document, 90)

    assert drafts.purge_old_conflict_copies() == 0
    assert EditorDraft.objects.filter(pk=plain.pk).exists()


def test_a_conflict_copy_that_was_replaced_after_it_was_selected_stays(org, user, monkeypatch):
    document, _ = make_ready(org, user)
    copy = make_draft(org, user, document, 31, kind=DraftKind.CONFLICT_COPY)
    selections = iter([[(copy.id, document.id, timezone.now())], []])
    monkeypatch.setattr(drafts, "_old_conflict_copy_rows", lambda *args, **kwargs: next(selections))
    EditorDraft.objects.filter(pk=copy.pk).update(updated_at=timezone.now())  # 선택 뒤 두 번째 충돌이 같은 행을 새 사본으로 바꿨다

    assert drafts.purge_old_conflict_copies() == 0
    assert EditorDraft.objects.filter(pk=copy.pk).exists()


def test_a_conflict_copy_that_became_a_plain_draft_after_it_was_selected_stays(org, user, monkeypatch):
    document, _ = make_ready(org, user)
    copy = make_draft(org, user, document, 31, kind=DraftKind.CONFLICT_COPY)
    selections = iter([[(copy.id, document.id, timezone.now())], []])
    monkeypatch.setattr(drafts, "_old_conflict_copy_rows", lambda *args, **kwargs: next(selections))
    EditorDraft.objects.filter(pk=copy.pk).update(kind=DraftKind.DRAFT)

    assert drafts.purge_old_conflict_copies() == 0
    assert EditorDraft.objects.filter(pk=copy.pk).exists()


def make_ready(org, user):
    document = make_document(org, user=user, lifecycle=Lifecycle.READY)
    return document, make_version(document)


# --- 파일 대기 24시간(확장 D31) ---


def waiting_document(org, user, hours):
    document = make_document(org, user=user, lifecycle=Lifecycle.UPLOAD_PENDING)
    Document.objects.filter(pk=document.pk).update(created_at=ago(hours=hours))
    return document


def test_a_waiting_document_older_than_25_hours_is_deleted_with_its_rows_and_one_of_23_hours_stays(org, user):
    department = make_department(org)
    old = make_document(org, user=user, lifecycle=Lifecycle.UPLOAD_PENDING, visibility="DEPARTMENTS", departments=(department,))
    Document.objects.filter(pk=old.pk).update(created_at=ago(hours=25))
    recent = waiting_document(org, user, 23)
    for document in (old, recent):
        IdempotencyRecord.objects.create(
            org=org, user=user, operation="documents.file", target_key=str(document.id), key=uuid.uuid4(),
            request_hash="0" * 64, response_status=202, response_body={"ok": True},
        )

    deleted = drafts.purge_unfilled_waiting_documents()

    assert deleted == 1
    assert not exists(old)
    assert DocumentDepartment.objects.filter(document_id=old.pk).count() == 0
    assert list(IdempotencyRecord.objects.values_list("target_key", flat=True)) == [str(recent.id)]
    assert exists(recent)


def test_a_filled_document_is_not_a_waiting_document_however_old(org, user):
    document, _ = make_ready(org, user)
    Document.objects.filter(pk=document.pk).update(created_at=ago(days=90))

    assert drafts.purge_unfilled_waiting_documents() == 0
    assert exists(document)


def test_a_waiting_document_that_got_its_file_after_it_was_selected_stays(org, user, monkeypatch):
    document = waiting_document(org, user, 25)
    selections = iter([[(document.id, timezone.now())], []])
    monkeypatch.setattr(drafts, "_unfilled_waiting_rows", lambda *args, **kwargs: next(selections))
    make_version(document)
    Document.objects.filter(pk=document.pk).update(lifecycle=Lifecycle.READY)  # 선택 뒤 파일이 도착해 READY가 됐다

    assert drafts.purge_unfilled_waiting_documents() == 0
    assert exists(document)


def test_waiting_documents_are_purged_in_batches_and_a_second_run_changes_nothing(org, user, settings):
    settings.CLEANUP_BATCH_SIZE = 2
    for _ in range(5):
        waiting_document(org, user, 30)

    assert drafts.purge_unfilled_waiting_documents() == 5
    assert drafts.purge_unfilled_waiting_documents() == 0


# --- 열린 트랜잭션과 겹침(실제 연결 둘) ---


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
def test_a_first_save_that_is_still_open_when_the_unsaved_purge_runs_keeps_the_document():
    org = make_org("첫 저장 경합")
    user = make_member_user(org)
    document = unsaved_document(org, user, 31)
    results = []

    with transaction.atomic():
        Document.objects.select_for_update().get(pk=document.pk)  # [저장]이 Document를 잠갔다
        make_version(document)
        Document.objects.filter(pk=document.pk).update(lifecycle=Lifecycle.READY)
        thread = _run_in_thread(drafts.purge_stale_unsaved_documents, results)
        time.sleep(WAIT)
        assert thread.is_alive(), "정리가 문서 행을 기다리지 않았다"
    thread.join(timeout=30)

    assert results == [("ok", 0)]
    assert exists(document)


@pytest.mark.django_db(transaction=True)
def test_an_autosave_that_is_still_open_when_the_unsaved_purge_runs_keeps_the_document():
    org = make_org("자동 저장 경합")
    user = make_member_user(org)
    document = unsaved_document(org, user, 31)
    draft = make_draft(org, user, document, 31)
    results = []

    with transaction.atomic():
        EditorDraft.objects.select_for_update().get(pk=draft.pk)  # 자동 저장이 임시 저장 행을 잠갔다(Document는 잠그지 않는다)
        EditorDraft.objects.filter(pk=draft.pk).update(updated_at=timezone.now())
        thread = _run_in_thread(drafts.purge_stale_unsaved_documents, results)
        time.sleep(WAIT)
        assert thread.is_alive(), "정리가 임시 저장 행을 기다리지 않았다"
    thread.join(timeout=30)

    assert results == [("ok", 0)]
    assert exists(document)
    assert EditorDraft.objects.filter(pk=draft.pk).exists()


@pytest.mark.django_db(transaction=True)
def test_a_conflict_replacement_that_is_still_open_when_the_purge_runs_keeps_the_copy():
    org = make_org("충돌 사본 경합")
    user = make_member_user(org)
    document, _ = make_ready(org, user)
    copy = make_draft(org, user, document, 31, kind=DraftKind.CONFLICT_COPY)
    results = []

    with transaction.atomic():
        Document.objects.select_for_update().get(pk=document.pk)  # 충돌 사본 전환이 Document를 잠갔다(사본 행은 아직 안 건드렸다)
        thread = _run_in_thread(drafts.purge_old_conflict_copies, results)
        time.sleep(WAIT)
        assert thread.is_alive(), "정리가 문서 행을 기다리지 않았다"
        EditorDraft.objects.filter(pk=copy.pk).update(updated_at=timezone.now())
    thread.join(timeout=30)

    assert results == [("ok", 0)]
    assert EditorDraft.objects.filter(pk=copy.pk).exists()


@pytest.mark.django_db(transaction=True)
def test_a_file_that_arrives_while_the_waiting_purge_runs_keeps_the_document():
    org = make_org("파일 도착 경합")
    user = make_member_user(org)
    document = waiting_document(org, user, 25)
    results = []

    with transaction.atomic():
        Document.objects.select_for_update().get(pk=document.pk)  # 대기 채우기가 Document를 잠갔다
        make_version(document)
        Document.objects.filter(pk=document.pk).update(lifecycle=Lifecycle.READY)
        thread = _run_in_thread(drafts.purge_unfilled_waiting_documents, results)
        time.sleep(WAIT)
        assert thread.is_alive(), "정리가 문서 행을 기다리지 않았다"
    thread.join(timeout=30)

    assert results == [("ok", 0)]
    assert exists(document)


# --- 항목별 실패 격리(리뷰 2) ---


def test_an_unsaved_document_that_fails_is_counted_and_the_others_are_still_purged(org, user, monkeypatch):
    from django.db import IntegrityError

    first, second = unsaved_document(org, user, 50), unsaved_document(org, user, 40)
    real = drafts._purge_unsaved

    def flaky(document_id, cutoff, now):
        if document_id == first.id:
            raise IntegrityError("가상의 예기치 않은 참조")
        return real(document_id, cutoff, now)

    monkeypatch.setattr(drafts, "_purge_unsaved", flaky)

    result = drafts.purge_stale_unsaved_documents()

    assert (result, result.failed) == (1, 1)
    assert exists(first) and not exists(second)


def test_a_conflict_copy_that_fails_is_counted_and_the_others_are_still_purged(org, user, monkeypatch):
    from django.db import OperationalError

    document, _ = make_ready(org, user)
    first = make_draft(org, user, document, 50, kind=DraftKind.CONFLICT_COPY)
    second = make_draft(org, make_member_user(org), document, 40, kind=DraftKind.CONFLICT_COPY)
    real = drafts._purge_copy

    def flaky(draft_id, document_id, cutoff):
        if draft_id == first.id:
            raise OperationalError("가상의 교착")
        return real(draft_id, document_id, cutoff)

    monkeypatch.setattr(drafts, "_purge_copy", flaky)

    result = drafts.purge_old_conflict_copies()

    assert (result, result.failed) == (1, 1)
    assert EditorDraft.objects.filter(pk=first.pk).exists() and not EditorDraft.objects.filter(pk=second.pk).exists()


def test_a_waiting_document_that_fails_is_counted_and_the_others_are_still_purged(org, user, monkeypatch):
    from django.db import IntegrityError

    first, second = waiting_document(org, user, 50), waiting_document(org, user, 40)
    real = drafts._purge_waiting

    def flaky(document_id, cutoff):
        if document_id == first.id:
            raise IntegrityError("가상의 예기치 않은 참조")
        return real(document_id, cutoff)

    monkeypatch.setattr(drafts, "_purge_waiting", flaky)

    result = drafts.purge_unfilled_waiting_documents()

    assert (result, result.failed) == (1, 1)
    assert exists(first) and not exists(second)
