"""편집 경합(시스템 아키텍처 6.1 잠금 순서: Document -> EditLease -> EditorDraft, 확장 D45). 실제 PostgreSQL 트랜잭션과 연결 여러 개로 확인한다(모의 없음).

[저장]·충돌 사본 전환·편집 시작은 Document 행을 FOR UPDATE로 잠그고 시작한다. 자동 저장은 Document를 잠그지 않고 임대 행과 내 임시 저장 행만 잠근다.
폴더 옮기기·지우기는 폴더 행과 조직 advisory lock만 잡고 Document 행은 잡지 않으므로 [저장]과 서로 기다리지 않아야 한다.
"""

import threading
import time
import uuid
from datetime import timedelta

import pytest
from django.db import connections, transaction
from django.utils import timezone
from rest_framework.exceptions import NotFound

from config.api_exceptions import ProblemError
from library.documents import services as document_services
from library.documents.models import Document, DocumentVersion, IndexJob
from library.documents.storage import StoredFile
from library.editing import services
from library.editing.models import EditLease, EditorDraft
from library.folders import services as folder_services
from library.folders.authority import admin_authority
from library.folders.models import Folder, Visibility
from library.folders.scope import Scope
from organizations.models import Membership
from tests.editing_helpers import make_new_document, make_text_document
from tests.factories import make_admin, make_folder, make_org

pytestmark = pytest.mark.django_db(transaction=True)


def authority_of(membership):
    return admin_authority(Membership.objects.get(org=membership.org, user=membership.user))


@pytest.fixture
def org():
    return make_org("편집 동시성 조직")


@pytest.fixture
def admin(org):
    return authority_of(make_admin(org))


@pytest.fixture
def other_admin(org):
    return authority_of(make_admin(org))


def outcome(call):
    try:
        with transaction.atomic():
            return ("ok", call())
    except ProblemError as exc:
        return (exc.problem_code, None)
    except NotFound:
        return ("NOT_FOUND", None)


def in_thread(call, results):
    def runner():
        try:
            results.append(outcome(call))
        except BaseException as exc:
            results.append(("CRASH", exc))
        finally:
            connections.close_all()

    thread = threading.Thread(target=runner)
    thread.start()
    return thread


def run_together(calls):
    barrier = threading.Barrier(len(calls))
    results = [None] * len(calls)

    def runner(index, call):
        try:
            barrier.wait()
            results[index] = outcome(call)
        except BaseException as exc:
            results[index] = ("CRASH", exc)
        finally:
            connections.close_all()

    threads = [threading.Thread(target=runner, args=(i, c)) for i, c in enumerate(calls)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)
        assert not thread.is_alive(), "스레드가 끝나지 않았다(교착 의심)"
    return results


def codes(results):
    return sorted(code for code, _ in results)


def start(authority, document):
    """편집을 시작하고 (draft_id, 임대 토큰)을 UUID로 돌려준다."""
    with transaction.atomic():
        opened = services.start_editing(authority, document.id)
    return uuid.UUID(opened["draft"]["id"]), uuid.UUID(opened["lease"]["token"])


def do_save(authority, document, draft_id, token, scope=None):
    return lambda: services.save(
        authority, document.id, draft_id=draft_id, lease_token=token, scope=scope, written=lambda stored: None
    )


def version_count(document):
    return DocumentVersion.objects.filter(document=document).count()


def stored(number):
    sha = f"{number:064x}"
    return StoredFile(key=f"org/x/sha256/{sha}", sha256=sha, byte_size=10, created=True)


# --- 동시 [저장]은 하나만 성공한다 ---


def test_simultaneous_saves_of_the_same_draft_let_exactly_one_succeed(org, admin):
    for round_number in range(6):
        document, _, _ = make_text_document(org, admin.membership.user, title=f"경합{round_number}.md")
        draft_id, token = start(admin, document)

        results = run_together([do_save(admin, document, draft_id, token) for _ in range(3)])

        assert codes(results) == ["VERSION_CONFLICT", "VERSION_CONFLICT", "ok"], (round_number, results)
        assert version_count(document) == 2 and IndexJob.objects.filter(document=document).count() == 2


def test_two_users_saving_from_the_same_base_version_cannot_both_win(org, admin, other_admin):
    # 두 사람 모두 v1 기준 임시 저장을 가졌다. 임대가 하나라서 토큰이 맞는 쪽만 저장하고 다른 쪽은 임대를 잃은 것이다.
    document, v1, _ = make_text_document(org, admin.membership.user)
    draft_id, token = start(admin, document)
    EditLease.objects.filter(document=document).update(expires_at=timezone.now() - timedelta(seconds=1))
    other_draft_id, other_token = start(other_admin, document)
    assert EditorDraft.objects.filter(document=document).count() == 2

    results = run_together([do_save(admin, document, draft_id, token), do_save(other_admin, document, other_draft_id, other_token)])

    assert codes(results) == ["EDIT_LEASE_LOST", "ok"], results
    assert version_count(document) == 2


