"""매일 정리 명령 `cleanup_daily`(시스템 아키텍처 8.1, 이슈 11): 문서가 정한 순서로 단계를 돌리고, 두 번 돌려도 같은 실행끼리 겹쳐도 안전하다.

순서: (1) 만료 진행 행 (2) 시연 방문 24시간 (3) 철회 30일 대화 (4) 고아 지출 예약 (5) 확장분: 저장 전 문서, 충돌 사본, 파일 대기, 소프트 삭제 문서 -> 폴더, 고아 원문 (6) 멱등 기록.
`cleanup_answers`는 이 명령에 합쳤다(질의 몫 (1)·(4)가 첫 단계와 네 번째 단계다).
"""

import threading
import uuid
from datetime import timedelta
from io import StringIO

import pytest
from django.core.files.base import ContentFile
from django.core.management import CommandError, call_command
from django.db import connection, connections
from django.utils import timezone

from answers import daily_cleanup
from answers.models import DailySpend, InProgressQuery, SpendReservation
from answers.spend import reserve, settle
from conversations.models import Conversation
from idempotency.models import IdempotencyRecord
from library.documents import storage
from library.documents.models import Document, DocumentVersion
from library.editing.models import DraftKind, EditorDraft
from library.folders.models import Folder
from organizations.models import DemoVisit, Membership, Role
from tests.answers_helpers import make_in_progress
from tests.conversation_helpers import make_conversation, make_member, make_turn, make_visit
from tests.document_helpers import make_document, make_member_user, make_version
from tests.editing_helpers import make_new_document
from tests.factories import make_folder, make_org

pytestmark = pytest.mark.django_db

STEP_NAMES = [
    "in_progress_queries",
    "demo_visits",
    "revoked_conversations",
    "spend_reservations",
    "unsaved_documents",
    "conflict_copies",
    "waiting_documents",
    "deleted_documents",
    "deleted_folders",
    "orphan_originals",
    "idempotency_records",
]


def ago(**kwargs):
    return timezone.now() - timedelta(**kwargs)


def run_command():
    out = StringIO()
    call_command("cleanup_daily", stdout=out)
    return out.getvalue()


def counts(result):
    return dict(result.steps)


def test_the_steps_run_in_the_documented_order():
    result = daily_cleanup.run()

    assert [name for name, _ in result.steps] == STEP_NAMES
    assert result.failed == [] and result.skipped is False


