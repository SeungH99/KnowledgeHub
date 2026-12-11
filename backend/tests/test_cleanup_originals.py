"""매일 정리의 문서 탐색기 몫 ④(시스템 아키텍처 8.1 (5), ERD 4절, 확장 설계 T25): 고아 원문. 참조가 없는 파일만 지우고 참조된 파일은 남긴다.

원본은 내용 주소(`org/{org}/sha256/{sha256}`)라 같은 내용의 문서·버전이 한 파일을 함께 가리킨다. 지우기 전에 파일마다 `storage.lock_original` 아래에서 참조(`storage_key`
또는 `html_storage_key`)가 없는지와 파일 나이를 다시 확인한다. 나이 기준(24시간)은 이 이슈가 정한 잠정 값이다.
"""

import os
import threading
import time
from datetime import timedelta

import pytest
from django.core.files.base import ContentFile
from django.db import connections, transaction
from django.utils import timezone

from library.cleanup import documents, originals
from library.documents import storage
from library.documents.models import DocumentVersion
from tests.document_helpers import make_document, make_member_user, make_version
from tests.factories import make_org

pytestmark = pytest.mark.django_db

WAIT = 0.8


@pytest.fixture
def org():
    return make_org("정리 조직")


@pytest.fixture
def user(org):
    return make_member_user(org)


def put_original(org, text, *, hours_old=48):
    """내용 주소 원본 파일을 쓰고 수정 시각을 `hours_old`시간 전으로 돌린다. 저장 키를 돌려준다."""
    stored = storage.store(org.id, ContentFile(text.encode("utf-8")))
    age(stored.key, hours_old)
    return stored


def age(key, hours_old):
    moment = (timezone.now() - timedelta(hours=hours_old)).timestamp()
    os.utime(storage.local_path(key), (moment, moment))


def put_html(org, version, name, *, hours_old=48):
    key = f"org/{org.id}/html/{version.id}/{name}.html"
    storage.put_bytes(key, "<p>가상</p>".encode("utf-8"))
    age(key, hours_old)
    return key


def referenced_version(document, stored, **extra):
    return make_version(
        document, storage_key=stored.key, sha256=stored.sha256, byte_size=stored.byte_size, **extra
    )


def test_an_original_nobody_references_is_deleted_and_a_referenced_one_stays(org, user):
    orphan = put_original(org, "고아 본문")
    kept = put_original(org, "참조되는 본문")
    referenced_version(make_document(org, user=user), kept)

    deleted = originals.purge_orphan_originals()

    assert deleted == 1
    assert not storage.exists(orphan.key)
    assert storage.exists(kept.key)


def test_a_file_that_is_only_a_viewer_html_of_a_version_stays_and_an_unreferenced_html_goes(org, user):
    stored = put_original(org, "본문")
    version = referenced_version(make_document(org, user=user), stored)
    used = put_html(org, version, "used")
    unused = put_html(org, version, "unused")
    DocumentVersion.objects.filter(pk=version.pk).update(html_storage_key=used)

    assert originals.purge_orphan_originals() == 1
    assert storage.exists(used) and storage.exists(stored.key)
    assert not storage.exists(unused)


def test_a_file_older_than_25_hours_is_deleted_and_one_of_23_hours_stays(org):
    old = put_original(org, "오래된 고아", hours_old=25)
    recent = put_original(org, "방금 쓴 고아", hours_old=23)

    assert originals.purge_orphan_originals() == 1
    assert not storage.exists(old.key)
    assert storage.exists(recent.key)  # 파일을 쓴 뒤 행이 커밋되기 전일 수 있다


def test_a_version_of_another_organization_that_points_at_the_file_keeps_it(org, user):
    other = make_org("다른 조직")
    stored = put_original(org, "다른 조직의 버전이 가리키는 본문")
    other_document = make_document(other)
    DocumentVersion.objects.create(
        org=other, document=other_document, version_no=1, format="pdf", source="UPLOAD", status="UPLOADED",
        storage_key=stored.key, sha256=stored.sha256, byte_size=stored.byte_size, uploaded_by_user=other_document.created_by_user,
    )

    assert originals.purge_orphan_originals() == 0
    assert storage.exists(stored.key)


def test_a_file_referenced_only_by_a_soft_deleted_document_stays_until_that_document_is_purged(org, user):
    stored = put_original(org, "지운 문서의 본문")
    document = make_document(org, user=user, deleted_at=timezone.now() - timedelta(days=3))
    referenced_version(document, stored)

    assert originals.purge_orphan_originals() == 0
    assert storage.exists(stored.key)

    assert documents.purge_soft_deleted_documents() == 1
    assert originals.purge_orphan_originals() == 1
    assert not storage.exists(stored.key)


def test_a_file_two_documents_share_survives_the_first_purge_and_goes_with_the_second(org, user):
    shared = put_original(org, "같은 내용")
    first = make_document(org, user=user, deleted_at=timezone.now() - timedelta(days=3))
    second = make_document(org, user=user, deleted_at=timezone.now() - timedelta(days=3))
    referenced_version(first, shared)
    referenced_version(second, shared)
    type(first).objects.filter(pk=second.pk).update(deleted_at=None)  # 둘째는 아직 살아 있다

    assert documents.purge_soft_deleted_documents() == 1
    assert originals.purge_orphan_originals() == 0
    assert storage.exists(shared.key)  # 살아 있는 문서의 버전이 가리킨다

    type(first).objects.filter(pk=second.pk).update(deleted_at=timezone.now() - timedelta(days=3))
    assert documents.purge_soft_deleted_documents() == 1
    assert originals.purge_orphan_originals() == 1
    assert not storage.exists(shared.key)