def test_a_save_waits_for_an_upload_of_a_new_version_in_flight_and_then_conflicts(org, admin, other_admin):
    document, v1, _ = make_text_document(org, admin.membership.user)
    draft_id, token = start(admin, document)
    results = []

    with transaction.atomic():
        document_services.add_version(other_admin, document.id, stored(1), "md")  # Document 행을 쥔 채 아직 커밋하지 않았다
        thread = in_thread(do_save(admin, document, draft_id, token), results)
        time.sleep(0.6)
        assert thread.is_alive(), "[저장]이 진행 중인 새 버전 올리기를 기다리지 않았다(Document FOR UPDATE 없음)"
    thread.join(timeout=30)

    assert [code for code, _ in results] == ["VERSION_CONFLICT"]
    assert version_count(document) == 2


def test_an_upload_waits_for_a_save_in_flight_and_gets_the_next_version_number(org, admin, other_admin):
    document, _, _ = make_text_document(org, admin.membership.user)
    draft_id, token = start(admin, document)
    results = []

    with transaction.atomic():
        do_save(admin, document, draft_id, token)()  # 새 버전을 만들고 Document 행을 쥔 채 아직 커밋하지 않았다
        thread = in_thread(lambda: document_services.add_version(other_admin, document.id, stored(2), "md"), results)
        time.sleep(0.6)
        assert thread.is_alive()
    thread.join(timeout=30)

    assert [code for code, _ in results] == ["ok"]
    assert sorted(DocumentVersion.objects.filter(document=document).values_list("version_no", flat=True)) == [1, 2, 3]


# --- 편집 시작·충돌 사본 전환 ---


def test_two_users_starting_to_edit_together_leave_one_lease_holder(org, admin, other_admin):
    for round_number in range(6):
        document, _, _ = make_text_document(org, admin.membership.user, title=f"임대경합{round_number}.md")

        results = run_together(
            [lambda: services.start_editing(admin, document.id), lambda: services.start_editing(other_admin, document.id)]
        )

        assert codes(results) == ["ok", "ok"], results
        flags = sorted(body["read_only"] for _, body in results)
        assert flags == [False, True], (round_number, flags)
        assert EditLease.objects.filter(document=document).count() == 1


def test_two_conversions_of_the_same_draft_make_one_copy_and_one_new_draft(org, admin):
    for round_number in range(5):
        document, _, _ = make_text_document(org, admin.membership.user, title=f"사본경합{round_number}.md")
        draft_id, _ = start(admin, document)

        def convert():
            return services.convert_to_conflict_copy(admin, document.id, draft_id=draft_id, replace_existing=True)

        results = run_together([convert, convert])

        assert codes(results) == ["VERSION_CONFLICT", "ok"], (round_number, results)
        kinds = sorted(EditorDraft.objects.filter(document=document).values_list("kind", flat=True))
        assert kinds == ["CONFLICT_COPY", "DRAFT"]


# --- 삭제와 자동 저장·충돌 사본 전환: 삭제 뒤 사본 0 ---


def test_racing_a_delete_with_an_autosave_or_a_conversion_never_leaves_editing_rows(org, admin):
    for round_number in range(8):
        document, v1, _ = make_text_document(org, admin.membership.user, title=f"삭제경합{round_number}.md")
        draft_id, token = start(admin, document)

        results = run_together(
            [
                lambda: document_services.delete_document(admin, document.id),
                lambda: services.autosave(
                    admin, document.id, draft_id=draft_id, base_version_id=v1.id, lease_token=token, schema_version=1, content="경합 중 자동 저장"
                ),
                lambda: services.convert_to_conflict_copy(admin, document.id, draft_id=draft_id, replace_existing=True),
            ]
        )

        assert not [code for code, _ in results if code == "CRASH"], results
        assert Document.objects.get(pk=document.pk).deleted_at is not None
        assert not EditLease.objects.filter(document=document).exists(), (round_number, results)
        assert not EditorDraft.objects.filter(document=document).exists(), (round_number, results)


def test_a_delete_waits_for_an_autosave_in_flight_and_removes_what_it_wrote(org, admin):
    document, v1, _ = make_text_document(org, admin.membership.user)
    draft_id, token = start(admin, document)
    results = []

    with transaction.atomic():
        services.autosave(
            admin, document.id, draft_id=draft_id, base_version_id=v1.id, lease_token=token, schema_version=1, content="쓰는 중"
        )  # 임대 행과 임시 저장 행을 쥔 채 아직 커밋하지 않았다
        thread = in_thread(lambda: document_services.delete_document(admin, document.id), results)
        time.sleep(0.6)
        assert thread.is_alive(), "삭제가 진행 중인 자동 저장을 기다리지 않았다"
    thread.join(timeout=30)

    assert [code for code, _ in results] == ["ok"]
    assert not EditorDraft.objects.filter(document=document).exists() and not EditLease.objects.filter(document=document).exists()