def make_one_expired_and_one_survivor_per_step(settings):
    """단계마다 지워질 행 하나와 남아야 할 행 하나(가상 데이터)를 만든다. 반환값은 남아야 할 것들의 확인 함수 목록이다."""
    settings.SPEND_RESERVATION_EXPIRY_SECONDS = 600
    org = make_org("정리 조직")
    user = make_member_user(org)
    survivors = []

    # (1) 진행 중 표시
    member, _ = make_member(org)
    make_in_progress(org, member, expired=True)
    live = make_in_progress(org, make_member(org)[0])
    survivors.append(lambda: InProgressQuery.objects.filter(pk=live.pk).exists())

    # (2) 시연 방문
    for hours, keep in ((25, False), (23, True)):
        demo, _ = make_member(org, Role.DEMO)
        visit = make_visit(org, demo)
        DemoVisit.objects.filter(pk=visit.pk).update(last_active_at=ago(hours=hours))
        conversation = make_conversation(org, demo, visit)
        if keep:
            survivors.append(lambda pk=conversation.pk: Conversation.unscoped.filter(pk=pk).exists())

    # (3) 철회 30일
    for days, keep in ((31, False), (29, True)):
        who, _ = make_member(org)
        Membership.objects.filter(org=org, user=who).update(revoked_at=ago(days=days))
        conversation = make_conversation(org, who)
        make_turn(conversation)
        if keep:
            survivors.append(lambda pk=conversation.pk: Conversation.unscoped.filter(pk=pk).exists())

    # (4) 지출 예약
    old, fresh = reserve(2_000), reserve(3_000)
    SpendReservation.objects.filter(process_key=old.process_key).update(reserved_at=ago(hours=1))
    survivors.append(lambda: list(SpendReservation.objects.values_list("process_key", flat=True)) == [fresh.process_key])

    # (5a) 저장 전 문서
    for days, keep in ((31, False), (29, True)):
        document = make_new_document(org, user)
        Document.objects.filter(pk=document.pk).update(updated_at=ago(days=days))
        if keep:
            survivors.append(lambda pk=document.pk: Document.objects.filter(pk=pk).exists())

    # (5b) 충돌 사본
    base = make_document(org, user=user, lifecycle="READY")
    make_version(base)
    for days, keep in ((31, False), (29, True)):
        draft = EditorDraft.objects.create(
            org=org, document=base, user=make_member_user(org), content="가상", kind=DraftKind.CONFLICT_COPY, schema_version=1
        )
        EditorDraft.objects.filter(pk=draft.pk).update(updated_at=ago(days=days))
        if keep:
            survivors.append(lambda pk=draft.pk: EditorDraft.objects.filter(pk=pk).exists())

    # (5c) 파일 대기
    for hours, keep in ((25, False), (23, True)):
        waiting = make_document(org, user=user, lifecycle="UPLOAD_PENDING")
        Document.objects.filter(pk=waiting.pk).update(created_at=ago(hours=hours))
        if keep:
            survivors.append(lambda pk=waiting.pk: Document.objects.filter(pk=pk).exists())

    # (5d, 5e, 5f) 소프트 삭제 문서가 든 소프트 삭제 폴더, 그 문서의 원본, 아무도 안 가리키는 원본
    gone_folder = make_folder(org)
    gone = make_document(org, gone_folder, user, deleted_at=ago(days=3))
    kept_file = storage.store(org.id, ContentFile("살아 있는 문서의 본문".encode("utf-8")))
    gone_file = storage.store(org.id, ContentFile("지울 문서의 본문".encode("utf-8")))
    orphan_file = storage.store(org.id, ContentFile("고아 본문".encode("utf-8")))
    for stored in (kept_file, gone_file, orphan_file):
        import os

        moment = ago(days=3).timestamp()
        os.utime(storage.local_path(stored.key), (moment, moment))
    make_version(gone, storage_key=gone_file.key, sha256=gone_file.sha256, byte_size=gone_file.byte_size)
    Folder.objects.filter(pk=gone_folder.pk).update(deleted_at=ago(days=3))
    live_folder = make_folder(org)
    live_document = make_document(org, live_folder, user, lifecycle="READY")
    make_version(live_document, storage_key=kept_file.key, sha256=kept_file.sha256, byte_size=kept_file.byte_size)
    survivors.append(lambda: Folder.objects.filter(pk=live_folder.pk).exists() and Document.objects.filter(pk=live_document.pk).exists())
    survivors.append(lambda: storage.exists(kept_file.key))
    expected_gone = {
        "document": lambda: not Document.objects.filter(pk=gone.pk).exists(),
        "folder": lambda: not Folder.objects.filter(pk=gone_folder.pk).exists(),
        "gone_file": lambda: not storage.exists(gone_file.key),
        "orphan_file": lambda: not storage.exists(orphan_file.key),
    }

    # (6) 멱등 기록
    for days, keep in ((8, False), (6, True)):
        record = IdempotencyRecord.objects.create(
            org=org, user=user, operation="documents.autosave", target_key=str(uuid.uuid4()), key=uuid.uuid4(),
            request_hash="0" * 64, response_status=200, response_body={"ok": True},
        )
        IdempotencyRecord.objects.filter(pk=record.pk).update(created_at=ago(days=days))
        if keep:
            survivors.append(lambda pk=record.pk: IdempotencyRecord.objects.filter(pk=pk).exists())
    return survivors, expected_gone


def test_one_run_removes_exactly_the_expired_row_of_every_step_and_keeps_the_rest(settings):
    survivors, expected_gone = make_one_expired_and_one_survivor_per_step(settings)

    result = daily_cleanup.run()

    assert counts(result) == {
        "in_progress_queries": 1,
        "demo_visits": 1,
        "revoked_conversations": 1,
        "spend_reservations": 1,
        "unsaved_documents": 1,
        "conflict_copies": 1,
        "waiting_documents": 1,
        "deleted_documents": 1,
        "deleted_folders": 1,
        "orphan_originals": 2,  # 지운 문서의 원본(문서를 정리한 뒤라 고아가 됐다)과 처음부터 고아인 원본
        "idempotency_records": 1,
    }
    assert all(check() for check in survivors)
    assert all(check() for check in expected_gone.values())  # 문서 -> 폴더 -> 원본이 한 번의 실행에서 이어졌다
    assert DailySpend.objects.get().reserved_amount == 3_000


def test_a_second_run_does_nothing(settings):
    make_one_expired_and_one_survivor_per_step(settings)
    daily_cleanup.run()

    second = daily_cleanup.run()

    assert set(counts(second).values()) == {0}


def test_the_command_prints_one_line_per_step_in_order(settings):
    make_one_expired_and_one_survivor_per_step(settings)

    output = run_command()

    lines = [line for line in output.splitlines() if ":" in line]
    assert [line.split(":")[0].strip() for line in lines] == STEP_NAMES
    assert lines[0].strip().endswith("1")