def test_leftover_temporary_files_are_deleted_only_when_old(org):
    old_tmp = storage.local_path("tmp/오래된임시")
    recent_tmp = storage.local_path("tmp/방금임시")
    os.makedirs(os.path.dirname(old_tmp), exist_ok=True)
    for path in (old_tmp, recent_tmp):
        with open(path, "wb") as handle:
            handle.write(b"x")
    moment = (timezone.now() - timedelta(hours=30)).timestamp()
    os.utime(old_tmp, (moment, moment))

    assert originals.purge_orphan_originals() == 1
    assert not os.path.exists(old_tmp)
    assert os.path.exists(recent_tmp)


def test_a_missing_storage_root_is_not_an_error(settings, tmp_path):
    settings.ORIGINAL_STORAGE_ROOT = str(tmp_path / "아직 없는 저장소")

    assert originals.purge_orphan_originals() == 0


def test_a_file_that_got_a_reference_after_it_was_listed_stays(org, user, monkeypatch):
    stored = put_original(org, "목록을 읽은 뒤 참조가 생긴 본문")
    monkeypatch.setattr(originals, "_old_files", lambda *args, **kwargs: iter([stored.key]))
    monkeypatch.setattr(originals, "_referenced_keys", lambda: set())  # 참조 집합을 읽은 뒤에 참조가 생겼다
    referenced_version(make_document(org, user=user), stored)

    assert originals.purge_orphan_originals() == 0
    assert storage.exists(stored.key)


def test_a_file_that_was_rewritten_after_it_was_listed_stays(org, monkeypatch):
    stored = put_original(org, "목록을 읽은 뒤 다시 쓴 본문")
    monkeypatch.setattr(originals, "_old_files", lambda *args, **kwargs: iter([stored.key]))
    age(stored.key, 0)  # 접수의 pin이 지워진 파일을 다시 썼다

    assert originals.purge_orphan_originals() == 0
    assert storage.exists(stored.key)


def test_a_file_that_vanished_after_it_was_listed_is_not_an_error(org, monkeypatch):
    stored = put_original(org, "사라질 본문")
    monkeypatch.setattr(originals, "_old_files", lambda *args, **kwargs: iter([stored.key]))
    storage.delete(stored.key)

    assert originals.purge_orphan_originals() == 0


def test_running_it_twice_changes_nothing_the_second_time(org):
    put_original(org, "고아")

    assert originals.purge_orphan_originals() == 1
    assert originals.purge_orphan_originals() == 0


@pytest.mark.django_db(transaction=True)
def test_an_intake_that_pinned_the_file_makes_the_purge_wait_and_then_keep_it():
    org = make_org("원본 경합")
    user = make_member_user(org)
    document = make_document(org, user=user)
    stored = put_original(org, "접수가 쥔 본문")
    results = []

    def runner():
        try:
            results.append(("ok", originals.purge_orphan_originals()))
        except BaseException as exc:
            results.append(("crash", exc))
        finally:
            connections.close_all()

    with transaction.atomic():
        storage.pin(org.id, stored, ContentFile("접수가 쥔 본문".encode("utf-8")))  # 접수 트랜잭션이 원본을 쥐었다(아직 커밋 전)
        thread = threading.Thread(target=runner)
        thread.start()
        time.sleep(WAIT)
        assert thread.is_alive(), "정리가 접수 트랜잭션의 원본 잠금을 기다리지 않았다"
        referenced_version(document, stored)
    thread.join(timeout=30)

    assert results == [("ok", 0)]
    assert storage.exists(stored.key)


def test_a_file_that_cannot_be_deleted_is_counted_and_the_others_are_still_deleted(org, monkeypatch):
    first, second = put_original(org, "첫째 고아"), put_original(org, "둘째 고아")
    real = storage.delete

    def flaky(key):
        if key == first.key:
            raise PermissionError("가상의 권한 오류")
        real(key)

    monkeypatch.setattr(storage, "delete", flaky)

    result = originals.purge_orphan_originals()

    assert (result, result.failed) == (1, 1)
    assert storage.exists(first.key) and not storage.exists(second.key)


def test_the_reference_check_reads_the_version_table_once_not_once_per_file(org, user):
    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    for index in range(6):
        referenced_version(make_document(org, user=user), put_original(org, f"참조되는 본문 {index}"))
    orphan = put_original(org, "고아 본문")

    with CaptureQueriesContext(connection) as queries:
        assert originals.purge_orphan_originals() == 1

    version_reads = [query["sql"] for query in queries if "library_documentversion" in query["sql"]]
    assert len(version_reads) <= 3, version_reads  # 한 번 읽은 집합과 고아로 보이는 파일의 잠금 아래 재확인
    assert not storage.exists(orphan.key)
