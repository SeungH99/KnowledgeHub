"""문서 쓰기 경합(시스템 아키텍처 6.1 잠금 순서, ERD 4절). 실제 PostgreSQL 트랜잭션과 연결 여러 개로 확인한다(모의 없음).

새 버전·재시도는 Document 행을 FOR UPDATE로 잠근 뒤 목표를 바꾼다. 문서를 옮기거나 묶음으로 만들 때는 대상 Folder 행을 먼저 잠가
같은 폴더를 지우려는 요청과 줄 선다(폴더 지우기가 잠금 뒤에 문서를 센다).
"""

import threading
import time
import uuid

import pytest
from django.db import connections, transaction
from rest_framework.exceptions import NotFound

from config.api_exceptions import ProblemError
from library.documents import services
from library.documents.models import Document, DocumentVersion, IndexJob
from library.documents.storage import StoredFile
from library.folders import services as folder_services
from library.folders.authority import admin_authority
from library.folders.models import Folder, Visibility
from library.folders.scope import Scope
from library.upload_batch import services as batch_services
from organizations.models import Membership
from tests.document_helpers import make_job, make_ready_document, make_version
from tests.factories import make_admin, make_folder, make_org

pytestmark = pytest.mark.django_db(transaction=True)


def authority_of(membership):
    return admin_authority(Membership.objects.get(org=membership.org, user=membership.user))


@pytest.fixture
def org():
    return make_org("동시성 조직")


@pytest.fixture
def admin(org):
    return authority_of(make_admin(org))


def stored(number):
    sha = f"{number:064x}"
    return StoredFile(key=f"org/x/sha256/{sha}", sha256=sha, byte_size=10, created=True)


def outcome(call):
    try:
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


def test_simultaneous_new_versions_get_distinct_numbers_and_leave_one_unactivated_target(org, admin):
    document, v1, job1 = make_ready_document(org, user=admin.membership.user, title="가상.md", format="md")

    results = run_together([lambda n=n: services.add_version(admin, document.id, stored(n), "md") for n in range(1, 7)])

    assert codes(results) == ["ok"] * 6, results
    numbers = sorted(DocumentVersion.objects.filter(document=document).values_list("version_no", flat=True))
    assert numbers == [1, 2, 3, 4, 5, 6, 7]
    document.refresh_from_db()
    target_version = IndexJob.objects.get(pk=document.target_index_job_id).version
    survivors = DocumentVersion.objects.filter(document=document, status="VALIDATED")
    assert [v.id for v in survivors] == [target_version.id]  # 목표만 남고 나머지 교체본은 DISCARDED
    assert DocumentVersion.objects.filter(document=document, status="DISCARDED").count() == 5
    assert DocumentVersion.objects.get(pk=v1.pk).status == "ACTIVE"


def test_simultaneous_retries_of_one_failed_job_create_exactly_one_retry(org, admin):
    document = make_ready_document(org, user=admin.membership.user, title="가상.md", format="md")[0]
    version = make_version(document, version_no=2, status="FAILED", failure_code="PARSE_TIMEOUT")
    failed = make_job(version, kind="REPLACE", status="FAILED", failure_code="PARSE_TIMEOUT")
    Document.objects.filter(pk=document.pk).update(target_index_job_id=failed.id)

    results = run_together([lambda: services.retry_job(admin, failed.id) for _ in range(5)])

    assert codes(results) == ["JOB_NOT_RETRYABLE"] * 4 + ["ok"], results
    assert IndexJob.objects.filter(document=document, kind="RETRY").count() == 1


def test_a_move_into_a_folder_waits_for_a_folder_delete_in_flight_and_then_is_not_found(org, admin):
    document = make_ready_document(org, user=admin.membership.user)[0]
    target = make_folder(org, name="지워지는 폴더")
    results = []

    with transaction.atomic():
        folder_services.delete_folder(admin, target.id)  # 빈 폴더라고 보고 deleted_at을 채웠지만 아직 커밋하지 않았다
        thread = in_thread(lambda: services.update_document(admin, document.id, folder_id=target.id), results)
        time.sleep(0.6)
        assert thread.is_alive(), "옮기기가 진행 중인 폴더 지우기를 기다리지 않았다"
    thread.join(timeout=30)

    assert [code for code, _ in results] == ["NOT_FOUND"]
    assert Document.objects.get(pk=document.pk).folder_id != target.id


def test_a_folder_delete_waits_for_a_move_into_it_and_then_sees_the_document(org, admin):
    document = make_ready_document(org, user=admin.membership.user)[0]
    target = make_folder(org, name="문서가 들어오는 폴더")
    results = []

    with transaction.atomic():
        services.update_document(admin, document.id, folder_id=target.id)  # 대상 폴더 행을 쥔 채 아직 커밋하지 않았다
        thread = in_thread(lambda: folder_services.delete_folder(admin, target.id), results)
        time.sleep(0.6)
        assert thread.is_alive(), "폴더 지우기가 진행 중인 옮기기를 기다리지 않았다"
    thread.join(timeout=30)

    assert [code for code, _ in results] == ["FOLDER_NOT_EMPTY"]
    assert Folder.objects.get(pk=target.pk).deleted_at is None


def test_a_batch_into_a_folder_waits_for_a_folder_delete_in_flight_and_then_is_not_found(org, admin):
    target = make_folder(org, name="지워지는 폴더")
    results = []
    scope = Scope(Visibility.ORG, frozenset())

    with transaction.atomic():
        folder_services.delete_folder(admin, target.id)
        thread = in_thread(
            lambda: batch_services.create_upload_batch(admin, target.id, scope, [{"relative_path": "a.pdf", "size": 10}]), results
        )
        time.sleep(0.6)
        assert thread.is_alive(), "묶음 등록이 진행 중인 폴더 지우기를 기다리지 않았다"
    thread.join(timeout=30)

    assert [code for code, _ in results] == ["NOT_FOUND"]
    assert not Document.objects.filter(folder_id=target.id).exists()


def test_a_folder_delete_waits_for_a_batch_into_it_and_then_sees_the_pending_files(org, admin):
    target = make_folder(org, name="묶음이 들어오는 폴더")
    results = []
    scope = Scope(Visibility.ORG, frozenset())

    with transaction.atomic():
        batch_services.create_upload_batch(admin, target.id, scope, [{"relative_path": "a.pdf", "size": 10}, {"relative_path": "b.md", "size": 10}])
        thread = in_thread(lambda: folder_services.delete_folder(admin, target.id), results)
        time.sleep(0.6)
        assert thread.is_alive(), "폴더 지우기가 진행 중인 묶음 등록을 기다리지 않았다"
    thread.join(timeout=30)

    assert [code for code, _ in results] == ["FOLDER_NOT_EMPTY"]
    assert Folder.objects.get(pk=target.pk).deleted_at is None


def test_random_folder_delete_and_move_racing_never_leave_a_document_in_a_deleted_folder(org, admin):
    for round_number in range(15):
        document = make_ready_document(org, user=admin.membership.user, title=f"경합{round_number}.pdf")[0]
        target = make_folder(org, name=f"경합 폴더{round_number}")

        results = run_together(
            [
                lambda: services.update_document(admin, document.id, folder_id=target.id),
                lambda: folder_services.delete_folder(admin, target.id),
            ]
        )

        assert not [code for code, _ in results if code not in ("ok", "NOT_FOUND", "FOLDER_NOT_EMPTY")], results
        moved = Document.objects.get(pk=document.pk).folder_id == target.id
        deleted = Folder.objects.get(pk=target.pk).deleted_at is not None
        assert not (moved and deleted), (round_number, results)