def test_a_failing_step_does_not_stop_the_later_steps_and_the_command_fails_afterwards(monkeypatch):
    org = make_org("실패 조직")
    user = make_member_user(org)
    record = IdempotencyRecord.objects.create(
        org=org, user=user, operation="documents.autosave", target_key="x", key=uuid.uuid4(), request_hash="0" * 64,
        response_status=200, response_body={"ok": True},
    )
    IdempotencyRecord.objects.filter(pk=record.pk).update(created_at=ago(days=30))

    def boom(**kwargs):
        raise RuntimeError("가상 단계 실패")

    steps = [(name, boom if name == "deleted_documents" else step) for name, step in daily_cleanup.STEPS]
    monkeypatch.setattr(daily_cleanup, "STEPS", steps)

    with pytest.raises(CommandError, match="deleted_documents"):
        run_command()

    assert not IdempotencyRecord.objects.filter(pk=record.pk).exists()  # 뒤 단계는 돌았다


def test_a_second_run_that_starts_while_one_is_running_does_nothing():
    org = make_org("겹침 조직")
    user = make_member_user(org)
    document = make_new_document(org, user)
    Document.objects.filter(pk=document.pk).update(updated_at=ago(days=40))
    results = []

    def other_run():
        try:
            results.append(daily_cleanup.run())
        finally:
            connections.close_all()

    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_lock(hashtextextended(%s, 0))", [daily_cleanup.LOCK_KEY])  # 다른 실행이 쥐고 있다
        thread = threading.Thread(target=other_run)
        thread.start()
        thread.join(timeout=30)
        cursor.execute("SELECT pg_advisory_unlock(hashtextextended(%s, 0))", [daily_cleanup.LOCK_KEY])

    assert results[0].skipped is True and results[0].steps == []
    assert Document.objects.filter(pk=document.pk).exists()
    assert daily_cleanup.run().skipped is False
    assert not Document.objects.filter(pk=document.pk).exists()


@pytest.mark.django_db(transaction=True)
def test_the_command_racing_a_settlement_releases_a_reservation_exactly_once(settings):
    settings.SPEND_RESERVATION_EXPIRY_SECONDS = 600
    for _ in range(10):
        SpendReservation.objects.all().delete()
        DailySpend.objects.all().delete()
        reservation = reserve(2_000)
        SpendReservation.objects.filter(process_key=reservation.process_key).update(reserved_at=ago(days=1))
        errors = []

        def run(target):
            try:
                target()
            except BaseException as exc:  # noqa: BLE001
                errors.append(exc)
            finally:
                connections.close_all()

        threads = [
            threading.Thread(target=run, args=(lambda: settle(reservation, 300),)),
            threading.Thread(target=run, args=(daily_cleanup.run,)),
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(60)

        assert errors == []
        day = DailySpend.objects.get()
        assert (day.reserved_amount, day.settled_amount) == (0, 300)
        assert not SpendReservation.objects.exists()


@pytest.mark.django_db(transaction=True)
def test_two_runs_at_the_same_time_do_not_fail_and_remove_each_row_once():
    org = make_org("동시 실행")
    user = make_member_user(org)
    for _ in range(4):
        document = make_new_document(org, user)
        Document.objects.filter(pk=document.pk).update(updated_at=ago(days=40))
    results, errors = [], []

    def run():
        try:
            results.append(daily_cleanup.run())
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)
        finally:
            connections.close_all()

    threads = [threading.Thread(target=run) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(60)

    assert errors == []
    assert Document.objects.count() == 0
    assert sum(counts(result).get("unsaved_documents", 0) for result in results) == 4
    assert DocumentVersion.objects.count() == 0


def test_an_unlock_that_fails_does_not_lose_the_step_results(monkeypatch):
    def broken_unlock(cursor):
        raise RuntimeError("가상의 연결 끊김")

    monkeypatch.setattr(daily_cleanup, "_unlock", broken_unlock)

    result = daily_cleanup.run()

    assert [name for name, _ in result.steps] == STEP_NAMES
    assert result.failed == []


def test_items_that_failed_inside_a_step_make_the_step_and_the_command_fail_while_the_count_is_kept(monkeypatch):
    from config.cleanup import Count

    steps = [(name, (lambda **kwargs: Count(3, failed=2)) if name == "deleted_documents" else step) for name, step in daily_cleanup.STEPS]
    monkeypatch.setattr(daily_cleanup, "STEPS", steps)

    result = daily_cleanup.run()

    assert counts(result)["deleted_documents"] == 3
    assert result.failed == ["deleted_documents"]
    assert result.item_failures == {"deleted_documents": 2}
    out = StringIO()
    with pytest.raises(CommandError, match="deleted_documents"):
        call_command("cleanup_daily", stdout=out)
    assert "deleted_documents: 3 (failed items: 2)" in out.getvalue()