# --- 폴더 옮기기·지우기와 [저장] 경합 ---


def test_a_save_does_not_wait_for_a_folder_move_or_delete_in_flight(org, admin):
    folder = make_folder(org, name="저장이 들어 있는 폴더")
    target = make_folder(org, name="옮겨 갈 곳")
    document, _, _ = make_text_document(org, admin.membership.user, folder=folder)
    draft_id, token = start(admin, document)
    results = []

    with transaction.atomic():
        folder_services.move_folder(admin, folder.id, target.id)  # 조직 advisory lock과 폴더 행을 쥔 채 아직 커밋하지 않았다
        thread = in_thread(do_save(admin, document, draft_id, token), results)
        thread.join(timeout=10)
        assert not thread.is_alive(), "[저장]이 폴더 옮기기를 기다렸다(잠금 순서 위반, 교착 위험)"
    assert [code for code, _ in results] == ["ok"]

    results = []
    empty = make_folder(org, name="비어 있는 폴더")
    other_document, _, _ = make_text_document(org, admin.membership.user, title="다른.md")
    other_draft, other_token = start(admin, other_document)
    with transaction.atomic():
        folder_services.delete_folder(admin, empty.id)
        thread = in_thread(do_save(admin, other_document, other_draft, other_token), results)
        thread.join(timeout=10)
        assert not thread.is_alive(), "[저장]이 폴더 지우기를 기다렸다"
    assert [code for code, _ in results] == ["ok"]


def test_a_first_save_racing_with_deleting_its_folder_keeps_the_folder_and_the_document(org, admin):
    for round_number in range(8):
        folder = make_folder(org, name=f"첫 저장 폴더{round_number}")
        document = make_new_document(org, admin.membership.user, title=f"처음{round_number}.md")
        Document.objects.filter(pk=document.pk).update(folder=folder)
        document.refresh_from_db()
        draft_id, token = start(admin, document)
        with transaction.atomic():
            services.autosave(
                admin, document.id, draft_id=draft_id, base_version_id=None, lease_token=token, schema_version=1, content="# 처음 쓴 글\n",
            )
        scope = Scope(Visibility.ORG, frozenset())

        results = run_together([do_save(admin, document, draft_id, token, scope), lambda: folder_services.delete_folder(admin, folder.id)])

        assert codes(results) == ["FOLDER_NOT_EMPTY", "ok"], (round_number, results)
        document.refresh_from_db()
        assert document.lifecycle == "READY" and document.folder_id == folder.id
        assert Folder.objects.get(pk=folder.pk).deleted_at is None
        assert version_count(document) == 1


def test_a_save_racing_with_moving_the_document_or_its_folder_ends_consistent(org, admin):
    for round_number in range(8):
        folder = make_folder(org, name=f"경합 원본{round_number}")
        target = make_folder(org, name=f"경합 대상{round_number}")
        document, _, _ = make_text_document(org, admin.membership.user, title=f"이동{round_number}.md", folder=folder)
        draft_id, token = start(admin, document)

        results = run_together(
            [
                do_save(admin, document, draft_id, token),
                lambda: document_services.update_document(admin, document.id, folder_id=target.id),
                lambda: folder_services.move_folder(admin, folder.id, target.id),
            ]
        )

        assert codes(results) == ["ok", "ok", "ok"], (round_number, results)
        document.refresh_from_db()
        assert document.folder_id == target.id and version_count(document) == 2
        assert Folder.objects.get(pk=folder.pk).parent_id == target.id


# --- 확장자 변경과 자동 저장: 빈 임시 저장 확인이 자동 저장의 쓰기를 기다린다 ---


def test_a_format_change_waits_for_an_autosave_in_flight_and_then_sees_the_content(org, admin):
    document = make_new_document(org, admin.membership.user, title="가상 계획.md")
    draft_id, token = start(admin, document)
    results = []

    with transaction.atomic():
        services.autosave(
            admin, document.id, draft_id=draft_id, base_version_id=None, lease_token=token, schema_version=1, content="쓰기 시작한 내용"
        )  # 내용을 쓴 임시 저장 행을 쥔 채 아직 커밋하지 않았다
        thread = in_thread(lambda: document_services.update_document(admin, document.id, title="가상 계획.txt"), results)
        time.sleep(0.6)
        assert thread.is_alive(), "확장자 변경이 진행 중인 자동 저장을 기다리지 않았다(임시 저장 행을 잠그지 않고 비어 있다고 봤다)"
    thread.join(timeout=30)

    assert [code for code, _ in results] == ["DOCUMENT_STATE_CONFLICT"]
    document.refresh_from_db()
    assert (document.title, document.format) == ("가상 계획.md", "md")
