"""묶음 취소와 파일 도착의 경합, 묶음 등록 경합(시스템 아키텍처 5.7, 6.1, ERD 4절, 확장 D61). 실제 PostgreSQL 트랜잭션과 연결 여러 개로 확인한다.

잠금 순서: UploadBatch -> Document(id 순). 취소는 문서를 잠근 뒤 lifecycle을 다시 평가하므로 READY가 된 문서는 보존된다.
각 스레드는 자기 DB 연결을 쓰고 끝나면 닫는다.
"""

import threading
import time

import pytest
from django.db import connections, transaction
from rest_framework.exceptions import NotFound

from config.api_exceptions import ProblemError
from library.documents import services as document_services
from library.documents.models import Document, DocumentVersion, IndexJob
from library.documents.storage import StoredFile
from library.folders.authority import admin_authority
from library.folders.models import Folder, Visibility
from library.folders.scope import Scope
from library.upload_batch import services
from library.upload_batch.models import UploadBatch
from organizations.models import Membership
from tests.document_helpers import make_document
from tests.factories import make_admin, make_org

pytestmark = pytest.mark.django_db(transaction=True)

STORED = StoredFile(key="org/x/sha256/aa", sha256="a" * 64, byte_size=10, created=True)


def authority_of(membership):
    return admin_authority(Membership.objects.get(org=membership.org, user=membership.user))


@pytest.fixture
def org():
    return make_org("동시성 조직")


@pytest.fixture
def admin(org):
    return authority_of(make_admin(org))


def make_pending(org, admin, batch, title):
    return make_document(
        org, None, Membership.objects.get(org=org, user_id=admin.user_id).user, title=title, format="md",
        lifecycle="UPLOAD_PENDING", upload_batch=batch,
    )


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
        except BaseException as exc:  # 교착 같은 예상 밖 예외도 결과로 남겨 시험이 보게 한다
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


def test_a_file_arriving_before_the_cancel_commits_stays_ready(org, admin):
    batch = UploadBatch.objects.create(org=org, created_by_user_id=admin.user_id)
    arriving = make_pending(org, admin, batch, "도착.md")
    waiting = make_pending(org, admin, batch, "대기.md")
    results = []

    with transaction.atomic():
        # 파일 채우기가 진행 중이다: 문서 행을 잠그고 READY로 바꿨지만 아직 커밋하지 않았다.
        document_services.attach_file(admin, arriving.id, STORED, "md")
        thread = in_thread(lambda: services.cancel_upload_batch(admin, batch.id), results)
        time.sleep(0.6)
        assert thread.is_alive(), "취소가 진행 중인 채우기의 문서 잠금을 기다리지 않았다"
    thread.join(timeout=30)

    assert [code for code, _ in results] == ["ok"]
    assert Document.objects.filter(id=arriving.id, lifecycle="READY").exists()  # READY 보존
    assert IndexJob.objects.filter(document_id=arriving.id).count() == 1
    assert not Document.objects.filter(id=waiting.id).exists()
    assert UploadBatch.objects.get(id=batch.id).status == "CANCELLED"


def test_a_cancel_that_commits_first_makes_the_late_file_a_not_found(org, admin):
    batch = UploadBatch.objects.create(org=org, created_by_user_id=admin.user_id)
    late = make_pending(org, admin, batch, "늦음.md")
    results = []

    with transaction.atomic():
        services.cancel_upload_batch(admin, batch.id)  # 문서 행 삭제를 커밋 전에 쥐고 있다
        thread = in_thread(lambda: document_services.attach_file(admin, late.id, STORED, "md"), results)
        time.sleep(0.6)
        assert thread.is_alive(), "채우기가 진행 중인 취소를 기다리지 않았다"
    thread.join(timeout=30)

    assert [code for code, _ in results] == ["NOT_FOUND"]
    assert not Document.objects.filter(id=late.id).exists()
    assert not DocumentVersion.objects.exists() and not IndexJob.objects.exists()


def test_cancel_and_fill_racing_never_leave_a_pending_document_or_a_half_filled_one(org, admin):
    for round_number in range(20):
        batch = UploadBatch.objects.create(org=org, created_by_user_id=admin.user_id)
        documents = [make_pending(org, admin, batch, f"경합{round_number}-{n}.md") for n in range(3)]
        calls = [lambda: services.cancel_upload_batch(admin, batch.id)] + [
            lambda document=document: document_services.attach_file(admin, document.id, STORED, "md") for document in documents
        ]

        results = run_together(calls)

        assert not [code for code, _ in results if code not in ("ok", "NOT_FOUND")], results
        assert not Document.objects.filter(upload_batch=batch, lifecycle="UPLOAD_PENDING").exists()
        for (code, _), document in zip(results[1:], documents):
            exists = Document.objects.filter(id=document.id, lifecycle="READY").exists()
            jobs = IndexJob.objects.filter(document_id=document.id).count()
            assert (code == "ok") == exists, (round_number, results)
            assert jobs == (1 if exists else 0)


def test_two_cancels_of_the_same_batch_both_succeed_without_deadlock(org, admin):
    batch = UploadBatch.objects.create(org=org, created_by_user_id=admin.user_id)
    for n in range(5):
        make_pending(org, admin, batch, f"대기{n}.md")

    results = run_together([lambda: services.cancel_upload_batch(admin, batch.id) for _ in range(2)])

    assert [code for code, _ in results] == ["ok", "ok"]
    assert not Document.objects.filter(upload_batch=batch).exists()


def test_two_batches_creating_the_same_folder_path_leave_one_folder_and_no_deadlock(org, admin):
    root = Folder.objects.get(org=org, parent__isnull=True)
    scope = Scope(Visibility.ORG, frozenset())
    items = [{"relative_path": "구매 규정/2026/a.pdf", "size": 10}, {"relative_path": "구매 규정/2025/b.pdf", "size": 10}]

    for round_number in range(5):
        name = f"공통{round_number}"
        batch_items = [{**item, "relative_path": f"{name}/" + item["relative_path"]} for item in items]
        results = run_together([lambda: services.create_upload_batch(admin, root.id, scope, batch_items) for _ in range(4)])

        assert [code for code, _ in results] == ["ok"] * 4, results
        assert Folder.objects.filter(org=org, name=name, deleted_at__isnull=True).count() == 1
        assert Folder.objects.filter(org=org, name="구매 규정", deleted_at__isnull=True).count() == round_number + 1
